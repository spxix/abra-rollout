"""Read-only Task-39 status. Keep platform states separate from measured activity."""

import argparse
from datetime import datetime, timezone
from collections import Counter
from sources import HERE, RAW, read
from core.timing import timeline


def batch_status(batch, detail, timing):
    s = read(batch / "status.json")
    trace = s.get("trace") or {}
    age = (
        (
            datetime.fromisoformat(s["at"]) - datetime.fromisoformat(trace["at"])
        ).total_seconds()
        if trace
        else None
    )
    alerts = [
        k for k in ("holds", "quota_paused", "judge_paused", "stalled") if s.get(k)
    ]
    if any(x["paused"] for x in s["isolation"].values()):
        alerts.append("source paused")
    current = dict(
        planned=s["planned"],
        waiting=sum(s["waiting"].values()),
        held=s["reserved"].get("answer", 0),
        verify=s["reserved"].get("verify", 0),
        judge=s["judge_reserved"],
        scored=s["scored"],
        isolated=s["quarantined"],
    )
    if (batch / "evaluation.json").is_file():
        evaluation = read(batch / "evaluation.json")
        assert evaluation["planned"] == current["planned"]
        assert current["scored"] <= evaluation["exported"] <= current["planned"]
        current["replayed"] = evaluation["exported"] - current["scored"]
        current["scored"] = evaluation["exported"]
        current["isolated"] = current["planned"] - current["scored"]
        alerts = ["certified"]
    if detail or alerts or current["held"] or current["isolated"] or current["scored"]:
        print(
            batch.parent.name,
            s["at"][11:19],
            *(f"{k}={v}" for k, v in current.items()),
            "queue",
            s["states_by_lane"].get("answer", {}).get("queued", 0),
            "unknown",
            s["unobserved"],
            "visible",
            trace.get("visible") if age is not None and age <= 120 else None,
            "sample",
            trace.get("at", "")[11:19],
            "free",
            s["free"],
            "available",
            s["dispatchable"],
            alerts,
        )
    if detail:
        print(
            " question owners",
            {k: v["attempts"] for k, v in s["unit_status"].items()},
            "unique",
            s.get("unique_questions"),
            "attempts",
            s.get("answer_attempts"),
            "retries",
            s.get("repeat_attempts"),
        )
        scores = Counter(
            read(p)["result"].get("label")
            for p in batch.glob("*/*/sample_1/score.json")
        )
        from training.flash import version
        from core.files import encoded, sha

        v = version()
        counts = []
        for f in batch.glob("*/*/sample_*/answer.json"):
            src = read(f)["artifacts"].get("source")
            if not src:
                continue
            p = batch / "checks/counts" / (sha(encoded([v, src])) + ".json")
            if p.exists() and (stamp := read(p)).get("flash1214"):
                counts.append(stamp["flash1214"])
        if scores or counts:
            print(
                " labels",
                dict(scores),
                "metered",
                len(counts),
                "15+ turns",
                sum(x["assistant_turns"] >= 15 for x in counts),
                "above 400k",
                sum(x["full_tokens"] > 400000 for x in counts),
            )
    if timing and (info := timeline(batch)):
        totals = info["totals"]
        print(
            " observed seconds",
            round(totals["observed_seconds"], 1),
            "unobserved",
            round(totals.get("missing_seconds", 0), 1),
            "answer reservation",
            info["reservation_fraction"]["answer"],
            "idle slot-seconds",
            {k: round(v, 1) for k, v in totals.items() if k.endswith("_idle") and v},
        )
    return current


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--detail", action="store_true")
    cli.add_argument("--timing", action="store_true")
    args = cli.parse_args()
    print(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    total = Counter()
    batches = []
    for p in sorted(HERE.glob("t39-*/admission.json")):
        b = p.parent / (p.parent.name + "-carbon")
        batches.append(b)
        if (b / "status.json").exists():
            total.update(batch_status(b, args.detail, args.timing))
    print(
        "latest snapshots",
        dict(total),
        "corpus files",
        len(list((RAW / "corpus/data").glob("*.parquet"))),
    )
    if args.timing:
        from core.accounting import answer_concurrency

        print("receipt through answer end", answer_concurrency(batches))
    charged = read(HERE / "balance/current.json")
    cap = Counter()
    for v in charged.values():
        cap.update(v)
    print("charged", dict(cap))
    assert (
        cap["slots"] <= 256
        and cap["verification_slots"] <= 32
        and cap["judge_workers"] <= 32
        and cap["sandbox_slots"] <= 288
    )


if __name__ == "__main__":
    main()
