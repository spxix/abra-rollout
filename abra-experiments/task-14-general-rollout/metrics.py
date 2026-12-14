"""Aggregate certified Task-14 rows, with denominators from the original draw."""

import json
import math
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime

from backends.abra import require
from core import archive, campaign, controller, ledger
from core.files import freeze, read, sha
from quality import CHECKS, HERE, ROOT, fingerprint, members

DOMAINS = {
    "engineering": ["deepcoder", "swe_rebench", "tmax"],
    "science": ["deepmath", "science_open", "science_python"],
    "office": ["workplace", "dr_tulu2_web", "dr_tulu2_finance"],
    "instruction": ["nemotron_if", "ifevalg", "arena"],
    "vision": ["docvqa", "infographicvqa", "chartqa", "textvqa"],
}


def distribution(values):
    items = sorted(n for n in values if n is not None)
    out = {"count": len(items), "total": sum(items) if items else None}
    if items:
        for q in (50, 90, 95, 100):
            out["p" + str(q)] = items[math.ceil(q / 100 * len(items)) - 1]
    return out


def judge_stats(b, s, row):
    folder = archive.material(b, s) / s.path.name / "judge"
    stats = Counter()
    for p in folder.glob("*.request"):
        stats["requests"] += 1
        reply = p.with_suffix(".json")
        if not reply.exists():
            continue
        r = read(reply)
        if r.get("transport"):
            stats["transport"] += 1
        elapsed = r.get("timing", {}).get("elapsed_s")
        if elapsed is not None:
            stats.update(seconds=elapsed, timed=1)
        usage = r.get("usage") or {}
        if all(
            type(usage.get(k)) is int for k in ("prompt_tokens", "completion_tokens")
        ):
            stats.update(
                input=usage["prompt_tokens"],
                output=usage["completion_tokens"],
                metered=1,
            )
    stats["http"] = len(row["http"]["judge"])
    stats["identified"] = sum(bool(v["request_id"]) for v in row["http"]["judge"])
    return stats


def sample_stats(b, s, row):
    proof = read(b / s.path / "answer.json")["artifacts"]
    r = proof["observation"]["receipt"]
    init = proof["observation"].get("initialization_finished_ms")
    done = r.get("answer_finished_ms")
    start = r.get("started_ms") or init
    duration = (done - start) / 1000 if start and done and start <= done else None
    run = row["timing"]["runMs"]
    separate = b / s.path / "verification.json"
    verification = (
        (read(separate).get("timing") or {}).get("runMs") if separate.exists() else None
    )
    usage = row["usage"] or {}
    k = row["k3"]
    t = row["trace"]
    records = row["http"]["answer"]
    return {
        "row": row,
        "judge": judge_stats(b, s, row),
        "stats": {
            "dispatched": 1,
            "archived": 1,
            "scored": int(row["score"] is not None),
            "complete": int(row["complete"]),
            "full_score": int(row["score"] == 1),
            "pending": int(row["score"] is None),
            "selected": int(row["selected"]),
            "tool_samples": int(bool(t.get("calls"))),
            "tool_calls": t.get("calls", 0),
            "tool_errors": t.get("tool_errors", 0),
            "python_samples": int(bool(t.get("python_calls"))),
            "partial_thinking": int(
                bool(t.get("missing")) and row["stages"]["thinking"]
            ),
            "compactions": t.get("compactions", 0),
            "http": len(records),
            "with_id": sum(bool(v.get("request_id")) for v in records),
            "http_429": sum(v["status"] == 429 for v in records),
            "model_errors": usage.get("errors", 0),
            "separate_verification": int(separate.exists()),
        },
        "times": {
            "answer_s": duration,
            "verify_s": verification / 1000 if verification is not None else None,
            "run_s": run / 1000 if run is not None else None,
            "queue_ms": row["timing"].get("queuedMs"),
            "model_ms": usage.get("durationMs"),
            "max_call_ms": usage.get("maxDurationMs"),
            "calls": usage.get("calls"),
            "input": usage.get("inputTokens"),
            "output": usage.get("outputTokens"),
            "measured_full": k.get("full_tokens"),
            "measured_supervision": k.get("supervision_tokens"),
        },
    }


def summarize(samples, available):
    complete = [s for s in samples if s["row"]["selected"]]
    stages = Counter()
    count = Counter()
    judge = Counter()
    reasons = Counter()
    for s in samples:
        r = s["row"]
        count.update(s["stats"])
        judge.update(s["judge"])
        stages.update(k for k, v in r["stages"].items() if not v)
        if r["score"] != 1:
            label = r["review"].get("issue") or (r["result"] or {}).get("label", "zero")
            if (
                not isinstance(label, str)
                or not label.isascii()
                or not label.replace("_", "").isalnum()
                or len(label) > 60
            ):
                label = "other"
            reasons[label] += 1
    selected = {
        k: distribution([s["row"]["k3"][k] for s in complete])
        for k in ("full_tokens", "supervision_tokens", "images")
    }
    n = len(samples)
    amount = selected["supervision_tokens"]["total"] or 0
    timing = {
        k: distribution([s["times"][k] for s in samples]) for k in samples[0]["times"]
    }
    run = timing["run_s"]
    return {
        "available": available,
        "planned": n,
        "remaining": available - n,
        "counts": count,
        "failed_criteria": stages,
        "loss": reasons,
        "selected": selected,
        "judge": judge,
        "all": timing,
        "yield": amount / n,
        "run_hours_per_million": run["total"] * 1e6 / 3600 / amount
        if amount and run["count"] == n
        else None,
        "per_million_fee": None,
    }


def aggregate(names):
    index = members()
    results = {}
    elapsed = Counter()
    events = []
    attempts = Counter()
    for name in names:
        b = ROOT / name
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        audited = read(CHECKS / (name + ".json"))
        require(sha((b / "decisions.json").read_bytes()) == audited["decisions"])
        for s, r in zip(rows, read(b / "decisions.json"), strict=True):
            require(s not in results and r["sample_sha256"] == fingerprint(s))
            results[s] = sample_stats(b, s, r)
        elapsed.update(read(b / "report.json")["timing"]["totals"])
        for rid, rec in controller.receipts(b).items():
            folder = b / "runs" / rid
            events.extend(
                [
                    datetime.fromisoformat(rec["prepared"]),
                    datetime.fromisoformat(read(folder / "settled.json")["at"]),
                ]
            )
            k = rec["kind"]
            attempts[k + "_runs"] += 1
            attempts[k + "_cases"] += len(rec["ids"])
            attempts[k + "_released"] += sum(1 for _ in folder.glob("*.released.json"))
            attempts[k + "_post"] += sum(1 for _ in folder.glob("submit-*.json"))
    pools = read(HERE / "pool/sample.json")["items"]
    items = defaultdict(list)
    layers = defaultdict(list)
    cases = {}
    images = set()
    selected_images = set()
    for s, meta in index.items():
        if s not in results:
            continue
        item = meta["item"]
        sample = results[s]
        row = sample["row"]
        items[item].append(sample)
        if item == "deepmath":
            layers[meta["layer"]].append(sample)
        if meta.get("image_sha256"):
            images.add(meta["image_sha256"])
            if row["selected"]:
                selected_images.add(meta["image_sha256"])
        key = item + (
            "_selected"
            if row["selected"]
            else "_pending"
            if row["score"] is None
            else "_excluded"
        )
        cases.setdefault(
            key,
            {
                k: row[k]
                for k in (
                    "case_sha256",
                    "sample",
                    "batch",
                    "identity",
                    "score",
                    "termination",
                    "stages",
                    "k3",
                )
            },
        )
    groups = {k: summarize(v, pools[k]["available"]) for k, v in items.items()}
    domain = {}
    for key, units in DOMAINS.items():
        part = [s for u in units for s in items[u]]
        if part:
            domain[key] = summarize(part, sum(pools[u]["available"] for u in units))
    bands = {
        k: summarize(v, pools["deepmath"]["layers"][k][""]["available"])
        for k, v in layers.items()
    }
    return {
        "groups": groups,
        "domains": domain,
        "bands": bands,
        "examples": cases,
        "all": summarize(
            list(results.values()), sum(v["available"] for v in pools.values())
        ),
        "images": len(images),
        "selected_images": len(selected_images),
        "attempts": attempts,
        "elapsed": elapsed,
        "first": min(events).isoformat(),
        "last": max(events).isoformat(),
        "collection_s": (max(events) - min(events)).total_seconds(),
    }


if __name__ == "__main__":
    os.umask(0o077)
    names = campaign.experiment(ROOT)["shards"]
    subset = sys.argv[1:]
    require(set(subset) <= names.keys())
    out = aggregate(subset or names)
    if not subset:
        verify = read(CHECKS / "summary.json")
        require(
            verify["planned"] == out["all"]["planned"] == 1000
            and verify["supervision"]
            == out["all"]["selected"]["supervision_tokens"]["total"]
            and verify["selected"] == out["all"]["counts"]["selected"]
        )
        freeze(HERE / "checks/metrics.json", out)
    print(json.dumps({k: v["counts"] for k, v in out["groups"].items()}))
