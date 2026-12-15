"""Schedule post-collection reviews independently from the frozen decision policy."""

import json
import math
import time
import uuid
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from core.files import freeze, read
from core.quota import QuotaPaused


def settings(checks):
    path = checks / "review-workers.json"
    if path.exists():
        config = read(path)["config"]
    else:
        # Earlier experiments predate the independent review budget.
        config = dict(
            initial=4,
            probe=4,
            window=64,
            baseline_rps={"screen": 0, "a": 0, "b": 0},
            view_batch=60,
        )
    if (
        set(config) != {"initial", "probe", "window", "baseline_rps", "view_batch"}
        or not isinstance(config["baseline_rps"], dict)
        or set(config["baseline_rps"]) != {"screen", "a", "b"}
        or not all(
            type(v) in (float, int) and math.isfinite(v) and v >= 0
            for v in config["baseline_rps"].values()
        )
        or not all(type(v) is int for k, v in config.items() if k != "baseline_rps")
        or not 0 < config["initial"] <= config["probe"]
        or config["window"] < config["probe"]
        or config["view_batch"] < 1
    ):
        raise ValueError("invalid review concurrency")
    return config


def attempts(checks, stage):
    if stage == "screen":
        for f in (checks / "trial").glob("*/attempts/*.end"):
            start = read(f.with_suffix(".start"))["time"]
            yield start, f.stat().st_mtime, str(read(f)["status"])
    else:
        log = checks / "blind/votes.jsonl"
        if log.exists():
            for r in map(json.loads, log.read_bytes().splitlines()):
                if r["mode"] == stage and r["status"] != "start":
                    yield r["started"], r["ended"], r["status"]


def metrics(rows, since=None, until=None):
    if not rows:
        return dict(completed=0, limited=0, errors={}, ok=0)
    start = min(r[0] for r in rows) if since is None else since
    stop = max(r[1] for r in rows) if until is None else until
    durations, edges, counts = [], [], Counter()
    for left, right, status in rows:
        if start < right <= stop:
            counts[status] += 1
            durations.append(max(0, right - left))
        if max(left, start) < min(right, stop):
            edges.extend([(max(left, start), 1), (min(right, stop), -1)])
    durations.sort()
    running = peak = 0
    for _, step in sorted(edges):
        running += step
        peak = max(peak, running)
    ok = counts.pop("ok", 0)
    span = stop - start
    return dict(
        start=start,
        end=stop,
        seconds=span,
        completed=len(durations),
        ok=ok,
        limited=counts["429"] + counts["http429"],
        errors=dict(sorted(counts.items())),
        ok_per_second=ok / span if span > 0 else None,
        peak=peak,
        mean_active=-sum((t - start) * d for t, d in edges) / span
        if span > 0
        else None,
        **{
            f"p{p}_seconds": durations[math.ceil(len(durations) * p / 100) - 1]
            if durations
            else None
            for p in (50, 95)
        },
    )


def adjust(config, stage, workers, baseline, record):
    """Use only completed observations. A failed probe stays at the initial level."""
    first = config["initial"]
    if record["errors"]:
        return first, False
    if workers == first:
        if (
            baseline is None
            and record["ok"] >= config["window"]
            and record["ok_per_second"] > config["baseline_rps"][stage]
        ):
            return config["probe"], record["ok_per_second"]
    elif record["ok"] >= config["window"] and record["ok_per_second"] <= baseline:
        return first, False
    return workers, baseline


def dispatch(checks, stage, groups, one, paused, *, snapshot=None):
    """Prefetch a source window as slots refill. Preserve input order in the return value."""
    cfg = settings(checks)
    workers = cfg["initial"]
    baseline = None
    started = tick = time.time()
    step = cfg["window"]
    outputs, records = [], []
    groups, ready = iter(groups), deque()
    exhausted = False
    pending = {}
    source = None
    take = snapshot or (lambda: list(attempts(checks, stage)))
    path = checks / "review-runs" / str(uuid.uuid4())

    def observe(final):
        nonlocal workers, baseline, tick
        stop = time.time()
        data = take()
        if tick == started:
            tick = min((left for left, _, _ in data if left >= started), default=tick)
        rec = metrics(data, tick, stop)
        before = workers
        if not final:
            workers, baseline = adjust(cfg, stage, workers, baseline, rec)
        rec.update(workers=before, next_workers=workers, final=final)
        freeze(path / f"{len(records):04d}.json", rec)
        records.append(rec)
        tick = stop
        print(
            "review",
            stage,
            len(outputs) - len(pending),
            before,
            workers,
            rec["ok"],
            rec.get("ok_per_second"),
            rec["errors"],
            flush=True,
        )

    with ThreadPoolExecutor(1) as reader, ThreadPoolExecutor(cfg["probe"]) as pool:
        try:
            while not exhausted or ready or pending:
                if paused():
                    raise QuotaPaused()
                if not exhausted and source is None and len(ready) < cfg["view_batch"]:
                    source = reader.submit(next, groups, None)
                while ready and len(pending) < workers:
                    if paused():
                        raise QuotaPaused()
                    pending[pool.submit(one, ready.popleft())] = len(outputs)
                    outputs.append(None)
                waiting = set(pending)
                if source is not None:
                    waiting.add(source)
                done, _ = wait(waiting, return_when=FIRST_COMPLETED)
                for f in done:
                    if f is source:
                        batch = f.result()
                        source = None
                        if batch is None:
                            exhausted = True
                        else:
                            ready.extend(batch)
                    else:
                        outputs[pending.pop(f)] = f.result()
                if len(outputs) - len(pending) >= step:
                    observe(False)
                    step += (
                        cfg["window"]
                        if workers == cfg["initial"]
                        else 2 * cfg["window"]
                    )
        finally:
            wait(pending)
            observe(True)
            freeze(
                path / "run.json", dict(stage=stage, started=started, windows=records)
            )
    return outputs


def summarize(checks):
    out = {}
    runs = sorted(
        (read(f) for f in (checks / "review-runs").glob("*/run.json")),
        key=lambda r: r["started"],
    )
    for mode, name in (("screen", "screen"), ("a", "blind"), ("b", "challenge")):
        rows = list(attempts(checks, mode))
        # Recalculate active time with completed receipts, including requests that
        # were still in flight at each scaling decision.
        phases = [r for r in runs if r["stage"] == mode]
        for run in phases:
            for window in run["windows"]:
                if "start" in window:
                    summary = metrics(rows, window["start"], window["end"])
                    for k in ("peak", "mean_active"):
                        window[k] = summary[k]
        out[name] = dict(overall=metrics(rows), runs=phases)
    return out
