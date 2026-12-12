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
