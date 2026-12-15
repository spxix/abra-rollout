"""Integrate the actual open capacity between observations, separating stale intervals."""

from collections import Counter
from datetime import datetime
import json, struct, tempfile
from itertools import pairwise


def seconds(value):
    return datetime.fromisoformat(value).timestamp()


def snapshots(stream, end):
    stream.seek(0)
    while stream.tell() < end:
        line = stream.readline(end - stream.tell())
        if not line:
            raise ValueError("event log shortened")
        if not line.endswith(b"\n"):
            # Only an interrupted final append may be incomplete.
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return
        else:
            event = json.loads(line)
        if event["kind"] == "snapshot":
            yield event["snapshot"]


def intervals(stream, end):
    for a, b in pairwise(snapshots(stream, end)):
        dt = seconds(b["at"]) - seconds(a["at"])
        if dt < 0:
            raise ValueError("nonmonotonic observations")
        yield a, dt


def select(stream, rank):
    # Nonnegative big-endian IEEE doubles sort lexicographically. Select one
    # exact order statistic in eight bounded passes over just the durations.
    prefix = b""
    for pos in range(8):
        counts = [0] * 256
        stream.seek(0)
        while block := stream.read(65536):
            for (value,) in struct.iter_unpack("8s", block):
                if value.startswith(prefix):
                    counts[value[pos]] += 1
        for digit, count in enumerate(counts):
            if rank < count:
                prefix += bytes([digit])
                break
            rank -= count
    return struct.unpack(">d", prefix)[0]


def timeline(root):
    path = root / "events.jsonl"
    if not path.exists():
        return None
    with path.open("rb") as stream, tempfile.TemporaryFile() as durations:
        end = stream.seek(0, 2)
        n = 0
        for _, dt in intervals(stream, end):
            durations.write(struct.pack(">d", dt))
            n += 1
        if not n:
            return None
        median = select(durations, n // 2)
        if not n % 2:
            median = (median + select(durations, n // 2 - 1)) / 2
        return integrate(intervals(stream, end), 3 * median)


def integrate(rows, stale):
    totals = Counter()
    for row, dt in rows:
        if dt > stale:
            totals["missing_seconds"] += dt
            continue
        totals["observed_seconds"] += dt
        a, v, total = row["limits"]
        busy, held = (row["reserved"].get(k, 0) for k in ("answer", "verify"))
        for lane, n, cap in [
            ("answer", busy, min(a, total)),
            ("verify", held, min(v, total)),
            ("all", busy + held, min(a + v, total)),
        ]:
            totals[lane + "_open"] += cap * dt
            totals[lane + "_reserved"] += n * dt
        free = row.get("free", max(0, min(a - busy, total - busy - held)))
        for reason, count in row.get("idle_slots", {row["idle_reason"]: free}).items():
            totals[reason + "_idle"] += count * dt
        if row["unobserved"]:
            totals["queue_missing_seconds"] += dt
        else:
            totals["queued"] += row["states"].get("queued", 0) * dt
        trace = row.get("trace")
        if trace is None or seconds(row["at"]) - seconds(trace["at"]) + dt > 120:
            totals["trace_missing_seconds"] += dt
        else:
            totals["pending_response"] += trace["pending"] * dt
            if "visible" in trace:
                totals["visible"] += trace["visible"] * dt
            totals["trace_missing_slots"] += trace["missing"] * dt
    return dict(
        unit="slot_seconds",
        totals=totals,
        reservation_fraction={
            k: totals[k + "_reserved"] / totals[k + "_open"]
            if totals[k + "_open"]
            else None
            for k in ("answer", "verify", "all")
        },
    )


def campaign_phases(root, schedule):
    """Integrate actual ramp changes and mirror waits against the charged ledger."""
    import math
    from . import campaign, scheduler
    from .files import read, sha, encoded
    from backends.abra import require

    p = campaign.experiment(root)
    limit = p["config"]["limits"]["slots"]
    config = p["config"]["scheduler"]
    pilots = read(root / "checks/pilots.json")
    scale = scheduler.scaled(root, p, sha(encoded(pilots)))
    require(scale and scale[0]["slots"] == config["steps"][0])
    changes = {seconds(r["at"]): r["slots"] for r in scale}
    deps = scheduler.dependencies(p, campaign.job_list(root))
    early, late = seconds(schedule["first"]), seconds(schedule["last"])
    led = (root / "allocations.jsonl").read_bytes()
    require(sha(led) == schedule["ledger"])
    charged = {
        seconds(z["at"]): z["occupied"]["slots"]
        for line in led.splitlines()
        if (z := json.loads(line))
    }
    bindings = campaign.private(root) / "images/bindings"
    spans, rest = {}, []
    for name, members in deps.items():
        times = [
            seconds(v["prepared"])
            for f in (root / name / "runs").glob("*/receipt.json")
            if (v := read(f))["kind"] == "answer"
        ]
        require(times)
        if members:
            require(scheduler.bound(bindings, members))
            bound = max(
                seconds(
                    read(bindings / j["group"] / j["case_sha256"] / "bound.json")["at"]
                )
                for j in members
            )
            require(bound <= min(times))
            spans[name] = (bound, min(times), max(times))
        else:
            rest.extend(times)
    last_free = max(rest, default=early)
    last = max([last_free, *(e for _, _, e in spans.values())])
    marks = sorted(
        {
            early,
            late,
            last_free,
            last,
            *charged,
            *changes,
            *(t for span in spans.values() for t in span),
        }
    )
    phases, unused, stages = Counter(), Counter(), Counter()
    held, stage = 0, None
    for t, u in pairwise(marks):
        held = charged.get(t, held)
        stage = changes.get(t, stage)
        if not early <= t < late:
            continue
        if stage is None:
            reason = "acceptance"
        elif t >= last:
            reason = "tail"
        elif (
            t >= last_free
            and any(t < x for x, _, _ in spans.values())
            and not any(x <= t < end for x, _, end in spans.values())
        ):
            reason = "mirror"
        elif stage == 0:
            reason = "paused"
        elif t < max(changes):
            reason = "ramp"
        else:
            reason = "dispatch"
        stages[str(stage) if stage is not None else "acceptance"] += u - t
        phases[reason] += u - t
        unused[reason] += (limit - held) * (u - t)
    require(
        math.isclose(
            sum(unused.values()),
            schedule["allocation_slot_seconds"]["unallocated"],
            abs_tol=0.01,
        )
    )

    def stamp(t):
        from datetime import UTC

        return datetime.fromtimestamp(t, UTC).isoformat()

    return dict(
        timing={n: [stamp(t) for t in span] for n, span in spans.items()},
        other_last=stamp(last_free),
        last=stamp(last),
        stage_seconds=stages,
        phase_seconds=phases,
        unallocated=unused,
        scale_sha256=sha(encoded(scale)),
    )
