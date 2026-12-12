"""Reconcile every local reservation. Missing UUIDs stay unresolved."""

from check import *
from core.dispatch import TERMINAL
from core.files import write
from core.errors import RolloutError
import sqlite3


def round3(result, path):
    state = ROOT / "abra-ops/state.json"
    data = read(state)
    entry = data["tasks"][D.name]
    rejected = set(entry["rejected_unlisted"])
    pending = sorted(
        set(result["unresolved"]) - (rejected & set(result["confirmed_missing"]))
    )
    receipts = (
        list(D.glob("round3-*/runs/*/receipt.json"))
        + list(D.glob("g1/*/round3-*/runs/*/receipt.json"))
        + list(D.glob("g1/880da4b73c5b/default-abranext/runs/*/receipt.json"))
    )
    runs = {
        p.parent.name: dict(
            batch=p.parents[2].name,
            status=result["tracked"].get(p.parent.name, "UNKNOWN"),
        )
        for p in receipts
    }
    pending = sorted(
        set(pending) | {k for k, v in runs.items() if v["status"] not in TERMINAL}
    )
    labels = {}
    for f in (ROOT / ".private/task-13-omni/data/round3-screen").glob("*/labels.db"):
        with sqlite3.connect(f.as_uri() + "?mode=ro", uri=True) as db:
            labels[f.parent.name] = dict(
                db.execute("select status,count(*) from labels group by status")
            )
    evidence = D / "checks" / path.name.replace("status-", "round3-")
    freeze(
        evidence,
        dict(
            observed_at=result["observed_at"],
            inventory=str(path.relative_to(ROOT)),
            runs=runs,
            pending=pending,
            classification=labels,
            quota_paused=result["quota_paused"],
            other_active=result["other_active"],
        ),
    )
    closed = (
        {k: entry[k] for k in ("stage", "status", "next_step")}
        if entry.get("round3_closeout") and not pending
        else {}
    )
    entry.update(
        stage="第三轮共用定标、建池与抽样验收",
        status="in_progress",
        implementation_started=True,
        observed_at=result["observed_at"],
        in_flight_run_ids=pending,
        evidence=str(evidence.relative_to(ROOT)),
        is_historical_snapshot=True,
        snapshot_scope="按原 UUID 回查 eval-pre，运行与分类仅为观察时快照。云资源沿用各自核验时间。前两轮字段保留历史结论。",
        next_step="先回查原 UUID 和云资源，再核对分类进程、原答复判与验收。未决保留分母。",
    )
    build = read(D / "g1/880da4b73c5b/build.json")
    entry["harness_commit"] = build["commit"]
    if build["commit"] not in entry["harness_commits"]:
        entry["harness_commits"].append(build["commit"])
    entry["round3_build"] = build
    entry["handoff"] = str((ROOT / "abra-ops/active.md").resolve().relative_to(ROOT))
    data.update(
        updated_at=abra.now(),
        active_runs=pending,
        active_runs_snapshot=dict(
            observed_at=result["observed_at"],
            is_historical_snapshot=True,
            active_run_ids=pending,
            evidence=entry["evidence"],
        ),
    )
    if "--close" in sys.argv:
        if pending:
            write(state, encoded(data), replace=True)
            raise ValueError("unresolved runs prevent closeout")
        from core import archive

        latest = sorted((D / "checks/round3").glob("representatives-*.json"))[-1]
        summary = read(latest)
        pools = read(D / "checks/round3-pools.json")
        abra.require(
            not pending
            and len(pools) == 12
            and summary["public_scheduled"] == 12
            and summary["training_scheduled"] == 24
        )
        unresolved = [s for s in summary["samples"] if s["pending"]]
        exported = 0
        for batch in summary["batches"]:
            root = D / batch
            if (root / "checks/partial.json").exists():
                partial = read(root / "checks/partial.json")
                abra.require(
                    len(partial["pending"])
                    == sum(s["batch"] == batch for s in unresolved)
                )
                exported += partial["export"]["exported"]
            else:
                abra.require(
                    (root / "checks/acceptance.json").exists()
                    and read(root / "retirement.json")["readback"]
                )
                exported += read(root / "checks/export.json")["exported"]
        abra.require(exported + len(unresolved) == 36)
        index = read(D / "checks/round3/index.json")
        for kind, count in (("scored", exported), ("pending", len(unresolved))):
            item = index[kind]
            file = ROOT / ".private/task-13-omni/round3-index" / item["file"]
            raw = file.read_bytes()
            abra.require(
                item["count"] == count == len(raw.splitlines())
                and sha(raw) == item["sha256"]
            )
        for name in {r["batch"] for r in runs.values()}:
            local = archive.PRIVATE / "experiments" / name
            abra.require(
                not (local / "trajectories").exists()
                and not list(local.rglob("incomplete.json.gz"))
            )
            for p in local.rglob("archive.json"):
                a = read(p)
                abra.require("trajectory" not in a)
                if p.parents[1].name == "verify":
                    abra.require(not a.get("answer") and not a.get("assistants"))
                else:
                    abra.require("answer" not in a and a.get("source"))
                if a["receipt"].get("execution_env") == "dind":
                    abra.require(a["receipt"].get("kill_ok") is True)
        resources = entry["pending_cloud_resources"]
        abra.require(not resources["temporary_fc"] and not resources["temporary_tags"])
        cleanup = {}
        for rid, run in runs.items():
            current = abra.cli("status", rid, "--json")
            abra.require(current["runId"] == rid and current["status"] == run["status"])
            cleanup[rid] = current["cleanup"]["state"]
        abra.require(set(cleanup.values()) == {"completed"})
        close = (
            D / "checks/round3" / ("closeout-" + abra.now().replace(":", "-") + ".json")
        )
        freeze(
            close,
            dict(
                inventory=entry["evidence"],
                cloud=resources["evidence"],
                representatives=str(latest.relative_to(ROOT)),
                cleanup=cleanup,
                index=index,
                pools=12,
                exported=exported,
                pending=unresolved,
                local_full_traces=0,
                deleted=0,
            ),
        )
        entry.update(
            stage="第三轮抽样结束，未决单列",
            status="completed_with_pending" if unresolved else "completed",
            round3_closeout=str(close.relative_to(ROOT)),
            round3_pending=unresolved,
            round3_verified_exports=exported,
            round3_verified_pools={k: v["accepted"] for k, v in pools.items()},
            next_step="保留裁判耗尽的未决项及固定分母。正式选题、配比和 Teacher 另议。",
        )
    if "--close" not in sys.argv or entry.get("active_scope"):
        entry.update(closed)
    if entry.get("active_scope"):
        entry["snapshot_scope"] = (
            "active_scope 为当前有效范围。各轮验收、未决项和复判按原分母留档。"
            "平台、分类与云资源均沿用各自观察时间的历史快照。"
        )
    write(state, encoded(data), replace=True)
    print(
        evidence.name,
        len(runs),
        len(pending),
        {k: sum(v.values()) for k, v in labels.items()},
    )


def refresh_unlisted(task):
    """Only explicit absence can corroborate a historical submission rejection."""
    missing = []
    for rid, status in task.items():
        if status != "UNKNOWN":
            continue
        try:
            current = abra.cli("status", rid, "--json")
        except RolloutError as exc:
            if exc.http_status == 404:
                missing.append(rid)
        except (OSError, ValueError):
            continue
        else:
            abra.require(current["runId"] == rid)
            task[rid] = current["status"]
    return sorted(missing)


def round_receipts(prefix):
    paths = [
        *D.glob(f"{prefix}-*/runs/*/receipt.json"),
        *D.glob(f"g1/*/{prefix}-*/**/runs/*/receipt.json"),
    ]
    runs = {}
    for path in paths:
        rid = path.parent.name
        abra.require(rid not in runs and read(path)["run_id"] == rid)
        runs[rid] = str(path.relative_to(D))
    return runs


def round4_receipts():
    return round_receipts("round4")


def cleanup_readback(rid, *, sessions=False):
    try:
        current = abra.cli("status", rid, "--json")
        abra.require(current["runId"] == rid)
        row = dict(
            status=current["status"],
            cleanup=(current.get("cleanup") or {}).get("state"),
        )
        if sessions:
            cases = current.get("result") or (current.get("progress") or {}).get("cases", [])
            ids = [c["sessionId"] for c in cases if c.get("sessionId")]
            row.update(
                cases_observed=len(cases),
                cases_without_session=len(cases) - len(ids),
                session_sha256=sorted({sha(s.encode()) for s in ids}),
            )
        return row
    except RolloutError as exc:
        return dict(error=type(exc).__name__, http=exc.http_status)
    except Exception as exc:
        return dict(error=type(exc).__name__)


def resource_audit(coverage, pending, runs, resources):
    """Read every UUID independently, including controls and unresolved samples."""
    from datetime import datetime
    from concurrent.futures import ThreadPoolExecutor

    def cleanup(rid):
        row = cleanup_readback(rid)
        row["verified"] = (
            row.get("status") == runs[rid]["status"]
            and row.get("status") in TERMINAL
            and row.get("cleanup") == "completed"
        )
        return rid, row

    with ThreadPoolExecutor(4) as pool:
        records = dict(pool.map(cleanup, runs))
    stable = round4_receipts() == {rid: r["receipt"] for rid, r in runs.items()}
    missing = [rid for rid, row in records.items() if not row["verified"]]
    cloud_error = None
    try:
        abra.require(not resources["temporary_fc"] and not resources["temporary_tags"])
        cloud = read(ROOT / resources["evidence"])
        abra.require(
            cloud["manifest_sha256"] == coverage["manifest_sha256"]
            and not cloud["active_fc"]
            and cloud["deleted"] == 0
            and cloud["batches"] == sorted(coverage["batches"])
        )
        observed = datetime.fromisoformat(cloud["observed_at"])
        for rid, row in runs.items():
            receipt = D / row["receipt"]
            abra.require(observed >= datetime.fromisoformat(read(receipt)["prepared"]))
            if row["receipt"].startswith("g1/"):
                checkpoint = receipt.parents[2] / "cleanup.json"
                if checkpoint.exists():
                    cleanup_record = read(checkpoint)
                    abra.require(
                        cleanup_record["run"] == rid
                        and cleanup_record["state"] == "completed"
                        and observed >= datetime.fromisoformat(cleanup_record["at"])
                    )
            settled = receipt.with_name("settled.json")
            if settled.exists():
                abra.require(observed >= datetime.fromisoformat(read(settled)["at"]))
        for name, batch in coverage["batches"].items():
            if batch["retired"]:
                abra.require(
                    observed
                    >= datetime.fromisoformat(read(D / name / "retirement.json")["at"])
                )
    except Exception as exc:
        cloud_error = type(exc).__name__
    return dict(
        observed_at=abra.now(),
        cleanup=records,
        missing=missing,
        stable_receipts=stable,
        cloud=resources.get("evidence"),
        cloud_error=cloud_error,
        deleted=0,
        reconciled=bool(
            runs and stable and not pending and not missing and not cloud_error
        ),
    )


def round4_close(coverage, pending, resources):
    abra.require(not pending and resources["reconciled"] and coverage)
    abra.require(
        coverage["verified"]
        == coverage["scored"]
        == coverage["planned"]
        == coverage["allocated"] + coverage["reused"]
    )
    abra.require(
        all(b["accepted"] and b["retired"] for b in coverage["batches"].values())
    )


def round4_stage(entry, coverage, pending, paused):
    current = entry["round4"]
    entry["implementation_round"] = 4
    current["approved"] = True
    current.setdefault("report_status", "pending")
    if coverage:
        current["counts"] = {
            k: coverage[k]
            for k in ("planned", "reused", "allocated", "scored", "verified")
        }
        current["coverage_observed_at"] = coverage["observed_at"]
    if current.get("operational_closeout") and not pending:
        if current["report_status"] == "accepted":
            stage = (
                "completed",
                "第四轮运行已核销，报告已验收。",
                "按报告中的逐项结论决定后续范围。",
            )
        else:
            stage = (
                "operations_closed",
                "第四轮运行和资源已核销，报告待验收。",
                "完成质量抽查、成本分析及逐项结论，核对报告。",
            )
    elif (
        current.get("resources_reconciled")
        and not pending
        and coverage
        and coverage["scored"] == coverage["verified"]
        and (
            coverage["planned"] == coverage["allocated"] + coverage["reused"]
            or current["report_status"] == "accepted"
        )
        and all(b["accepted"] or b.get("partial") for b in coverage["batches"].values())
        and coverage["scored"] < coverage["planned"]
    ):
        if current["report_status"] == "accepted":
            stage = (
                "completed_with_pending",
                "第四轮资源已核销，已判部分及报告已验收，未决保留原分母。",
                "按报告中的逐项结论处理未决，保留原答和独立判分证据。",
            )
        else:
            stage = (
                "resources_closed_with_pending",
                "第四轮资源已核销，已判部分已复核，未决保留原分母。",
                "完成未决归因和报告验收，保留部分导出与未退役批次记录。",
            )
    elif paused:
        stage = (
            "quota_paused",
            "第四轮共享额度暂停。",
            "继续回收在途产物、归档和可独立完成的判分。实测恢复后按原账本接续。",
        )
    elif coverage and coverage["scored"] == coverage["planned"] and not pending:
        stage = (
            "closeout_pending",
            "第四轮已判齐，运行和资源待核销。",
            "核对逐题回源、批次退役和云资源回读，再结算运行并完成报告。",
        )
    elif current["expansion_started"]:
        stage = (
            "in_progress",
            "第四轮已开始，按冻结清单分批执行和验收。",
            "核对原 UUID、共享余量及逐项门禁，按原账本接续作答、判分、回源和异常处置。未就绪项继续补环境及定标。",
        )
    else:
        stage = (
            "preparing",
            "第四轮实施准备中，尚无新增作答回执。",
            "核对冻结范围、运行环境和可用额度，按项贯通首题。",
        )
    current["status"], entry["stage"], entry["next_step"] = stage
    entry["status"] = "completed" if stage[0] == "completed" else "round4_" + stage[0]


def round4(result, path):
    import accept

    state = ROOT / "abra-ops/state.json"
    data = read(state)
    entry = data["tasks"][D.name]
    rejected = set(entry.get("rejected_unlisted", [])) & set(
        result["confirmed_missing"]
    )
    runs = {
        rid: dict(receipt=p, status=result["tracked"].get(rid, "UNKNOWN"))
        for rid, p in round4_receipts().items()
    }
    pending = sorted(
        (set(result["unresolved"]) - rejected)
        | {rid for rid, r in runs.items() if r["status"] not in TERMINAL}
    )
    coverage_path = coverage = None
    manifest = D / "data/round4.json"
    if manifest.exists():
        file, coverage = accept.expansion_results()
        coverage_path = str(file.relative_to(ROOT))
    evidence = D / "checks/round4" / path.name
    snapshot = dict(
        observed_at=result["observed_at"],
        inventory=str(path.relative_to(ROOT)),
        runs=runs,
        pending=pending,
        coverage=coverage_path,
        quota_paused=result["quota_paused"],
        other_active=result["other_active"],
    )
    freeze(evidence, snapshot)
    entry.update(
        observed_at=result["observed_at"],
        evidence=str(evidence.relative_to(ROOT)),
        in_flight_run_ids=pending,
        is_historical_snapshot=True,
        snapshot_scope="按原 UUID 核查 eval-pre。第四轮覆盖、运行及云核销分别按证据时间读取。",
    )
    current = entry.setdefault("round4", {})
    current.update(
        implementation_started=True,
        manifest=str(manifest.relative_to(ROOT)) if coverage else None,
        expansion_started=any(
            not r["receipt"].startswith("g1/") for r in runs.values()
        ),
        submitted=any(
            not r["receipt"].startswith("g1/") and r["status"] != "UNKNOWN"
            for r in runs.values()
        ),
        coverage=coverage_path,
        inventory=entry["evidence"],
    )
    membership = sha(encoded(sorted(runs)))
    if pending or current.get("resource_runs_sha256") != membership:
        current.update(resources_reconciled=False)
        current.pop("operational_closeout", None)
    round4_stage(entry, coverage, pending, result["quota_paused"])
    account = sorted(set(pending) | set(result["other_active_ids"]))
    data.update(
        updated_at=abra.now(),
        active_runs=account,
        active_runs_snapshot=dict(
            observed_at=result["observed_at"],
            is_historical_snapshot=True,
            active_run_ids=account,
            scope="eval-pre 账号在途及 Task-13 未确认回执。云资源沿用各自核查时间。",
            evidence=entry["evidence"],
        ),
    )
    write(state, encoded(data), replace=True)
    if "--resources" in sys.argv or "--close" in sys.argv:
        audit = resource_audit(
            coverage, pending, runs, entry["pending_cloud_resources"]
        )
        file = evidence.with_name(evidence.name.replace("status-", "resources-"))
        freeze(file, dict(**audit, inventory=entry["evidence"], coverage=coverage_path))
        # Read back the shared state after the long platform check. Never overwrite
        # a newer inventory or certify cloud evidence replaced during that check.
        data = read(state)
        entry = data["tasks"][D.name]
        abra.require(
            entry["evidence"] == str(evidence.relative_to(ROOT))
            and entry["pending_cloud_resources"].get("evidence") == audit["cloud"]
        )
        current = entry["round4"]
        current.update(
            resource_audit=str(file.relative_to(ROOT)),
            resources_reconciled=audit["reconciled"],
            resource_runs_sha256=membership,
        )
        round4_stage(entry, coverage, pending, result["quota_paused"])
        data["updated_at"] = abra.now()
        write(state, encoded(data), replace=True)
        print(
            file.name,
            "cleanup_pending",
            len(audit["missing"]),
            "cloud_error",
            audit["cloud_error"],
            "resources_reconciled",
            audit["reconciled"],
            flush=True,
        )
        abra.require(audit["reconciled"])
        if "--close" in sys.argv:
            round4_close(coverage, pending, audit)
            file = evidence.with_name(evidence.name.replace("status-", "closeout-"))
            freeze(
                file,
                dict(
                    resources=current["resource_audit"],
                    inventory=entry["evidence"],
                    coverage=coverage_path,
                ),
            )
            current.update(operational_closeout=str(file.relative_to(ROOT)))
            round4_stage(entry, coverage, pending, result["quota_paused"])
            write(state, encoded(data), replace=True)
    print(
        evidence.name,
        len(runs),
        len(pending),
        result["other_active"],
        result["quota_paused"],
    )


def round5_bound_receipts(owner, tenant):
    import uuid

    digest = read(D / "data/round5.json")["manifest_sha256"]
    records = {}
    for rid, relative in round_receipts("round5").items():
        path = D / relative
        root = path.parents[2]
        raw = path.read_bytes()
        receipt = json.loads(raw)
        config = read(root / "config.json")
        abra.require(str(uuid.UUID(rid)) == rid and path.resolve() == path)
        abra.require(
            receipt["experiment"] == root.name
            and receipt["owner"] == owner
            and receipt["tenant"] == tenant
        )
        abra.require(
            all(
                receipt[k] == config[k]
                for k in ("owner", "tenant", "commit", "image", "revision")
            )
        )
        probe = relative.startswith("g1/")
        if probe:
            abra.require(receipt["kind"] == "verify")
        else:
            selection = read(root / "selection.json")
            abra.require(selection["manifest_sha256"] == digest)
        records[rid] = dict(
            receipt=relative,
            receipt_sha256=sha(raw),
            kind="zero_model_probe" if probe else receipt["kind"],
        )
    return records


def round5_uuid(rid, binding, listed):
    from datetime import datetime, timezone

    result = cleanup_readback(rid, sessions=True)
    folder = (D / binding["receipt"]).parent
    submissions = [read(p) for p in folder.glob("submit-*.json")]
    accepted = any(row.get("accepted") is True for row in submissions)
    # A local error, timeout, duplicate response, or absent inventory row alone
    # cannot establish that a submission was rejected before creation.
    rejected = (
        bool(submissions)
        and all(
            row.get("accepted") is False
            and row.get("exit")
            and row.get("http") in (400, 401, 403, 413, 422)
            and isinstance(row.get("code"), str)
            and row["code"]
            for row in submissions
        )
        and not (folder / "observed.json").exists()
        and not (folder / "settled.json").exists()
    )
    status = result.get("status")
    if result.get("http") == 404 and rid not in listed and rejected:
        disposition = "explicit_rejection_confirmed_absent"
    elif (
        status in TERMINAL
        and result.get("cleanup") == "completed"
        and listed.get(rid, status) == status
    ):
        disposition = "terminal_cleaned"
    elif status in TERMINAL:
        disposition = "terminal_needs_readback"
    elif status:
        disposition = "in_flight"
    else:
        disposition = "submission_or_status_unconfirmed"
    return dict(
        **binding,
        **result,
        submitted_records=len(submissions),
        accepted_receipt=accepted,
        listed_status=listed.get(rid),
        disposition=disposition,
        observed_at=datetime.now(timezone.utc).isoformat(),
    )


def round5_resources(prior=None):
    from concurrent.futures import ThreadPoolExecutor
    import urllib.request

    config = read(G / "configs/config.json")
    session = abra.platform.session()
    url = session["baseUrl"].rstrip("/")
    abra.require(
        url == config.get("platform_url", "https://eval-pre.simplexfoundry.com")
    )
    abra.platform.bind(url)
    request = urllib.request.Request(
        url + "/api/v1/auth/me", headers={"Cookie": session["cookie"]}
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        request, timeout=15
    ) as response:
        account = json.load(response)
    abra.require(
        account["id"] == config["owner"]
        and account["email"]
        == config.get("email", "rollout-01@pre.internal.simplex.co")
    )
    started = abra.now()
    receipts = round5_bound_receipts(config["owner"], config["tenant"])
    raw = abra.cli("list", "--all")
    listed = {r["runId"]: r["status"] for r in raw}
    abra.require(len(raw) == len(listed))
    rows = {}
    source = None
    if prior is not None:
        folder = D / "checks/round5"
        abra.require(prior.resolve() == prior and prior.parent == folder and prior.name.startswith("resources-"))
        audit = read(prior)
        abra.require(audit["environment"] == url and audit["owner_verified"] and audit["stable_receipts"])
        abra.require(audit["round_manifest_sha256"] == read(D / "data/round5.json")["manifest_sha256"])
        abra.require(receipts.keys() == audit["runs"].keys())
        for rid, row in audit["runs"].items():
            abra.require(all(row[k] == v for k, v in receipts[rid].items()))
            if row["disposition"] == "terminal_cleaned" and listed.get(rid) == row["status"]:
                rows[rid] = row
        source = dict(path=str(prior.relative_to(D)), sha256=sha(prior.read_bytes()), preserved_terminal_rows=len(rows))
    refresh = sorted(receipts.keys() - rows.keys())
    with ThreadPoolExecutor(4) as pool:
        rows.update(
            zip(refresh, pool.map(lambda rid: round5_uuid(rid, receipts[rid], listed), refresh), strict=True)
        )
    stable = receipts == round5_bound_receipts(config["owner"], config["tenant"])
    counts = collections.Counter(r["disposition"] for r in rows.values())
    accepted = {"terminal_cleaned", "explicit_rejection_confirmed_absent"}
    sessions = {s for row in rows.values() for s in row.get("session_sha256", [])}
    actual = [r for r in rows.values() if r.get("status")]
    batches = {Path(r["receipt"]).parts[0] for r in actual if r["kind"] != "zero_model_probe"}
    pending = [rid for rid, r in rows.items() if r["disposition"] not in accepted]
    at = abra.now()
    path = D / "checks/round5" / ("resources-" + at.replace(":", "-") + ".json")
    freeze(
        path,
        dict(
            started_at=started,
            observed_at=at,
            previous_readback=source,
            refreshed_run_count=len(refresh),
            environment=url,
            owner_verified=True,
            round_manifest_sha256=read(D / "data/round5.json")["manifest_sha256"],
            runs=rows,
            counts=dict(counts),
            by_kind=dict(collections.Counter(r["kind"] for r in rows.values())),
            actual_answer_and_verify_batches=len(batches),
            platform_run_count=len(actual),
            platform_runs_by_kind=dict(collections.Counter(r["kind"] for r in actual)),
            platform_session_count=len(sessions),
            observed_cases_without_session=sum(r.get("cases_without_session", 0) for r in rows.values()),
            pending=pending,
            stable_receipts=stable,
            other_active=sum(
                k not in receipts and v not in TERMINAL for k, v in listed.items()
            ),
            run_cleanup_complete=bool(rows and stable and not pending),
            deleted=0,
        ),
    )
    print(path.name, len(rows), dict(counts), "stable", stable)
    abra.require(rows and stable and not pending)


def collect():
    if "--round5" in sys.argv[1:]:
        if sys.argv[1:4] == ["--round5", "--resources", "--resume"] and len(sys.argv) == 5:
            return round5_resources(D / "checks/round5" / sys.argv[4])
        abra.require(
            len(sys.argv) == 3 and set(sys.argv[1:]) == {"--round5", "--resources"}
        )
        return round5_resources()
    cfg = read(G / "configs/config.json")
    if "--round4" in sys.argv:
        from live import select_service
        from round4 import SERVICE

        select_service(cfg, SERVICE)
    abra.preflight(cfg)
    rows = abra.cli("list", "--all")
    states = {r["runId"]: r["status"] for r in rows}
    abra.require(len(states) == len(rows))
    task = {
        p.parent.name: states.get(p.parent.name, "UNKNOWN")
        for p in D.glob("**/runs/*/receipt.json")
    }
    missing = refresh_unlisted(task)
    active = [k for k, v in task.items() if v not in TERMINAL]
    at = abra.now()
    if "--round4" in sys.argv:
        result = dict(
            observed_at=at,
            tracked=task,
            confirmed_missing=missing,
            unresolved=active,
            other_active=sum(
                r not in task and s not in TERMINAL for r, s in states.items()
            ),
            other_active_ids=sorted(
                r for r, s in states.items() if r not in task and s not in TERMINAL
            ),
            quota_paused=grade.quota(cfg).paused(),
        )
        path = D / "checks" / ("status-" + at.replace(":", "-") + ".json")
        freeze(path, result)
        return round4(result, path)
    db = ROOT / ".private/task-13-omni/data/screen/decisions.db"
    c = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    counts = dict(c.execute("select status,count(*) from attempts group by status"))
    c.close()
    result = dict(
        observed_at=at,
        tracked=task,
        confirmed_missing=missing,
        unresolved=active,
        other_active=sum(
            r not in task and s not in TERMINAL for r, s in states.items()
        ),
        screen_attempts=counts,
        quota_paused=grade.quota(cfg).paused(),
        docker=int(
            subprocess.check_output(["docker", "info", "--format", "{{.Images}}"])
        ),
    )
    if "--alignment" in sys.argv:
        labels = {}
        for f in db.parents[1].glob("alignment-screen/*/labels.db"):
            with sqlite3.connect(f.as_uri() + "?mode=ro", uri=True) as conn:
                labels[f.parent.name] = dict(
                    conn.execute("select status,count(*) from labels group by status")
                )
        result["alignment_labels"] = labels
    path = D / "checks" / ("status-" + at.replace(":", "-") + ".json")
    freeze(path, result)
    if "--round3" in sys.argv:
        return round3(result, path)
    print(collections.Counter(task.values()), counts, result["quota_paused"])
    if "--alignment" in sys.argv:
        rejected = {
            "f24ad3ba-1a49-4ba3-af02-dc90a0ab945d",
            "cf5a1dc5-9888-4f5b-a014-dc1482557367",
        }
        absent = sorted(rejected & set(missing))
        pending = sorted(set(active) - set(absent))
        state = ROOT / "abra-ops/state.json"
        data = read(state)
        entry = data["tasks"][D.name]
        build = read(D / "g1" / entry["harness_commit"][:12] / "build.json")
        evidence = str(path.relative_to(ROOT))
        entry["images"][build["commit"]] = build["image"]
        entry["build_submission"]["status"] = task[build["run"]]
        entry.update(
            stage="G1–G3 执行中",
            observed_at=at,
            evidence=evidence,
            in_flight_run_ids=pending,
            snapshot_scope="按原回执核查 eval-pre。两份已确认拒绝且曾回查为 404 的旧请求单列。首轮筛选和导出计数仅作历史对照。",
            rejected_unlisted=absent,
            next_step="续接原 UUID，核实定标、候选准入、代表样本、导出和资源。",
        )
        exports = collections.Counter()
        batches = {}
        for f in sorted(D.glob("alignment-*/checks/acceptance.json")):
            root = f.parents[1]
            proof = read(f)
            kind = (
                "switch"
                if "switch-" in root.name
                else "synthetic"
                if "continuation-" in root.name
                else "supplement"
                if root.name.startswith("alignment-science-")
                else "representative"
            )
            exports[kind] += len(proof["samples"])
            batches[root.name] = dict(
                acceptance_sha256=sha(f.read_bytes()),
                retired=(root / "retirement.json").exists(),
                samples=len(proof["samples"]),
            )
        pools = {
            f.name.removesuffix("-verified.json"): read(f)["accepted"]
            for f in (D / "data/alignment").glob("*-verified.json")
        }
        entry.update(
            alignment_verified_exports=dict(exports), alignment_verified_pools=pools
        )
        if "--close" in sys.argv or entry.get("alignment_closeout"):
            resources = entry["pending_cloud_resources"]
            abra.require(
                not pending
                and result["docker"] == 1
                and not resources["temporary_fc"]
                and not resources["temporary_tags"]
            )
            abra.require(
                len(pools) == 12
                and exports
                == dict(representative=40, switch=2, synthetic=3, supplement=2)
                and all(x["retired"] for x in batches.values())
            )
            close = (
                D / "checks" / ("alignment-closeout-" + at.replace(":", "-") + ".json")
            )
            freeze(
                close,
                dict(
                    observed_at=at,
                    status=evidence,
                    resources=resources,
                    batches=batches,
                    exports=dict(exports),
                    pools=pools,
                    rejected_unlisted=absent,
                ),
            )
            entry.update(
                status="completed_with_exclusions",
                stage="G0–G3 代表验收结束",
                alignment_closeout=str(close.relative_to(ROOT)),
                next_step="无在途或待核销资源。范围、历史未决和复现入口见报告。未启动正式全评或批量训练采样。",
            )
        data.update(
            updated_at=at,
            active_runs=pending,
            active_runs_snapshot=dict(
                observed_at=at,
                is_historical_snapshot=True,
                active_run_ids=pending,
                evidence=evidence,
            ),
        )
        write(state, encoded(data), replace=True)
        return
    if "--state" in sys.argv:
        p = ROOT / "abra-ops/state.json"
        data = read(p)
        key = D.name
        evidence = str(path.relative_to(ROOT))
        data.update(
            updated_at=at,
            active_task=key,
            active_runs=active,
            active_runs_snapshot=dict(
                observed_at=at,
                is_historical_snapshot=True,
                active_run_ids=active,
                evidence=evidence,
            ),
        )
        data["tasks"].setdefault(key, {}).update(
            status="in_progress",
            observed_at=at,
            brief="abra-tasks/" + key + "/brief.md",
            plan="abra-tasks/" + key + "/plan.md",
            output_dir=str(D.relative_to(ROOT)),
            branch="wndai/task-13-omni",
            worktree=str(ROOT.parent / ".codex/worktrees/task-13-omni/AbraNext"),
            base_commit="51d375fdf470e4246e31d0e7f3a71f75431190a1",
            harness_commit="3b4d2fc9957f835faeebd6e63daa10b1017d5f96",
            harness_commits=[
                "4cd91b38db1eaabab9f12d7c537ebd99ed0a49e2",
                "3b4d2fc9957f835faeebd6e63daa10b1017d5f96",
            ],
            in_flight_run_ids=active,
            evidence=evidence,
            screen_attempts=counts,
            pending_cloud_resources=dict(
                temporary_fc=[],
                registry_ledgers=[
                    "abra-experiments/task-13-omni/images",
                    "abra-experiments/task-13-omni/runtime/mirror",
                ],
                reconciliation="pending",
            ),
            next_step="按原 UUID 核对状态，继续分项门禁、作答、归档和核销。",
        )
        if "--close" in sys.argv or (D / "checks/closeout.json").exists():
            delivery = read(D / "data/delivery.json")
            accepted = read(D / "checks/acceptance.json")
            local = read(D / "images/retirement/result.json")
            cloud = sorted((D / "checks").glob("cloud-*.json"))[-1]
            verified = read(cloud)
            abra.require(
                not active
                and not delivery["pending"]
                and not local["remaining"]
                and result["docker"] == 1
            )
            abra.require(
                (D / "omni-arena/retirement.json").exists()
                and not verified["fc_active"]
            )
            abra.require(
                all(
                    read(b / "retirement.json")["readback"]
                    for b in map(lambda n: D / n, accepted)
                )
            )
            totals = {
                k: sum(
                    v["source"]["verified"]
                    for n, v in accepted.items()
                    if n.startswith("omni-switch-") == flag
                )
                for k, flag in (("smoke", False), ("switch", True))
            }
            resources = dict(
                observed_at=verified["finish"],
                is_historical_snapshot=True,
                fc_ephemeral_templates_pending_cleanup=[],
                acr_ephemeral_tags_pending_cleanup=[],
                fc_active_sandbox_ids=verified["fc_active"],
                observed_template_ids=verified["fc_templates"],
                evidence=str(cloud.relative_to(ROOT)),
                local_evidence=str(
                    (D / "images/retirement/result.json").relative_to(ROOT)
                ),
            )
            data["cloud_resources_snapshot"]["task13_newer_snapshot"] = resources
            data["tasks"][key].update(
                status="completed_with_exclusions",
                report="abra-tasks/" + key + "/report.md",
                pending_cloud_resources=dict(
                    temporary_fc=[], temporary_tags=[], reconciliation="complete"
                ),
                verified_exports=totals,
                images={
                    read(f)["commit"]: read(f)["image"]
                    for f in D.glob("g1/*/build.json")
                },
                next_step="无在途或待核销项。正式刷轨未启动。挂起范围见报告。",
            )
            entry = dict(
                observed_at=at,
                runs=len(task),
                status=evidence,
                resources=resources,
                exports=totals,
            )
            if not (D / "checks/closeout.json").exists():
                freeze(D / "checks/closeout.json", entry)
        write(p, encoded(data), replace=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        collect()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
