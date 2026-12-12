"""Exercise grading after interruption against a copied, frozen answer with outbound calls disabled."""

from live import D, G, private, ledger, read, grade, archive, need, freeze, sha
import os, shutil, tempfile
from pathlib import Path
from unittest.mock import patch


def drill(batch, dataset):
    import subprocess

    run = subprocess.run

    def parser(argv, **kwargs):
        need(
            dataset == "swe_smith"
            and argv
            == [
                private / "runtime/env/bin/python",
                "-B",
                G / "benchmarks/swe_smith/score.py",
            ]
        )
        return run(argv, **kwargs)

    src = D / batch
    rows = ledger.manifest(src, G, historical=True)
    s = next(
        s
        for s in rows
        if s.dataset == dataset and (src / s.path / "score.json").exists()
    )
    expected = (src / s.path / "score.json").read_bytes()
    origin = archive.material(src, s)
    with tempfile.TemporaryDirectory(dir=private) as tmp:
        base = Path(tmp)
        root = base / batch
        dest = root / s.path
        dest.mkdir(parents=True)
        for f in ("config.json", "schedule.json"):
            shutil.copyfile(src / f, root / f)
        for f in ("answer.json", "verification.json"):
            if (src / s.path / f).exists():
                shutil.copyfile(src / s.path / f, dest / f)
        with (
            patch.object(archive, "PRIVATE", base),
            patch(
                "socket.socket.connect",
                side_effect=AssertionError("unexpected network"),
            ) as network,
            patch("subprocess.run", side_effect=parser) as proc,
        ):
            shutil.copytree(origin, archive.material(root, s))
            # Interrupt after the score has been computed, immediately before persistence.
            with patch.object(
                grade, "record_score", side_effect=InterruptedError
            ) as save:
                try:
                    grade.grade(root, s, rows[s])
                except InterruptedError:
                    pass
                save.assert_called_once()
            score = dest / "score.json"
            need(not score.exists())
            grade.grade(root, s, rows[s])
            need(score.read_bytes() == expected)
            score.unlink()
            a = read(dest / "answer.json")["artifacts"]
            raw = (
                archive.packet(root, s, "answer")
                / a["identity"]["run"]
                / "archive.json"
            )
            raw.write_bytes(raw.read_bytes() + b" ")
            try:
                grade.grade(root, s, rows[s])
            except ValueError:
                pass
            else:
                raise AssertionError("mutated artifact accepted")
            need(not score.exists())
            network.assert_not_called()
            need(proc.call_count in ((0, 2) if dataset == "swe_smith" else (0,)))
            freeze(
                src / "checks" / ("recovery-" + dataset + ".json"),
                dict(
                    identity=a["identity"],
                    score_sha256=sha(expected),
                    replayed=True,
                    corrupt_unscored=True,
                    network_calls=0,
                    subprocess_calls=proc.call_count,
                ),
            )


def source_drill(batch, dataset):
    """Regrade with only SSH access to originals and private judge receipts."""
    from core import trajectories

    src = D / batch
    rows = ledger.manifest(src, G, historical=True)
    s = next(
        s
        for s in rows
        if s.dataset == dataset and (src / s.path / "score.json").exists()
    )
    expected = (src / s.path / "score.json").read_bytes()
    proof = read(src / s.path / "answer.json")["artifacts"]
    rid = proof["identity"]["run"]
    origin = archive.material(src, s)
    need(
        proof["source"]["verified"]
        and not (origin.parents[1] / "trajectories").exists()
    )
    with tempfile.TemporaryDirectory(dir=private) as tmp:
        base = Path(tmp)
        root = base / batch
        for f in [
            Path("config.json"),
            Path("schedule.json"),
            s.path / "answer.json",
            Path("runs") / rid / "receipt.json",
        ]:
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / f, root / f)
        with (
            patch.object(archive, "PRIVATE", base),
            patch(
                "socket.socket.connect",
                side_effect=AssertionError("unexpected outbound request"),
            ) as network,
        ):
            shutil.copytree(origin, archive.material(root, s))
            with patch.object(
                grade, "record_score", side_effect=InterruptedError
            ) as save:
                try:
                    grade.grade(root, s, rows[s])
                except InterruptedError:
                    pass
                save.assert_called_once()
            need(not (root / s.path / "score.json").exists())
            grade.grade(root, s, rows[s])
            need((root / s.path / "score.json").read_bytes() == expected)
            row = trajectories.index_row(trajectories.scored(root, s))
            need(row["path"] == proof["source"]["path"])
            network.assert_not_called()
            freeze(
                src / "checks" / ("recovery-" + dataset + ".json"),
                dict(
                    identity=proof["identity"],
                    score_sha256=sha(expected),
                    agenticfs=True,
                    replayed=True,
                    model_requests=0,
                ),
            )


def step_limit(batch):
    root = D / batch
    with ledger.locked(root):
        rows = ledger.manifest(root, G, historical=True)
        for s, meta in rows.items():
            incident = root / "quarantine" / s.path / "incident.json"
            if not incident.exists() or read(incident)["incident"]["stage"] != "grade":
                continue
            a = read(root / s.path / "answer.json")
            raw, _ = grade.original(root, s, a["artifacts"], "answer")
            if not raw["receipt"].get("step_limit_reached"):
                continue
            spec = read(archive.material(root, s) / "inputs/task_spec.json")
            need(
                grade.stop(raw) == "step_limit"
                and raw["receipt"]["steps"] == spec["max_steps"]
            )
            target = root / "checks/resolved" / s.path
            target.mkdir(parents=True, exist_ok=True)
            freeze(target / "incident.json", read(incident))
            grade.grade(root, s, meta)
            result = read(root / s.path / "score.json")["result"]
            need(result["label"] == "step_limit" and result["score"] == 0)
            freeze(
                target / "resolution.json",
                dict(
                    identity=a["identity"],
                    archive_sha256=a["artifacts"]["archive_sha256"],
                    steps=spec["max_steps"],
                    result=result,
                    grader_sha256=sha(Path(grade.__file__).read_bytes()),
                    additional_generation=0,
                ),
            )
            incident.unlink()
            incident.parent.rmdir()


def science(batch):
    need("science" in read(G / "benchmarks/dr_tulu2/source.json")["active_splits"])
    from live import ROOT

    root = D / batch
    frozen = ROOT / (".task13-runtime-" + read(root / "runtime.json")["sha256"])
    with ledger.locked(root):
        rows = ledger.manifest(root, frozen)
        (s,) = rows
        need(s.dataset == "dr_tulu2")
        adapter = Path("benchmarks/dr_tulu2/__init__.py")
        original = (frozen / adapter).read_bytes()
        current = (G / adapter).read_bytes()
        need(
            original.replace(
                b"max_completion_tokens=8192", b"max_completion_tokens=65536", 1
            )
            == current
        )
        incident = root / "quarantine" / s.path / "incident.json"
        need(read(incident)["incident"]["error"] == "JudgeExhausted")
        a = read(root / s.path / "answer.json")
        raw, _ = grade.original(root, s, a["artifacts"], "answer")
        need(raw["answer"].strip())
        target = root / "checks/resolved" / s.path
        freeze(target / "incident.json", read(incident))
        judge = archive.material(root, s) / s.path.name / "judge"
        old = judge.with_name("judge-8192")
        src = old if old.exists() else judge
        replies = [read(src / f"{i}.json") for i in range(3)]
        need(
            all(
                r["finish"] == "length" and r["usage"]["completion_tokens"] == 8192
                for r in replies
            )
        )
        if not old.exists():
            judge.rename(old)
        grade.grade(root, s, rows[s])
        result = read(root / s.path / "score.json")["result"]
        need(len(result["matched"]) == len(result["weights"]) > 0)
        freeze(
            target / "resolution.json",
            dict(
                identity=a["identity"],
                archive_sha256=a["artifacts"]["archive_sha256"],
                additional_generation=0,
                prior_truncated=len(replies),
                previous_limit=8192,
                judge_limit=65536,
                adapter_sha256=sha(current),
                score=result["score"],
            ),
        )
        incident.unlink()
        incident.parent.rmdir()


def retire_split(batch):
    from core import reconcile
    from core.files import write
    from live import ROOT
    import difflib

    root = D / batch
    version = read(root / "runtime.json")
    frozen = ROOT / (".task13-runtime-" + version["sha256"])
    with ledger.locked(root):
        rows = ledger.manifest(root, frozen)
        need({s.dataset for s in rows} == {"deepcoder"})
        # Validate the immutable generation manifest against its original tree.
        # Record the sole controller change used for post-run ownership checks.
        original = (frozen / "core/controller.py").read_text()
        current = (G / "core/controller.py").read_text()
        need(
            (G / "core/reconcile.py").read_bytes()
            == (frozen / "core/reconcile.py").read_bytes()
        )
        delta = "".join(
            difflib.unified_diff(
                original.splitlines(True),
                current.splitlines(True),
                "frozen/controller.py",
                "reconciliation/controller.py",
            )
        )
        write(root / "checks/ownership.patch", delta.encode())
        with patch.object(reconcile, "BASE", frozen):
            reconcile.retire(root, {"deepcoder": {"score": (0, 1)}})
        freeze(
            root / "checks/ownership.json",
            dict(
                runtime=version["sha256"],
                controller=sha(current.encode()),
                patch=sha(delta.encode()),
                runs=len(reconcile.receipts(root)),
                samples=len(rows),
            ),
        )


def failed_answers():
    """Classify archived error stops by allowlisted signals without copying bodies."""
    import json, shlex
    from live import encoded

    code = r"""
import json,sys,re,hashlib,pathlib
ref=json.load(sys.stdin)
signals=[]
for p in sorted((pathlib.Path(ref['path'])/'state').glob('*.jsonl')):
 raw=p.read_bytes()
 if hashlib.sha256(raw).hexdigest() not in ref['sources'].values():continue
 for line in raw.splitlines():
  if not line.strip():continue
  m=json.loads(line).get('message',{})
  if m.get('stopReason')!='error':continue
  e=m.get('errorMessage','')
  flags=re.findall(r'(?i)\b(?:400|401|403|405|408|413|429|500|502|503|504)\b|timed out|timeout|connection reset|security|blocked|quota|overload|context length|cancelled|aborted|aliyun',e)
  signals.append(dict(sha256=hashlib.sha256(e.encode()).hexdigest(),flags=sorted(set(x.lower() for x in flags)),content=bool(m.get('content'))))
print(json.dumps(signals))
"""
    for answer in D.glob("round4-*/*/*/sample_1/answer.json"):
        root = answer.parents[3]
        s = ledger.Sample(**read(answer)["sample"])
        p = root / "quarantine" / s.path / "incident.json"
        target = root / "checks/errors" / (sha(encoded(vars(s))) + ".json")
        answer = root / s.path / "answer.json"
        if target.exists() or not answer.exists():
            continue
        proof = read(answer)["artifacts"]
        if proof["stop"] != "error":
            continue
        a, files = grade.original(root, s, proof, "answer")
        need(a["source"]["verified"])
        errors = json.loads(
            archive.ssh("python3 -c " + shlex.quote(code), encoded(a["source"]))
        )
        flags = {x for e in errors for x in e["flags"]}
        blocked = {"405", "security", "blocked"} <= flags
        freeze(
            target,
            dict(
                sample=vars(s),
                identity=proof["identity"],
                archive_sha256=proof["archive_sha256"],
                incident_sha256=sha(p.read_bytes()) if p.exists() else None,
                answer_chars=len(a["answer"].strip()),
                files=len(files),
                calls=len(a["calls"]),
                errors=errors,
                security_rejection=blocked,
            ),
        )
        print(root.name, s.dataset, target.name, sorted(flags))


def transport(batch, replacement):
    """Authorize one linked reroute only after terminal, empty transport failures."""
    from live import abra, encoded
    from core.dispatch import TERMINAL
    import json, shlex

    root = D / batch
    with ledger.locked(root):
        (rec_path,) = root.glob("runs/*/receipt.json")
        rec = read(rec_path)
        rid = rec["run_id"]
        status = abra.cli("status", rid, "--json")
        need(status["runId"] == rid and status["status"] in TERMINAL)
        (item,) = read(rec_path.parent / "observed.json")["cases"]
        need(item["state"] == "failed" and rec["kind"] == "answer")
        s = ledger.Sample(**rec["inputs"][item["id"]]["sample"])
        need(not (root / s.path / "score.json").exists())
        proof = read(rec_path.parent / (item["id"] + ".archive.json"))
        path = archive.packet(root, s, "answer") / rid / "archive.json"
        need(sha(path.read_bytes()) == proof["archive_sha256"])
        a = read(path)
        need(
            proof["identity"]["run"] == rid
            and proof["stop"] == "error"
            and not proof["files"]
        )
        need(
            not a["calls"]
            and not a["tools"]
            and not a["tool_events"]
            and not a["ready_matches"]
        )
        need(a["source"]["verified"] and archive.read_source(root, s, proof, a) == "")
        code = r"""
import json,sys,re,hashlib,pathlib
ref=json.load(sys.stdin)
errors=[]
for p in sorted((pathlib.Path(ref["path"])/"state").glob("*.jsonl")):
 raw=p.read_bytes()
 rows=[json.loads(l) for l in raw.splitlines() if l.strip()]
 if not rows or rows[0].get("type")!="session":continue
 assert hashlib.sha256(raw).hexdigest() in ref["sources"].values()
 for row in rows:
  m=row.get("message",{})
  if m.get("role")!="assistant":continue
  assert m["stopReason"]=="error" and not m.get("content")
  e=m.get("errorMessage","")
  match=re.search(r"\b(408|502|504)\b",e)
  assert match and (match[1]=="408" or "timed out" in e.lower())
  errors.append(int(match[1]))
print(json.dumps(errors))
"""
        errors = json.loads(
            archive.ssh("python3 -c " + shlex.quote(code), encoded(a["source"]))
        )
        need(len(errors) == len(a["assistants"]) > 0)
        need(len(errors) == sum(k == "abra.request" for k, v in a["wire"]))
        evidence = dict(
            identity=proof["identity"],
            sample=vars(s),
            archive_sha256=proof["archive_sha256"],
            empty_errors=errors,
            answer_chars=0,
            calls=0,
            terminal=status["status"],
            replacement=replacement,
            reason="transport timeout before any output",
        )
        freeze(root / "checks/transport-audit.json", evidence)
        if replacement:
            need(s.dataset == "ifbench" and replacement == "round3-ifbench")
            rest = read(root / "schedule.json")["ids"]
            need(
                rest.pop(s.dataset) == [s.case]
                and rest == read(D / "round3-public/schedule.json")["ids"]
            )
            freeze(
                root / "pause-controller", dict(moved=["round3-public", replacement])
            )
            freeze(private / (replacement + ".json"), {s.dataset: [s.case]})
        print(batch, errors)


def historical_sources():
    """Compare frozen answers with compact references, without copying journals."""
    from live import abra
    import traceback

    results = []
    for root in sorted(D.glob("alignment-*")):
        if not (root / "checks/acceptance.json").exists():
            continue
        for sample in ledger.manifest(root, G, historical=True):
            path = root / sample.path
            if not (path / "score.json").exists():
                continue
            ident = read(path / "answer.json")["identity"]
            rid = ident["run"]
            row = dict(batch=root.name, dataset=sample.dataset, identity=ident)
            results.append(row)
            try:
                rec = read(root / "runs" / rid / "receipt.json")
                (meta,) = [
                    v for v in rec["inputs"].values() if v["sample"] == vars(sample)
                ]
                old = read(
                    archive.packet(root, sample, "answer") / rid / "archive.json"
                )
                spec = read(
                    archive.inputs(root, sample, "answer", meta["backend"])
                    / "task_spec.json"
                )
                request = dict(
                    root=archive.analysis_host.sessions(read(root / "config.json")),
                    sessionId=ident["session"],
                    taskId=ident["task"],
                    executionId=ident["execution"],
                    spec=spec,
                    files=meta["files"],
                    index_only=True,
                    skip_files=True,
                )
                (current,) = archive.fetch([request])
                need(
                    not {"trajectory", "answer"} & current.keys()
                    and not current.get("files")
                )
                ref = current["source"]
                need(
                    ref["verified"]
                    and all(
                        ref[k] == ident[k] for k in ("session", "task", "execution")
                    )
                )
                need(current["answer_sha256"] == sha(old["answer"].encode()))
                need(all(current[k] == old[k] for k in ("images", "users", "receipt")))
                row.update(
                    verified=True,
                    images=len(current["images"]),
                    compactions=ref["compactions"],
                )
            except Exception as exc:
                row.update(
                    verified=False,
                    error=type(exc).__name__,
                    line=traceback.extract_tb(exc.__traceback__)[-1].lineno,
                )
    freeze(
        D / "checks/round3" / ("sources-" + abra.now().replace(":", "-") + ".json"),
        results,
    )
    print(len(results), sum(r["verified"] for r in results))
    need(results and all(r["verified"] for r in results))


def rejected_turns(source, assistants):
    """Read only redacted failure facts from the exact indexed Pi journal."""
    import json, shlex
    from live import encoded

    code = r"""
import json,sys,re,hashlib,pathlib
ref=json.load(sys.stdin)
(digest,)=ref["sources"].values()
matches=[b for p in (pathlib.Path(ref["path"])/"state").glob("*.jsonl")
         if hashlib.sha256(b:=p.read_bytes()).hexdigest()==digest]
(data,)=matches
turns=[]
for line in data.splitlines():
 if not line.strip():continue
 m=json.loads(line).get("message",{})
 if m.get("role")!="assistant":continue
 e=m.get("errorMessage","")
 rejected=(m["stopReason"]=="error" and m.get("content")==[] and
           re.search(r"\b405\b",e) and "security" in e.lower() and "blocked" in e.lower())
 turns.append([m["stopReason"],hashlib.sha256(e.encode()).hexdigest() if rejected else None])
print(json.dumps(turns))
"""
    need(source["verified"])
    turns = json.loads(archive.ssh("python3 -c " + shlex.quote(code), encoded(source)))
    need([t[0] for t in turns] == [m["stopReason"] for m in assistants])
    errors = []
    for i, (stop, digest) in enumerate(turns):
        if stop == "error":
            need(digest and len(digest) == 64)
            errors.append(dict(index=i, http=405, error_sha256=digest))
    need(errors)
    return errors


def security_replay(root, s, meta, issue):
    """Recheck empty rejected turns and preserve the on-site verifier's reward."""
    import accept
    from live import ROOT, abra, adapter, encoded
    from backends import audit

    need(s.dataset in ("tmax", "swe_rebench") and issue["stage"] == "audit")
    path = root / issue["unvalidated_archive"]
    proof = read(path)
    ident = proof["identity"]
    rid = ident["run"]
    rec = read(path.parent / "receipt.json")
    status = abra.cli("status", rid, "--json")
    need(status["runId"] == rid)
    cases = status.get("result") or (status.get("progress") or {}).get("cases", [])
    (item,) = [v for v in cases if v["id"] + ".archive.json" == path.name]
    need(item["state"] in ("completed", "failed"))

    need(item["sessionId"] == ident["session"] and item["taskId"] == ident["task"])
    need(
        item["state"] == proof["platform"]
        and item["revision"] == proof["profile_revision"]
    )
    raw, files = grade.original(root, s, proof, "answer")
    need(proof["stop"] == raw["receipt"]["stop_reason"] == "error")
    need(grade.stop(raw) is None and raw["receipt"]["kill_ok"])
    if s.dataset == "tmax":
        need(files["test.log"])
    else:
        need({"report.json", "test_results.json", "reward.txt"} <= files.keys())
        need(
            raw["receipt"]["command_exit"] == 0
            and not raw["receipt"]["verifier_issues"]
        )

    errors = rejected_turns(proof["source"], raw["assistants"])
    skipped = {e["index"] for e in errors}

    # Use the frozen validator in this standalone process. Intercept its two
    # ledger writes. The skip annotation affects only in-memory context replay.
    def audit_rejected(a, *args):
        need(a["assistants"] == raw["assistants"])
        turns = [
            dict(m, empty_transport=True) if i in skipped else m
            for i, m in enumerate(a["assistants"])
        ]
        audit.audit(dict(a, assistants=turns), *args)

    with (
        patch.object(archive, "audit", side_effect=audit_rejected) as checked,
        patch.object(archive, "record_answer") as recorded,
        patch.object(archive, "freeze") as validated,
    ):
        archive.validate(root, rec, item, proof)
        checked.assert_called_once()
        recorded.assert_called_once_with(root, s, ident, proof, proof["stop"])
        validated.assert_called_once()
    answer = dict(
        sample=vars(s), identity=ident, artifacts=proof, termination=proof["stop"]
    )
    folder = archive.material(root, s)
    spec = read(folder / "inputs/task_spec.json")
    accept.expansion_wire(root, s, meta, raw, answer, spec, independent=True)
    contexts = proof["source"]["contexts"]
    tools = sorted(raw["receipt"]["active_tools"])
    need(contexts and all(ctx["tools"] == tools for ctx in contexts))
    need(all(v["tools"] == len(tools) for k, v in raw["wire"] if k == "abra.request"))
    ref = folder / "reference.json"
    need(sha(ref.read_bytes()) == meta["reference"])
    mod, lock, _ = adapter(s.dataset)
    runtime = read(root / "runtime.json")["sha256"]
    frozen = ROOT / (".task13-runtime-" + runtime)
    for module in (mod, grade, archive, audit):
        code = Path(module.__file__)
        need(sha((frozen / code.relative_to(G)).read_bytes()) == sha(code.read_bytes()))
    source_path = frozen / Path(mod.__file__).relative_to(G).parent / "source.json"
    lock = read(source_path)
    result = mod.grade(read(ref), raw, files, src=grade.SOURCES, lock=lock)
    reward = int(files["reward.txt"])
    need(result["score"] == reward in (0, 1))
    pointer = accept.security_link(root, s)
    if pointer.exists():
        link = read(pointer)
        prior = read(D / link["evidence"])
        need(
            prior["empty_errors"] == errors
            and prior["result"] == result
            and prior["original_reward"] == reward
        )
        need(accept.adjudication(root, s)["replay_result"] == result)
        return
    version = dict(
        code={
            m.__name__: sha(Path(m.__file__).read_bytes())
            for m in (mod, grade, archive, audit)
        },
        recovery=sha(Path(__file__).read_bytes()),
        lock=sha(encoded(lock)),
        runtime=read(root / "runtime.json")["sha256"],
        exception="Only hash-verified empty HTTP 405 security errors are skipped in Pi context replay.",
    )
    key = sha(encoded(version))
    out = pointer.parent / key / pointer.stem
    freeze(out.parent / "version.json", version)
    freeze(out / "answer.json", answer)
    link = dict(
        reason="security_rejection_empty_turn",
        executed=len(raw["tools"]),
        rejected_turns=len(errors),
        answer_sha256=sha(encoded(answer)),
    )
    evidence = out / "result.json"
    freeze(
        evidence,
        dict(
            **link,
            issue=issue,
            manifest=read(root / "manifest.sha256"),
            version=key,
            empty_errors=errors,
            wire_rechecked=True,
            additional_generation=0,
            original_reward=reward,
            result=result,
            limitation="Original wire validation rejected omitted empty 405 turns. On-site tests were not rerun.",
        ),
    )
    freeze(
        pointer,
        dict(
            **link,
            evidence=str(evidence.relative_to(D)),
            sha256=sha(evidence.read_bytes()),
        ),
    )
    accept.adjudication(root, s)


def security_batches(names):
    import accept, traceback
    from live import abra

    failures = 0
    for name in names:
        root = D / name
        need(root.parent == D and root.name.startswith("round4-"))
        abra.preflight(read(root / "config.json"))
        _, rows = accept.expansion_batch(root)
        for s, meta in rows.items():
            if s.dataset not in ("tmax", "swe_rebench"):
                continue
            issue = accept.unresolved(root, s)
            if not issue or "unvalidated_archive" not in issue:
                continue
            try:
                security_replay(root, s, meta, issue)
                print(name, accept.adjudication(root, s)["replay_result"]["score"])
            except Exception as exc:
                failures += 1
                print(
                    name,
                    type(exc).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)
                    ],
                )
    need(not failures)


def round5_workplace(names):
    """Resolve schema-rejected calls using the archived first actions and reward."""
    from collections import Counter
    import accept
    from rescore import workplace_replay

    totals = Counter()
    for name in names:
        need(Path(name).name == name and name.startswith("round5-"))
        batch = D / name
        need(read(batch / "config.json").get("score_protocol") == grade.TASK13_ROUND5)
        rows = ledger.manifest(batch, G, historical=True)
        for path in sorted(batch.glob("quarantine/workplace/*/sample_*/incident.json")):
            incident = read(path)
            if incident["incident"]["stage"] != "grade":
                continue
            s = ledger.Sample(**incident["sample"])
            need(s in rows and path == batch / "quarantine" / s.path / "incident.json")
            try:
                proof = read(batch / s.path / "answer.json")["artifacts"]
                raw, _ = grade.original(batch, s, proof, "answer")
                need(not grade.stop(raw, protocol=grade.TASK13_ROUND5))
                issue = accept.adjudication(batch, s, reread=True)
                if "replay_result" not in issue:
                    workplace_replay(batch, s, rows[s])
                    issue = accept.adjudication(batch, s, reread=True)
                totals["verified"] += 1
                totals["score_sum"] += issue["replay_result"]["score"]
            except Exception as exc:
                totals["pending"] += 1
                print(name, sha(s.case.encode()), type(exc).__name__, flush=True)
    print(dict(totals), flush=True)
    need(names and not totals["pending"])


if __name__ == "__main__":
    import sys

    os.umask(0o077)
    if sys.argv[1] == "round5-workplace":
        try:
            round5_workplace(sys.argv[2:])
        except Exception as exc:
            raise SystemExit(type(exc).__name__) from None
    elif sys.argv[1] == "security-replay":
        try:
            security_batches(sys.argv[2:])
        except Exception as exc:
            raise SystemExit(type(exc).__name__) from None
    elif sys.argv[1] == "failed-answers":
        failed_answers()
    elif sys.argv[1] == "transport":
        transport(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    elif sys.argv[1] == "historical-sources":
        historical_sources()
    elif sys.argv[1] == "source":
        source_drill(*sys.argv[2:])
    elif sys.argv[1] == "retire-split":
        retire_split(sys.argv[2])
    elif sys.argv[1] == "science":
        science(sys.argv[2])
    elif sys.argv[1] == "step-limit":
        step_limit(sys.argv[2])
    else:
        drill(*sys.argv[1:])
