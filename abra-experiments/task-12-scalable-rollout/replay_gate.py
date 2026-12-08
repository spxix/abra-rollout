"""Reuse read-only comparisons, redirecting every evidence write away from Task-11."""

import collections, contextlib, io, os, sys, tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
T = D.parent / "task-11-general-eval-refactor"
W = ROOT.parent / ".codex/worktrees" / D.name / "AbraNext"
G = ROOT / "general-rollout"
sys.path.insert(0, str(T))
import replay, compare
from core.files import read, sha, freeze
from core.ledger import Sample
from replay import need


def cached_math(b, mod, lock):
    from core.files import encoded
    from core.grade import original, stop
    import concurrent.futures

    requests = {}

    def add(ref, answer):
        requests[sha(encoded([ref, answer]))] = [ref, answer]

    import json

    refs = {cid: json.loads(ref) for cid, (_, _, ref) in mod.prepare(replay.SRC, lock)}
    for folder, r in replay.historical("task8"):
        if r["benchmark"] != b:
            continue
        cid = str(int(r["id"].split("-")[-1])) if b == "apex" else r["id"]
        a = replay.pinned(
            replay.P / folder.name / "answers" / (r["id"] + ".json"), r["sha256"]
        )["archive"]
        if not a.get("filtered") and not a["length"] and a["answer"].strip():
            add(refs[cid], a["answer"])
    for row in read(compare.root / "manifest.json")["rows"]:
        sample = Sample(**row["sample"])
        if sample.dataset != b:
            continue
        proof = read(compare.root / sample.path / "answer.json")["artifacts"]
        a, _ = original(compare.root, sample, proof, "answer")
        if not stop(a) and a["answer"].strip():
            add(refs[sample.case], a["answer"])
    cache = {}

    def batch(keys):
        values = mod.grade_batch([requests[k] for k in keys])
        need(len(values) == len(keys))
        for k, v in zip(keys, values):
            if isinstance(v, Exception):
                raise v
            cache[k] = v

    keys = list(requests)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(batch, [keys[i : i + 8] for i in range(0, len(keys), 8)]))
    mod.score_answer = lambda src, lock, ref, answer: cache[sha(encoded([ref, answer]))]


def history(b):
    mod, lock, _ = replay.adapter(b)
    if b in ("arxivmath", "apex"):
        cached_math(b, mod, lock)
    if b == "automation":
        prepare = mod.prepare

        def old_inputs(*a):
            for cid, (files, spec, ref) in prepare(*a):
                for k in ("bridge.py", "tools.json"):
                    need(files.pop(k) == (G / "benchmarks/automation" / k).read_bytes())
                yield cid, (files, spec, ref)

        mod.prepare = old_inputs
    replay.freeze = lambda path, value: need(value == read(path))
    old = replay.run(b)
    if old["errors"]:
        print(dict(old["errors"]), file=sys.__stdout__)
    need(not old["errors"])
    result = dict(historical=old)
    if b != "gpqa_diamond":
        root = compare.root
        raw = (root / "manifest.json").read_bytes()
        need(sha(raw) == read(root / "manifest.sha256"))
        counts = collections.Counter()
        total = 0
        for row in read(root / "manifest.json")["rows"]:
            s = Sample(**row["sample"])
            if s.dataset != b:
                continue
            folder = root / s.path
            need(
                read(folder / "score.json")["answer_sha256"]
                == sha((folder / "answer.json").read_bytes())
            )
            proof = read(folder / "answer.json")["artifacts"]
            _, _, r = compare.replay(s, row["inputs"], proof, mod, lock)
            counts[r["label"]] += 1
            total += r["score"]
        need(sum(counts.values()) == old["planned"])
        result.update(
            task11=dict(
                labels=counts,
                total=total,
                matched=sum(counts.values()),
                manifest=sha(raw),
            )
        )
    freeze(D / "g0/history" / (b + ".json"), result)


def tools():
    # Run the original Pi validator and simulator fixtures against the new bridge.
    sys.path.insert(0, str(D.parent / "task-10-dind"))
    sys.modules.pop("compare", None)
    sys.argv.append("--official")
    import automation_audit as audit

    with tempfile.TemporaryDirectory(dir=ROOT / ".private") as tmp:
        root = Path(tmp)
        g = root / "packages/pi/abra-core/general"
        g.mkdir(parents=True)
        (root / "node_modules").symlink_to(W / "node_modules")
        base = G / "benchmarks/automation"
        (g / "automation.py").symlink_to(base / "bridge.py")
        (g / "automation.ts").write_text(
            """
import {register} from '"""
            + str(W / "packages/pi/abra-core/general/guest.ts")
            + """';
import {readFileSync} from 'node:fs';
export function registerAutomationTools(pi){register(pi,{spec:{guest:{}}},JSON.parse(readFileSync('"""
            + str(base / "tools.json")
            + """','utf8')))}
"""
        )

        def save(path, data):
            data.pop("at", None)
            data.pop("adapter_sha256", None)
            data.update(
                bridge=sha((base / "bridge.py").read_bytes()),
                definitions=sha((base / "tools.json").read_bytes()),
                guest=sha((W / "packages/pi/abra-core/general/guest.ts").read_bytes()),
            )
            freeze(D / "g0/history" / path.name, data)

        audit.save = save
        audit.fixtures(root)
        audit.validate_pi(root)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            if sys.argv[1] == "tools":
                tools()
            else:
                history(sys.argv[1])
        print("passed", sys.argv[1])
    except Exception as exc:
        sys.exit(replay.failure(exc))
