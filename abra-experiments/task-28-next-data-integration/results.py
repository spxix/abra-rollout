"""Summarize only certified campaigns. Do not infer training rows from API success."""

from admit import HERE, read, require, encoded, sha, freeze, digest
from collections import Counter
import json, os, sys


def results(root):
    config = read(root / "pilot.json")
    name = config["order"][0]
    q = read(HERE / "checks" / (name + ".json"))
    train = read(root / "training.json")
    batch = config["teachers"]["flash"]["batches"]
    decisions = []
    for b in batch:
        path = root / b["name"]
        [r] = read(path / "decisions.json")
        require(
            r["archive_verified"]
            and r["replay_verified"]
            and r["state"] == "scored"
            and r["recorded_score"] == r["score"]
        )
        require(r["item"] == name and r["score"] in (0, 1))
        record = {
            k: r[k]
            for k in (
                "sample_sha256",
                "case_sha256",
                "sample",
                "identity",
                "termination",
                "score",
                "result",
                "usage",
                "timing",
                "trace",
                "k3",
                "selected",
                "archive_verified",
                "replay_verified",
                "batch",
            )
        }
        record.update(decision_sha256=digest(path / "decisions.json"))
        decisions.append(record)
    eligible = sum(r["selected"] for r in decisions)
    require(
        eligible
        == train["post_rollout"]["eligible"]
        == train["rows"] + train["post_rollout"]["dropped"]
    )
    require(len(set(x["sample_sha256"] for x in decisions)) == len(batch))
    return dict(
        pool=q["accepted"],
        planned=len(batch),
        scored=len(decisions),
        unresolved=0,
        positive=sum(x["score"] for x in decisions),
        labels=dict(Counter(x["result"]["label"] for x in decisions)),
        eligible=eligible,
        rows=train["rows"],
        full_tokens=train["full_tokens"],
        supervision_tokens=train["supervision_tokens"],
        run_ms=sum(x["timing"]["runMs"] for x in decisions),
        queue_ms=sum(x["timing"]["queuedMs"] for x in decisions),
        input_tokens=sum(x["usage"]["inputTokens"] for x in decisions),
        output_tokens=sum(x["usage"]["outputTokens"] for x in decisions),
        tool_calls=sum(x["trace"].get("calls", 0) for x in decisions),
        billed_amount=None,
        training_sha256=digest(root / "training.json"),
        runtime_sha256=digest(root / "runtime.json"),
        samples=decisions,
    )


if __name__ == "__main__":
    os.umask(0o077)
    all_results = {}
    for root in sorted((HERE / "pilots").glob("t28-*")):
        if not (root / "training.json").exists():
            continue
        name = read(root / "pilot.json")["order"][0]
        summary = results(root)
        freeze(HERE / "checks" / (name + ".outcomes.json"), summary)
        all_results[name] = summary
        print(
            name,
            summary["labels"],
            summary["rows"],
            summary["run_ms"],
            summary["tool_calls"],
        )
    totals = {
        k: sum(x[k] for x in all_results.values())
        for k in (
            "pool",
            "planned",
            "positive",
            "rows",
            "full_tokens",
            "supervision_tokens",
            "run_ms",
            "queue_ms",
            "input_tokens",
            "output_tokens",
        )
    }
    totals["pilot_pool"] = totals.pop("pool")
    expanded = HERE / "checks/expanded/appworld.audit.json"
    if expanded.exists() and "appworld" in all_results:
        totals["published_pool"] = (
            totals["pilot_pool"]
            - all_results["appworld"]["pool"]
            + read(expanded)["checked"]
        )
    from core import assets

    views = read(assets.CATALOG)["pools"]
    totals["published_pool"] = sum(views[name]["count"] for name in all_results)
    print(totals)
