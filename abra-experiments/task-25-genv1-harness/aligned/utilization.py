"""Time-weighted occupancy. A slot can be both reported queued and active on the host."""

import json
from collections import Counter
from datetime import datetime
import sys
from study import OUT, LABELS, freeze, read, require
from coordinate import routed as cohort


def when(t):
    return datetime.fromisoformat(t).timestamp()


def summarize(rows):
    sums = Counter()
    idle = Counter()
    spans = Counter()
    credits = Counter()
    examples = {}
    applied = Counter()
    longest = 0
    observations = []
    last = 0
    for x, y in zip(rows, rows[1:]):
        now = when(x["at"])
        dt = when(y["at"]) - now
        longest = max(longest, dt)
        require(dt >= 0)
        if dt > 90:
            sums["missing_s"] += dt
            continue
        sums["seconds"] += dt
        columns = x["columns"]
        used = sum(c["answers"] for c in columns.values())
        charged = x["charged"]["slots"]
        require(charged <= 128 and x["charged"]["verification_slots"] <= 8)
        n = max(used, charged)
        require(n <= 128)
        stale = any(c["stale"] and not c["done"] for c in columns.values())
        metrics = dict(
            reserved=used,
            charged=charged,
            queued=sum(c["queue"] for c in columns.values()),
            visible=sum(c["visible"] for c in columns.values()),
            unobserved=sum(c["unobserved"] for c in columns.values()),
            dispatchable=sum(c["dispatchable"] for c in columns.values()),
            granted=sum(c["grant"] for c in columns.values()),
            verifying=sum(c["verifying"] for c in columns.values()),
        )
        for key, v in metrics.items():
            sums[key] += v * dt
        if stale:
            sums["stale_s"] += dt
        left = 128 - used

        def account(reason, count):
            nonlocal left
            value = max(0, min(count, left))
            idle[reason] += dt * value
            left -= value

        account("dispatchable", metrics["dispatchable"])
        if x["blocked"]:
            account("blocked", left)
        elif not any(c["waiting"] for c in columns.values()):
            account("tail", left)
        else:
            account("allocated", charged - used)
            for t in ("bio", "kd"):
                order = [k for k in LABELS if k.endswith(t)]
                actual = sum(columns[k]["answers"] for k in order)
                bound = x["limits"][t]
                wait = sum(columns[k]["waiting"] for k in order)
                possible = sum(
                    columns[k]["waiting"]
                    for k in order
                    if columns[k]["admitted"]
                    and not (columns[k]["hold"] or columns[k]["stale"])
                )
                gap = max(0, bound - actual)
                account("not_ready", min(wait - possible, max(0, gap - possible)))
                account(
                    "turnover",
                    min(
                        possible,
                        gap,
                        max(0, bound - sum(columns[k]["charged"] for k in order)),
                    ),
                )
            account("service", left)
        require(left == 0)
        for t in ("bio", "kd"):
            order = [k for k in LABELS if k.endswith(t)]
            v = x["load"][t]
            n = sum(columns[k]["answers"] for k in order)
            spans[t, x["limits"][t]] += dt
            credits[t, x["decisions"][t]] += dt
            applied[t] += n * dt
            for j, k in enumerate(order):
                c = columns[k]
                if j and c["grant"] and k not in examples:
                    examples[k] = dict(
                        at=x["at"],
                        limit=x["limits"][t],
                        granted=c["grant"],
                        reserved=n,
                        prior={
                            u: {
                                f: columns[u][f]
                                for f in [
                                    "answers",
                                    "waiting",
                                    "admitted",
                                    "stale",
                                    "hold",
                                    "grant",
                                ]
                            }
                            for u in order[:j]
                        },
                    )
        if now - last >= 59:
            observations.append(
                dict(
                    at=x["at"],
                    **metrics,
                    limits=x["limits"],
                    decisions=x["decisions"],
                    load=x["load"],
                    service={
                        t: sum(
                            v["answers"] for k, v in columns.items() if k.endswith(t)
                        )
                        for t in ("bio", "kd")
                    },
                )
            )
            last = now
    require(abs(sum(idle.values()) + sums["reserved"] - 128 * sums["seconds"]) < 1)
    return dict(
        start=rows[0]["at"],
        end=rows[-1]["at"],
        records=len(rows),
        max_interval=round(longest, 3),
        seconds=round(sums["seconds"], 3),
        missing=round(sums["missing_s"], 3),
        stale=round(sums["stale_s"], 3),
        average={k: round(sums[k] / sums["seconds"], 3) for k in metrics},
        idle={k: round(s / 3600, 4) for k, s in idle.items()},
        service_limits={
            t: {str(k): round(s / 60, 2) for (name, k), s in spans.items() if name == t}
            for t in ("bio", "kd")
        },
        decisions={
            t: {k: round(s / 60, 2) for (name, k), s in credits.items() if name == t}
            for t in ("bio", "kd")
        },
        by_service={t: round(v / sums["seconds"], 3) for t, v in applied.items()},
        examples=examples,
        minutes=observations,
    )


def load():
    with (OUT / "dispatch/dispatch.jsonl").open() as f:
        return [json.loads(line) for line in f if line.endswith("\n")]


if __name__ == "__main__":
    doc = summarize(load())
    print(doc["start"], doc["end"], doc["average"], doc["idle"], doc["missing"])
    if "--seal" in sys.argv:
        require(
            all(read(cohort(k)[1] / "readback.json")["answers"] == 113 for k in LABELS)
        )
        freeze(OUT / "results/occupancy.json", doc)
