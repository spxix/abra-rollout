"""Refresh sanitized platform and Shanghai inventory, paired scores and handoff state."""

import collections, datetime, json, os, subprocess, sys, tempfile
from compare import D, P, N, require, compare, read, save

ROOT = D.parents[1]
sys.path.insert(0, str(ROOT / "general-eval"))
from cloud import api
from summary import timeline


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def completed_usage(summary, window):
    """Cache terminal platform counters. Never retain full status responses."""
    import concurrent.futures

    def counters(folder):
        path = folder / "usage.json"
        if (folder / "settled.json").exists() and not path.exists():
            status = json.loads(
                subprocess.check_output(
                    ["abra", "status", folder.name, "--json"],
                    stderr=subprocess.DEVNULL,
                    timeout=90,
                )
            )
            require(status["runId"] == folder.name)
            result = {}
            for row in status["result"]:
                cid = row["id"]
                score = read(P / "answers" / (cid + ".json"))["identity"]
                require(
                    cid not in result
                    and score["session_id"] == row["sessionId"]
                    and score["task_id"] == row["taskId"]
                    and score["run_id"] == folder.name
                )
                stats = row["stats"]
                model = stats["model"]
                result[cid] = dict(
                    benchmark=score["benchmark"],
                    state=row["state"],
                    queue_ms=stats["queuedMs"],
                    run_ms=stats["runMs"],
                    model_ms=model["durationMs"],
                    calls=model["calls"],
                    errors=model["errors"],
                    inputs=model["inputTokens"],
                    outputs=model["outputTokens"],
                )
            require(result.keys() == set(read(folder / "receipt.json")["ids"]))
            save(str(path.relative_to(D)), result)
        return read(path) if path.exists() else {}

    totals = {b: collections.Counter() for b in N}
    missing = []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {
            pool.submit(counters, p.parent): p.parent
            for p in D.glob("runs/*/receipt.json")
        }
        for job, folder in jobs.items():
            try:
                cases = job.result()
            except Exception:
                missing.append(folder.name)
                continue
            for row in cases.values():
                b = row["benchmark"]
                total = totals[b]
                total["n"] += 1
                for k, v in row.items():
                    if isinstance(v, (int, float)):
                        total[k] += v
    duration = (
        datetime.datetime.fromisoformat(window["last"])
        - datetime.datetime.fromisoformat(window["first"])
    ).total_seconds()
    held = collections.Counter(hle_diamond=4, deepswe=4)
    for b, t in totals.items():
        n = t["n"]
        remaining = N[b] - held[b] - summary["columns"][b]["scored"]
        t["tokens_per_elapsed_minute"] = (
            (t["inputs"] + t["outputs"]) * 60 / duration if n else None
        )
        t["ungraded_eligible"] = remaining
        t["projected_ungraded_tokens"] = (
            round((t["inputs"] + t["outputs"]) * remaining / n) if n else None
        )
        t["projected_full_slot_hours"] = (
            t["run_ms"] * remaining / (3600000 * n) if n else None
        )
    judge = collections.Counter()
    extra = [p for p in (P / "hle-fixed").glob("*/*.json") if p.name != "0.json"]
    judge["additional_fixed_budget_attempts"] = len(extra)
    for path in [*(P / "judge").glob("*/*.json"), *extra]:
        v = read(path)
        judge["responses"] += 1
        if v.get("usage"):
            judge["with_usage"] += 1
            judge["tokens"] += v["usage"].get("total_tokens", 0)
        if v.get("http"):
            judge["http_errors"] += 1
    return dict(
        scope="Terminal reconciled Runs only. Model duration includes provider waits. Projections apply settled means to whole ungraded cases, including in-flight work. Early finishes bias means. Slot hours exclude queue and grading.",
        by_benchmark=totals,
        judge=judge,
        unavailable=missing,
        elapsed_seconds=duration,
    )


def main():
    compare()
    summary = read(D / "comparison.json")
    runs = json.loads(
        subprocess.check_output(
            ["abra", "list", "--all"], stderr=subprocess.DEVNULL, timeout=120
        )
    )
    active = sorted(
        r["runId"]
        for r in runs
        if r["status"]
        not in (
            "COMPLETED",
            "FAILED",
            "CANCELED",
            "CANCELLED",
            "TERMINATED",
            "TIMED_OUT",
        )
    )
    run_at = stamp()
    own = {p.parent.name for p in D.glob("runs/*/receipt.json")}
    inventory = api.inventory()
    live = api.live_sandboxes()
    ledgers = []
    tids = set()
    tags = []
    for path in sorted(D.rglob("templates.json")):
        m = read(path)
        if m["state"] == "retired":
            continue
        ledgers.append(str(path.relative_to(ROOT)))
        for item in m["items"].values():
            if item.get("template_id"):
                tids.add(item["template_id"])
            tags.extend(
                m["repo"] + ":" + item[k] for k in ("tag", "build_tag") if item.get(k)
            )
    cloud_at = stamp()
    payload = dict(
        runs_observed_at=run_at,
        active=active,
        owned_active=sorted(own.intersection(active)),
        cloud_observed_at=cloud_at,
        templates=sorted(inventory),
        owned_templates=sorted(tids),
        live=live,
        candidate_tags=tags,
        ledgers=ledgers,
        timeline=timeline(D, 2301),
    )
    payload["usage"] = completed_usage(summary, payload["timeline"])
    save("observation.json", payload)
    path = ROOT / "abra-ops/state.json"
    state = read(path)
    evidence = str((D / "observation.json").relative_to(ROOT))
    state.update(
        updated_at=stamp(),
        active_runs=active,
        active_runs_snapshot=dict(
            observed_at=run_at, is_historical_snapshot=True, evidence=evidence
        ),
    )
    cloud = state["cloud_resources_snapshot"]
    cloud.update(
        observed_at=cloud_at,
        is_historical_snapshot=True,
        observed_template_ids=sorted(inventory),
        fc_ephemeral_templates_pending_cleanup=sorted(tids),
        acr_ephemeral_tags_pending_cleanup=tags,
        fc_active_sandbox_ids=sorted(live),
        active_ledgers=ledgers,
        batch_ledger=evidence,
        evidence=evidence,
        retirement_status="pending" if ledgers else "retired",
        retirement_note="Task-8 retirement.json records batch readback. Retained inventory and storage fields are earlier snapshots.",
    )
    t = state["tasks"][D.name]
    t.update(
        observed_at=run_at,
        observation_scope="Run list and separate timestamped FC inventory. See observation.json.",
        submitted=summary["submitted"],
        scored=summary["scored"],
        historical_regraded=summary["historical_regraded"],
        in_flight_run_ids=payload["owned_active"],
        pending_resource_ledgers=ledgers,
        status="completed"
        if summary["scored"] == t["fixed_denominator"] and not active and not ledgers
        else "in_progress",
        judge_failures=summary["judge_failures"],
        formal_complete=summary["scored"] == t["fixed_denominator"]
        and summary["historical_regraded"] == t["historical_deterministic_regrade_denominator"]
        and not active
        and not ledgers,
        formal_release=False,
        current_gate="全量 2,309 题已提交，等待在途 Run 收集判分与剩余模板核销。"
        if active or ledgers
        else "全量 2,309/2,309 题与 1,009/1,009 历史确定性重判已完成，115 批模板已全部核销。",
        next_step="收集剩余在途 Run 并判分，完成后执行 evaluate retire 核销剩余模板并更新复算报告。Task-7 保持结项。"
        if active or ledgers
        else "Task-8 已全量完结，零在途、零待核销资源。Task-7 保持结项。",
    )
    t["evidence"] = list(
        dict.fromkeys(
            [*t["evidence"], evidence, str((D / "comparison.json").relative_to(ROOT))]
        )
    )
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(f.name, path)
    print("active, ledgers, live", len(active), len(ledgers), len(live))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        import traceback

        sys.exit(
            f"{type(exc).__name__} at {traceback.extract_tb(exc.__traceback__)[-1].lineno}"
        )
