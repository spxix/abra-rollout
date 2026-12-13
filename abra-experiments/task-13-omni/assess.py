"""Replay archived grades and audit source journals. Only digests and counts leave the host."""

import base64, concurrent.futures, inspect, io, json, os, shlex, subprocess, sys, traceback, zipfile
from pathlib import Path
from experiment import D, G, ROOT, read, encoded, freeze, sha, ledger, require as need
from sample import hashobj, TRAIN
from selection import complete, selection
from core.errors import InconclusiveVerifier
from backends import analysis_host, collect, abra
from core import archive, replay, trajectories
import k3

TOKENIZER = "da094bfd4ff32e85095ea62be5cf1f683bf6ff214767a6bf592419e53f5dd743"


def tokenizer_bundle(wheels):
    lock = read(D / "data/tokenizer.json")
    need(hashobj(lock) == TOKENIZER)
    joined = "import json,hashlib\nfrom pathlib import Path\n" + "\n".join(
        inspect.getsource(f)
        for f in (collect.require, collect.sha, collect.join_sessions)
    )
    need(sha(joined.encode()) == lock["join"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("joined.py", joined)
        z.write(k3.__file__, "k3.py")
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


def original(root, s, c):
    folder = root / s.path
    answer = read(folder / "answer.json")
    proof = answer["artifacts"]
    rid = answer["identity"]["run"]
    run = root / "runs" / rid
    rec = read(run / "receipt.json")
    (cid,) = [k for k, v in rec["inputs"].items() if v["sample"] == vars(s)]
    need(
        proof == read(run / (cid + ".validated.json"))
        and proof["identity"] == answer["identity"]
    )
    source = proof["source"]
    ident = proof["identity"]
    expected = Path(analysis_host.sessions(c)) / ident["session"]
    if ident["layout"] == "attempt":
        expected = expected / ".attempts" / ident["execution"]
    need(
        source["verified"]
        and str(expected) == source["path"]
        and all(source[k] == ident[k] for k in ("session", "task", "execution"))
    )
    need(
        all(
            Path(name).name == name and name.endswith(".jsonl")
            for name in source["sources"]
        )
    )
    url = abra.provider(c, sandbox=True)["baseUrl"].rstrip("/")
    need(
        rec["commit"] == c["commit"]
        and rec["image"] == c["image"]
        and sha(url.encode()) == rec["endpoint_sha256"]
    )
    if c["model"] == "google/gemini-4-carbon":
        need(
            url.startswith("https://")
            and url.endswith("/onerouter/v2")
            and c["thinking_level"] == "high"
        )
    return proof


def cache_path(root, s, name, cache):
    if cache is None:
        return root / s.path / name
    return cache / root.name / sha(encoded(vars(s))) / name


def measurement(root, c, inputs, cache=None):
    todo = [s for s in inputs if not cache_path(root, s, "length.json", cache).exists()]
    if not todo:
        return
    bundle = tokenizer_bundle(ROOT / ".local/omni/tokenizer-wheels")

    def measure(chunk):
        jobs = [inputs[s]["source"] for s in chunk]
        result = json.loads(
            analysis_host.ssh(
                "umask 077; python3 -B -c " + shlex.quote(k3.BOOT),
                encoded(dict(code=bundle, jobs=jobs)),
                timeout=1800,
            )
        )
        need(isinstance(result, list))
        for s, job, value in zip(chunk, jobs, result, strict=True):
            if "error" in value:
                print(
                    "trace",
                    sha(encoded(vars(s)))[:12],
                    value["error"],
                    value.get("lines"),
                    flush=True,
                )
                continue
            need(
                not value.keys() - {"trace", "k3"}
                and all(
                    type(n) in (int, float) and n >= 0
                    for a in value.values()
                    for n in a.values()
                )
            )
            freeze(
                cache_path(root, s, "length.json", cache),
                dict(
                    **value,
                    source=sha(encoded(job)),
                    worker=sha(Path(k3.__file__).read_bytes()),
                    tokenizer=TOKENIZER,
                ),
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(measure, (todo[i : i + 40] for i in range(0, len(todo), 40))))


def recheck(root, s, meta, proof, cache=None):
    folder = root / s.path
    target = cache_path(root, s, "replay.json", cache)
    score = read(folder / "score.json")
    judge = archive.material(root, s) / s.path.name / "judge"
    fields = dict(
        sample_sha256=sha(encoded(vars(s))),
        source=sha(encoded(proof["source"])),
        answer=sha((folder / "answer.json").read_bytes()),
        ref=meta["reference"],
        score=sha((folder / "score.json").read_bytes()),
        manifest=read(root / "manifest.sha256"),
        judge=sha(encoded(read(root / "schedule.json")["judge"])),
        calls={
            p.name: sha(p.read_bytes())
            for p in sorted(judge.glob("*"))
            if p.suffix in (".json", ".request")
        },
        replay=sha(Path(replay.__file__).read_bytes()),
    )
    if not target.exists():
        need(score["sample"] == vars(s) and score["answer_sha256"] == fields["answer"])
        try:
            need(replay.recorded_score(root, s, meta) == score["result"])
        except InconclusiveVerifier as exc:
            if cache is None:
                raise
            # Historical scores stay immutable. Flag an inconclusive replay separately.
            return exc.tag
        freeze(target, fields)
    need(read(target) == fields)
    return None


def filtered_attempt(root, s, meta):
    """Reconcile a rejected text response when Pi retained an undelivered fragment."""
    from core import grade

    folder = root / s.path
    incident = root / "quarantine" / s.path / "incident.json"
    issue = read(incident)
    answer = read(folder / "answer.json")
    proof = original(root, s, read(root / "config.json"))
    raw, files = grade.original(root, s, proof, "answer")
    need(issue["sample"] == answer["sample"] == vars(s))
    need(issue["incident"]["stage"] == "grade" and not (folder / "score.json").exists())
    need(not files and not raw["tools"] and not raw["calls"] and not raw["stops"])
    need(
        raw["answer"].strip() and not raw["ready_matches"] and not raw["ready_conflict"]
    )
    need(proof["platform"] == "failed" and raw["receipt"]["stop_reason"] == "error")
    need(not grade.incomplete_reason(raw))
    need([v["status"] for k, v in raw["wire"] if k == "abra.http"] == [200])
    need(
        [v.get("finish_reason") for k, v in raw["wire"] if k == "abra.response"]
        == ["content_filter"]
    )
    # Check the actual delivery events for this task. Do not use the partial text as a submission.
    script = """import sys, pathlib, json
p=pathlib.Path(sys.argv[1])/'.puck/journal'
events=[x['event'] for f in p.glob('*.jsonl') for x in map(json.loads,f.open()) if x['event'].get('runId')==sys.argv[2]]
print(json.dumps([e['type'] for e in events]))"""
    events = json.loads(
        analysis_host.ssh(
            "python3 -c "
            + shlex.quote(script)
            + " "
            + shlex.join([proof["source"]["path"], proof["identity"]["task"]])
        )
    )
    need(events == ["run.started", "run.failed"])
    base = archive.material(root, s)
    need(sha((base / "reference.json").read_bytes()) == meta["reference"])
    need(not list((base / s.path.name / "judge").glob("*.request")))
    result = dict(score=0, label="content_filter", origin="independent_replay")
    freeze(
        folder / "adjudication.json",
        dict(
            sample=vars(s),
            identity=proof["identity"],
            manifest=read(root / "manifest.sha256"),
            answer_sha256=sha((folder / "answer.json").read_bytes()),
            archive_sha256=proof["archive_sha256"],
            incident_sha256=sha(incident.read_bytes()),
            reference=meta["reference"],
            method="filtered_attempt",
            version=sha(inspect.getsource(filtered_attempt).encode()),
            events=events,
            fragment_sha256=raw["answer_sha256"],
            additional_generation=0,
            result=result,
        ),
    )
    return result


def check(root, pilot=False, *, cache=None):
    c = read(root / "config.json")
    analysis_host.configure(c)
    rows = ledger.manifest(root, G, historical=cache is not None)
    schedule = read(root / "schedule.json")
    units = {
        (g["dataset"], case): u
        for u, g in schedule["units"].items()
        for case in g["ids"]
    }
    inputs = {
        s: original(root, s, c)
        for s in rows
        if (root / s.path / "answer.json").exists()
    }
    scored = [s for s in inputs if (root / s.path / "score.json").exists()]
    print(
        root.name,
        "planned,archived,scored",
        len(rows),
        len(inputs),
        len(scored),
        flush=True,
    )
    if pilot:
        need(len(scored) == len(rows))

    def verify(s):
        try:
            return recheck(root, s, rows[s], inputs[s], cache)
        except Exception as exc:
            problem(s, exc)
            raise

    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        f = pool.submit(measurement, root, c, inputs, cache)
        issues = dict(zip(scored, pool.map(verify, scored), strict=True))
        f.result()
    summaries = []
    for s, proof in inputs.items():
        path = root / s.path
        stamp = read(cache_path(root, s, "length.json", cache))
        if cache is not None:
            prior = read(path / "length.json")
            need(
                stamp["k3"] == prior["k3"]
                and stamp["tokenizer"] == prior["tokenizer"] == TOKENIZER
            )
        packet = (
            archive.packet(root, s, "answer")
            / proof["identity"]["run"]
            / "archive.json"
        )
        data = packet.read_bytes()
        need(sha(data) == proof["archive_sha256"])
        original_packet = json.loads(data)
        need(
            stamp["source"] == sha(encoded(proof["source"]))
            and stamp["worker"] == sha(Path(k3.__file__).read_bytes())
        )
        trace = stamp["trace"]
        counts = stamp["k3"]
        if c["model"] == "google/gemini-4-carbon":
            need(trace.get("transport", 0) > 0)
        ident = proof["identity"]
        score = read(path / "score.json")["result"] if s in scored else {}
        separate = path / "adjudication.json"
        if separate.exists():
            from workplace import workplace_replay

            need(s not in scored)
            if read(separate).get("method") == "filtered_attempt":
                score = filtered_attempt(root, s, rows[s])
            else:
                score = workplace_replay(root, s, rows[s])

        result = dict(
            item=units[s.dataset, s.case],
            sample_sha256=sha(encoded(vars(s))),
            batch=root.name,
            identity=ident,
            archive_run=ident["run"],
            attempts=[dict(run=ident["run"], trace=trace, archive_verified=True)],
            score=score.get("score"),
            incomplete=score.get("incomplete"),
            replay_verified=bool(score) and not issues.get(s),
            ready_matches=original_packet["ready_matches"]
            and not original_packet.get("ready_conflict"),
            k3=counts,
            k3_consistent=(
                counts.get("assistant_turns") == trace.get("turns")
                and counts.get("missing_thinking_turns") == trace.get("missing")
            ),
            usage=proof.get("usage"),
            termination=proof["stop"],
            timing=proof.get("timing"),
            archive_sha256=proof["archive_sha256"],
            original=proof["source"]["path"],
        )
        if issues.get(s):
            result["verification_issue"] = issues[s]
        result["complete"] = complete(result)
        if separate.exists():
            result["adjudication_sha256"] = sha(separate.read_bytes())
        if result["item"] in TRAIN:
            result.update(selection(result))
        summaries.append(result)
        if pilot:
            need(
                trace["turns"]
                and trace["requests"]
                and result["k3_consistent"]
                and not trace["unpaired"]
            )
            print(
                result["item"],
                ident["run"],
                "score",
                result["score"],
                "requests/calls/images",
                trace["requests"],
                trace["calls"],
                counts["images"],
                "missing",
                trace["missing"],
                flush=True,
            )
    if pilot:
        need(all(r["replay_verified"] for r in summaries))
        if c["model"] == "google/gemini-4-carbon":
            need(
                any(r["k3"]["images"] for r in summaries)
                and any(
                    r["attempts"][0]["trace"]["calls"]
                    and r["attempts"][0]["trace"]["requests"] > 1
                    for r in summaries
                )
            )
    return rows, summaries


def offline_export(root, rows, cache):
    from types import SimpleNamespace

    target = cache / root.name / "export.json"
    if not target.exists():
        args = SimpleNamespace(
            dataset=None,
            quarantine=False,
            min_score=float("-inf"),
            max_score=float("inf"),
            min_variance=None,
            clean=False,
        )
        freeze(target, trajectories.export(root, rows, {}, args))
    return read(target)


def verify_export(root, rows, results, info):
    indexed = {r["sample_sha256"]: r for r in results}
    assessed = {
        s: indexed[sha(encoded(vars(s)))]
        for s in rows
        if sha(encoded(vars(s))) in indexed
    }
    need(len(assessed) == len(results))
    count = trajectories.verify_index(root, rows, info, assessed=assessed)
    need(count == sum(r["score"] is not None for r in results))
    return count


def finish(root, pilot=False):
    from experiment import is_pilot

    need(is_pilot(root) == pilot)
    rows, results = check(root, pilot)
    for action in ("report", "export"):
        out = subprocess.run(
            [sys.executable, "-B", G / "rollout", action, root], capture_output=True
        )
        need(out.returncode == 0)
    info = json.loads(out.stdout)
    count = verify_export(root, rows, results, info)
    independent = sum("adjudication_sha256" in r for r in results)
    raw = b"".join(trajectories.line(r) for r in results)
    from core.files import write

    index = root / "checks" / ("index-" + sha(raw) + ".jsonl")
    write(index, raw)
    record = dict(
        accepted=True,
        commit=read(root / "config.json")["commit"],
        manifest_sha256=read(root / "selection.json")["manifest_sha256"],
        export=info,
        index=index.name,
        verified=count,
        **({"independent": independent} if independent else {}),
        selected=sum(bool(r.get("selected")) for r in results),
    )
    freeze(root / "checks" / ("accepted.json" if pilot else "assessment.json"), record)
    print(root.name, "verified", count, "selected", record["selected"], flush=True)


def problem(s, exc):
    print(
        sha(encoded(vars(s)))[:12] if s else "batch",
        type(exc).__name__,
        [
            (Path(f.filename).name, f.lineno)
            for f in traceback.extract_tb(exc.__traceback__)[-7:]
        ],
        flush=True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        action, name = sys.argv[1:]
        root = D / name
        need(root.resolve().parent == D)
        if action == "audit":
            check(root)
        elif action in ("pilot", "finish"):
            finish(root, action == "pilot")
        else:
            raise ValueError("command")
    except Exception as e:
        problem(None, e)
        sys.exit(1)
