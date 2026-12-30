"""Verified answer outages. Keep every Run and retry only its original frozen sample."""

from collections import Counter
from pathlib import Path
import sys
from backends import abra
from . import archive, grade, ledger
from .files import encoded, freeze, read, sha, write
from .dispatch import TERMINAL

require = abra.require
MAX_ATTEMPTS = 3  # Same ceiling as reconcile.release, including the original.
TRANSIENT = {408, 425, 429, 500, 502, 503, 504, 529}


SERVICE_ERRORS = {
    "network_error",
    "model_error",
    "service_unavailable",
    "connection_reset",
    "transport_error",
}


def failure_code(item):
    # Do not persist free-form platform errors.
    failure = item.get("failure")
    value = failure.get("code") if isinstance(failure, dict) else None
    return (
        {"failure_code": value}
        if isinstance(value, str) and value in SERVICE_ERRORS
        else {}
    )


def digest(path):
    return sha(path.read_bytes())


def delivery_error(rows, events):
    """Executed beside the verified journal. No free-form error text leaves the host."""
    import re

    if any(e["type"] in ("answer", "run.completed") for e in events) or not any(
        e["type"] == "run.failed" for e in events
    ):
        return False
    messages = [
        r["message"]
        for r in rows
        if (r.get("message") or {}).get("role") == "assistant"
    ]
    if (
        not messages
        or messages[-1].get("stopReason") != "error"
        or messages[-1].get("content") != []
    ):
        return False
    msg = (messages[-1].get("errorMessage") or "").lower()
    if re.search(
        r"quota|context length|content.filter|safety|refusal|billing|payment required|invalid.request|unauthorized",
        msg,
    ):
        return False
    return bool(
        re.search(
            r"econnreset|epipe|etimedout|connection (?:reset|closed|aborted)|socket hang up|unexpected eof|network error|stream (?:closed|interrupted|terminated)|service unavailable|server overloaded",
            msg,
        )
        or (
            "stream" in msg
            and "upstream" in msg
            and ("server" in msg or "service" in msg)
        )
    )


def verified_interruption(source):
    if not source or not source.get("verified"):
        return False
    import inspect, shlex
    from backends.analysis_host import ssh
    from training import bundle

    code = (
        inspect.getsource(delivery_error)
        + """
import base64,io,json,sys,tempfile,zipfile
with tempfile.TemporaryDirectory() as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.buffer.readline()))) as z:
        z.extractall(folder)
    sys.path.insert(0,folder)
    import reader
    print(int(delivery_error(*reader.source_rows(json.load(sys.stdin)))))
"""
    )
    raw = ssh(
        "umask 077; python3 -B -c " + shlex.quote(code),
        bundle(screen=True).encode() + b"\n" + encoded(source),
        timeout=90,
    )
    require(raw.strip() in (b"0", b"1"))
    return raw.strip() == b"1"


def cause(a, files, item):
    """A failed Run or an HTTP code alone never authorizes a new generation."""
    if (
        item.get("state") != "failed"
        or a["answer"].strip()
        or files
        or a["ready_matches"]
        or a.get("ready_conflict")
        or grade.incomplete_reason(a)
        or a["receipt"]["stop_reason"] != "error"
        or a["stops"]
    ):
        return None
    ends = [r.get("finish_reason") for k, r in a["wire"] if k == "abra.response"]
    if (ends and ends[-1] not in (None, "error")) or any(
        e in ("content_filter", "length", "max_tokens", "refusal", "stop", "end_turn")
        for e in ends
    ):
        return None
    if a["assistants"] and a["assistants"][-1]["stopReason"] != "error":
        return None
    attempts = a["http_attempts"]
    if attempts:
        last = [x["status"] for x in attempts if x["call"] == attempts[-1]["call"]]
        if last[-1] in TRANSIENT:
            return "http_" + str(last[-1])
        if last[-1] is None:
            return "no_headers"
        if last[-1] == 200 and verified_interruption(a.get("source")):
            return "stream_interrupted"
    if a["assistants"] and a["assistants"][-1].get("empty_transport"):
        return "network"
    if item.get("failure_code") in SERVICE_ERRORS:
        return "service_error"
    return None


def counts(records):
    return Counter(
        ledger.Sample(**m["sample"])
        for r in records.values()
        if r["kind"] == "answer"
        for m in r["inputs"].values()
    )


def pull_failure(a, files, proof, item, spec):
    """Lite may fail while pulling DinD, before a guest or any model request exists."""
    r = a["receipt"]
    start, end = r.get("pull_started_ms"), r.get("answer_finished_ms")
    if not (
        item["state"] == proof["platform"] == "failed"
        and spec.get("execution_env") == r.get("execution_env") == "dind"
        and r.get("kill_ok") is True
        and r.get("status") == "finished"
        and r.get("stop_reason") == proof["stop"] == "unknown"
        and type(start) is int
        and type(end) is int
        and end - start >= 600_000
        and not any(
            r.get(k)
            for k in (
                "pull_finished_ms",
                "network",
                "started_ms",
                "budget_exhausted",
                "step_limit_reached",
                "required_artifact",
                "archive_verified",
            )
        )
        and all(
            r.get(k) and r[k] == spec.get(k)
            for k in ("image", "instance_id", "prompt_sha256")
        )
        and r.get("system_prompt_sha256") == spec.get("system_prompt_sha256")
        and proof["usage"].get("calls") == 0
        and not files
        and not proof["files"]
        and not a["answer"]
        and not any(
            a[k]
            for k in (
                "ready_matches",
                "ready_conflict",
                "wire",
                "stops",
                "assistants",
                "http_attempts",
                "calls",
            )
        )
    ):
        return None
    return "image_pull_timeout"


def evidence_path(root, s, row):
    if row["failure"] == "image_pull_timeout":
        return root / "runs" / row["run"] / (row["id"] + ".archive.json")
    return root / s.path / "answer.json"


def check_inputs(root, s, meta, submitted, *, retry):
    """Check the actual answer receipt, including FC's immutable template binding."""
    require(submitted["sample"] == vars(s) and submitted["backend"] == meta["backend"])
    files = dict(meta["files"])
    if meta["backend"] == "fc":
        from .controller import fc_spec
        from .files import declared

        files["task_spec.json"] = sha(fc_spec(root, s, meta, submitting=retry))
        if retry:
            declared(archive.inputs(root, s, "answer", "fc"), files)
    require(submitted["files"] == files)


def classify(root, s, rec, meta, attempt):
    folder = root / "runs" / rec["run_id"]
    answer = root / s.path / "answer.json"
    incident = root / "quarantine" / s.path / "incident.json"
    if not incident.exists() or not (folder / "settled.json").exists():
        return None
    problem = read(incident)
    stage = problem["incident"]["stage"]
    if stage not in ("grade", "audit") or problem["incident"].get("verifier_failure"):
        return None
    (cid,) = [cid for cid, r in rec["inputs"].items() if r["sample"] == vars(s)]
    validated = folder / (cid + ".validated.json")
    if stage == "audit":
        if answer.exists() or validated.exists() or meta["backend"] != "dind":
            return None
        require(
            problem["incident"]["key"]
            == ["audit", rec["run_id"] + "/" + cid, s.dataset]
        )
        answer = folder / (cid + ".archive.json")
        proof = read(answer)
        if proof["stop"] != "unknown" or proof["platform"] != "failed":
            return None
    else:
        if not answer.exists():
            return None
        doc = read(answer)
        proof = doc["artifacts"]
        if proof["stop"] != "error" or proof["platform"] != "failed":
            return None
        require(
            doc["sample"] == vars(s)
            and doc["identity"] == proof["identity"]
            and doc["termination"] == "error"
            and read(validated) == proof
        )
    ident = proof["identity"]
    require(ident["run"] == rec["run_id"] and rec["kind"] == "answer")
    require(problem["sample"] == vars(s))
    check_inputs(root, s, meta, rec["inputs"][cid], retry=True)
    if any(
        (root / s.path / p).exists()
        for p in (
            "score.json",
            "adjudication.json",
            "verification.json",
            "verify-ready.json",
        )
    ):
        return None
    if any((archive.material(root, s) / s.path.name / "judge").glob("*.request")):
        return None
    state = read(folder / "observed.json")
    if state["status"] not in TERMINAL:
        return None
    (item,) = [x for x in state["cases"] if x["id"] == cid]
    require(item["sessionId"] == ident["session"] and item["taskId"] == ident["task"])
    a, files = grade.original(root, s, proof, "answer")
    if stage == "audit":
        spec = archive.inputs(root, s, "answer", "dind") / "task_spec.json"
        require(digest(spec) == meta["files"]["task_spec.json"])
        why = pull_failure(a, files, proof, item, read(spec))
    else:
        why = cause(a, files, item)
    if not why:
        return None
    return dict(
        failure=why,
        run=ident["run"],
        id=cid,
        sample=vars(s),
        manifest=read(root / "manifest.sha256"),
        receipt=digest(folder / "receipt.json"),
        answer=digest(answer),
        incident=digest(incident),
        archive_sha256=proof["archive_sha256"],
        platform=state["status"],
        case_state=item["state"],
        no_valid_answer=True,
        infra_confirmed=True,
        attempt=attempt,
    )


def commit(root, plan):
    """The controller lock excludes submitting, certifying and concurrent recovery."""
    row = read(plan)
    s = ledger.Sample(**row["sample"])
    rid, cid = row["run"], row["id"]
    folder = root / "runs" / rid
    require(
        folder.resolve() == folder
        and folder.parent == root / "runs"
        and (folder / cid).parent == folder
    )
    rec = read(folder / "receipt.json")
    require(
        rec["inputs"][cid]["sample"] == vars(s)
        and rec["kind"] == "answer"
        and rec["run_id"] == rid
    )
    require(
        row["manifest"] == read(root / "manifest.sha256")
        and row["receipt"] == digest(folder / "receipt.json")
    )
    require(
        0 < row["attempt"] < MAX_ATTEMPTS
        and row["infra_confirmed"]
        and row["no_valid_answer"]
    )
    require(
        not any(
            (root / n).exists()
            for n in (
                "decisions.json",
                "evaluation.json",
                "retirement.json",
                "certification.json",
            )
        )
    )
    answer = root / s.path / "answer.json"
    incident = root / "quarantine" / s.path / "incident.json"
    require(
        not (root / s.path / "score.json").exists()
        and not (root / s.path / "adjudication.json").exists()
    )
    dest = folder / (cid + ".infra.json")
    freeze(dest, row)
    keep = {incident: (folder / (cid + ".quarantine.json"), row["incident"])}
    if row["failure"] == "image_pull_timeout":
        require(
            not answer.exists() and not (folder / (cid + ".validated.json")).exists()
        )
        require(digest(evidence_path(root, s, row)) == row["answer"])
    else:
        keep[answer] = (folder / (cid + ".superseded.json"), row["answer"])
    hold = root / "answer-holds" / s.dataset
    if hold.exists() and read(hold)["sample"] == vars(s):
        keep[hold] = (folder / (cid + ".hold.json"), digest(hold))
    for path in (root / "incidents").glob("*.json"):
        if read(path).get("key") in (
            ["grade", str(s.path)],
            ["audit", rid + "/" + cid, s.dataset],
        ):
            keep[path] = (folder / (cid + ".incidents") / path.name, digest(path))
    for path, (prior, h) in keep.items():
        if path.exists():
            require(h == digest(path))
            write(prior, path.read_bytes())
        require(h == digest(prior))
    for path in keep:
        path.unlink(missing_ok=True)
    freeze(
        folder / (cid + ".released.json"),
        dict(row, proof=str(dest.relative_to(root)), sha256=digest(dest)),
    )
    plan.unlink()


def pending(root):
    for plan in sorted((root / "recovery").glob("*.pending")):
        commit(root, plan)


def isolated_trigger(root, s, rec, cid):
    """Classify a trigger without releasing it or changing its run ownership."""
    folder = root / "runs" / rec["run_id"]
    incident = root / "quarantine" / s.path / "incident.json"
    answer = root / s.path / "answer.json"
    if not incident.exists() or not answer.exists():
        return None
    row = read(incident)
    doc = read(answer)
    proof = doc["artifacts"]
    ident = doc["identity"]
    if not (
        row["incident"]["stage"] == "grade"
        and row["sample"] == doc["sample"] == vars(s)
        and ident == proof["identity"]
        and ident["run"] == rec["run_id"]
        and proof["stop"] == doc["termination"]
        and proof == read(folder / (cid + ".validated.json"))
        and not (answer.parent / "score.json").exists()
    ):
        return None
    if row["incident"]["error"] == "JudgeExhausted" and proof["stop"] in (
        "stop",
        "end_turn",
    ):
        kind = "judge_format"
    elif (
        proof["stop"] == "error"
        and proof["platform"] == "failed"
        and not (folder / "settled.json").exists()
    ):
        (item,) = [x for x in read(folder / "observed.json")["cases"] if x["id"] == cid]
        if not (
            item.get("finished")
            and item["sessionId"] == ident["session"]
            and item["taskId"] == ident["task"]
        ):
            return None
        a, files = grade.original(root, s, proof, "answer")
        kind = cause(a, files, item)
        if not kind:
            return None
    else:
        return None
    return dict(
        issue=kind, run=ident["run"], incident=digest(incident), answer=digest(answer)
    )


def resume_verified_retries(root, waiting, used, records, attempts):
    """Only restore proven retries after every trigger has an independent explanation."""
    for hold in (root / "answer-holds").glob("*"):
        queue = waiting[hold.name]
        if not queue or any(not 0 < attempts[s] < MAX_ATTEMPTS for s in queue):
            continue
        # A manual release, a fresh question or an unknown trigger stays held.
        proven = {}
        for rid, rec in records.items():
            if rec["kind"] != "answer":
                continue
            for cid, meta in rec["inputs"].items():
                s = ledger.Sample(**meta["sample"])
                if s not in queue:
                    continue
                path = root / "runs" / rid / (cid + ".released.json")
                if path.exists():
                    info = read(path)
                    if (
                        info.get("attempt") == attempts[s]
                        and info.get("sample") == vars(s)
                        and info.get("infra_confirmed") is True
                        and info.get("no_valid_answer") is True
                        and info["sha256"]
                        == digest(path.with_name(cid + ".infra.json"))
                    ):
                        proven[s] = info["sha256"]
        if proven.keys() != queue.keys():
            continue
        trigger = read(hold)["trigger"]
        evidence, other = [], []
        for item in trigger["isolated"]:
            s = ledger.Sample(**item)
            rid = used.get(("answer", s))
            if s.dataset != hold.name:
                break
            if not rid and s in proven:
                other.append(dict(released=proven[s]))
                continue
            if not rid:
                break
            (cid,) = [
                k for k, v in records[rid]["inputs"].items() if v["sample"] == item
            ]
            path = root / "runs" / rid / (cid + ".exhausted.json")
            if attempts[s] != MAX_ATTEMPTS or not path.exists():
                try:
                    detail = isolated_trigger(root, s, records[rid], cid)
                except (OSError, RuntimeError, ValueError, KeyError, IndexError):
                    detail = None
                if not detail:
                    break
                other.append(detail)
                continue
            incident = root / "quarantine" / s.path / "incident.json"
            proof = read(path)
            require(
                proof["sample"] == item
                and proof["run"] == rid
                and proof["attempt"] == MAX_ATTEMPTS
                and proof["infra_confirmed"]
                and proof["incident"] == digest(incident)
                and proof["answer"] == digest(evidence_path(root, s, proof))
            )
            evidence.append(digest(path))
        else:
            require(len(evidence) + len(other) >= trigger["threshold"] > 0)
            freeze(
                root / "recovery" / (digest(hold) + ".hold.json"),
                dict(hold=read(hold), exhausted=evidence, verified=other),
            )
            hold.unlink()


def recover(root, rows, records, used, progress, checked, config):
    """Check each terminal failure once. Reuse the ordinary pending queue and capacity."""
    released = []
    attempts = None
    for s in tuple(progress.quarantine):
        rid = used.get(("answer", s))
        if not rid or rid in progress.active or (s, rid) in checked:
            continue
        if attempts is None:
            attempts = counts(records)
        try:
            row = classify(root, s, records[rid], rows[s], attempts[s])
        except (OSError, RuntimeError, ValueError, KeyError, IndexError) as exc:
            # An inconclusive check cannot release ownership.
            from .errors import public

            write(
                root / "recovery" / (sha(encoded([rid, vars(s)])) + ".audit"),
                encoded(dict(run=rid, error=public(exc))),
                replace=True,
            )
            continue
        checked.add((s, rid))
        if row is None:
            continue
        require(0 < attempts[s] <= MAX_ATTEMPTS)
        if attempts[s] == MAX_ATTEMPTS:
            freeze(root / "runs" / rid / (row["id"] + ".exhausted.json"), row)
            continue
        plan = root / "recovery" / (sha(encoded(row)) + ".pending")
        freeze(plan, row)
        commit(root, plan)
        require(used.pop(("answer", s)) == rid)
        progress.waiting[s.dataset][s] = None
        progress.attempts[s.dataset] -= 1
        released.append(s)
    if released:
        from .progress import Journal

        journal = Journal(root, config)
        require(
            journal.scores == progress.scores
            and journal.quarantine == progress.quarantine - set(released)
        )
        progress.journal = journal
        progress.scores = journal.scores
        progress.count = journal.count
        progress.quarantine = journal.quarantine
    if any((root / "answer-holds").glob("*")):
        resume_verified_retries(
            root, progress.waiting, used, records, attempts or counts(records)
        )
    return released


def version(root, base):
    """Bind a controller-only upgrade to an already accepted manifest and receipts."""
    from . import campaign

    m = read(root / "manifest.json")
    require(read(root / "manifest.sha256") == digest(root / "manifest.json"))
    changed = {
        p: digest(base / p) for p, h in m["versions"].items() if digest(base / p) != h
    }
    require(
        set(changed)
        <= {
            "core/ledger.py",
            "core/controller.py",
            "core/recovery.py",
            "training/flash.py",
        }
    )
    changed["core/recovery.py"] = digest(base / "core/recovery.py")
    return dict(
        manifest=read(root / "manifest.sha256"),
        source_commit=campaign.source_version(),
        versions=changed,
    )


def activate(root):
    from . import controller
    from .prepare import BASE

    with ledger.locked(root):
        rows = ledger.manifest(root, BASE, archived=True)
        records = controller.receipts(root)
        controller.owners(root, records, rows)
        frozen = {
            str(p.relative_to(root)): digest(p)
            for pattern in (
                "runs/*/receipt.json",
                "*/*/sample_*/score.json",
                "*/*/sample_*/answer.json",
            )
            for p in root.glob(pattern)
        }
        proof = version(root, BASE)
        receipts = {
            rid: digest(root / "runs" / rid / "receipt.json") for rid in records
        }
        marker = root / "recovery-update.json"
        update = dict(
            proof, receipts=receipts, evidence=sha(encoded(sorted(frozen.items())))
        )
        previous = read(marker) if marker.exists() else None
        if previous:
            require(previous["manifest"] == proof["manifest"])
            require(all(receipts[k] == v for k, v in previous["receipts"].items()))
            if previous["source_commit"] == proof["source_commit"]:
                require(ledger.manifest(root, BASE) == rows)
                return
            update["previous"] = sha(encoded(previous))
            freeze(root / "recovery" / (update["previous"] + ".update.json"), previous)
        try:
            write(marker, encoded(update), replace=bool(previous))
            require(ledger.manifest(root, BASE) == rows)
            require(all(digest(root / path) == h for path, h in frozen.items()))
        except BaseException:
            if previous:
                write(marker, encoded(previous), replace=True)
            elif marker.exists() and read(marker) == update:
                marker.unlink()
            raise
        print("verified", root.name, len(rows), len(records), len(frozen), flush=True)


if __name__ == "__main__":
    activate(Path(sys.argv[1]).resolve())
