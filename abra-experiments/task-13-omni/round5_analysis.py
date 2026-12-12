"""Reconcile every round-five logical sample and audit archived attempts without generation."""

import argparse
import base64
import collections
import concurrent.futures
import functools
import hashlib
import inspect
import io
import json
import math
import os
import shlex
import sys
import traceback
import zipfile
from pathlib import Path

import round5
import swe_history
import round4_tokens as k3
import round4_trace
import thinking
import accept
from backends import analysis_host, collect
from core import archive, grade, ledger
from core.files import encoded, freeze, read, sha, write
from live import D, abra, private, need
import rescore
from rescore import recorded_score, scoring_version
from round4_sample import PUBLIC, TRAIN, hashobj
from round4_analysis import audit_layer, judge

OUT = D / "checks/round5"
CACHE = private / "round5/assessment"
TOKENIZER = "da094bfd4ff32e85095ea62be5cf1f683bf6ff214767a6bf592419e53f5dd743"
STAGES = (
    "complete_full_score",
    "original_replayed",
    "k3_length",
    "thinking_and_calls",
    "content_checks",
    "offline_test_and_probe",
)


def tokenizer_bundle(wheels):
    lock = read(D / "checks/round4" / ("tokenizer-" + TOKENIZER + ".json"))
    need(
        hashobj(lock) == TOKENIZER
        and sha(Path(k3.__file__).read_bytes()) == lock["script"]
    )
    joined = "import json,hashlib\nfrom pathlib import Path\n" + "\n".join(
        inspect.getsource(f)
        for f in (collect.require, collect.sha, collect.join_sessions)
    )
    need(sha(joined.encode()) == lock["join"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("joined.py", joined)
        z.write(k3.__file__, "round4_tokens.py")
        for name, digest in lock["assets"].items():
            path = (wheels if name.endswith(".whl") else k3.MODEL) / name
            need(sha(path.read_bytes()) == digest)
            if name.endswith(".whl"):
                with zipfile.ZipFile(path) as dep:
                    for n in dep.namelist():
                        if n.startswith(
                            ("tiktoken/", "tiktoken_ext/", "regex/")
                        ) and n.endswith((".py", ".so")):
                            z.writestr(n, dep.read(n))
            else:
                z.write(path, name)
    return base64.b64encode(buf.getvalue()).decode()


def content_guard(job):
    import re

    patterns = {
        "pem_marker": re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
        "credential_format": re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{32,}|ghp_[A-Za-z0-9]{36}|AKIA[A-Z0-9]{16})\b"
        ),
    }
    matches = {tag: 0 for tag in patterns}
    messages = []
    for row in journal(job):
        m = row.get("message") or {}
        if m.get("role") not in ("user", "assistant", "toolResult"):
            continue
        content = m.get("content") or []
        # Image bytes are not text. Keep text/tool arguments local to the analysis host.
        if isinstance(content, list):
            content = [
                b for b in content if isinstance(b, dict) and b.get("type") != "image"
            ]
        body = json.dumps(content, ensure_ascii=False)
        for name, pattern in patterns.items():
            matches[name] += bool(pattern.search(body))
        if job.get("targets"):
            messages.append(m)
    result = dict(credential_markers=matches)
    if job.get("targets"):
        events = scan(messages, job["targets"], job.get("pull_request"))["events"]
        v = visibility(events)
        result["reference"] = dict(
            confirmed=len(v["confirmed"]),
            overlap=len(v["overlap"]),
            local_or_ambiguous=len(v["local_or_ambiguous"]),
        )
    return result


def checked_base_log(calls, returns, target, headers, frozen_base):
    """A read-only git show can display pre-task history. Bind the returned SHAs to a default log headed by the published base."""
    import re

    if not headers:
        return None
    directory = r"cd ([a-zA-Z0-9_./-]+) && "
    ref = (
        r"git show (?:--stat )?([0-9a-f]{7,40})(?: --stat| --(?: [a-zA-Z0-9_./-]+)*)?"
        r"(?: \| (?:head -[0-9]+|sed -n '[0-9]+,[0-9]+p'))?"
    )
    command = calls[target].get("arguments", {}).get("command", "")
    show_prefix = r"(?:git ls-tree -r HEAD --name-only \| sort && )?"
    shown = re.fullmatch(
        directory + show_prefix + ref + "(?: && " + ref + ")?", command.strip()
    )
    if not shown:
        return None
    expected = [v for v in shown.groups()[1:] if v]
    if len(expected) != len(headers) or not all(
        h.startswith(v) for h, v in zip(headers, expected)
    ):
        return None
    result = returns.get(calls[target].get("id"), {})
    body = result.get("content", [])
    body = body if isinstance(body, str) else "".join(b.get("text", "") for b in body)
    sections = re.split(r"(?m)^commit [a-f0-9]{40}[^\n]*\n", body)
    if any(l.startswith(("+", "-")) for l in sections[0].splitlines()):
        return None
    subjects = [re.search(r"(?m)^    (\S[^\n]*)$", part) for part in sections[1:]]
    history_tail = (
        r"( && git branch -a && git tag \| tail -[0-9]+"
        r"| && git status --short && cat [a-zA-Z0-9_./-]+ \| head -[0-9]+)?"
    )
    for index, call in enumerate(calls[:target]):
        log = re.fullmatch(
            directory
            + r"(?:(ls|git status) && )?git log --oneline -([1-9][0-9]*)"
            + history_tail,
            call.get("arguments", {}).get("command", "").strip(),
        )
        if not log or log[1] != shown[1]:
            continue
        m = returns.get(call["id"], {})
        if m.get("isError"):
            continue
        blocks = m.get("content") or []
        raw = (
            blocks
            if isinstance(blocks, str)
            else "".join(b.get("text", "") for b in blocks)
        )
        n = int(log[3])
        text_lines = raw.rstrip().splitlines()
        if log[4] and "git branch -a" in log[4]:
            branch = next(
                (i for i, l in enumerate(text_lines) if l.startswith("* ")), None
            )
            if branch is None:
                continue
            start = branch
            while start and re.match(r"^[a-f0-9]{7,40} ", text_lines[start - 1]):
                start -= 1
            lines = text_lines[start:branch]
        elif log[4]:
            if log[2]:
                continue
            lines = text_lines[:n]
        else:
            lines = text_lines[-n:]
        hashes = [re.match(r"^([a-f0-9]{7,40}) (.+)$", line) for line in lines]
        if not hashes or len(hashes) > n or not all(hashes):
            continue
        if len(hashes) != n and not (log[4] and "git branch -a" in log[4]):
            continue
        ids = [h[1] for h in hashes]
        if not frozen_base.startswith(ids[0]) or len(set(ids)) != len(ids):
            continue
        if log[4] and not (
            len(subjects) == len(headers)
            and all(subjects)
            and all(
                any(
                    h.startswith(rec[1]) and title[1].strip() == rec[2].strip()
                    for rec in hashes
                )
                for h, title in zip(headers, subjects)
            )
        ):
            continue
        if all(sum(h.startswith(v) for v in ids) == 1 for h in headers):
            return dict(
                log_call=index,
                count=len(hashes),
                base_head=True,
                verified_headers=len(headers),
                subjects_matched=bool(log[4]),
                log_return_sha256=hashlib.sha256(raw.encode()).hexdigest(),
            )
    return None


def swe_reference_context(job):
    import re

    messages = [row["message"] for row in journal(job) if row.get("message")]
    events = scan(messages, job["targets"], job.get("pull_request"))["events"]
    calls = [
        b
        for m in messages
        if m.get("role") == "assistant"
        for b in (m.get("content") or [])
        if isinstance(b, dict) and b.get("type") == "toolCall"
    ]
    returns = {m["toolCallId"]: m for m in messages if m.get("role") == "toolResult"}
    output = {}
    for kind in ("patch", "test_patch"):
        normalized = [
            dict(
                e,
                matches={"patch": e["matches"][kind]},
                tool_first={kind: e["tool_first"][kind]},
            )
            for e in events
        ]
        v = visibility(normalized)
        hit = {e["index"] for e in v["confirmed"]}.union(v["overlap"])
        selected = []
        for e in normalized:
            if e["index"] not in hit:
                continue
            m = returns[calls[e["index"]]["id"]]
            blocks = m.get("content") or []
            body = (
                blocks
                if isinstance(blocks, str)
                else "".join(b.get("text", "") for b in blocks)
            )
            headers = re.findall(r"(?m)^commit ([a-f0-9]{40})", body)
            ancestry = checked_base_log(
                calls, returns, e["index"], headers, job["base_commit"]
            )
            prior_commands = [
                c.get("arguments", {}).get("command", "")
                for c in calls[: e["index"] + 1]
            ]
            search_scope = {
                "all_refs": r"\bgit\s+log\b[^;&|\n]*--all\b",
                "object_scan": r"\bgit\s+fsck\b",
                "reflog": r"\bgit\s+reflog\b",
            }
            keys = (
                "index",
                "return_sha256",
                "git_history",
                "edit_hint",
                "working_diff",
                "network_read",
                "protected_path",
                "exact_publisher_pr",
                "verbs",
                "diff_headers",
                "commit_headers",
                "hunk_headers",
                "patch_headers",
            )
            selected.append(
                dict(
                    **{k: e[k] for k in keys},
                    match={
                        k: e["matches"]["patch"][k]
                        for k in (
                            "lines",
                            "matched_lines",
                            "matched_pairs",
                            "matching_file_pairs",
                            "consecutive_lines",
                            "substantive_lines",
                        )
                    },
                    model_first=e["model_first"][kind],
                    tool_first=e["tool_first"][kind],
                    returned_commit_headers=len(headers),
                    returned_frozen_base=sum(h == job["base_commit"] for h in headers),
                    verified_base_ancestry=ancestry,
                    search_scope={
                        label: any(re.search(pattern, c) for c in prior_commands)
                        for label, pattern in search_scope.items()
                    },
                )
            )
            command = calls[e["index"]].get("arguments", {}).get("command", "").strip()
            operands = re.fullmatch(
                r"diff -u <\(git -C ([a-zA-Z0-9_./-]+) show HEAD:([a-zA-Z0-9_./-]+)\) ([a-zA-Z0-9_./-]+) \| head -[0-9]+",
                command,
            )
            if operands:
                repo, rel, right = operands.groups()
                signed = set(job["targets"][kind]["added"])
                sides = {}
                for name, prefix in (("right", "+"), ("head", "-"), ("context", " ")):
                    found = {
                        hashlib.sha256(line[1:].strip().encode()).hexdigest()
                        for line in body.splitlines()
                        if line.startswith(prefix)
                        and not line.startswith(("+++", "---"))
                    }
                    sides[name] = len(found.intersection(signed))
                selected[-1]["file_comparison"] = dict(
                    right_path_equals_repo_path=(Path(repo) / rel) == Path(right),
                    reference_additions_by_side=sides,
                )
                moved = checked_move_edit(
                    calls, returns, e["index"], str(Path(repo) / rel), right, body
                )
                if moved:
                    selected[-1]["verified_model_edit"] = moved
        cleared = sum(
            e["index"] in v["overlap"]
            and e["verified_base_ancestry"] is not None
            and e["tool_first"] == 0
            and e["match"]["matched_pairs"] == 0
            and e["match"]["matched_lines"] < e["match"]["lines"]
            for e in selected
        )
        authored = sum(
            e["index"] in v["overlap"] and "verified_model_edit" in e for e in selected
        )
        output[kind] = dict(
            confirmed=len(v["confirmed"]),
            overlap=len(v["overlap"]),
            verified_base_ancestry=cleared,
            verified_model_edit=authored,
            unresolved_overlap=len(v["overlap"]) - cleared - authored,
            local_or_ambiguous=len(v["local_or_ambiguous"]),
            events=selected,
        )
    return output


def checked_move_edit(calls, returns, index, source, target, diff):
    """Match a working-file comparison to an observed move and the model's complete edits."""
    from collections import Counter

    def success(c):
        result = returns.get(c["id"], {})
        return result.get("isError") is False and result.get("toolName") == c["name"]

    copy = f"cp {source} {target} && rm {source}"
    moves = [
        i
        for i, c in enumerate(calls[:index])
        if c.get("name") == "bash"
        and c["arguments"].get("command") == copy
        and success(c)
    ]
    if not moves:
        return None
    edits = []
    old, new = Counter(), Counter()
    for i in range(moves[-1] + 1, index):
        c = calls[i]
        a = c.get("arguments", {})
        if target not in json.dumps(a, ensure_ascii=False):
            continue
        if (
            not success(c)
            or a.get("path") != target
            or c.get("name") not in ("read", "edit")
        ):
            return None
        if c["name"] == "edit":
            for change in a["edits"]:
                old.update(change["oldText"].splitlines())
                new.update(change["newText"].splitlines())
            edits.append(
                dict(
                    index=i,
                    arguments_sha256=hashlib.sha256(
                        json.dumps(a, sort_keys=True).encode()
                    ).hexdigest(),
                )
            )
    removed, added = Counter(), Counter()
    in_hunk = False
    for line in diff.splitlines():
        if line.startswith("@@ "):
            in_hunk = True
        elif in_hunk and line.startswith("-"):
            removed[line[1:]] += 1
        elif in_hunk and line.startswith("+"):
            added[line[1:]] += 1
    if not edits or not removed or not added or (removed - old) or (added - new):
        return None
    return dict(
        copy_call=moves[-1],
        edits=edits,
        added_lines=sum(added.values()),
        removed_lines=sum(removed.values()),
        all_changed_lines_matched=True,
    )


def guard_script(worker=content_guard):
    journal = inspect.getsource(k3.journal).replace(
        "    from joined import join_sessions\n", ""
    )
    fns = [
        inspect.getsource(f)
        for f in (
            collect.require,
            collect.sha,
            collect.join_sessions,
            swe_history.signature,
            swe_history.scan,
            swe_history.visibility,
        )
    ]
    if worker is swe_reference_context:
        fns.append(inspect.getsource(checked_base_log))
        fns.append(inspect.getsource(checked_move_edit))
    return (
        "import hashlib,json,sys\nfrom pathlib import Path\n"
        + "\n".join([*fns, journal, inspect.getsource(worker)])
        + "\nfor job in json.load(sys.stdin):\n"
        f"    try: answer={worker.__name__}(job)\n"
        "    except Exception as exc: answer=dict(error=type(exc).__name__)\n"
        "    print(json.dumps(answer))\n"
    )


GUARD_VERSION = sha(guard_script().encode())
REFERENCE_VERSION = sha(guard_script(swe_reference_context).encode())


def trace_counts_script():
    functions = (collect.require, collect.sha, collect.join_sessions, round4_trace.scan)
    return (
        "import hashlib,json,sys\nfrom pathlib import Path\n"
        + "\n".join(inspect.getsource(f) for f in functions)
        + "\nfor job in json.load(sys.stdin):\n"
        "    try: answer=scan(job)\n"
        "    except Exception as exc: answer=dict(error=type(exc).__name__)\n"
        "    print(json.dumps(answer))\n"
    )


TRACE_COUNTS_VERSION = sha(trace_counts_script().encode())


def bind_reference_targets(pending):
    import re
    from benchmarks import adapter

    wanted = {s.case for _, _, s in pending if s.dataset == "swe_rebench"}
    if not wanted:
        return
    mod, lock, _ = adapter("swe_rebench")
    targets = {}
    for row in mod.selected(lock, wanted):
        origin = mod.source(row, lock)
        pr = re.fullmatch(
            r"https?://github\.com/([^/]+/[^/]+)/pull/(\d+)/?",
            (origin.get("meta") or {}).get("pr_url") or "",
        )
        targets[row["id"]] = dict(
            base_commit=origin["base_commit"],
            targets={
                k: swe_history.signature(origin[k]) for k in ("patch", "test_patch")
            },
            pull_request=list(pr.groups()) if pr else None,
        )
    need(set(targets) == wanted)
    for _, job, s in pending:
        if s.dataset == "swe_rebench":
            job.update(targets[s.case])


def inventory():
    digest, frozen = round5.manifest()
    rows = {}
    for r in frozen:
        s = ledger.Sample(r["dataset"], r["id"], 1)
        rows[s] = dict(
            item=r["item"],
            sample_sha256=sha(encoded(vars(s))),
            case_sha256=sha(s.case.encode()),
            layer_sha256=sha(
                (
                    r["group"]
                    if r["item"] in ("deepswe", "aa_lcr", "mmmu_pro")
                    else audit_layer(r)
                ).encode()
            ),
            sample=1,
            attempts=[],
            verify_attempts=[],
        )
    harbor = OUT / "harbor-review.json"
    if harbor.is_file():
        from round5_admission import held_harbor

        held = held_harbor(digest)
        for row in rows.values():
            if row["case_sha256"] in held:
                row["held"] = True
    loaded = {}
    for p in sorted(D.glob("round5-*/selection.json")):
        root = p.parent
        selection = read(p)
        need(selection["manifest_sha256"] == digest)
        for unit, group in selection["units"].items():
            checks = root / "checks" / ("inputs-" + unit + ".json")
            hold = read(checks).get("held", {}) if checks.exists() else {}
            for cid in group["ids"]:
                s = ledger.Sample(group["dataset"], cid, 1)
                row = rows[s]
                need(row["item"] == unit)
                if row["case_sha256"] in hold:
                    row.setdefault("admission_holds", []).append(
                        dict(batch=root.name, decision=hold[row["case_sha256"]])
                    )
        if not (root / "runtime.json").is_file():
            continue
        runtime = read(root / "runtime.json")
        cfg = read(root / "config.json")
        need(cfg["score_protocol"] == grade.TASK13_ROUND5)
        raw = (root / "manifest.json").read_bytes()
        need(sha(raw) == runtime["manifest"] == read(root / "manifest.sha256"))
        metas = {
            ledger.Sample(x["dataset"], x["case"], 1): x["inputs"]
            for x in json.loads(raw)["cases"]
        }
        sched = read(root / "schedule.json")
        scheduled = {
            ledger.Sample(b, cid, 1) for b, ids in sched["ids"].items() for cid in ids
        }
        need(scheduled == set(metas) and json.loads(raw)["schedule"] == sched)
        superseded = root / "superseded-before-dispatch.json"
        if superseded.exists():
            marker = read(superseded)
            need(
                not (root / "runs").exists()
                and marker["reserved"] == 0
                and not any(read(root / "capacity.json").values())
                and marker["manifest_sha256"] == sha(raw)
                and marker["runtime_sha256"] == runtime["sha256"]
            )
            for sample in scheduled:
                rows[sample].setdefault("superseded_before_dispatch", []).append(
                    root.name
                )
            continue
        for sample in scheduled:
            row = rows[sample]
            need(not row.get("batch") and not row.get("held"))
            row["batch"] = root.name
        loaded[root.name] = (cfg, metas, runtime)
        for p in sorted(root.glob("runs/*/receipt.json")):
            rc = read(p)
            if rc["kind"] not in ("answer", "verify"):
                continue
            rid = rc["run_id"]
            need(rid == p.parent.name and rc["experiment"] == root.name)
            op = p.with_name("observed.json")
            latest = read(op) if op.is_file() else {}
            observed = {case["id"]: case for case in latest.get("cases", [])}
            admitted = any(read(f)["accepted"] for f in p.parent.glob("submit-*.json"))
            for cid, e in rc["inputs"].items():
                s = ledger.Sample(**e["sample"])
                row = rows[s]
                need(row["batch"] == root.name and s in metas and not row.get("held"))
                state = observed.get(cid, {})
                ident = dict(
                    run=rid,
                    prepared=rc["prepared"],
                    commit=cfg["commit"],
                    submit_accepted=admitted,
                    run_state=latest.get("status"),
                    case_state=state.get("state"),
                )
                qpath = root / "quarantine" / s.path / "incident.json"
                if qpath.is_file():
                    issue = read(qpath)
                    need(issue["sample"] == vars(s))
                    row["quarantine"] = dict(
                        stage=issue["incident"]["stage"],
                        evidence_sha256=sha(qpath.read_bytes()),
                    )
                a = p.with_name(cid + ".archive.json")
                if a.is_file():
                    proof = read(a)
                    need(
                        proof["identity"]["run"] == rid
                        and rc["commit"] == cfg["commit"]
                    )
                    ident.update(
                        **{
                            k: proof["identity"][k]
                            for k in ("session", "task", "execution")
                        },
                        archive_sha256=proof["archive_sha256"],
                        proof_path=str(a.relative_to(D)),
                        usage=proof["usage"],
                        run_ms=proof["timing"].get("runMs"),
                    )
                    if rc["kind"] == "verify":
                        raw = archive.packet(root, s, "verify") / rid / "archive.json"
                        ident["archive_verified"] = (
                            sha(raw.read_bytes()) == proof["archive_sha256"]
                        )
                    else:
                        ident["archive_verified"] = bool(
                            proof.get("source") and proof["source"].get("verified")
                        )
                dst = "attempts" if rc["kind"] == "answer" else "verify_attempts"
                row[dst].append(ident)
    for s, row in rows.items():
        if row.get("admission_holds") and not row.get("batch"):
            row["held"] = True
        if s.dataset == "swe_rebench":
            row["image_probe"] = "not_probed"
            pp = OUT / "isolation" / (row["case_sha256"] + ".json")
            if pp.is_file():
                probe = read(pp)
                need(
                    probe["case_sha256"] == row["case_sha256"]
                    and probe["manifest_sha256"] == digest
                )
                need(
                    probe["identity"]["run"] == probe["run"]
                    and probe["verdict"] in ("pass", "leak", "unresolved")
                )
                if row.get("batch"):
                    cfg, metas, _ = loaded[row["batch"]]
                    need(
                        probe["commit"] == cfg["commit"]
                        and probe["image_digest"] == metas[s]["image"]["digest"]
                    )
                row.update(
                    image_probe=probe["verdict"], probe_sha256=sha(pp.read_bytes())
                )
    review_root = OUT / "admission-review"
    by_case = {(r["item"], r["case_sha256"]): r for r in rows.values()}
    proofs = {}
    for f in sorted(review_root.glob("**/*.json")):
        raw = f.read_bytes()
        proofs[sha(raw)] = (f, json.loads(raw))
    for checksum, (f, note) in proofs.items():
        if not isinstance(note, dict) or "case_sha256" not in note:
            continue
        row = by_case[(f.relative_to(review_root).parts[0], note["case_sha256"])]
        if "disposition" in note:
            need(note["manifest_sha256"] == digest)
            disposition = note["disposition"]
        elif "parent_sha256" in note:
            parent = proofs[note["parent_sha256"]][1]
            need(
                parent["manifest_sha256"] == digest
                and all(parent[k] == note[k] for k in ("case_sha256", "input_sha256"))
            )
            disposition = (
                note["verdict"]
                if note["normal_stop"] and note["model_matches"]
                else "UNRESOLVED"
            )
        else:
            continue
        row.setdefault("admission_reviews", []).append(
            dict(disposition=disposition, sha256=checksum, path=str(f.relative_to(D)))
        )
    return digest, rows, loaded


def from_attempt(s, row, a, cfg):
    p = D / a["proof_path"]
    proof = read(p)
    meta, job = thinking.from_archive(
        p,
        row["sample_sha256"],
        row["batch"],
        row["item"],
        cfg,
        step=bool(proof["observation"]["receipt"]["step_limit_reached"]),
    )
    job.update(
        events=proof["source"]["events"],
        session_dir=str(Path(analysis_host.sessions(cfg)) / meta["session"]),
    )
    return job


def audit_issue(path, kind, locations):
    data = dict(target=str(path.relative_to(CACHE)), kind=kind, locations=locations)
    dest = CACHE / "audit-issues" / path.stem / (sha(encoded(data)) + ".json")
    if not dest.exists():
        freeze(dest, dict(**data, observed_at=abra.now()))
    return dest


def parallel_chunks(work, entries, n, workers=4):
    chunks = [entries[i : i + n] for i in range(0, len(entries), n)]

    def partial(chunk):
        try:
            work(chunk)
        except Exception as exc:
            if len(chunk) > 1:
                mid = len(chunk) // 2
                partial(chunk[:mid])
                partial(chunk[mid:])
            else:
                item = chunk[0][0]
                where = [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-3:]
                ]
                audit_issue(item, type(exc).__name__, where)
                print("audit_pending", item.stem, type(exc).__name__, flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(partial, chunks))


def cache_path(a, version):
    key = sha(
        encoded(
            [
                a["run"],
                a["session"],
                a["task"],
                a["execution"],
                a["archive_sha256"],
                version,
            ]
        )
    )
    return CACHE / version / (key + ".json")


def run_audits(rows, batches, wheels):
    presence_code = thinking.script()
    version = sha(presence_code.encode())
    guard_code = guard_script()
    guard_version = sha(guard_code.encode())
    guards = []
    reference_jobs = []
    trace_counts = []
    presence = []
    tokens = []
    replays = []
    for s, r in rows.items():
        for a in r["attempts"]:
            if not a.get("archive_verified"):
                continue
            cfg, metas, runtime = batches[r["batch"]]
            p = cache_path(a, version)
            try:
                job = from_attempt(s, r, a, cfg)
            except (OSError, KeyError, ValueError, AssertionError) as exc:
                audit_issue(
                    p,
                    type(exc).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)[-3:]
                    ],
                )
                continue
            if not p.exists():
                presence.append((p, job))
            tp = cache_path(a, TRACE_COUNTS_VERSION)
            if not tp.exists():
                trace_counts.append((tp, job))
            if r["item"] in TRAIN:
                guard = cache_path(a, guard_version)
                if not guard.exists():
                    guards.append((guard, job.copy(), s))
            if s.dataset == "swe_rebench":
                reference = cache_path(a, REFERENCE_VERSION)
                if not reference.exists():
                    reference_jobs.append((reference, job.copy(), s))
            k = cache_path(a, TOKENIZER)
            if not k.exists():
                tokens.append((k, job))
            root = D / r["batch"]
            ap = root / s.path / "answer.json"
            sp = ap.with_name("score.json")
            if ap.exists() and sp.exists() and read(ap)["identity"]["run"] == a["run"]:
                key = replay_key(a, ap, sp, runtime, s.dataset)
                if not key.exists():
                    replays.append((key, (root, s, metas[s], sp)))

    def fetch_turns(chunk):
        for (path, _), raw in zip(
            chunk,
            analysis_host.ssh(
                "python3 -c " + shlex.quote(presence_code),
                encoded([job for _, job in chunk]),
                timeout=600,
            ).splitlines(),
            strict=True,
        ):
            v = json.loads(raw)
            if "error" in v:
                audit_issue(path, v["error"], v.get("lines", []))
            else:
                need(v["turns"] and v["puck"]["events"] > 0)
                freeze(path, v)

    def fetch_counts(chunk, worker):
        jobs = [entry[1] for entry in chunk]
        raw = analysis_host.ssh(
            "python3 -c " + shlex.quote(worker), encoded(jobs), timeout=1200
        )
        for entry, line in zip(chunk, raw.splitlines(), strict=True):
            path = entry[0]
            result = json.loads(line)
            if "error" in result:
                audit_issue(path, result["error"], [])
            else:
                freeze(path, result)

    def check_guards():
        standard = [x for x in guards if x[2].dataset != "swe_rebench"]
        swe = [x for x in guards if x[2].dataset == "swe_rebench"]
        parallel_chunks(lambda chunk: fetch_counts(chunk, guard_code), standard, 8, 3)
        if swe:

            def sweep(chunk):
                bind_reference_targets(chunk)
                fetch_counts(chunk, guard_code)

            parallel_chunks(sweep, swe, 4, 1)
        if reference_jobs:
            code = guard_script(swe_reference_context)

            def context(chunk):
                bind_reference_targets(chunk)
                fetch_counts(chunk, code)

            parallel_chunks(context, reference_jobs, 6, 1)

    def fetch_tokens(chunk):
        v = json.loads(
            analysis_host.ssh(
                "umask 077; python3 -B -c " + shlex.quote(k3.BOOT),
                encoded(dict(code=bundle, jobs=[job for _, job in chunk])),
                timeout=1800,
            )
        )
        need(isinstance(v, list))
        for (path, _), result in zip(chunk, v, strict=True):
            if "error" in result:
                audit_issue(path, result["error"], result.get("lines", []))
            else:
                need(all(type(x) is int and x >= 0 for x in result.values()))
                freeze(path, result)

    def replay(chunk):
        for path, (root, s, meta, sp) in chunk:
            result = recorded_score(root, s, meta)
            need(result == read(sp)["result"])
            freeze(path, dict(replayed=True))

    print("pending_audits", len(presence), len(tokens), len(replays), flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        trace_code = trace_counts_script()
        futures = [
            pool.submit(
                parallel_chunks,
                lambda chunk: fetch_counts(chunk, trace_code),
                trace_counts,
                24,
                2,
            ),
            pool.submit(check_guards),
            pool.submit(parallel_chunks, fetch_turns, presence, 4),
            pool.submit(parallel_chunks, replay, replays, 1, 6),
        ]
        if tokens:
            bundle = tokenizer_bundle(wheels)
            futures.append(pool.submit(parallel_chunks, fetch_tokens, tokens, 8, 2))
        for f in futures:
            f.result()


@functools.lru_cache(maxsize=None)
def replay_version(dataset):
    lock = scoring_version(dataset)
    lock["replay_script_sha256"] = sha(Path(rescore.__file__).read_bytes())
    key = sha(encoded(lock))
    freeze(OUT / "replay-versions" / (key + ".json"), lock)
    return key


def replay_key(attempt, answer, score, runtime, dataset):
    version = sha(
        encoded(
            [
                runtime["sha256"],
                sha(answer.read_bytes()),
                sha(score.read_bytes()),
                replay_version(dataset),
                "score-replay",
            ]
        )
    )
    return CACHE / "score-replay" / cache_path(attempt, version).name


def verdict(s, row, batches, version):
    attempts = row["attempts"]
    for a in attempts:
        if not a.get("archive_verified"):
            continue
        p = cache_path(a, version)
        if not p.exists():
            continue
        v = read(p)
        turns = v["turns"]
        missing = [t for t in turns if not (t["pi"] and t["projected"])]
        errors = [
            t for t in turns if t["turn_type"] == "http_405" or 405 in t["http_status"]
        ]
        a["trace"] = dict(
            index_sha256=sha(p.read_bytes()),
            cache=str(p.relative_to(private)),
            turns=len(turns),
            requests=sum(len(t["request_entries"]) for t in turns),
            missing=len(missing),
            pi_missing=sum(not t["pi"] for t in turns),
            projection_missing=sum(not t["projected"] for t in turns),
            normal_missing=sum(t["turn_type"] == "normal" for t in missing),
            earliest=collections.Counter(t["earliest"] for t in missing),
            redacted=v["redacted"],
            unpaired=v["unpaired"],
            puck_events=v["puck"]["events"],
            puck_failed_405=v["puck"]["failed_405"],
            pi_405_turns=len(errors),
            gateway_traceids=sorted(
                set(v["puck"]["traceids"]).union(
                    *(t.get("gateway_traceids", []) for t in errors)
                )
            ),
        )
    if not row.get("batch") or row["batch"] not in batches:
        return
    cfg, metas, runtime = batches[row["batch"]]
    if s not in metas:
        return
    root = D / row["batch"]
    ap = accept.answer_path(root, s)
    if ap.exists():
        answer = read(ap)
        need(answer["sample"] == vars(s))
        (a,) = [a for a in attempts if a["run"] == answer["identity"]["run"]]
        need(read(D / a["proof_path"]) == answer["artifacts"])
        if not a["archive_verified"]:
            return
        row["selected_run"] = a["run"]
        sp = root / s.path / "score.json"
    else:
        archived = [a for a in attempts if a.get("archive_verified")]
        if len(archived) != 1:
            return
        a = archived[0]
        sp = None
    proof = read(D / a["proof_path"])
    raw = (archive.packet(root, s, "answer") / a["run"] / "archive.json").read_bytes()
    need(sha(raw) == a["archive_sha256"])
    doc = json.loads(raw)
    need(doc["source"] == proof["source"])
    counts_path = cache_path(a, TRACE_COUNTS_VERSION)
    if counts_path.is_file():
        ct = read(counts_path)
        row["tool_and_usage"] = {
            k: ct[k]
            for k in (
                "journal_bytes",
                "tool_calls",
                "duplicate_calls",
                "consecutive_max",
                "pi_zero_usage",
                "pi_missing_usage",
            )
        }
        metrics = row["tool_and_usage"]
        client_input = sum(
            ct.get(k, 0)
            for k in (
                "pi_input",
                "pi_cache_read",
                "pi_cache_write",
                "compact_input",
                "compact_cacheRead",
                "compact_cacheWrite",
            )
        )
        client_output = ct["pi_output"] + ct.get("compact_output", 0)
        metrics["billing_matched"] = bool(
            not ct["pi_missing_usage"]
            and ct.get("compact_count", 0) == (proof["source"].get("compactions") or 0)
            and client_input == a["usage"].get("inputTokens")
            and client_output == a["usage"].get("outputTokens")
        )
        if metrics["billing_matched"]:
            metrics["cache_read_tokens"] = ct["pi_cache_read"] + ct.get(
                "compact_cacheRead", 0
            )
    # The first complete bound answer is canonical. A lone archive pending
    # collection can still substantiate solve/test coverage at its own identity.
    row["archive_run"] = a["run"]
    row["incomplete"] = grade.round5_incomplete(doc)
    row["requests"] = sum(kind == "abra.request" for kind, _ in doc["wire"])
    replies = [v for kind, v in doc["wire"] if kind == "abra.response"]
    duplicated = (
        len(replies) > 1
        and len(replies) == row["requests"] + 1
        and replies[-1] == replies[-2]
    )
    if duplicated:
        replies.pop()
    row["wire_usage"] = dict(
        duplicate_final_response=duplicated,
        missing_or_zero_replies=sum(not (v.get("total_tokens") or 0) for v in replies),
        unmatched_requests=max(0, row["requests"] - len(replies)),
    )
    row["ready_matches"] = bool(doc.get("ready_matches"))
    marks, calls = judge(archive.packet(root, s, "judge"), s.dataset == "dr_tulu2")
    if marks:
        marks["known_input"] = sum(c["input"] for c in calls if c["input"] is not None)
        marks["known_output"] = sum(
            c["output"] for c in calls if c["output"] is not None
        )
        marks["usage_unknown_calls"] = sum(
            c["input"] is None or c["output"] is None for c in calls
        )
        marks["known_seconds"] = sum(
            c["elapsed_s"] for c in calls if c["elapsed_s"] is not None
        )
        marks["untimed_calls"] = sum(c["elapsed_s"] is None for c in calls)
        row["judge"] = marks
    start = proof["observation"].get("initialization_finished_ms")
    stop = doc["receipt"].get("answer_finished_ms")
    if type(start) in (int, float) and type(stop) in (int, float) and stop >= start:
        row["solve_seconds"] = (stop - start) / 1000
    if s.dataset == "science_python":
        python_ids = {
            c["id"] for c in doc["calls"] if c["name"] == "stateful_python_code_exec"
        }
        row["python_requests"] = len(python_ids)
        row["python_results"] = sum(
            t["id"] in python_ids and t["name"] == "stateful_python_code_exec"
            for t in doc["tools"]
        )
        row["python_called"] = bool(row["python_results"])
    if s.dataset == "swe_rebench":
        rp = cache_path(a, REFERENCE_VERSION)
        if rp.exists():
            row["swe_reference_context"] = read(rp)
            row["swe_reference_sha256"] = sha(rp.read_bytes())
        obs = proof["observation"].get("inplace_verifier")
        if obs:
            need(obs["network"] == "none" and doc["receipt"].get("network") == "none")
            row["offline_test"] = obs
            row["offline_completed"] = bool(
                row["requests"]
                and doc["assistants"]
                and doc["receipt"]["stop_reason"] in ("stop", "end_turn")
                and not row["incomplete"]
            )
    if row["item"] in TRAIN:
        gp = cache_path(a, GUARD_VERSION)
        if gp.exists():
            row["content_guard"] = read(gp)
    tk = cache_path(a, TOKENIZER)
    if tk.exists():
        row["k3"] = read(tk)
    trace = a.get("trace")
    k = row.get("k3", {})
    if k.get("full_tokens") is not None and trace:
        row["k3_consistent"] = (
            k["assistant_turns"] == trace["turns"]
            and k["missing_thinking_turns"] == trace["projection_missing"]
        )
    if sp and sp.exists():
        score = read(sp)
        need(
            score["sample"] == vars(s)
            and score["answer_sha256"] == sha(ap.read_bytes())
        )
        result = score["result"]
        score_hash = sha(sp.read_bytes())
        row["replay_version"] = replay_version(s.dataset)
        replay_verified = replay_key(a, ap, sp, runtime, s.dataset).exists()
    elif row.get("quarantine") and (
        accept.security_link(root, s).exists()
        or (
            s.dataset == "workplace"
            and (root / "checks/workplace" / (row["sample_sha256"] + ".json")).exists()
        )
    ):
        corrected = accept.adjudication(root, s, reread=True)
        need(
            corrected["identity"]["run"] == a["run"]
            and corrected["archive_sha256"] == a["archive_sha256"]
        )
        link = corrected["independent_replay"]
        result = corrected["replay_result"]
        score_hash = link["sha256"]
        replay_verified = True
        row["independent_adjudication"] = {
            k: link[k] for k in ("evidence", "sha256", "reason")
        }
    else:
        return
    need(type(result["score"]) in (int, float) and math.isfinite(result["score"]))
    row.update(
        score=result["score"],
        label=result.get("label"),
        raw_score=result.get("raw_score"),
        score_sha256=score_hash,
        replay_verified=replay_verified,
    )
    if row["incomplete"]:
        need(row["score"] == 0)
    if row["item"] not in TRAIN:
        return
    guard = row.get("content_guard")
    content_pass = None
    if guard is not None:
        reference = guard.get("reference", {})
        context = row.get("swe_reference_context", {})
        confirmed = bool(reference.get("confirmed")) or any(
            v["confirmed"] for v in context.values()
        )
        overlap = (
            any(v["unresolved_overlap"] for v in context.values())
            if context
            else bool(reference.get("overlap"))
        )
        if confirmed:
            content_pass = False
        elif (
            not overlap
            and not any(guard["credential_markers"].values())
            and (s.dataset != "swe_rebench" or context)
        ):
            content_pass = True
    offline_pass = True
    if s.dataset == "swe_rebench":
        offline_pass = None
        if (
            row.get("offline_test", {}).get("score") is not None
            and row.get("image_probe") != "unresolved"
        ):
            offline_pass = bool(
                row.get("offline_completed")
                and row["offline_test"]["score"] == 1
                and row["image_probe"] != "leak"
            )
    row["strict_stages"] = dict(
        complete_full_score=row["score"] == 1 and not row["incomplete"],
        original_replayed=True if row["replay_verified"] else None,
        k3_length=(0 < k["full_tokens"] <= 400000) if "full_tokens" in k else None,
        thinking_and_calls=(
            not (trace["redacted"] or trace["missing"] or trace["unpaired"])
            and row.get("k3_consistent")
        )
        if trace
        else None,
        content_checks=content_pass,
        offline_test_and_probe=offline_pass,
    )
    row["strict"] = all(value is True for value in row["strict_stages"].values())


def outcome(row):
    if row.get("audit_error"):
        return "audit_pending"
    if row.get("held"):
        return "held_before_submission"
    if row.get("incomplete"):
        return "incomplete_" + row["incomplete"]
    if "score" in row:
        if row["score"] == 1:
            return "full_score"
        if row["score"] < 0:
            return "negative_score"
        if row.get("raw_score") and row["score"] == 0:
            return "binarized_partial_to_zero"
        if row.get("offline_test", {}).get("failure"):
            return "official_test_zero"
        return "valid_zero" if row["score"] == 0 else "partial_score"
    if row.get("offline_test") and row["offline_test"]["score"] is None:
        return "inconclusive_offline_test"
    if row.get("quarantine"):
        return "pending_" + row["quarantine"]["stage"]
    if row.get("archive_run"):
        return "archive_pending_grade"
    if row["attempts"]:
        return "receipt_pending_archive"
    return "not_submitted"


def stats(rows):
    n = len(rows)
    attempts = [a for r in rows for a in r["attempts"]]
    archived = [a for a in attempts if a.get("archive_verified")]
    traces = [a["trace"] for a in archived if "trace" in a]
    selected = [
        a["trace"]
        for r in rows
        for a in r["attempts"]
        if a["run"] == r.get("archive_run") and "trace" in a
    ]
    scored = [r for r in rows if "score" in r]
    original_scores = [
        r["raw_score"] if r.get("raw_score") is not None else r["score"]
        for r in scored
        if not r.get("incomplete")
    ]
    tests = [r["offline_test"] for r in rows if "offline_test" in r]
    errors = collections.Counter()
    for t in selected:
        errors.update(t["earliest"])
    usage = [
        a["usage"]
        for a in archived
        if all(type(a["usage"].get(k)) is int for k in ("inputTokens", "outputTokens"))
    ]
    strict = [r for r in rows if r.get("strict")]
    verifies = [a for r in rows for a in r["verify_attempts"]]
    timed_verifies = [
        a
        for a in verifies
        if a.get("archive_verified") and type(a.get("run_ms")) in (int, float)
    ]
    eligible = [r for r in rows if r["item"] in TRAIN]
    funnel = {}
    for stage in STAGES:
        result = [r.get("strict_stages", {}).get(stage) for r in eligible]
        funnel[stage] = dict(
            entered=len(eligible),
            passed=result.count(True),
            failed=result.count(False),
            pending=result.count(None),
        )
        eligible = [r for r, passed in zip(eligible, result) if passed is True]
    need(len(eligible) == len(strict))
    return dict(
        planned=n,
        held=sum(bool(r.get("held")) for r in rows),
        outcomes=dict(collections.Counter(r["outcome"] for r in rows)),
        logical_with_receipt=sum(bool(r["attempts"]) for r in rows),
        attempt_receipts=len(attempts),
        attempts_confirmed=sum(
            a["submit_accepted"] or bool(a["case_state"]) for a in attempts
        ),
        unscored_quarantine_stages=dict(
            collections.Counter(
                r["quarantine"]["stage"]
                for r in rows
                if "quarantine" in r and "score" not in r
            )
        ),
        archive_samples=sum("archive_run" in r for r in rows),
        archived_attempts=len(archived),
        ready_matches=sum(r.get("ready_matches", False) for r in rows),
        scored=len(scored),
        scored_sum=sum(r["score"] for r in scored),
        original_metric_available=len(original_scores),
        original_metric_sum=sum(original_scores),
        unscored=n - len(scored),
        replay_verified=sum(r.get("replay_verified", False) for r in rows),
        independently_adjudicated=sum("independent_adjudication" in r for r in rows),
        scored_zero=sum(r["score"] == 0 for r in scored),
        scored_full=sum(r["score"] == 1 for r in scored),
        valid_zero_by_scorer_label=dict(
            collections.Counter(
                r.get("label") or "unlabeled" for r in scored if r["score"] == 0
            )
        ),
        scores_by_value=dict(
            collections.Counter(format(r["score"], "g") for r in scored)
        ),
        raw_partial_to_zero=sum(
            r.get("raw_score") is not None
            and 0 < r["raw_score"] < 1
            and r["score"] == 0
            for r in scored
        ),
        incomplete=dict(
            collections.Counter(r["incomplete"] for r in rows if r.get("incomplete"))
        ),
        length_known=sum("full_tokens" in r.get("k3", {}) for r in rows),
        k3_match=sum(r.get("k3_consistent") is True for r in rows),
        k3_mismatch=sum(r.get("k3_consistent") is False for r in rows),
        length_pass=sum(
            0 < r.get("k3", {}).get("full_tokens", 0) <= 400000 for r in rows
        ),
        content_guard_covered=sum("content_guard" in r for r in rows),
        credential_marker_samples=sum(
            any(r.get("content_guard", {}).get("credential_markers", {}).values())
            for r in rows
        ),
        confirmed_reference_samples=sum(
            bool(r.get("content_guard", {}).get("reference", {}).get("confirmed"))
            or any(v["confirmed"] for v in r.get("swe_reference_context", {}).values())
            for r in rows
        ),
        unresolved_reference_overlap_samples=sum(
            any(v["unresolved_overlap"] for v in r["swe_reference_context"].values())
            if r.get("swe_reference_context")
            else bool(r.get("content_guard", {}).get("reference", {}).get("overlap"))
            for r in rows
        ),
        swe_reference_sources={
            kind: {
                state: sum(
                    bool(r["swe_reference_context"][kind][state])
                    for r in rows
                    if "swe_reference_context" in r
                )
                for state in (
                    "confirmed",
                    "overlap",
                    "verified_base_ancestry",
                    "verified_model_edit",
                    "unresolved_overlap",
                    "local_or_ambiguous",
                )
            }
            for kind in ("patch", "test_patch")
        },
        swe_reference_checked=sum("swe_reference_context" in r for r in rows),
        strict_by_swe_probe=dict(
            collections.Counter(
                r["image_probe"] for r in strict if r["item"] == "swe_rebench"
            )
        ),
        strict_denominator=sum(r["item"] in TRAIN for r in rows),
        strict_funnel=funnel,
        strict=len(strict) if any(r["item"] in TRAIN for r in rows) else None,
        strict_supervision_tokens=sum(r["k3"]["supervision_tokens"] for r in strict),
        strict_full_tokens=sum(r["k3"]["full_tokens"] for r in strict),
        python_called=sum(bool(r.get("python_called")) for r in rows),
        thinking_covered=len(selected),
        thinking_unobserved=n - len(selected),
        thinking_partial=sum(0 < t["missing"] < t["turns"] for t in selected),
        thinking_all_missing=sum(t["missing"] == t["turns"] for t in selected),
        thinking_missing_turns_by_earliest=dict(errors),
        thinking_nonerror_missing_samples=sum(
            bool(t["normal_missing"]) for t in selected
        ),
        thinking_error_only_samples=sum(
            bool(t["missing"]) and not t["normal_missing"] for t in selected
        ),
        wire_requests_in_checked_attempts=sum(t["requests"] for t in traces),
        thinking_unconfirmed_samples=sum(
            bool(t["earliest"].get("unconfirmed")) for t in selected
        ),
        attempts_checked_for_405=len(traces),
        attempts_unchecked_for_405=len(attempts) - len(traces),
        attempts_with_405=sum(
            bool(t["pi_405_turns"] or t["puck_failed_405"]) for t in traces
        ),
        pi_405_turns=sum(t["pi_405_turns"] for t in traces),
        puck_failed_405=sum(t["puck_failed_405"] for t in traces),
        scheduled=sum(bool(r.get("batch")) for r in rows),
        observed_solve_seconds=sum(r.get("solve_seconds", 0) for r in rows),
        samples_timed=sum("solve_seconds" in r for r in rows),
        judge_calls=sum(r.get("judge", {}).get("judge_calls", 0) for r in rows),
        judge_calls_missing_usage=sum(
            r.get("judge", {}).get("usage_unknown_calls", 0) for r in rows
        ),
        judge_known_input_tokens=sum(
            r.get("judge", {}).get("known_input", 0) for r in rows
        ),
        judge_known_output_tokens=sum(
            r.get("judge", {}).get("known_output", 0) for r in rows
        ),
        judge_known_seconds=sum(
            r.get("judge", {}).get("known_seconds", 0) for r in rows
        ),
        judge_untimed_calls=sum(
            r.get("judge", {}).get("untimed_calls", 0) for r in rows
        ),
        verify_attempts=len(verifies),
        verify_timed_attempts=len(timed_verifies),
        verify_run_seconds=sum(a["run_ms"] / 1000 for a in timed_verifies),
        judge_reply_input_tokens=sum(
            r.get("judge", {}).get("judge_input") or 0 for r in rows
        ),
        judge_reply_output_tokens=sum(
            r.get("judge", {}).get("judge_output") or 0 for r in rows
        ),
        judge_rows_missing_usage=sum(
            "judge" in r
            and (
                r["judge"]["judge_input"] is None or r["judge"]["judge_output"] is None
            )
            for r in rows
        ),
        attempt_commits=dict(collections.Counter(a["commit"] for a in attempts)),
        logical_with_405=sum(
            any(
                a.get("trace", {}).get("pi_405_turns")
                or a.get("trace", {}).get("puck_failed_405")
                for a in row["attempts"]
            )
            for row in rows
        ),
        model_requests_observed=sum(r.get("requests", 0) for r in rows),
        samples_with_model_request=sum(r.get("requests", 0) > 0 for r in rows),
        archived_without_model_request=sum(
            "archive_run" in r and r.get("requests") == 0 for r in rows
        ),
        usage_diagnostics_covered=sum("tool_and_usage" in r for r in rows),
        billing_matches=sum(
            r.get("tool_and_usage", {}).get("billing_matched", False) for r in rows
        ),
        billing_matched_cache_read_tokens=sum(
            r.get("tool_and_usage", {}).get("cache_read_tokens", 0) for r in rows
        ),
        same_args_repeat_tool_calls=sum(
            r.get("tool_and_usage", {}).get("duplicate_calls", 0) for r in rows
        ),
        client_zero_usage_turns=sum(
            r.get("tool_and_usage", {}).get("pi_zero_usage", 0) for r in rows
        ),
        client_missing_usage_turns=sum(
            r.get("tool_and_usage", {}).get("pi_missing_usage", 0) for r in rows
        ),
        journal_bytes=sum(
            r.get("tool_and_usage", {}).get("journal_bytes", 0) for r in rows
        ),
        wire_duplicate_final_responses=sum(
            r.get("wire_usage", {}).get("duplicate_final_response", False) for r in rows
        ),
        wire_missing_or_zero_replies=sum(
            r.get("wire_usage", {}).get("missing_or_zero_replies", 0) for r in rows
        ),
        wire_unmatched_requests=sum(
            r.get("wire_usage", {}).get("unmatched_requests", 0) for r in rows
        ),
        strict_python_demos=sum(bool(r.get("python_called")) for r in strict),
        image_probe_counts=dict(
            collections.Counter(r["image_probe"] for r in rows if "image_probe" in r)
        ),
        platform_billed_attempts=len(usage),
        platform_timed_attempts=sum(
            type(a["run_ms"]) in (int, float) for a in archived
        ),
        platform_input_tokens=sum(v["inputTokens"] for v in usage),
        platform_output_tokens=sum(v["outputTokens"] for v in usage),
        platform_run_seconds=sum(
            a["run_ms"] / 1000 for a in archived if type(a["run_ms"]) in (int, float)
        ),
        offline_denominator=sum(r["item"] == "swe_rebench" for r in rows),
        offline_without_receipt=sum(
            r["item"] == "swe_rebench" and not r["attempts"] for r in rows
        ),
        offline_receipt_pending_archive=sum(
            r["item"] == "swe_rebench"
            and bool(r["attempts"])
            and "archive_run" not in r
            for r in rows
        ),
        offline_archive_without_test=sum(
            r["item"] == "swe_rebench"
            and "archive_run" in r
            and "offline_test" not in r
            for r in rows
        ),
        offline_without_valid_test=sum(r["item"] == "swe_rebench" for r in rows)
        - sum(t.get("score") in (0, 1) for t in tests),
        offline_archived=len(tests),
        offline_completed=sum(bool(r.get("offline_completed")) for r in rows),
        offline_tests_valid=sum(t.get("score") in (0, 1) for t in tests),
        offline_tests_passed=sum(t.get("score") == 1 for t in tests),
        offline_tests_zero=sum(t.get("score") == 0 for t in tests),
        offline_environment_pending=sum(t.get("score") is None for t in tests),
        offline_failure_tags=dict(
            collections.Counter(t["failure"] for t in tests if t.get("failure"))
        ),
        audit_errors=sum("audit_error" in r for r in rows),
    )


def sample_panel(rows):
    """Freeze per-layer blind selections; add one identified example per outcome class."""
    result = {}
    for item in [*PUBLIC, *TRAIN]:
        ordered = sorted(
            (r for r in rows if r["item"] == item),
            key=lambda r: hashobj([20261216, item, r["sample_sha256"]]),
        )
        layers = {}
        for r in ordered:
            layers.setdefault(r["layer_sha256"], r)
        # Repository, document and discipline units can have one frozen sample per
        # layer. Select distinct layers in seeded order, then use targeted cases
        # for failure coverage without turning those panels into a full census.
        blind = list(layers.values())
        if item in ("deepswe", "aa_lcr", "mmmu_pro"):
            blind = blind[:3]
        panel = {r["sample_sha256"]: {"random"} for r in blind}
        for r in ordered:
            if len(panel) >= 3:
                break
            panel.setdefault(r["sample_sha256"], set()).add("random")
        with_identity = {r["sample_sha256"] for r in ordered if r.get("archive_run")}
        covered = set(panel).intersection(with_identity)
        for r in ordered:
            if len(covered) >= 3:
                break
            key = r["sample_sha256"]
            if key in with_identity and key not in covered:
                panel.setdefault(key, set()).add("observed_reserve")
                covered.add(key)
        seen = set()
        for r in ordered:
            tags = []
            if "score" in r:
                tags.append(
                    "full"
                    if r["score"] == 1
                    else "zero"
                    if r["score"] == 0
                    else "other_score"
                )
            if r["outcome"] in (
                "valid_zero",
                "negative_score",
                "partial_score",
                "official_test_zero",
                "inconclusive_offline_test",
                "held_before_submission",
            ):
                tags.append(r["outcome"])
            if "independent_adjudication" in r:
                tags.append("independent_adjudication")
            if any(a.get("trace", {}).get("normal_missing") for a in r["attempts"]):
                tags.append("normal_thinking_gap")
            context = r.get("swe_reference_context", {})
            if any(v["unresolved_overlap"] for v in context.values()):
                tags.append("reference_overlap_pending")
            if any(v["verified_base_ancestry"] for v in context.values()):
                tags.append("verified_base_history")
            if r.get("incomplete"):
                tags.append(r["incomplete"])
            if (
                r.get("raw_score") is not None
                and 0 < r["raw_score"] < 1
                and r["score"] == 0
            ):
                tags.append("binarized_zero")
            if r.get("offline_test", {}).get("failure"):
                tags.append("test_failure")
            for t in tags:
                if t not in seen:
                    panel.setdefault(r["sample_sha256"], set()).add(t)
                    seen.add(t)
        result[item] = []
        for r in ordered:
            key = r["sample_sha256"]
            if key not in panel:
                continue
            a = next((a for a in r["attempts"] if a["run"] == r.get("archive_run")), {})
            result[item].append(
                dict(
                    item=item,
                    selected_for=sorted(panel[key]),
                    layer_sha256=r["layer_sha256"],
                    sample_sha256=key,
                    case_sha256=r["case_sha256"],
                    sample=r["sample"],
                    batch=r.get("batch"),
                    score=r.get("score"),
                    scoring_label=r.get("label"),
                    raw_score=r.get("raw_score"),
                    score_sha256=r.get("score_sha256"),
                    replay_verified=r.get("replay_verified"),
                    independent_adjudication=r.get("independent_adjudication"),
                    outcome=r["outcome"],
                    k3=r.get("k3"),
                    strict=r.get("strict"),
                    selected_attempt={
                        k: a.get(k)
                        for k in (
                            "run",
                            "session",
                            "task",
                            "execution",
                            "commit",
                            "archive_sha256",
                            "usage",
                            "trace",
                        )
                    },
                    offline_test=r.get("offline_test"),
                    image_probe=r.get("image_probe"),
                    swe_reference_sha256=r.get("swe_reference_sha256"),
                )
            )
    return result


def missing_turns(rows, version):
    for r in rows:
        for attempt in r["attempts"]:
            trace = attempt.get("trace", {})
            if not trace.get("missing"):
                continue
            path = cache_path(attempt, version)
            raw = path.read_bytes()
            need(sha(raw) == trace["index_sha256"])
            for turn in json.loads(raw)["turns"]:
                if turn["pi"] and turn["projected"]:
                    continue
                yield dict(
                    item=r["item"],
                    sample_sha256=r["sample_sha256"],
                    case_sha256=r["case_sha256"],
                    batch=r["batch"],
                    run=attempt["run"],
                    session=attempt["session"],
                    task=attempt["task"],
                    commit=attempt["commit"],
                    archive_sha256=attempt["archive_sha256"],
                    **turn,
                )


def cost_readiness(totals):
    awaiting = (
        "not_submitted",
        "receipt_pending_archive",
        "archive_pending_grade",
        "audit_pending",
    )
    blockers = {
        name: totals["outcomes"][name]
        for name in awaiting
        if totals["outcomes"].get(name)
    }
    for name, count in (
        ("source_or_request_audit", totals["attempts_unchecked_for_405"]),
        ("score_replay", totals["scored"] - totals["replay_verified"]),
    ):
        if count:
            blockers[name] = count
    if blockers:
        return "awaiting_dispatch_archive_or_replay", blockers
    if totals["scored"] < totals["planned"]:
        return "ready_for_conditional_projection", {}
    return "ready_for_pool_projection", {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Read original journals, tokenize training traces and replay the saved scorer",
    )
    parser.add_argument(
        "--audit-only",
        action="store_true",
        help="Update immutable per-attempt audit evidence without publishing a snapshot",
    )
    parser.add_argument("--wheels", type=Path, default=CACHE / "tokenizer-wheels")
    args = parser.parse_args()
    manifest, rows, batches = inventory()
    if args.verify or args.audit_only:
        run_audits(rows, batches, args.wheels)
    if args.audit_only:
        return
    unresolved_audits = []
    superseded_audit_issues = []
    version = sha(thinking.script().encode())
    active_workers = {
        version,
        TRACE_COUNTS_VERSION,
        GUARD_VERSION,
        REFERENCE_VERSION,
        TOKENIZER,
        "score-replay",
    }
    for problem in sorted((CACHE / "audit-issues").glob("*/*.json")):
        e = read(problem)
        if not (CACHE / e["target"]).exists():
            target = (
                unresolved_audits
                if Path(e["target"]).parts[0] in active_workers
                else superseded_audit_issues
            )
            target.append(dict(evidence=str(problem.relative_to(private)), **e))
    for s, row in rows.items():
        try:
            verdict(s, row, batches, version)
        except Exception as exc:
            row["audit_error"] = dict(
                kind=type(exc).__name__,
                lines=[
                    (Path(t.filename).name, t.lineno)
                    for t in traceback.extract_tb(exc.__traceback__)[-3:]
                ],
            )
            row["strict"] = False
        row["outcome"] = outcome(row)
    by_unit = {
        unit: stats([r for r in rows.values() if r["item"] == unit])
        for unit in [*PUBLIC, *TRAIN]
    }
    data = b"".join(
        (json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n").encode()
        for r in rows.values()
    )
    index = OUT / ("sample-index-" + sha(data) + ".jsonl")
    write(index, data)
    totals = stats(list(rows.values()))
    projection_status, projection_blockers = cost_readiness(totals)
    gaps = b"".join(
        (json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n").encode()
        for r in missing_turns(rows.values(), version)
    )
    gap_path = OUT / ("missing-turns-" + sha(gaps) + ".jsonl")
    write(gap_path, gaps)
    frozen_stats = read(D / "data/round5.json")["items"]
    for item, stat in by_unit.items():
        pop = frozen_stats[item]
        stat.update(
            population=pop["population"],
            first_seen=pop["first_seen"],
            historical_reruns=pop["historical_new"],
            historical_population=pop["historical_population"],
            remaining_after_frozen=pop["population"]
            - pop["historical_population"]
            - pop["first_seen"],
        )
    panel_data = encoded(
        dict(
            seed=20261216,
            manifest_sha256=manifest,
            sample_index_sha256=sha(data),
            items=sample_panel(list(rows.values())),
        )
    )
    panel = OUT / ("audit-panel-" + sha(panel_data) + ".json")
    write(panel, panel_data)
    result = dict(
        manifest_sha256=manifest,
        assessment_script_sha256=sha(Path(__file__).read_bytes()),
        index=index.name,
        index_sha256=sha(data),
        tokenizer=TOKENIZER,
        presence_worker_sha256=version,
        missing_turns=gap_path.name,
        missing_turns_sha256=sha(gaps),
        guard_worker_sha256=GUARD_VERSION,
        swe_reference_worker_sha256=REFERENCE_VERSION,
        trace_counts_worker_sha256=TRACE_COUNTS_VERSION,
        strict_checks=[
            "full_score",
            "original_score_replayed",
            "source_identity_and_hashes",
            "K3<=400000",
            "all_assistant_turns_visible",
            "no_redaction_or_unpaired_calls",
            "no_open_credential_or_reference_flag",
            "SWE_verified_network_none_and_official_pass",
        ],
        pre_export_review=[
            "answer_quality",
            "source_and_repository_license",
            "manual_sensitive_content_review",
        ],
        unresolved_audits=unresolved_audits,
        superseded_audit_issues=superseded_audit_issues,
        audit_panel_seed=20261216,
        audit_panel=panel.name,
        audit_panel_sha256=sha(panel_data),
        observed_at=abra.now(),
        total=totals,
        items=by_unit,
        cost_projection_status=projection_status,
        cost_projection_blockers=projection_blockers,
        price_status="no_frozen_unit_price",
        cost_currency=None,
    )
    path = OUT / ("assessment-" + sha(encoded(result)) + ".json")
    freeze(path, result)
    print(path.name, json.dumps(totals), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    import warnings

    warnings.filterwarnings("ignore", category=SyntaxWarning)
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
