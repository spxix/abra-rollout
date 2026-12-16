"""Reproduce Task-17 before retry, then pair the first score on each authorized slot."""

import os
from collections import Counter

import capacity
from compare import audit_row, collect, metering, overlap, pair_collected, summarize
from core import campaign, decisions, ledger, timing
from core.files import encoded, freeze, read, sha
from retry_scope import BATCH, COUNTS, ORIGINAL, RETRY, ROOT, require, verify


def periods(rows, meta):
    path = BATCH / "events.jsonl"
    with path.open("rb") as stream:
        ticks = list(timing.snapshots(stream, path.stat().st_size))
    start, end = ticks[0]["at"], ticks[-1]["at"]
    require(not any(ticks[-1]["reserved"].values()))
    answers = [
        {
            "started_ms": min(a["started_ms"] for a in row["http"]["answer"]),
            "answer_finished_ms": row["answer_finished_ms"],
        }
        for row in rows.values()
    ]
    tools = [row for s, row in rows.items() if meta[s]["backend"] == "dind"]
    require(len(tools) == 33)

    def span(values):
        result = overlap(values, 0)
        require(result["missing"] == 0)
        return {k: v for k, v in result.items() if k not in ("before", "after")}

    return {
        "first": start,
        "last": end,
        "elapsed_s": timing.seconds(end) - timing.seconds(start),
        "peak_reserved": max(t["reserved"].get("answer", 0) for t in ticks),
        "peak_tool_reserved": max(t["tool_reserved"] for t in ticks),
        "peak_visible": max((t.get("trace") or {}).get("visible", 0) for t in ticks),
        "peak_judge": max(t["judge_reserved"] for t in ticks),
        "peak_verify": max(t["reserved"].get("verify", 0) for t in ticks),
        "answer_intervals": span(answers),
        "dind": span(tools),
        "timeline": timing.timeline(BATCH),
    }


def metered_attempts(rows, windows):
    summary = summarize(rows)
    result = {
        k: summary[k]
        for k in ("model_seconds", "run_seconds", "answer", "judge", "estimated_usd")
    }
    result["attempts"] = len(rows)
    result["periods"] = windows
    for prefix in ("solving", "sampling"):
        if prefix == "solving":
            minutes = (
                sum(t["answer_intervals"]["span_seconds"] for t in windows.values())
                / 60
            )
        else:
            minutes = sum(t["elapsed_s"] for t in windows.values()) / 60
        result[prefix + "_minutes"] = minutes
        result[prefix + "_tpm"] = {
            k: summary["answer"][k] / minutes for k in ("input", "output")
        }
    result["http_status"] = dict(
        sorted(
            Counter(
                str(a.get("status")) for r in rows for a in r["http"]["answer"]
            ).items()
        )
    )
    return result


def collect_retry():
    allowed = verify()
    meta = ledger.manifest(BATCH, campaign.BASE, archived=True)
    rows = decisions.effective(BATCH, meta)
    require(rows and set(rows) == set(allowed))
    approval = read(RETRY / "approval.json")
    require(approval["run_script"] == sha((ROOT / "retry_run.py").read_bytes()))
    require(approval["manifest"] == read(BATCH / "manifest.sha256"))
    ids = set()
    dispatched = Counter()
    for path in BATCH.glob("runs/*/receipt.json"):
        record = read(path)
        require(record["kind"] == "answer" and record["run_id"] == path.parent.name)
        require((path.parent / "settled.json").is_file())
        ids.add(record["run_id"])
        dispatched.update(
            ledger.Sample(**v["sample"]) for v in record["inputs"].values()
        )
    require(dispatched == Counter(list(allowed)))
    for sample, row in rows.items():
        require(row["sample_sha256"] == allowed[sample] and row["sample"] == 1)
        require(row["item"] == sample.dataset and row["identity"]["run"] in ids)
        require(
            row["archive_verified"]
            and row["teacher"]
            == {"service": "ds_flash_1214_suwen", "model": "deepseek-v4.1-flash-1214"}
        )
        require(
            (row["score"] is not None and row["replay_verified"])
            or (row["score"] is None and row["review"].get("issue"))
        )
        row["answer_meter"], row["judge_meter"] = metering(BATCH, sample, row)
    return rows, meta, sorted(ids)


def main():
    capacity.install()
    left = collect("kd", False)
    before = collect("suwen", False)
    prior = pair_collected(left, before)
    require(sha(encoded(prior)) == sha((ROOT / "comparison.json").read_bytes()))
    right, material, base = before
    rows, meta, ids = collect_retry()
    require(set(rows) == {s for s, r in right.items() if r["score"] is None})
    require(
        all(
            material[s] == meta[s] and right[s]["review"] == {"issue": "no_delivery"}
            for s in rows
        )
    )
    original_ids = {
        p.parent.name
        for root in (ORIGINAL, ROOT / "t17-kd")
        for p in root.glob("*/runs/*/receipt.json")
    }
    original_ids.update(
        read(root / "build.json")["run"] for root in (ORIGINAL, ROOT / "t17-kd")
    )
    require(len(original_ids) == 2745 and not original_ids.intersection(ids))
    for k in ("session", "task"):
        require(
            len({r["identity"][k] for g in (left[0], right, rows) for r in g.values()})
            == 5403
        )
    # Keep the original record for a still unscored case. Both attempts are in retry.attempts.
    merged = dict(right)
    for s, r in rows.items():
        if r["score"] is not None:
            merged[s] = r
    require(len(merged) == 2679 and list(merged) == list(right))
    require(all(merged[s] is right[s] for s in right if right[s]["score"] is not None))
    valid = [s for s, r in merged.items() if r["score"] is not None]
    window = periods(rows, meta)
    extra = metered_attempts(list(rows.values()), {"retry": window})
    total = metered_attempts(
        list(right.values()) + list(rows.values()), dict(base["periods"], retry=window)
    )
    summary = summarize(list(merged.values()))
    result = pair_collected(left, (merged, material, summary))
    require(result["kd"] == prior["kd"])
    require(
        all(
            result["items"][k] == prior["items"][k]
            for k in prior["items"]
            if k not in COUNTS
        )
    )
    require(sum(v["paired"] for v in result["items"].values()) == len(valid))
    require(sum(v["scored"] for v in (result["kd"], summary)) == 2679 + len(valid))
    for party in ("answer", "judge"):
        for key in ("input", "output", "cached", "http_attempts"):
            require(total[party][key] == base[party][key] + extra[party][key])

    def paired(data):
        return {
            k: sum(v[k] for v in data["items"].values())
            for k in ("paired", "higher_kd", "equal", "higher_suwen")
        }

    newcounts = paired(result)
    require(
        newcounts["paired"]
        == sum(newcounts[k] for k in ("higher_kd", "equal", "higher_suwen"))
    )
    result["paired_totals"] = newcounts
    result["before"] = {
        "file": "comparison.json",
        "sha256": sha(encoded(prior)),
        "paired_totals": paired(prior),
        "suwen": base,
        "changed_items": {k: prior["items"][k] for k in COUNTS},
    }
    result["paired_usage"] = {
        key: summarize([g[s] for s in valid])
        for key, g in (("kd", left[0]), ("suwen", merged))
    }
    result["retry"] = {
        "scope_sha256": sha((RETRY / "scope.json").read_bytes()),
        "decision_sha256": read(BATCH / "decisions.sha256"),
        "batch": BATCH.name,
        "run_ids": ids,
        "reused_control_run": read(RETRY / "build.json")["run"],
        "unique_runs_including_original": len(ids) + len(original_ids),
        "summary": summarize(list(rows.values())),
        "items": {
            k: summarize([r for s, r in rows.items() if s.dataset == k]) for k in COUNTS
        },
        "attempts": [
            {
                "item": s.dataset,
                "sample_sha256": r["sample_sha256"],
                "case_sha256": r["case_sha256"],
                "sample": 1,
                "original": audit_row(right[s]),
                "retry": audit_row(r),
                "kd": audit_row(left[0][s]),
                "promoted": r["score"] is not None,
            }
            for s, r in rows.items()
        ],
        "cost_and_time": extra,
    }
    result["suwen_all_attempts"] = total
    result["accounting"] = {
        "suwen": "first scored attempt per planned sample, otherwise original unresolved",
        "suwen_all_attempts": "original 2679 and all 45 retries; pre-existing control excluded",
        "elapsed": "sum of active batch spans, excluding gaps between batches",
        "estimated_usd": "answers only, observed tokens only",
        "uncached_cached_output_usd_per_million": [0.30, 0.006, 1.2],
    }
    freeze(ROOT / "comparison-after-retry.json", result)
    print(newcounts, summary["scored"], extra["estimated_usd"], total["estimated_usd"])


if __name__ == "__main__":
    os.umask(0o077)
    main()
