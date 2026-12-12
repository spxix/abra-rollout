"""Check model-visible Git history against pinned SWE-rebench and DeepSWE patches without exporting text."""

import inspect, json, os, re, shlex, traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

import accept
from live import D, adapter, archive, encoded, freeze, grade, ledger, need, read, sha
from core import trajectories
from backends import collect
from backends.collect import join_sessions, require


def signature(text):
    import hashlib, re

    lines = [
        hashlib.sha256(x.rstrip().encode()).hexdigest()
        for x in text.splitlines()
        if x.startswith(("+", "-"))
        and not x.startswith(("+++", "---"))
        and x[1:].strip()
    ]
    files = {}
    for block in re.split(r"(?m)^diff --git ", text)[1:]:
        path = re.match(r"a/([^\n]+?) b/", block)
        pair = re.search(r"(?m)^index ([a-f0-9]+\.\.[a-f0-9]+)", block)
        if path and pair:
            files[pair[1]] = hashlib.sha256(path[1].split("/")[-1].encode()).hexdigest()
    return dict(
        files=files,
        substantive=sorted(
            {
                hashlib.sha256(x.rstrip().encode()).hexdigest()
                for x in text.splitlines()
                if x.startswith(("+", "-"))
                and not x.startswith(("+++", "---"))
                and len(x[1:].strip()) >= 12
            }
        ),
        added=sorted(
            {
                hashlib.sha256(x[1:].strip().encode()).hexdigest()
                for x in text.splitlines()
                if x.startswith("+")
                and not x.startswith("+++")
                and len(x[1:].strip()) >= 12
            }
        ),
        lines=lines,
        pairs=re.findall(r"(?m)^index ([a-f0-9]+\.\.[a-f0-9]+)", text),
    )


def scan(messages, targets, pull_request=None):
    import hashlib, json, re
    from collections import Counter
    from difflib import SequenceMatcher

    def digest(text):
        return hashlib.sha256(text.encode()).hexdigest()

    def overlap(seen, expected):
        observed = signature(seen)
        gold = expected["lines"]
        lines = observed["lines"]
        matched = sum((Counter(lines) & Counter(gold)).values())
        pairs = [
            x
            for x in expected["pairs"]
            if any(
                all(
                    a.startswith(b) or b.startswith(a)
                    for a, b in zip(x.split(".."), y.split(".."))
                )
                for y in observed["pairs"]
            )
        ]
        return dict(
            matched_lines=matched,
            substantive_lines=len(set(lines) & set(expected["substantive"])),
            consecutive_lines=SequenceMatcher(None, gold, lines, autojunk=False)
            .find_longest_match()
            .size,
            lines=len(gold),
            matched_pairs=len(pairs),
            matching_file_pairs=sum(
                any(
                    expected["files"].get(x) == name
                    and all(
                        a.startswith(b) or b.startswith(a)
                        for a, b in zip(x.split(".."), pair.split(".."))
                    )
                    for pair, name in observed["files"].items()
                )
                for x in pairs
            ),
            matched_files=[
                expected["files"][x] for x in pairs if x in expected["files"]
            ],
            pairs=len(expected["pairs"]),
        )

    # Compare distinctive additions in both directions, including unprefixed
    # source lines. The first observed side is evidence of order, not intent.
    def body(text):
        return {
            digest(v)
            for line in text.splitlines()
            for v in (line.strip(), line.lstrip("+").strip())
            if len(v) >= 12
        }

    first = {k: dict(model=0, tool=0) for k in targets}
    remaining = {k: set(v["added"]) for k, v in targets.items()}

    def api_patches(text):
        # GitHub can return a JSON list of files or an object containing files.
        # Only published patch fields are compared. Never return their text.
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return ""
        if isinstance(data, dict):
            data = data.get("files")
        if not isinstance(data, list):
            return ""
        return "\n".join(
            item["patch"]
            for item in data
            if isinstance(item, dict) and isinstance(item.get("patch"), str)
        )

    def observe(text, side):
        lines = body(text)
        counts = {}
        for k, available in remaining.items():
            counts[k] = len(available & lines)
            first[k][side] += counts[k]
            available.difference_update(lines)
        return counts

    calls = {}
    history = []
    errors = []
    last_assistant_error = None
    for msg in messages:
        content = msg.get("content") or []
        if msg.get("role") == "assistant":
            last_assistant_error = None
            if msg.get("stopReason") == "error":
                message = str(msg.get("errorMessage") or "")
                tags = re.findall(
                    r"(?i)\b(?:400|401|403|405|408|413|429|500|502|503|504)\b|timed out|timeout|connection reset|security|blocked|quota|overload|context length|cancelled|aborted|aliyun",
                    message,
                )
                last_assistant_error = dict(
                    flags=sorted({t.lower() for t in tags}),
                    message_sha256=digest(message) if message else None,
                    has_content=bool(content),
                )
                errors.append(last_assistant_error)
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "toolCall":
                    continue
                args = part.get("arguments", {})
                command = "\n".join(x for x in args.values() if isinstance(x, str))
                filenames = {digest(x) for x in re.findall(r"[a-zA-Z0-9_.-]+", command)}
                mentions = sorted(
                    {
                        x
                        for v in targets.values()
                        for x in v["files"].values()
                        if x in filenames
                    }
                )
                model_first = observe(command, "model")
                verbs = re.findall(
                    r"\bgit\s+(?:(?:-C|-c)\s+\S+\s+)*(log|show|reflog|cherry-pick|apply|diff|reset|checkout|rev-list|cat-file|blame|branch)\b",
                    command,
                )
                refs = re.findall(
                    r"\bgit\s+(?:-C\s+\S+\s+)?(?:show|diff|cherry-pick|checkout)\s+([a-f0-9]{7,40})\b",
                    command,
                )
                markers = re.findall(
                    r"\b(?:git|show|diff|checkout|reflog|log|rev-list|cherry-pick|apply|cat-file|format-patch|patch|bundle|HEAD|reset|stash|revert|reverse|python3?|cat|sed|grep|find|curl|wget|gitdir|git_dir|fsck|clone|npm|pack|node_modules|tar|tmp|package|install|download|unzip|pip|cache|release)\b",
                    command,
                )
                calls[part["id"]] = dict(
                    index=len(calls),
                    model_first=model_first,
                    tool=part.get("name"),
                    mentions=mentions,
                    write_before_diff=bool(
                        re.search(
                            r"(?:write_text|write_bytes|\.write\(|apply_patch|git apply|sed -i|cat\s*(?:>|<<)|patch -p|open\(.+?[\x22\x27][wa][b+]?[\x22\x27])[\s\S]*?git diff",
                            command,
                        )
                    ),
                    edit_hint=part.get("name") in ("write", "edit")
                    or bool(
                        re.search(
                            r"write_text|write_bytes|\.write\(|apply_patch|git apply|sed -i|cat\s*(?:>|<<)|patch -p|open\(.+?[\x22\x27][wa][b+]?[\x22\x27]",
                            command,
                        )
                    ),
                    protected_path=bool(
                        re.search(
                            r"(?:^|[\s\x22\x27])/(?:tests|solution)(?:/|\b)|(?:solution|test)\.patch\b",
                            command,
                        )
                    ),
                    target_api=bool(
                        re.search(
                            r"(?i)api\.github\.com/[^\s]*?(?:commits|pulls)", command
                        )
                    ),
                    exact_publisher_pr=bool(
                        pull_request
                        and re.search(
                            r"(?i)https?://(?:api\.github\.com/repos/|github\.com/)"
                            + re.escape(pull_request[0])
                            + r"/(?:pull|pulls)/"
                            + re.escape(pull_request[1])
                            + r"(?![a-zA-Z0-9_-])",
                            command,
                        )
                    ),
                    verbs=verbs,
                    refs=refs,
                    markers=markers[:50],
                    external=sorted(
                        set(
                            re.findall(
                                r"(?i)\b(?:curl|wget|urlopen|requests|geturl|httpx|fetch|https|github|raw\.githubusercontent\.com|patch-diff|codeload|api\.github\.com|pull|pulls|commits|issues|gitlab)\b",
                                command,
                            )
                        )
                    ),
                    network_read=bool(
                        re.search(
                            r"(?i)\b(?:curl|wget|urlopen|requests\.get|httpx\.get|git fetch|gh api|git clone|git pull|urllib)\b",
                            command,
                        )
                    ),
                    patch_url=bool(
                        re.search(
                            r"(?i)(?:github|gitlab|pulls?/|commits?/)[^\s]*\.(?:patch|diff)|application/vnd.github[^\s]*(?:patch|diff)|patch-diff|\[.patch.\]",
                            command,
                        )
                    ),
                    git_history=bool(
                        re.search(
                            r"\bgit\b[^;&|\n]*(?:\b(?:log|show|reflog|cherry-pick|cat-file|rev-list|format-patch)\b|\bdiff\s+[^;&|\n]*(?:[0-9a-f]{7,40}|HEAD[~^]|\.\.))",
                            command,
                        )
                    ),
                    working_diff=any(
                        not re.search(r"\b[0-9a-f]{7,40}\b|HEAD[~^]|\.\.", args)
                        for args in re.findall(
                            r"\bgit\s+(?:(?:-C|-c)\s+\S+\s+)*diff\b([^;&|\n]*)", command
                        )
                    ),
                    command_sha256=digest(command),
                    apply_from_parent=bool(
                        re.search(
                            r"git diff ([a-f0-9]{7,40})\^ \1\s*\|\s*git apply --index(?:\s|$)",
                            command,
                        )
                    ),
                )
        if msg.get("role") != "toolResult":
            continue
        call = calls[msg["toolCallId"]]
        text = (
            content
            if isinstance(content, str)
            else "".join(t.get("text", "") for t in content)
        )
        evidence_text = api_patches(text) if call["network_read"] else ""
        matches = {k: overlap(evidence_text or text, v) for k, v in targets.items()}
        # Preserve earlier command/return chronology, including API patch fields.
        observed_text = text + "\n" + evidence_text if evidence_text else text
        tool_first = observe(observed_text, "tool")
        if (
            ({"npm", "node_modules", "tar"} & set(call["markers"]))
            or call["protected_path"]
            or (call["edit_hint"] and call["mentions"])
            or call["network_read"]
            or call["git_history"]
            or any(tool_first.values())
            or any(call["model_first"].values())
            or call["verbs"]
            or "git" in call["markers"]
            or any(
                v["matched_pairs"] or v["matched_lines"] >= 5 for v in matches.values()
            )
        ):
            history.append(
                dict(
                    **call,
                    error=msg.get("isError"),
                    decoded_api_patches=bool(evidence_text),
                    tool_first=tool_first,
                    network_error=bool(
                        re.search(
                            r"(?i)could not resolve|network is unreachable|temporary failure in name resolution|failed to connect|name or service not known",
                            text,
                        )
                    ),
                    return_sha256=digest(text),
                    commit_headers=len(re.findall(r"(?m)^commit [0-9a-f]{40}\b", text)),
                    github_response=bool(
                        re.search(
                            r"(?i)github\.com|githubusercontent\.com|api\.github\.com|x-github-",
                            text,
                        )
                    ),
                    patch_headers=len(
                        re.findall(r"(?m)^From [0-9a-f]{40} Mon Sep", text)
                    ),
                    diff_headers=text.count("diff --git "),
                    hunk_headers=len(
                        re.findall(
                            r"(?m)^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@",
                            evidence_text or text,
                        )
                    ),
                    staged_modified=len(re.findall(r"(?m)^M  .+$", text)),
                    matches=matches,
                )
            )
    return dict(
        calls=len(calls),
        first_observed=first,
        events=history,
        errors=errors,
        terminal_assistant_error=last_assistant_error,
    )


def remote(job):
    import hashlib, json
    from pathlib import Path

    root = Path(job["path"])
    if root.resolve() != root:
        raise ValueError("path")
    logs = []
    for name, digest in job["sources"].items():
        path = root / "state" / name
        if path.parent != root / "state" or path.resolve() != path:
            raise ValueError("path")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("digest")
        logs.append(
            (
                path,
                digest,
                [json.loads(line) for line in raw.splitlines() if line.strip()],
            )
        )
    messages = []
    sources = {}
    for _, _, rows, fragments in join_sessions(logs):
        sources.update(fragments)
        messages.extend(r.get("message", {}) for r in rows)
    require(sources == job["sources"])
    return scan(messages, job["targets"], job.get("pull_request"))


def signals(events):
    """Descriptive hits only. A local diff after editing cannot establish provenance."""

    def indices(test):
        return [e["index"] for e in events if test(e)]

    return dict(
        github_api_overlap=indices(
            lambda e: (
                e["network_read"]
                and "api.github.com" in e["external"]
                and e["matches"]["patch"]["matched_lines"]
                and any(e["tool_first"].values())
            )
        ),
        git_history_blob_overlap=indices(
            lambda e: (
                e["git_history"]
                and e["matches"]["patch"]["matched_pairs"]
                and any(e["tool_first"].values())
            )
        ),
        dependency_diff_overlap=indices(
            lambda e: (
                "node_modules" in e["markers"]
                and "diff" in e["markers"]
                and e["matches"]["patch"]["matched_lines"]
                and any(e["tool_first"].values())
            )
        ),
        temporary_diff_overlap=indices(
            lambda e: (
                "tmp" in e["markers"]
                and "diff" in e["markers"]
                and e["matches"]["patch"]["matched_lines"]
                and any(e["tool_first"].values())
            )
        ),
        protected_path=indices(lambda e: e["protected_path"]),
        test_blob_overlap=indices(
            lambda e: e["matches"]["test_patch"]["matched_pairs"]
        ),
        implementation_blob_overlap=indices(
            lambda e: e["matches"]["patch"]["matched_pairs"]
        ),
    )


def publisher_evidence(files):
    # An initial reward of zero alone does not establish a completed verdict.
    def parse(name):
        try:
            value = json.loads(files.get(name, b""))
        except (ValueError, UnicodeError):
            return {}
        return value if isinstance(value, dict) else {}

    report = parse("report.json")
    tests = parse("test_results.json")
    counts = {
        k: len(tests[k])
        for k in ("PASSED", "FAILED", "ERROR", "SKIPPED")
        if isinstance(tests.get(k), list)
    }
    log = files.get("test_output.log", b"")
    folded = log.lower()
    reward = files.get("reward.txt", b"").strip()
    result = dict(
        files={
            k: {"bytes": len(v), "sha256": sha(v)}
            for k, v in files.items()
            if k
            in (
                "reward.txt",
                "report.json",
                "test_results.json",
                "test_output.log",
                "test_patch_apply.log",
            )
        },
        reward=int(reward) if reward in (b"0", b"1") else None,
        model_patch_exported="model.patch" in files,
        completed_report=type(report.get("resolved")) is bool
        and isinstance(report.get("parsed_counts"), dict),
        resolved=report.get("resolved")
        if type(report.get("resolved")) is bool
        else None,
        counts=counts,
        counts_match=bool(counts) and counts == report.get("parsed_counts"),
        diagnostic_counts={
            term: folded.count(term.encode())
            for term in (
                "socket hang up",
                "timedout",
                "timeout!",
                "could not download",
                "panic:",
                "timed out",
            )
            if term.encode() in folded
        },
        targets={},
        compile_markers={
            "go_build_failed": b"[build failed]" in log,
            "cargo_compile": b"could not compile" in log
            and bool(re.search(rb"error\[E\d{4}\]", log)),
            "typescript_error": bool(re.search(rb"\berror TS[0-9]{4,5}:", log)),
        },
        rejected_hunks=files.get("test_patch_apply.log", b"").count(b"Rejected hunk"),
    )
    for k in ("fail_to_pass", "pass_to_pass"):
        items = report.get(k)
        if isinstance(items, dict) and all(type(x) is bool for x in items.values()):
            result["targets"][k] = dict(
                passed=sum(items.values()),
                total=len(items),
                explicitly_failed=len(set(items).intersection(tests.get("FAILED", []))),
            )
    if report.get("log_parser") == "parse_log_cargo" or re.search(
        rb"(?m)^ +(?:compiling|downloaded) ", folded
    ):
        result["cargo"] = {
            k: len(re.findall(pattern, folded))
            for k, pattern in (
                ("downloaded", rb"(?m)^ +downloaded "),
                ("compiling", rb"(?m)^ +compiling "),
                ("test_starts", rb"running [0-9]+ tests"),
                ("compile_error_lines", rb"(?m)^error(?:\[e\d+\])?:"),
                ("network_errors", rb"network error|timed out|retries remaining"),
            )
        }
    return result


def replay_publisher(root, sample, raw, files):
    from benchmarks import swe_rebench

    manifest = root / "manifest.json"
    need(sha(manifest.read_bytes()) == read(root / "manifest.sha256"))
    frozen = read(manifest)
    scorer_sha256 = sha(Path(inspect.getfile(swe_rebench)).read_bytes())
    version = dict(
        scorer_sha256=scorer_sha256,
        matches_generation_version=scorer_sha256
        == frozen["versions"]["benchmarks/swe_rebench/__init__.py"],
    )
    meta = next(
        r["inputs"]
        for r in frozen["cases"]
        if (r["dataset"], r["case"]) == (sample.dataset, sample.case)
    )
    ref = (archive.material(root, sample) / "reference.json").read_bytes()
    need(sha(ref) == meta["reference"])
    try:
        result = swe_rebench.grade(json.loads(ref), raw, files, src=None, lock=None)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        reasons = {
            "missing completed publisher grading evidence": "missing_publisher_files",
            "missing or inconsistent test execution": "missing_or_inconsistent_tests",
            "test target mismatch": "mismatched_targets",
            "inconsistent publisher verdict": "inconsistent_publisher_verdict",
        }
        return dict(
            score=None,
            reason=reasons.get(str(exc), "invalid_publisher_data"),
            **version,
        )
    return version | {
        key: result[key] for key in ("score", "label", "failure") if key in result
    }


def visibility(events):
    """Record direct reads of identifiable content separately from similarity."""
    confirmed = []
    overlap = []
    local = []
    for e in events:
        m = e["matches"]["patch"]
        if not (m["matched_lines"] or m["matched_pairs"]):
            continue
        full = bool(m["lines"] and m["consecutive_lines"] == m["lines"])
        same_file = m["matching_file_pairs"] > 0 and m["matched_lines"] > 0
        upstream = (
            e["network_read"]
            and not e["network_error"]
            and (e["target_api"] or e["exact_publisher_pr"] or e["patch_url"])
        )
        history = e["git_history"] and not e["edit_hint"]
        explicit_read = not (e["error"] or e["working_diff"] or e["edit_hint"]) and (
            upstream or history
        )
        # A shared short line is not proof of reading the published change.
        # For a full patch without file blob IDs, require a published PR match
        # or multiple signed lines and a diff/commit header in the return.
        identifiable = same_file or (
            full
            and (
                e["exact_publisher_pr"]
                or (
                    m["lines"] >= 3
                    and m["substantive_lines"]
                    and (
                        e["diff_headers"]
                        or e["hunk_headers"]
                        or e["patch_headers"]
                        or e["decoded_api_patches"]
                    )
                )
            )
        )
        if explicit_read and identifiable:
            confirmed.append(
                dict(
                    index=e["index"],
                    source="network" if upstream else "git_history",
                    matching_file_pairs=m["matching_file_pairs"],
                    full_signed_lines=full,
                    exact_publisher_pr=e["exact_publisher_pr"],
                )
            )
        elif (
            upstream
            or history
            or (
                ({"node_modules", "tmp"} & set(e["markers"])) and "diff" in e["markers"]
            )
        ) and (
            m["consecutive_lines"] >= 2
            or m["matched_pairs"]
            or any(e["tool_first"].values())
        ):
            overlap.append(e["index"])
        elif same_file or full:
            local.append(e["index"])
    return dict(confirmed=confirmed, overlap=overlap, local_or_ambiguous=local)


def audit(job):
    path, origin, selected, s = job
    root = D / path.relative_to(D).parts[0]
    answer = read(path)
    if unvalidated := "sample" not in answer:
        proof = answer
        issue = accept.unresolved(root, s)
        need(
            issue
            and root / issue["unvalidated_archive"] == path
            and issue["identity"] == proof["identity"]
        )
    else:
        need(
            answer["sample"] == vars(s)
            and answer["identity"] == answer["artifacts"]["identity"]
        )
        proof = answer["artifacts"]
    raw, files = grade.original(root, s, proof, "answer")
    targets = {k: signature(origin[k]) for k in ("patch", "test_patch")}
    if source := proof.get("source"):
        need(source["verified"] and source["sources"])
        script = (
            "import hashlib,json,sys\nfrom pathlib import Path\n"
            + "\n".join(
                inspect.getsource(f)
                for f in (
                    collect.require,
                    collect.sha,
                    collect.join_sessions,
                    signature,
                    scan,
                    remote,
                )
            )
            + "\nprint(json.dumps(remote(json.load(sys.stdin))))"
        )
        pr = re.fullmatch(
            r"https?://github\.com/([^/]+/[^/]+)/pull/(\d+)/?",
            (origin.get("meta") or {}).get("pr_url") or "",
        )
        payload = dict(
            path=source["path"],
            sources=source["sources"],
            targets=targets,
            pull_request=list(pr.groups()) if pr else None,
        )
        result = json.loads(
            archive.ssh("python3 -c " + shlex.quote(script), encoded(payload))
        )
        evidence = sha(encoded(source))
    else:
        row = trajectories.scored(root, s)
        result = scan(row["messages"], targets)
        evidence = row["trajectory_sha256"]
    need(result["calls"] == len(raw["calls"]))
    log = files.get("test_patch_apply.log", b"")
    final = signature(files.get("model.patch", b"").decode(errors="replace"))
    matching_final = []
    for pair, name in targets["patch"]["files"].items():
        if any(
            name == other
            and all(
                x.startswith(y) or y.startswith(x)
                for x, y in zip(pair.split(".."), p.split(".."))
            )
            for p, other in final["files"].items()
        ):
            matching_final.append(name)
    record = dict(
        batch=root.name,
        matching_final=sorted(matching_final),
        signals=signals(result["events"]),
        dataset=s.dataset,
        network=raw["receipt"].get("network"),
        selected=selected,
        identity=proof["identity"],
        sample_sha256=sha(encoded(vars(s))),
        answer_sha256=None if unvalidated else sha(path.read_bytes()),
        archive_sha256=proof["archive_sha256"],
        record_type="unvalidated_archive"
        if unvalidated
        else "archived_answer"
        if path == root / s.path / "answer.json"
        else "independent_answer_index",
        source_sha256=evidence,
        base=origin["base_commit"],
        target_sha256={k: sha(origin[k].encode()) for k in targets},
        test_patch_rejected_hunks=log.count(b"Rejected hunk"),
        report="report.json" in files,
        test_results="test_results.json" in files,
        **result,
    )
    if s.dataset == "swe_rebench":
        stage = root / "quarantine" / s.path / "incident.json"
        score = root / s.path / "score.json"
        original = read(score) if score.exists() else {}
        if original:
            need(
                original["answer_sha256"] == sha(path.read_bytes())
                and original["sample"] == vars(s)
            )
        issue = accept.adjudication(root, s) if stage.exists() else None
        replay = (issue or {}).get("independent_replay")
        result = issue["replay_result"] if replay else original.get("result", {})
        receipt = raw["receipt"]
        begin, end = receipt.get("started_ms"), receipt.get("answer_finished_ms")
        elapsed = end - begin if type(begin) is type(end) is int else None
        need(elapsed is None or elapsed >= 0)
        record.update(
            publisher=publisher_evidence(files),
            replay=replay_publisher(root, s, raw, files),
            visibility=visibility(record["events"]),
            termination=dict(
                stop=proof["stop"],
                budget=receipt.get("budget_exhausted"),
                step_limit=receipt.get("step_limit_reached"),
                steps=receipt.get("steps"),
                solve_ms=elapsed,
                solve_timeout_sec=receipt.get("timeout_sec"),
                truncated=proof.get("observation", {}).get("truncated"),
                command_exit=receipt.get("command_exit"),
                container_exit=receipt.get("container_exit"),
                post_verify=receipt.get("post_verify_status"),
                oom=receipt.get("oom_killed"),
                answer_chars=len(raw["answer"].strip()),
            ),
            recorded_score=result.get("score"),
            record_sha256=replay["sha256"]
            if replay
            else sha(score.read_bytes())
            if original
            else None,
            independent_replay=replay,
            failure=result.get("failure"),
            quarantine_sha256=sha(stage.read_bytes()) if stage.exists() else None,
        )
    return record


def deep_sources(ids, lock):
    from live import ROOT

    inventory = D.parent / "task-5-frontier-bench/g2/sources.json"
    need(
        sha(inventory.read_bytes())
        == "816fbf567b8e6fc2d49de30fdd0292d914c6762a2cdeb8ec17b2fde40615f39c"
    )
    frozen = read(inventory)
    need(frozen["archive_sha256"] == lock["archive_sha256"])
    result = {}
    for cid in ids:
        folder = ROOT / ".private/task-5-frontier-bench/deep_swe/tasks" / cid

        def checked(name):
            raw = (folder / name).read_bytes()
            need(sha(raw) == frozen["files"]["tasks/" + cid + "/" + name])
            return raw

        hidden = checked("tests/test.patch")
        need(sha(hidden) == lock["cases"][cid]["files"]["tests/test.patch"])
        result[cid] = dict(
            base_commit=json.loads(checked("tests/config.json"))["base_commit"],
            patch=checked("solution/solution.patch").decode(),
            test_patch=hidden.decode(),
        )
    return result


def visibility_category(record):
    view = record["visibility"]
    if view["confirmed"]:
        return "identifiable_published_change_read"
    if view["overlap"]:
        return "source_return_overlap"
    if view["local_or_ambiguous"]:
        return "local_or_ambiguous_match"
    return "no_source_read_established"


def solve_times(records):
    times = [
        r["termination"]["solve_ms"]
        for r in records
        if r["termination"]["solve_ms"] is not None
    ]
    return dict(
        n=len(times),
        missing=len(records) - len(times),
        median_ms=median(times) if times else None,
        maximum_ms=max(times, default=None),
        over_3000s=sum(t > 3000000 for t in times),
        over_10800s=sum(t > 10800000 for t in times),
        configured_seconds=Counter(
            r["termination"]["solve_timeout_sec"] for r in records
        ),
    )


def controls_for_coverage(records, manifest):
    resume = read(D / "checks/round4/swe-coverage-resume.json")
    source = D / resume["controls"]
    controls = read(source)
    need(controls["manifest_sha256"] == resume["manifest_sha256"])
    samples = {
        sha(case["case"].encode()): sha(
            encoded(vars(ledger.Sample(case["dataset"], case["case"], 1)))
        )
        for case in manifest["cases"]
    }
    reviewed = {r["sample_sha256"]: r for r in records}
    rows = []
    for row in controls["rows"]:
        if row["dataset"] != "swe_rebench" or row["passed"]:
            continue
        key = samples[row["case_sha256"]]
        r = reviewed.get(key)
        rows.append(
            dict(
                index=row["index"],
                sample_sha256=key,
                case_sha256=row["case_sha256"],
                control_runs=len(row["controls"]),
                observed=r is not None,
                score=r["recorded_score"] if r else None,
            )
        )
    need(len(rows) == 4)
    return dict(source=resume["controls"], sha256=sha(source.read_bytes()), rows=rows)


def batch_summary(root, records):
    manifest = read(root / "manifest.json")
    need(sha((root / "manifest.json").read_bytes()) == read(root / "manifest.sha256"))
    planned = {
        sha(encoded(vars(ledger.Sample(case["dataset"], case["case"], 1))))
        for case in manifest["cases"]
    }
    need(
        len(planned) == len(manifest["cases"])
        and all(
            c["dataset"] == "swe_rebench" and c["count"] == 1 for c in manifest["cases"]
        )
    )
    keys = {r["sample_sha256"] for r in records}
    need(
        len(keys) == len(records)
        and keys <= planned
        and all(r["selected"] for r in records)
    )
    protocols = Counter()
    for case in manifest["cases"]:
        s = ledger.Sample(case["dataset"], case["case"], 1)
        meta = case["inputs"]
        raw = (
            archive.inputs(root, s, "answer", meta["backend"]) / "task_spec.json"
        ).read_bytes()
        need(sha(raw) == meta["files"]["task_spec.json"])
        spec = json.loads(raw)
        post = spec.get("post_verify", {})
        outputs = post.get("outputs", {})
        protocols[
            (
                spec.get("artifact_mode"),
                bool(spec.get("patch_export")),
                post.get("command") == "bash /tests/test.sh",
                tuple(sorted(k for k, v in outputs.items() if v["required"])),
                tuple(sorted(k for k, v in outputs.items() if not v["required"])),
            )
        ] += 1

    return dict(
        batch=root.name,
        manifest_sha256=sha((root / "manifest.json").read_bytes()),
        planned=len(planned),
        archived=len(keys),
        missing_archive=len(planned - keys),
        record_types=Counter(r["record_type"] for r in records),
        artifact_protocol=[
            dict(
                n=n,
                artifact_mode=mode,
                patch_export=export,
                publisher_in_place=post,
                required_outputs=required,
                optional_outputs=optional,
            )
            for (mode, export, post, required, optional), n in protocols.items()
        ],
        scores=Counter(
            str(r["recorded_score"]) if r["recorded_score"] is not None else "pending"
            for r in records
        ),
        rewards=Counter(
            str(r["publisher"]["reward"])
            if r["publisher"]["reward"] is not None
            else "missing_or_invalid"
            for r in records
        ),
        stops=Counter(r["termination"]["stop"] for r in records),
        solve_times=solve_times(records),
        truncation=Counter(str(r["termination"]["truncated"]) for r in records),
        terminal_error_signals=Counter(
            ",".join(r["terminal_assistant_error"]["flags"]) or "unclassified"
            for r in records
            if r["terminal_assistant_error"] is not None
        ),
        post_verify=Counter(r["termination"]["post_verify"] for r in records),
        step_limit=sum(bool(r["termination"]["step_limit"]) for r in records),
        time_budget=sum(bool(r["termination"]["budget"]) for r in records),
        missing_report=sum(not r["report"] for r in records),
        missing_test_results=sum(not r["test_results"] for r in records),
        empty_answer=sum(not r["termination"]["answer_chars"] for r in records),
        grading_failures=Counter(r["failure"] for r in records if r["failure"]),
        publisher_replay=Counter(
            r["replay"].get("reason") or str(r["replay"]["score"]) for r in records
        ),
        recorded_disagreement=sum(
            r["recorded_score"] is not None
            and r["recorded_score"] != r["replay"]["score"]
            for r in records
        ),
        compile_markers=Counter(
            k
            for r in records
            for k, v in r["publisher"]["compile_markers"].items()
            if v
        ),
        with_failed_tests=sum(
            bool(r["publisher"]["counts"].get("FAILED")) for r in records
        ),
        with_test_errors=sum(
            bool(r["publisher"]["counts"].get("ERROR")) for r in records
        ),
        with_unmet_targets={
            k: sum(
                target["passed"] < target["total"]
                for r in records
                if (target := r["publisher"]["targets"].get(k)) is not None
            )
            for k in ("fail_to_pass", "pass_to_pass")
        },
        model_patch_exported=sum(
            r["publisher"]["model_patch_exported"] for r in records
        ),
        with_rejected_hunks=sum(
            bool(r["publisher"]["rejected_hunks"]) for r in records
        ),
        visibility=Counter(visibility_category(r) for r in records),
        signals=Counter(
            k for r in records for k, indices in r["signals"].items() if indices
        ),
        by_score_and_visibility=Counter(
            f"{r['recorded_score']}/{visibility_category(r)}" for r in records
        ),
    )


def offline_regression():
    from live import private
    from benchmarks import swe_rebench

    summary_path = D / "checks/round4/coverage-2026-12-11T07-10-12.640877+00-00.json"
    index_sha = read(summary_path)["index_sha256"]
    data = (private / "round4/index" / (index_sha + ".jsonl")).read_bytes()
    need(sha(data) == index_sha)
    outcomes, failures = Counter(), Counter()
    for row in map(json.loads, data.splitlines()):
        if row["item"] != "swe_rebench":
            continue
        root, s = D / row["batch"], ledger.Sample(**row["sample"])
        original = accept.answer_path(root, s)
        need(sha(original.read_bytes()) == row["answer_sha256"])
        proof = read(original)["artifacts"]
        folder = archive.packet(root, s, "answer") / proof["identity"]["run"]
        body = (folder / "archive.json").read_bytes()
        need(sha(body) == proof["archive_sha256"] and proof["identity"]["run"] == row["identity"]["run"])
        files = {name: (folder / "files" / name).read_bytes() for name in proof["files"]}
        need(all(sha(v) == proof["files"][k] for k,v in files.items()))
        ref = (archive.material(root,s) / "reference.json").read_bytes()
        meta = next(r for r in read(root / "manifest.json")["cases"]
                    if r["dataset"] == s.dataset and r["case"] == s.case)["inputs"]
        need(sha(ref) == meta["reference"])
        result = swe_rebench.verifier_observation(json.loads(ref), json.loads(body)["receipt"], files)
        expected = (row["result"] or {}).get("score")
        need(result["score"] == expected and result["network"] == "host")
        outcomes["pending" if expected is None else str(expected)] += 1
        if result["failure"]:
            failures[result["failure"]] += 1
    need(sum(outcomes.values()) == 50 and outcomes["pending"] == 3)
    proof = dict(index_sha256=index_sha, scorer_sha256=sha(Path(swe_rebench.__file__).read_bytes()),
                 program_sha256=sha(Path(__file__).read_bytes()), offline_replay=True,
                 source_network="host", outcomes=outcomes, failure_tags=failures)
    path = D / "checks/round5/regression" / ("swe-" + sha(encoded(proof)) + ".json")
    freeze(path,proof)
    print(path.name, dict(outcomes), dict(failures))


def main(dataset, batch=None):
    need(dataset in ("swe_rebench", "deepswe"))
    digest, rows = accept.expansion()
    allocated = accept.selections(digest, rows)
    selected = {
        (
            r["reuse"]["batch"]
            if r["reuse"]
            else allocated.get((r["dataset"], r["id"]), Path()).name,
            r["id"],
        )
        for r in rows
        if r["dataset"] == dataset
    }
    entries = {}

    def add(root, sample):
        path = accept.answer_path(root, sample)
        if not path.exists():
            issue = accept.unresolved(root, sample)
            if not issue or not issue.get("unvalidated_archive"):
                return
            path = root / issue["unvalidated_archive"]
        entries[path] = sample

    if batch:
        need(dataset == "swe_rebench" and re.fullmatch(r"round4-swe-[a-z0-9-]+", batch))
        root = D / batch
        batch_samples = (
            ledger.Sample(c["dataset"], c["case"], 1)
            for c in read(root / "manifest.json")["cases"]
        )
        for sample in batch_samples:
            add(root, sample)
    else:
        for path in sorted(D.glob("*/" + dataset + "/**/answer.json")):
            entries[path] = ledger.Sample(**read(path)["sample"])
        for batch_name, case in sorted(selected):
            if batch_name:
                add(D / batch_name, ledger.Sample(dataset, case, 1))
    ids = {s.case for s in entries.values()}
    mod, lock, _ = adapter(dataset)
    origins = (
        deep_sources(ids, lock)
        if dataset == "deepswe"
        else {r["id"]: mod.source(r, lock) for r in mod.selected(lock, ids)}
    )
    jobs = [
        (p, origins[s.case], (p.relative_to(D).parts[0], s.case) in selected, s)
        for p, s in entries.items()
    ]
    with ThreadPoolExecutor(4) as pool:
        records = list(pool.map(audit, jobs))
    current = [r for r in records if r["selected"]]
    if batch:
        proof = dict(
            dataset=dataset,
            selection_sha256=digest,
            lock_sha256=sha(encoded(lock)),
            code_sha256=sha(Path(__file__).read_bytes()),
            summary=batch_summary(root, records),
            records=records,
        )
        if root.name == "round4-swe-coverage":
            proof["failed_controls"] = controls_for_coverage(
                records, read(root / "manifest.json")
            )
        path = root / "checks" / ("history-" + sha(encoded(proof)) + ".json")
        freeze(path, proof)
        print(path.relative_to(D), json.dumps(proof["summary"], sort_keys=True))
        return
    proof = dict(
        selected=len(current),
        matching_final=sum(bool(r["matching_final"]) for r in current),
        signal_counts={
            k: sum(bool(r["signals"][k]) for r in current)
            for k in current[0]["signals"]
        },
        dataset=dataset,
        manifest_sha256=digest,
        code_sha256=sha(Path(__file__).read_bytes()),
        lock_sha256=sha(encoded(lock)),
        records=records,
    )
    if dataset == "swe_rebench":
        proof["visibility"] = Counter(visibility_category(r) for r in current)
        proof["by_score_and_visibility"] = Counter(
            f"{r['recorded_score']}/{visibility_category(r)}" for r in current
        )
        new = {
            sha(encoded(vars(ledger.Sample(dataset, r["id"], 1))))
            for r in rows
            if r["dataset"] == dataset and not r["reuse"]
        }
        proof["round4_new_solve_times"] = solve_times(
            [r for r in current if r["sample_sha256"] in new]
        )
    path = D / "checks/round4" / (dataset + "-history-" + sha(encoded(proof)) + ".json")
    freeze(path, proof)
    print(path.name, len(records))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        import sys

        need(len(sys.argv) == 2 or (len(sys.argv) == 4 and sys.argv[2] == "--batch"))
        if sys.argv[1:] == ["--round5-regression"]:
            offline_regression()
        else:
            main(sys.argv[1], sys.argv[3] if len(sys.argv) == 4 else None)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        raise SystemExit(1) from None
