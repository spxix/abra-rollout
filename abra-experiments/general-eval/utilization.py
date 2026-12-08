"""Integrate observed slot counts. No inference concurrency is inferred from sessions."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path


def epoch(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Use an explicit time zone")
    return t.timestamp()


def integrate(events, start, end, max_gap):
    if end <= start or max_gap <= 0:
        raise ValueError("Invalid window")
    samples = []
    for row in events:
        if row["event"] not in (
            "occupancy",
            "capacity",
            "stage_start",
            "stage_end",
            "stage_failure",
            "scheduler_switch",
        ):
            continue
        t = row.get("observed_epoch") or epoch(row["at"])
        samples.append((t, row))
    seconds = capacity = used = queued = dispatchable = known = 0
    reasons = Counter()
    idle = Counter()
    for (t, x), (u, _) in zip(samples, samples[1:]):
        dt = min(end, u) - max(start, t)
        if (
            dt <= 0
            or u - t > max_gap
            or x["event"] not in ("capacity", "occupancy")
            or not x.get("reconciled", True)
        ):
            continue
        limit = x["outer_target"]
        reserved = x["reserved"]
        if not 0 <= reserved <= limit:
            continue
        seconds += dt
        capacity += limit * dt
        used += reserved * dt
        queued += x["queued_without_session"] * dt
        reason = x.get("idle_reason", "legacy_unclassified")
        reasons[reason] += dt
        idle[reason] += (limit - reserved) * dt
        if "dispatchable" in x:
            known += dt
            dispatchable += min(limit - reserved, x["dispatchable"]) * dt
    return dict(
        observed_seconds=seconds,
        missing_seconds=end - start - seconds,
        max_gap_seconds=max_gap,
        reserved_fraction=used / capacity if capacity else None,
        actual_inference_fraction=None,
        idle_slot_hours=(capacity - used) / 3600,
        queued_without_session_slot_hours=queued / 3600,
        dispatchability_observed_seconds=known,
        dispatchable_idle_slot_hours=dispatchable / 3600 if known else None,
        seconds_by_reason=dict(reasons),
        idle_slot_hours_by_reason={k: v / 3600 for k, v in idle.items()},
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("start")
    p.add_argument("end")
    p.add_argument(
        "--max-gap",
        type=float,
        required=True,
        help="Exclude longer intervals and report them as missing",
    )
    args = p.parse_args()
    with (args.output / "operations/events.jsonl").open() as f:
        events = (json.loads(line) for line in f if line.endswith("\n"))
        print(
            json.dumps(
                integrate(events, epoch(args.start), epoch(args.end), args.max_gap),
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
