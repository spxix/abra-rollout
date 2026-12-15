"""Count the retained rows and both token measures from effective, sealed results."""

import os
import sys
from collections import Counter

import batches
from batches import digest, encoded, freeze, need, read, root_for, series, sha
from replay_history import ordered_rows

# isort: split
# batches adds the pinned experiment modules to the import path.
from release import partition

COLUMNS = ["rows", "gemini_output", "k3_supervision"]
# Completeness is an observation on all attempts. It is not a scoring prerequisite.
DENOMINATOR = {
    "complete": "collected",
    "scored": "collected",
    "full": "scored",
    "base": "full",
    "retained": "base",
}
LOSSES = ("pending", "zero", "base_exclusion", "screen_exclusion")


def observation(row, verdict):
    label = partition(row, verdict)
    need(row["selected"] == bool(verdict))
    if verdict:
        need(
            verdict["sample_sha256"] == row["sample_sha256"]
            and verdict["item"] == row["item"]
            and verdict["projection_sha256"] == row["projection_sha256"]
            and verdict["tokens"] == row["k3"]["supervision_tokens"]
        )
    values = (
        1,
        (row["usage"] or {}).get("outputTokens"),
        row["k3"].get("supervision_tokens"),
    )
    need(all(v is None or (type(v) is int and v >= 0) for v in values))
    return row["item"], row["complete"], label, values


def summarize(observations):
    buckets = {k: [] for k in ("collected", *DENOMINATOR, *LOSSES)}
    for _, complete, category, values in observations:
        buckets["collected"].append(values)
        if complete:
            buckets["complete"].append(values)
        if category != "pending":
            buckets["scored"].append(values)
        if category not in ("pending", "zero"):
            buckets["full"].append(values)
        if category in ("retained", "screen_exclusion"):
            buckets["base"].append(values)
        buckets[category].append(values)
    totals, missing = {}, {}
    for name, group in buckets.items():
        amounts, absent = [], []
        for i in range(len(COLUMNS)):
            valid = [r[i] for r in group if r[i] is not None]
            amounts.append(sum(valid) if valid or not group else None)
            absent.append(len(group) - len(valid))
        totals[name] = amounts
        if any(absent):
            missing[name] = absent
    for i, value in enumerate(totals["collected"]):
        need(sum(totals[k][i] or 0 for k in (*LOSSES, "retained")) == (value or 0))

    def ratios(name, denominator):
        return [
            n / d if d and n is not None else None
            for n, d in zip(totals[name], totals[denominator], strict=True)
        ]

    return {
        "amount": totals,
        "missing_rows": missing,
        "fraction_collected": {
            k: ratios(k, "collected") for k in totals if k != "collected"
        },
        "fraction_entering": {k: ratios(k, d) for k, d in DENOMINATOR.items()},
    }


def scan(root, contribution):
    folder = root / "post-rollout" / contribution["screen"]
    votes = read(folder / "decisions.json")
    by_key = {v["sample_sha256"]: v for v in votes}
    need(len(by_key) == len(votes))
    rows, kept = [], []
    for (_, _, row), source in zip(
        ordered_rows(root, contribution), contribution["rows"], strict=True
    ):
        key = row["sample_sha256"]
        need(key == source["fingerprint"] and row["item"] == source["item"])
        record = observation(row, by_key.pop(key, None))
        rows.append(record)
        if record[2] == "retained":
            kept.append(key)
    info = contribution["info"]
    need(not by_key and sha(encoded(kept)) == info["selected_order"])
    need(len(rows) == 1000 and Counter(r[0] for r in rows) == contribution["counts"])
    return rows


def scope(rows, expected):
    result = summarize(rows)
    retained = result["amount"]["retained"]
    need(
        retained[0] == expected["rows"]
        and retained[2] == expected["supervision_tokens"]
    )
    return {
        "total": result,
        "items": {k: summarize([r for r in rows if r[0] == k]) for k in series.ITEMS},
    }


def report(number):
    batches.protect()
    root = root_for(number)
    checks = root / "checks"
    batches_by_name = batches.accepted(number)
    batches_by_name[root.name] = series.contribution(root)
    cumulative = read(checks / "cumulative.json")
    sources = batches.HISTORY + [root_for(i) for i in range(1, number + 1)]
    need(
        cumulative["batches"]
        == [
            dict(**b["info"], delivery_sha256=b["delivery"], screen=b["screen"])
            for b in batches_by_name.values()
        ]
    )
    by_batch, current, combined = {}, [], []
    for p in sources:
        b = batches_by_name[p.name]
        rows = scan(p, b)
        combined.extend(rows)
        if p not in batches.HISTORY:
            current.extend(rows)
        by_batch[p.name] = summarize(rows)
        if p == root:
            this = scope(rows, b["info"])
    need(len(current) == number * 1000 and len(combined) == len(sources) * 1000)
    report = {
        "columns": COLUMNS,
        "denominator": DENOMINATOR,
        "cumulative_sha256": digest(checks / "cumulative.json"),
        "batches": by_batch,
        "batch": this,
        "new": scope(current, cumulative["new"]["readback"]),
        "cumulative": scope(combined, cumulative["cumulative"]["readback"]),
    }
    freeze(checks / "retention.json", report)
    print("retained", this["total"]["amount"]["retained"])


if __name__ == "__main__":
    os.umask(0o077)
    try:
        report(int(sys.argv[1]))
    except Exception as exc:  # noqa: BLE001  Redact restricted paths in failures.
        series.fail(exc)
