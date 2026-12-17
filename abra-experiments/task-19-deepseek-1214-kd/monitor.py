import json, time, shlex, math, traceback
from collections import defaultdict
from statistics import median
import os
from records import CFG, CHECKS, HERE, MAIN, encoded, ledger, read
from backends import analysis_host, abra
from core.files import write

PATH = CHECKS / "minutes.jsonl"
CACHE = CHECKS / "latest.json"
cfg = read(MAIN / "config.json")


def p95(v):
    return sorted(v)[math.ceil(0.95 * len(v)) - 1] if v else None


def stats(v):
    return [round(x, 2) for x in (median(v), p95(v), max(v))] if v else []


def tick(cache):
    now = time.time()
    status = read(MAIN / "status.json")
    live = {}
    todo = set(status["reserved_runs"]) | set(cache.get("active", []))
    for rid in todo:
        folder = MAIN / "runs" / rid
        rec = read(folder / "receipt.json")
        if rec["kind"] != "answer" or not (folder / "observed.json").exists():
            continue
        obs = read(folder / "observed.json")
        for row in obs["cases"]:
            sid = row.get("sessionId")
            if not sid:
                continue
            b = rec["inputs"][row["id"]]["sample"]["dataset"]
            live[sid] = (b, rid, row["state"])
    old = cache.get("sessions", {})
    inp = dict(
        root=analysis_host.sessions(cfg),
        sessions={sid: old.get(sid, {}) for sid in live},
    )
    rows = (
        json.loads(
            analysis_host.ssh(
                "python3 -c " + shlex.quote((HERE / "pulse.py").read_text()),
                encoded(inp),
                timeout=45,
            )
        )
        if live
        else {}
    )
    now = time.time()
    points = defaultdict(list, cache.get("points", {}))
    by = defaultdict(list)
    for sid, v in rows.items():
        b, rid, state = live[sid]
        v.update(dataset=b, run=rid, state=state)
        points[b].extend(v.pop("points"))
        if state not in ("completed", "canceled", "failed", "timed_out", "cancelled"):
            by[b].append(v)
    metrics = {}
    candidates = []
    for b in CFG["order"]:
        points[b] = [p for p in points[b] if p[0] > now - 300]
        vals = by[b]
        wait = [
            max(0, v.get("sampled", now) - v["pending"])
            for v in vals
            if v.get("pending") and not v.get("header")
        ]
        stream = [
            max(0, v.get("sampled", now) - v["header"])
            for v in vals
            if v.get("pending") and v.get("header")
        ]
        h = [p[2] for p in points[b] if p[1] == "h"]
        r = [p[2] for p in points[b] if p[1] == "r"]
        per_minute = [p for p in points[b] if p[0] > now - 60]
        for sid, v in rows.items():
            if (
                v["dataset"] != b
                or not v.get("pending")
                or v.get("final")
                or v.get("error")
            ):
                continue
            age = now - v["pending"]
            if age < 300:
                continue
            hist = old.get(sid, {})
            v["stale"] = (
                hist.get("stale", 0) if hist.get("pending") == v["pending"] else 0
            ) + 1
            candidates.append(
                dict(
                    run=v["run"],
                    session=sid,
                    dataset=b,
                    header=v.get("header"),
                    pending=v["pending"],
                    age=round(age),
                    stale=v["stale"],
                    budget=round(10800 - now + v["first"]),
                )
            )
        metrics[b] = dict(
            responses_min=sum(p[1] == "r" for p in per_minute),
            output_min=sum(p[2] or 0 for p in per_minute if p[1] == "r"),
            wait60=sum(x >= 60 for x in wait),
            http_errors=sum(p[1] == "h" and (p[3] or 0) >= 400 for p in points[b]),
            duration=stats([p[3] for p in points[b] if p[1] == "r"]),
            active=len(vals),
            visible=sum(bool(v.get("first")) for v in vals),
            responses=len(r),
            output=sum(x or 0 for x in r),
            missing=r.count(None),
            headers=stats(h),
            waiting=len(wait),
            age=stats(wait),
            streaming=len(stream),
            stream_age=stats(stream),
            tools=sum(p[1] == "t" for p in points[b]),
            budget_min=round(
                min(
                    [10800 - now + v["first"] for v in vals if v.get("first")],
                    default=10800,
                )
            ),
            errors=sum(bool(v.get("error")) for v in vals),
        )
    cache = dict(active=status["reserved_runs"], sessions=rows, points=points)
    write(CACHE, encoded(cache), replace=True)
    row = {
        k: status.get(k)
        for k in (
            "reserved",
            "states",
            "limits",
            "scored",
            "quarantined",
            "judge_reserved",
            "unobserved",
            "free",
            "dispatchable",
            "holds",
            "quota_paused",
            "judge_paused",
            "idle_slots",
        )
    }
    row.update(at=abra.now(), observed=status["at"], epoch=now, metrics=metrics)
    row["watch"] = candidates
    with PATH.open("a") as f:
        print(json.dumps(row), file=f)
    return cache


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(CHECKS / "monitor"):
        cache = read(CACHE) if CACHE.exists() else {}
        while not (MAIN / "retirement.json").exists():
            start = time.monotonic()
            try:
                cache = tick(cache)
            except Exception as e:
                print(
                    abra.now(),
                    type(e).__name__,
                    [(t.name, t.lineno) for t in traceback.extract_tb(e.__traceback__)][
                        -4:
                    ],
                    flush=True,
                )
            time.sleep(max(1, 60 - time.monotonic() + start))
