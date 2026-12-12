"""Review the original SWE protocol panel and replay round-five test failures."""

import json
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import accept
import round4_analysis as analysis
import swe_history
from live import D, archive, coverage_dispatch, encoded, freeze, grade, need, read, sha


ROOT = D / "round4-swe-coverage"
OUT = D / "checks/round4"
BASELINE = OUT / "analysis-2026-12-10T20-48-02.981170+00-00.json"
ORIGINAL = (
    OUT
    / "reviews-44c9915b438ad76dea432134d89a799fbfd27709cb839ee3c3c5d76433581268.json"
)


def panel():
    a, reviews = read(BASELINE), read(ORIGINAL)
    need(analysis.hashobj(reviews) == ORIGINAL.stem.removeprefix("reviews-"))
    need(
        reviews["analysis_sha256"] == a["analysis_sha256"]
        and a["seed"] == analysis.SEED
    )
    rows = {r["key"]: r for r in analysis.snapshot_rows(BASELINE)}
    random = {k for k, r in rows.items() if r["random"]}
    required = {k for k, r in rows.items() if r["random"] or r["targeted"]}
    entries = {r["sample_sha256"]: r for r in reviews["entries"]}
    reviewed = {k for k, r in entries.items() if r["protocol_reviewed"]}
    need(
        entries.keys() == required | reviewed
        and all(entries[k]["random"] == rows[k]["random"] for k in entries)
    )
    need(
        all(
            rows[k]["item"] == "swe_rebench" and not rows[k]["batch"]
            for k in required - reviewed
        )
    )
    return random, required, reviewed


def review(root, s, meta, control, record):
    key = sha(encoded(vars(s)))
    path = accept.answer_path(root, s)
    issue = accept.adjudication(root, s)
    need(
        record["batch"] == root.name
        and record["selected"]
        and record["sample_sha256"] == key
    )
    if path.exists():
        answer = read(path)
        need(
            record["answer_sha256"] == sha(path.read_bytes())
            and answer["sample"] == vars(s)
        )
        proof = answer["artifacts"]
    else:
        need(issue and issue["unvalidated_archive"] and record["answer_sha256"] is None)
        proof = read(root / issue["unvalidated_archive"])
        answer = dict(
            identity=proof["identity"], artifacts=proof, termination=proof["stop"]
        )
    ident = proof["identity"]
    source = proof["source"]
    need(ident == record["identity"] == answer["identity"] and source["verified"])
    need(all(source[k] == ident[k] for k in ("session", "task", "execution")))
    need(
        sha(encoded(source)) == record["source_sha256"]
        and proof["archive_sha256"] == record["archive_sha256"]
    )
    raw, files = grade.original(root, s, proof, "answer")
    spec = read(archive.material(root, s) / "inputs/task_spec.json")
    accept.expansion_wire(
        root,
        s,
        meta,
        raw,
        answer,
        spec,
        independent=not (root / s.path / "answer.json").exists(),
    )
    receipt = raw["receipt"]
    need(
        raw["users"] == [spec["prompt_sha256"]]
        and receipt["network"] == record["network"] == "host"
    )
    need(spec["allow_internet"] and receipt["image"] == spec["image"])
    need(
        spec["image"].endswith("@" + control["image"])
        and receipt["image_id"] == control["image"]
    )
    requests = [v for k, v in raw["wire"] if k == "abra.request"]
    tools = sorted(receipt["active_tools"])
    need(requests and all(r["tools"] == len(tools) for r in requests))
    need(raw["assistants"] and len(raw["calls"]) == record["calls"])
    pub = swe_history.publisher_evidence(files)
    replay = swe_history.replay_publisher(root, s, raw, files)
    need(
        pub == record["publisher"]
        and replay["matches_generation_version"]
        and replay == record["replay"]
    )
    score = replay["score"]
    need(score == record["recorded_score"])
    actual = root / s.path / "score.json"
    if actual.exists():
        ledger_score = read(actual)
        need(
            ledger_score["sample"] == vars(s)
            and ledger_score["answer_sha256"] == record["answer_sha256"]
        )
        need(
            ledger_score["result"]["score"] == score
            and sha(actual.read_bytes()) == record["record_sha256"]
        )
    elif score is not None:
        need(
            issue
            and issue["replay_result"]["score"] == score
            and issue["independent_replay"]["sha256"] == record["record_sha256"]
        )
    else:
        need(issue and not record["record_sha256"] and replay["reason"])
    stop = record["termination"]["stop"]
    need(
        stop == proof["stop"]
        and record["termination"]["answer_chars"] == len(raw["answer"].strip())
    )
    need(record["quarantine_sha256"] == (issue["incident_sha256"] if issue else None))
    security_end = "405" in (record.get("terminal_assistant_error") or {}).get(
        "flags", []
    )
    note = []
    if not control["calibrated"]:
        note.append("原镜像正对照未通过。")
    if security_end:
        note.append("末轮模型请求触发 405。")
    if score is None:
        if pub["completed_report"]:
            note.append(f"发布方报告记录 reward={pub['reward']}。")
        if pub["counts_match"] and not any(pub["counts"].values()):
            note.append("解析到 0 个测试结果。")
        if pub.get("cargo", {}).get("network_errors") and pub["diagnostic_counts"].get(
            "could not download"
        ):
            note.append("Cargo 依赖下载失败。")
        note.append("冻结评分器拒判，原因 " + replay["reason"] + "。")
    else:
        for group, label in [
            ("fail_to_pass", "FAIL_TO_PASS"),
            ("pass_to_pass", "PASS_TO_PASS"),
        ]:
            target = pub["targets"][group]
            note.append(f"{label} 通过 {target['passed']}/{target['total']}。")
        note.append(f"原件独立回放得 {score} 分。")
    return dict(
        sample_sha256=key,
        sample_index=s.index,
        case_sha256=sha(s.case.encode()),
        identity=ident,
        image=control["image"],
        calibrated=control["calibrated"],
        network=receipt["network"],
        source_sha256=record["source_sha256"],
        archive_sha256=record["archive_sha256"],
        answer_sha256=record["answer_sha256"],
        score_sha256=record["record_sha256"],
        quarantine_sha256=record["quarantine_sha256"],
        independent_replay=bool(record["independent_replay"]),
        publisher_files=pub["files"],
        publisher_reward=pub["reward"],
        parsed_counts=pub["counts"],
        counts_match=pub["counts_match"],
        targets=pub["targets"],
        replay=replay,
        stop=stop,
        requests=len(requests),
        tools=len(tools),
        calls=len(raw["calls"]),
        security_end=security_end,
        final_chars=record["termination"]["answer_chars"],
        visibility=swe_history.visibility_category(record),
        scope="protocol_only",
        quality_ok=None,
        note="".join(note),
    )


def supplement(history):
    random, required, reviewed = panel()
    groups, meta = accept.expansion_batch(ROOT)
    planned = groups["swe_rebench"]
    need(coverage_dispatch({"swe_rebench": [s.case for s in planned]}, ROOT.name))
    controls = read(ROOT / "checks/run-coverage.json")["cases"]
    batch = {sha(encoded(vars(s))): s for s in planned}
    h = read(history)
    need(
        history.parent == ROOT / "checks"
        and history.name == "history-" + sha(encoded(h)) + ".json"
    )
    need(h["selection_sha256"] == read(ROOT / "selection.json")["manifest_sha256"])
    records = {r["sample_sha256"]: r for r in h["records"]}
    need(records.keys() == batch.keys() and len(records) == len(h["records"]))
    need(not reviewed.intersection(batch) and required - reviewed <= batch.keys())

    def check(s):
        key = sha(encoded(vars(s)))
        row = review(ROOT, s, meta[s], controls[sha(s.case.encode())], records[key])
        row.update(original_random=key in random, original_required=key in required)
        return row

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(check, planned))
    total = reviewed | batch.keys()
    counts = dict(
        prior_reviewed=len(reviewed),
        original_required=len(required),
        original_required_reviewed=len(required & total),
        original_indexed=len(required | reviewed),
        original_indexed_reviewed=len((required | reviewed) & total),
        original_random=len(random),
        original_random_prior=len(random & reviewed),
        original_random_reviewed=len(random & total),
        resumed=len(rows),
        original_random_added=len(random & batch.keys()),
        extra_outside_original=len(batch.keys() - required),
        distinct_total=len(total),
        resumed_scored=sum(r["replay"]["score"] is not None for r in rows),
        resumed_unscored=sum(r["replay"]["score"] is None for r in rows),
    )
    out = dict(
        scope="protocol_only",
        use="execution_coverage_only",
        seed=analysis.SEED,
        original_random_panel_sha256=read(BASELINE)["random_panel_sha256"],
        original_analysis=str(BASELINE.relative_to(D)),
        original_analysis_sha256=sha(BASELINE.read_bytes()),
        original_reviews=str(ORIGINAL.relative_to(D)),
        original_reviews_sha256=sha(ORIGINAL.read_bytes()),
        history=str(history.relative_to(D)),
        history_sha256=sha(history.read_bytes()),
        batch_manifest_sha256=read(ROOT / "manifest.sha256"),
        runtime_sha256=read(ROOT / "runtime.json")["sha256"],
        run_controls_sha256=sha((ROOT / "checks/run-coverage.json").read_bytes()),
        code_sha256=sha(Path(__file__).read_bytes()),
        counts=counts,
        rows=rows,
    )
    path = OUT / ("swe-protocol-" + sha(encoded(out)) + ".json")
    freeze(path, out)
    for row in rows:
        s = batch[row["sample_sha256"]]
        score = row["replay"]["score"]
        evidence = dict(
            item=s.dataset,
            random=row["original_random"],
            reasons=["resumed_coverage"],
            scores={} if score is None else {"score": score},
            label=row["replay"].get("label"),
            stop=row["stop"],
            chars=row["final_chars"],
            requests=row["requests"],
            tools=row["tools"],
            calls=row["calls"],
            window=None,
            flags=["405"] if row["security_end"] else [],
            details=dict(
                sample_sha256=row["sample_sha256"],
                visibility=row["visibility"],
                calibrated=row["calibrated"],
            ),
            proof=str(path.relative_to(D)),
            proof_sha256=sha(path.read_bytes()),
        )
        cause = (
            "environment"
            if score is None
            else "data"
            if row["visibility"] == "identifiable_published_change_read"
            else "platform"
            if row["security_end"]
            else "ok"
            if score == 1
            else "unknown"
        )
        freeze(
            analysis.BASE / "reviews" / (row["sample_sha256"] + ".json"),
            dict(
                sample=vars(s),
                identity=row["identity"] if row["answer_sha256"] else None,
                evidence=row["note"],
                cause=cause,
                quality_ok=None,
                scope="protocol_only",
                observed=evidence,
            ),
        )
    print(path.relative_to(D), json.dumps(counts, sort_keys=True))


def export_counts(messages, targets, pull_request=None):
    """Scan original tool messages for patch delivery. Return structural counts only."""
    import re

    calls = {}
    kinds = []
    results = []
    for msg in messages:
        parts = msg.get("content")
        if not isinstance(parts, list):
            continue
        if msg.get("role") == "assistant":
            for part in parts:
                if not isinstance(part, dict) or part.get("type") != "toolCall":
                    continue
                args = part.get("arguments") or {}
                cmd = args.get("command") or args.get("cmd") or ""
                if not isinstance(cmd, str):
                    cmd = ""
                git_diff = bool(
                    re.search(r"\bgit\s+(?:(?:-C|-c)\s+\S+\s+)*diff\b", cmd)
                )
                command_parts = [
                    t.strip() for t in re.split(r"&&|[;|\n]", cmd) if t.strip()
                ]
                read_only = bool(command_parts) and all(
                    re.match(
                        r"^(?:cat|pwd|ls|wc|head|tail|rg|grep|cd|git\s+(?:diff|status|log|show|rev-parse))\b",
                        t,
                    )
                    and not re.search(r"(?:>|--output\b|--ext-diff\b)", t)
                    for t in command_parts
                )
                kind = (
                    "read_only"
                    if read_only or part.get("name") in ("read", "grep", "find", "ls")
                    else "other"
                )
                if part.get("name") in ("write", "edit", "apply_patch") or re.search(
                    r"\b(?:rm|mv|cp|tee|git\s+(?:apply|checkout|reset)|sed\s+-i)\b|>>?",
                    cmd,
                ):
                    kind = "modifying"
                kinds.append(kind)
                entire = re.fullmatch(
                    r"(?:cd\s+\S+\s*&&\s*)?git\s+(?:-C\s+\S+\s+)?diff(?:\s+(?:--binary|--no-color|--full-index|HEAD))*\s*",
                    cmd.strip(),
                )
                calls[part.get("id")] = (len(calls), git_diff, bool(entire))
        if msg.get("role") == "toolResult":
            body = "\n".join(
                p["text"]
                for p in parts
                if isinstance(p, dict)
                and p.get("type") == "text"
                and isinstance(p.get("text"), str)
            )
            if "diff --git " in body and "\n+++ " in body and "\n@@ " in body:
                idx, diff, whole = calls.get(msg.get("toolCallId"), (-1, False, False))
                details = msg.get("details") or {}
                truncated = (
                    bool(details.get("truncation", {}).get("truncated"))
                    if isinstance(details, dict)
                    and isinstance(details.get("truncation", {}), dict)
                    else False
                )
                truncated |= bool(
                    re.search(
                        r"output (?:was )?truncated|lines? omitted|showing lines? \d+[-–]\d+ of",
                        body,
                        re.I,
                    )
                )
                results.append(
                    dict(
                        ordinal=idx,
                        git_diff=diff,
                        unrestricted_diff_command=whole,
                        truncated=truncated,
                    )
                )
    for row in results:
        row["subsequent_calls"] = {
            tag: kinds[row["ordinal"] + 1 :].count(tag)
            for tag in ("read_only", "modifying", "other")
        }
    return dict(
        tool_calls=len(calls),
        git_diff_calls=sum(x[1] for x in calls.values()),
        unified_diff_tool_outputs=len(results),
        diff_outputs=results,
    )


def recovery_witness(source, identity):
    import inspect, shlex
    from backends import collect

    parts = [
        inspect.getsource(f)
        for f in (collect.require, collect.join_sessions, export_counts)
    ]
    script = (
        "import json,sys\nfrom pathlib import Path\n"
        + "\n".join(parts)
        + "\nscan=export_counts\n"
        + inspect.getsource(swe_history.remote)
        + "\nprint(json.dumps(remote(json.load(sys.stdin))))"
    )
    job = dict(path=source["path"], sources=source["sources"], targets={})
    evidence = json.loads(
        archive.ssh("python3 -B -c " + shlex.quote(script), encoded(job))
    )
    return dict(identity=identity, source_sha256=sha(encoded(source)), **evidence)


def replay_round5_failures():
    """Re-evaluate failed or unresolved in-place tests from the original private artifacts."""
    import re
    from collections import Counter
    from benchmarks import swe_rebench
    from core.ledger import Sample
    from round5 import manifest

    manifest_hash, rows = manifest()
    selected = {r["id"] for r in rows if r["dataset"] == "swe_rebench"}
    scorer = sha(Path(swe_rebench.__file__).read_bytes())
    checks = D / "checks/round5/swe-offline-failures"
    outcomes = Counter()
    for p in sorted(D.glob("round5-*/swe_rebench/*/*/answer.json")):
        root = D / p.relative_to(D).parts[0]
        a = read(p)
        s = Sample(**a["sample"])
        need(
            s.dataset == "swe_rebench"
            and s.case in selected
            and p == root / s.path / "answer.json"
        )
        proof = a["artifacts"]
        obs = proof["observation"]["inplace_verifier"]
        if not obs["failure"]:
            continue
        key = sha(s.case.encode())
        dest = checks / (key + ".json")
        scope = checks / "recovery/scope" / (key + ".json")
        if obs["score"] is None and not scope.exists():
            evidence = recovery_witness(proof["source"], a["identity"])
            freeze(scope, evidence)
        terms = (
            "download",
            "network is unreachable",
            "no matching package",
            "failed to select a version",
            "could not resolve host",
            "offline mode",
            "npm",
            "proxy",
            "econnrefused",
        )
        markers_sha = sha(encoded(terms))
        environment = checks / "recovery/environment" / markers_sha / (key + ".json")
        if (
            obs["score"] is None
            and not environment.exists()
            and "test_output.log" in proof["files"]
        ):
            packet = archive.packet(root, s, "answer") / a["identity"]["run"]
            body = (packet / "files/test_output.log").read_bytes()
            need(sha(body) == proof["files"]["test_output.log"])
            folded = body.lower()
            freeze(
                environment,
                dict(
                    case_sha256=key,
                    identity=a["identity"],
                    test_log_sha256=sha(body),
                    markers_sha256=markers_sha,
                    markers={
                        t: folded.count(t.encode())
                        for t in terms
                        if t.encode() in folded
                    },
                ),
            )
        if dest.exists():
            prior = read(dest)
            need(
                prior["manifest_sha256"] == manifest_hash
                and prior["batch"] == root.name
                and prior["archive_sha256"] == proof["archive_sha256"]
                and prior["answer_sha256"] == sha(p.read_bytes())
                and prior["observation"] == obs
                and prior["scorer_sha256"] == scorer
            )
            outcomes[obs["failure"]] += 1
            continue
        frozen = root / "manifest.json"
        need(sha(frozen.read_bytes()) == read(root / "manifest.sha256"))
        cfg = read(frozen)
        need(cfg["versions"]["benchmarks/swe_rebench/__init__.py"] == scorer)
        inputs = next(
            v["inputs"]
            for v in cfg["cases"]
            if (v["dataset"], v["case"]) == (s.dataset, s.case)
        )
        ref = (archive.material(root, s) / "reference.json").read_bytes()
        need(sha(ref) == inputs["reference"] and a["identity"] == proof["identity"])
        raw, files = grade.original(root, s, proof, "answer")
        recovered = swe_rebench.verifier_observation(
            json.loads(ref), raw["receipt"], files
        )
        need(recovered == obs and obs["network"] == "none")
        pub = swe_history.publisher_evidence(files)
        log = files.get("test_output.log", b"")
        diagnostic = {
            name: len(re.findall(pattern, log, re.I | re.M))
            for name, pattern in {
                "dependency_download": rb"could not (?:download|resolve)|failed to (?:download|get)|unable to (?:download|resolve)|cannot find module providing",
                "dns": rb"temporary failure in name resolution|could not resolve host|no such host|name or service not known",
                "offline_dependency": rb"offline mode|\x60--offline\x60|module lookup disabled|network is unreachable",
                "missing_executable": rb"command not found|executable file not found",
                "missing_module": rb"ModuleNotFoundError|ImportError:|Cannot find module|cannot find package",
                "assertion": rb"AssertionError|assertion [^\r\n]{0,80}failed",
            }.items()
        }
        answer = raw.get("answer")
        final_diff = isinstance(answer, str) and all(
            mark in answer for mark in ("diff --git ", "\n+++ ", "\n@@ ")
        )
        result = dict(
            manifest_sha256=manifest_hash,
            batch=root.name,
            case_sha256=key,
            sample_sha256=sha(encoded(vars(s))),
            identity=a["identity"],
            termination=a["termination"],
            answer_sha256=sha(p.read_bytes()),
            archive_sha256=proof["archive_sha256"],
            reference_sha256=sha(ref),
            scorer_sha256=scorer,
            observation=recovered,
            publisher=pub,
            diagnostic={k: v for k, v in diagnostic.items() if v},
            final_contains_unified_diff=final_diff,
        )
        freeze(dest, result)
        outcomes[obs["failure"]] += 1
    print("original artifact replays", dict(outcomes))


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--round5-failures"]:
            replay_round5_failures()
        else:
            supplement(Path(sys.argv[1]).resolve())
    except Exception as exc:
        last = traceback.extract_tb(exc.__traceback__)[-1]
        raise SystemExit(
            f"{type(exc).__name__} at {Path(last.filename).name}:{last.lineno}"
        ) from None
