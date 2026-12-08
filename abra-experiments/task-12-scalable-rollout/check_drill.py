"""Gate G4 on observed overlap, isolation, recovery and capacity, including injected signals."""

import json, os
from drill import root, proof, external
from execute import read, freeze, ledger, G
from verify_export import check
from core.timing import seconds
from core.controller import receipts


def audit():
    report = read(root / "report.json")
    partial = read(proof / "sample-report.json")
    modes = [x["current"] for x in report["isolation_history"]]
    check(
        modes == ["strict", "sample", "strict"]
        and report["retired"]
        and report["scored_all"],
        "mode",
    )
    check(read(external / "report.json")["retired"], "peer")
    check(
        partial["quarantined"] == 1
        and not partial["scored_all"]
        and read(proof / "partial-export.json")["exported"] == 19
        and read(proof / "isolated-export.json")["exported"] == 1,
        "denominator",
    )
    check(
        set(read(proof / "strict-block.json")["unknown"])
        & set(read(proof / "overlap.json")["external"]),
        "external",
    )
    events = [json.loads(line) for line in (root / "events.jsonl").open()]
    frames = [
        e["snapshot"]
        for e in events
        if e["kind"] == "snapshot" and e["snapshot"]["isolation_mode"] == "sample"
    ]
    check(all(not f["unknown"] for f in frames), "own only")
    start, end = [seconds(x["at"]) for x in report["isolation_history"][1:]]
    check(
        not any(
            start < seconds(json.loads(line)["at"]) < end
            for line in (root / "inventory.jsonl").open()
        ),
        "no account list",
    )

    def at(name):
        return seconds(read(proof / (name + ".json"))["at"])

    begin, finish = at("delay-start"), at("delay-end")
    fast = [
        s
        for s in ledger.manifest(root, G)
        if s.dataset != "aa"
        and begin <= (root / s.path / "score.json").stat().st_mtime <= finish
    ]
    check(fast, "parallel grade")
    pressure = at("synthetic-pressure")
    low = next(
        seconds(f["at"])
        for f in frames
        if seconds(f["at"]) >= pressure and f["judge_limit"] == 1
    )
    restored = next(
        seconds(f["at"])
        for f in frames
        if seconds(f["at"]) > low and f["judge_limit"] > 1
    )
    check(
        any(
            f["judge_paused"] and not f["quota_paused"] and f["reserved"].get("answer")
            for f in frames
        ),
        "independent",
    )
    bound = max(
        f["reserved"].get("answer", 0) + f["workers"].get("grade", 0) for f in frames
    )
    check(bound <= 20, "joint upper bound")
    check(sum(len(r["ids"]) for r in receipts(root).values()) == 20, "no resampling")
    fault = read(proof / "injection.json")
    s = ledger.Sample(**fault["sample"])
    check(
        read(root / s.path / "answer.json")["artifacts"] == fault["proof"], "same proof"
    )
    freeze(
        proof / "verified.json",
        dict(
            modes=modes,
            fast_during_delay=len(fast),
            synthetic_pressure_recovery_s=restored - low,
            synthetic_independent_pause=True,
            upper_bound_including_fast=bound,
            isolated=1,
            recovered_from_same_archive=True,
            planned=20,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    audit()
