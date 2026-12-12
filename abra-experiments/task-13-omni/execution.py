"""Reconcile the frozen design with evidenced model execution, grading and outstanding stages."""

import json
import os
import traceback
from collections import Counter, defaultdict
from pathlib import Path

import accept
from core.files import write
from core.trajectories import line
from live import (
    D,
    archive,
    coverage_dispatch,
    encoded,
    freeze,
    ledger,
    need,
    private,
    read,
    sha,
)


OUT = D / "checks/round4"
SWE = "swe_rebench"
OFFICIAL = {"reward.txt", "report.json", "test_results.json"}


def attempts(records):
    """Only answer receipts for frozen, selected samples enter this reconciliation."""
    by_batch = defaultdict(set)
    for row in records:
        if row["batch"]:
            by_batch[row["batch"]].add(ledger.Sample(**row["sample"]))
    receipts = defaultdict(list)
    for batch, selected in by_batch.items():
        for path in sorted((D / batch).glob("runs/*/receipt.json")):
            raw = path.read_bytes()
            rec = json.loads(raw)
            if rec["kind"] != "answer":
                continue
            run = path.parent.name
            need(run == rec["run_id"] and rec["experiment"] == batch)
            observed = path.with_name("observed.json")
            cases = (
                {r["id"]: r for r in read(observed)["cases"]}
                if observed.exists()
                else {}
            )
            submitted = any(
                read(p)["accepted"] for p in path.parent.glob("submit-*.json")
            )
            for cid, sent in rec["inputs"].items():
                s = ledger.Sample(**sent["sample"])
                if s not in selected:
                    continue
                obs = cases.get(cid, {})
                need(not obs or obs["sample"] == s.index)
                stage = obs.get("state") or (
                    "submitted" if submitted else "receipt_only"
                )
                receipts[batch, s].append(
                    dict(
                        run=run,
                        prepared=rec["prepared"],
                        stage=stage,
                        receipt_sha256=sha(raw),
                        cid=cid,
                        observed=obs,
                    )
                )
    return receipts


def evidence(root, s, row, seq):
    path = accept.answer_path(root, s)
    if row.get("answer_sha256"):
        need(sha(path.read_bytes()) == row["answer_sha256"])
        proof = read(path)["artifacts"]
        (attempt,) = [a for a in seq if a["run"] == row["identity"]["run"]]
        archived = root / "runs" / attempt["run"] / (attempt["cid"] + ".archive.json")
        need(read(archived) == proof)
    else:
        # A Run can finish before the controller accepts its case archive.
        for attempt in reversed(seq):
            archived = (
                root / "runs" / attempt["run"] / (attempt["cid"] + ".archive.json")
            )
            if archived.exists():
                proof = read(archived)
                break
        else:
            return None
    ident = proof["identity"]
    obs = attempt["observed"]
    need(ident["run"] == attempt["run"] and ident["session"] and ident["task"])
    need(
        not obs
        or (
            obs["sessionId"] in (None, ident["session"])
            and obs["taskId"] in (None, ident["task"])
        )
    )
    folder = archive.packet(root, s, "answer") / ident["run"]
    raw = (folder / "archive.json").read_bytes()
    need(sha(raw) == proof["archive_sha256"])
    body = json.loads(raw)
    source = proof.get("source") or {}
    need(body.get("source") == source and source["verified"] and source["sources"])
    need(all(source[k] == ident[k] for k in ("session", "task", "execution")))
    need(row.get("archive_sha256") in (None, proof["archive_sha256"]))
    files = proof["files"]
    for name, digest in files.items():
        need(
            Path(name).name == name
            and sha((folder / "files" / name).read_bytes()) == digest
        )
    requests = sum(k == "abra.request" for k, _ in body["wire"])
    # Submissions, controls and empty setup logs do not prove a model request.
    ran = bool(requests and (body["assistants"] or files))
    swe = {}
    if s.dataset == SWE:
        spec = read(archive.material(root, s) / "inputs/task_spec.json")
        receipt = body["receipt"]
        image = spec["image"].split("@")[-1]
        need(spec["allow_internet"] is True and receipt["network"] == "host")
        need(
            spec["image"] == receipt["image"]
            and image == receipt["image_id"]
            and image.startswith("sha256:")
        )
        swe = dict(
            image=image,
            network=receipt["network"],
            verifier_status=receipt.get("post_verify_status"),
            verifier_exit=receipt.get("command_exit"),
            missing_official_files=sorted(OFFICIAL - files.keys()),
            official_files=OFFICIAL <= files.keys(),
            official_report_sha256=files.get("report.json"),
            official_tests_sha256=files.get("test_results.json"),
        )
        if (
            row["result"] is None
            and (row.get("pending_evidence") or {}).get("stage") == "grade"
            and swe["official_files"]
        ):
            from swe_history import publisher_evidence, replay_publisher

            contents = {k: (folder / "files" / k).read_bytes() for k in files}
            pub = publisher_evidence(contents)
            replay = replay_publisher(root, s, body, contents)
            need(replay["matches_generation_version"] and replay["score"] is None)
            swe.update(
                official_reward=pub["reward"],
                parsed_counts=pub["counts"],
                counts_match=pub["counts_match"],
                verifier_rejection=replay["reason"],
                scorer_sha256=replay["scorer_sha256"],
            )
    return dict(
        ran=ran,
        identity={k: ident.get(k) for k in ("run", "session", "task", "execution")},
        platform=proof["platform"],
        termination=proof["stop"],
        requests=requests,
        assistant_turns=len(body["assistants"]),
        trajectory_sources_sha256=sha(encoded(source["sources"])),
        archive_sha256=proof["archive_sha256"],
        files_sha256=sha(encoded(files)),
        **swe,
        receipt_sha256=attempt["receipt_sha256"],
    )


def stage(row, evidence, attempts, prepared):
    if not evidence:
        if issue := row.get("pending_evidence"):
            return "quarantined_before_verified_archive", issue["stage"]
        if attempts:
            return "before_verified_archive", attempts[-1]["stage"]
        return (
            ("awaiting_dispatch", "prepared" if prepared else "selected")
            if row["batch"]
            else ("not_allocated", "frozen_plan")
        )
    if not evidence["ran"]:
        need(row["result"] is None)
        return "before_model_execution", "archived_without_model_activity"
    issue = row.get("pending_evidence", {})
    if row["result"] is None:
        if row["sample"]["dataset"] == SWE and not evidence["official_files"]:
            return "grading_incomplete", "missing_official_report" if not evidence[
                "official_report_sha256"
            ] else "incomplete_official_artifacts"
        if reason := evidence.get("verifier_rejection"):
            counts = evidence["parsed_counts"]
            if (
                reason == "missing_or_inconsistent_tests"
                and evidence["counts_match"]
                and set(counts) == {"PASSED", "FAILED", "ERROR", "SKIPPED"}
                and not any(counts.values())
            ):
                reason = "no_executed_tests"
            return "grading_incomplete", reason
        if issue.get("reason") == "security_rejection_without_delivery":
            return "answer_incomplete", "security_rejection_without_delivery"
        return (
            ("quarantined", issue["stage"])
            if issue
            else ("awaiting_grading", "archived")
        )
    if row["sample"]["dataset"] == SWE:
        label = row["result"].get("label")
        if label in ("resolved", "unresolved"):
            need(
                evidence["official_files"]
                and row["result"]["score"] == int(label == "resolved")
            )
            return (
                "verified" if row["verified"] else "awaiting_score_review",
                "official_tests_passed"
                if label == "resolved"
                else "official_tests_failed",
            )
        need(label in ("content_filter", "step_limit") and row["result"]["score"] == 0)
        return ("verified" if row["verified"] else "awaiting_score_review", label)
    result = row["result"]["score"]
    need(
        isinstance(result, (int, float))
        and (0 <= result <= 1 or (row["sample"]["dataset"] == "aa" and result == -1))
    )
    return (
        "verified" if row["verified"] else "awaiting_score_review",
        "full_score"
        if result == 1
        else "zero_score"
        if result == 0
        else "penalty"
        if result < 0
        else "partial_score",
    )


def project(row, position, seq):
    s = ledger.Sample(**row["sample"])
    root = D / row["batch"] if row["batch"] else None
    seq = sorted(seq, key=lambda a: (a["prepared"], a["run"]))
    actual = evidence(root, s, row, seq) if root else None
    verified = bool(row["verified"])
    scored = row["result"] is not None
    ran = bool(actual and actual["ran"])
    need(not scored or ran)
    need(not verified or scored)
    phase, reason = stage(row, actual, seq, root and (root / "runtime.json").exists())
    issue = row.get("pending_evidence", {})
    diagnostic = {}
    if root and actual:
        path = root / "checks/errors" / (sha(encoded(vars(s))) + ".json")
        if path.exists():
            d = read(path)
            need(
                d["sample"] == vars(s)
                and d["archive_sha256"] == actual["archive_sha256"]
            )
            diagnostic = dict(
                security_rejection=d.get("security_rejection"),
                diagnosis_sha256=sha(path.read_bytes()),
            )
    return dict(
        item=row["item"],
        position=position,
        sample_sha256=sha(encoded(vars(s))),
        sample=s.index,
        origin="reused" if row["reused"] else "new",
        batch=row["batch"],
        attempts=[
            {k: a[k] for k in ("run", "prepared", "stage", "receipt_sha256")}
            for a in seq
        ],
        ran=ran,
        scored=scored,
        verified=verified,
        stage=phase,
        reason=reason,
        score=row["result"]["score"] if scored else None,
        failure_label=row["result"]["label"]
        if scored
        and row["result"].get("label")
        in (
            "empty",
            "empty_patch",
            "step_limit",
            "length",
            "apply_failed",
            "tests_failed",
            "failed_tests",
            "tests_timeout",
            "content_filter",
        )
        else None,
        verifier_failure=(
            row["result"].get("failure")
            if scored
            and s.dataset == SWE
            and row["result"].get("failure") in ("missing_go_api", "cargo_compile")
            else None
        ),
        independent_replay=(row.get("independent_replay") or {}).get("sha256"),
        incident_sha256=issue.get("incident_sha256"),
        answer_sha256=row.get("answer_sha256"),
        score_sha256=row.get("score_sha256"),
        comparison_row_sha256=row.get("comparison_row_sha256"),
        use="execution_coverage_only" if s.dataset == SWE else "as_reported",
        evidence=actual,
        **diagnostic,
    )


def counts(rows):
    ran = sum(r["ran"] for r in rows)
    scored = sum(r["scored"] for r in rows)
    return dict(
        planned=len(rows),
        allocated=sum(bool(r["batch"]) for r in rows),
        ran=ran,
        scored=scored,
        verified=sum(r["verified"] for r in rows),
        without_run_evidence=len(rows) - ran,
        never_dispatched=sum(not r["attempts"] for r in rows),
        ran_without_score=ran - scored,
        zero=sum(r["score"] == 0 for r in rows),
        penalty=sum(r["score"] is not None and r["score"] < 0 for r in rows),
        positive=sum(r["score"] is not None and r["score"] > 0 for r in rows),
        stages=dict(Counter(r["stage"] for r in rows)),
        reasons=dict(Counter(r["reason"] for r in rows)),
    )


def continuation(records, rows):
    approval_path = OUT / "swe-coverage-resume.json"
    approval = read(approval_path)
    previous = read(D / approval["coverage"])
    need(
        previous["index_sha256"] == approval["index_sha256"]
        and previous["manifest_sha256"] == approval["manifest_sha256"]
    )
    raw = (
        private / "round4/index" / (previous["index_sha256"] + ".jsonl")
    ).read_bytes()
    need(sha(raw) == previous["index_sha256"])
    gaps = [
        r["sample"]["case"]
        for r in map(json.loads, raw.splitlines())
        if r["item"] == SWE
        and not r["batch"]
        and not r["identity"]
        and r["result"] is None
    ]
    batch = approval["batch"]
    need(coverage_dispatch({SWE: gaps}, batch))
    subset = [
        (r, projected)
        for r, projected in zip(records, rows, strict=True)
        if r["batch"] == batch
    ]
    need([r["sample"]["case"] for r, _ in subset] == gaps)
    control = read(D / batch / "checks/run-coverage.json")
    need(control["approval"] == approval)
    for r, out in subset:
        declared = control["cases"][sha(r["sample"]["case"].encode())]
        out.update(
            continuation=True,
            planned_image=declared["image"],
            calibrated=declared["calibrated"],
        )
        if out["evidence"]:
            need(out["evidence"]["image"] == out["planned_image"])
    return dict(
        batch=batch,
        approval_sha256=sha(approval_path.read_bytes()),
        original_index_sha256=previous["index_sha256"],
        total=counts([out for _, out in subset]),
    )


def report():
    coverage_path, coverage = accept.expansion_results()
    digest, design = accept.expansion()
    need(digest == coverage["manifest_sha256"])
    raw = (
        private / "round4/index" / (coverage["index_sha256"] + ".jsonl")
    ).read_bytes()
    need(sha(raw) == coverage["index_sha256"])
    records = [json.loads(x) for x in raw.splitlines()]
    receipts = attempts(records)
    rows = []
    for plan, row in zip(design, records, strict=True):
        s = ledger.Sample(plan["dataset"], plan["id"], 1)
        need(
            row["item"] == plan["item"]
            and row["sample"] == vars(s)
            and row["reused"] == bool(plan["reuse"])
        )
        rows.append(project(row, plan["position"], receipts[row["batch"], s]))
    resumed = continuation(records, rows)
    groups = defaultdict(list)
    for r in rows:
        groups[r["item"]].append(r)
    total = counts(rows)
    need(
        total["planned"] == coverage["planned"]
        and total["scored"] == coverage["scored"]
        and total["verified"] == coverage["verified"]
        and total["allocated"] == coverage["allocated"] + coverage["reused"]
    )
    data = b"".join(line(r) for r in rows)
    index = OUT / ("execution-rows-" + sha(data) + ".jsonl")
    write(index, data)
    result = dict(
        observed_at=coverage["observed_at"],
        manifest_sha256=digest,
        code_sha256=sha(Path(__file__).read_bytes()),
        coverage=coverage_path.name,
        coverage_sha256=sha(coverage_path.read_bytes()),
        index=index.name,
        index_sha256=sha(data),
        total=total,
        continuation=resumed,
        items={
            k: dict(
                total=counts(rs),
                reused=counts([r for r in rs if r["origin"] == "reused"]),
                new=counts([r for r in rs if r["origin"] == "new"]),
            )
            for k, rs in groups.items()
        },
    )
    path = OUT / ("execution-" + sha(encoded(result)) + ".json")
    freeze(path, result)
    return path, result


if __name__ == "__main__":
    os.umask(0o077)
    try:
        path, r = report()
    except Exception as exc:
        last = traceback.extract_tb(exc.__traceback__)[-1]
        raise SystemExit(
            f"{type(exc).__name__} {Path(last.filename).name}:{last.lineno}"
        ) from None
    print(
        path.name,
        r["index"],
        {
            k: r["total"][k]
            for k in (
                "planned",
                "ran",
                "scored",
                "verified",
                "ran_without_score",
                "without_run_evidence",
            )
        },
    )
