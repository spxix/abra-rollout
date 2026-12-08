"""Compare original private bytes and pinned public scoring records. Never print questions."""

import base64, collections, contextlib, io, json, os, sys, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
sys.path.insert(0, os.environ.get("TASK11_RUNTIME", str(ROOT / "general-rollout")))
from benchmarks import adapter
from benchmarks._llm_judge import verdict
from core.files import read, sha, freeze, encoded

T8 = D.parent / "task-8-general-eval-framework"
T10 = D.parent / "task-10-dind"
P = ROOT / ".private"
SRC = P / T8.name / "sources"
CACHE = Path.home() / ".cache/abra-leaderboard-official/sources"


def need(ok):
    if not ok:
        raise ValueError("mismatch")


def pinned(path, digest):
    data = path.read_bytes()
    need(sha(data) == digest)
    return json.loads(data)


def historical(name):
    if name == "task8":
        revisions = read(T8 / "score-revisions.json")
        records = {f.stem: read(f) for f in (T8 / "scores").glob("*.json")}
        for cid, r in revisions.items():
            records[cid] = pinned(T8 / r["path"], r["sha256"])
        for r in records.values():
            yield T8, r
    else:
        for pair in read(T10 / "feedback/official-pairs.json"):
            folder = T10 / (
                pair["source"] if name == "official" else "task10-regression"
            )
            r = read(folder / "scores" / (pair["id"] + ".json"))
            need(
                all(
                    r.get(k) == v
                    for k, v in pair[
                        "official" if name == "official" else "first"
                    ].items()
                )
            )
            yield folder, r


def judge(b, folder):
    for i in range(3):
        r = read(folder / f"{i}.json")
        try:
            return verdict(b, r["content"])
        except (ValueError, TypeError, KeyError, AttributeError):
            pass
    need(b == "hle_diamond")
    return dict(score=0, label="judge_failed")


def deep(mod, folder, r, a):
    cid = r["id"]
    patch = base64.b64decode(a["artifact"], validate=True)
    need(sha(patch) == a["receipt"]["patch_sha256"])
    if folder == T8:
        rec = read(folder / "deep" / cid / "formal/result.json")
        need(rec["patch"] == sha(patch))
        code = rec["exit"]
        reward = (
            pinned(
                P / folder.name / "deep" / cid / "formal/reward.json",
                rec["files"]["reward.json"],
            )
            if code != 124
            else None
        )
    else:
        path = P / folder.name / "verify-results" / r["verification_run"]
        rec = read(path / "archive.json")["receipt"]
        need(
            rec["verification"]["files"]["model.patch"] == sha(patch)
            and rec["model_requests"] == 0
        )
        hashes = rec["verifier_files"]
        code = int((path / "exit-code").read_bytes())
        need(sha((path / "exit-code").read_bytes()) == hashes["exit-code"])
        reward = (
            pinned(path / "reward.json", hashes["reward.json"]) if code != 124 else None
        )
    return mod.grade(code, reward, not patch)


def score(mod, b, folder, r, ref, grader):
    cid = r["id"]
    raw = pinned(P / folder.name / "answers" / (cid + ".json"), r["sha256"])
    need(all(r[k] == v for k, v in raw["identity"].items()))
    a = raw["archive"]
    if b == "deepswe":
        return deep(mod, folder, r, a)
    if a.get("filtered"):
        return dict(score=0, label="content_filter")
    if a["length"]:
        return dict(score=0, label="length", **({"exact": 0} if b == "office" else {}))
    if b == "automation":
        state = base64.b64decode(a["artifact"], validate=True)
        need(
            sha(state)
            == (a.get("recovered") or {}).get(
                "sha256", a["receipt"].get("world_state_sha256")
            )
        )
        result = mod.automation(ref, state, False)
    elif b == "office":
        result = mod.office(grader, ref["truth"], a["answer"], False)
    elif not a["answer"].strip():
        return dict(score=0, label="empty")
    elif b in ("aa", "hle_diamond"):
        fixed = P / folder.name / "hle-fixed" / cid
        return judge(b, fixed if fixed.exists() else P / folder.name / "judge" / cid)
    else:
        return mod.score_answer(SRC, {}, ref, a["answer"])
    return dict(**result, label="correct" if result["score"] else "incorrect")


def gpqa():
    import csv

    mod, lock, _ = adapter("gpqa_diamond")
    src = P / "general-rollout/sources"
    _, pattern = mod.protocol(src / "gpqa", lock)
    t4 = D.parent / "task-4-general-eval"
    t2 = P / "task-2-math-knowledge"
    refs = read(t2 / "gpqa.references.json")
    prompts = {r["id"]: r["query"] for r in read(t2 / "gpqa.cases.json")}
    with (t4 / "results/cases.csv").open() as f:
        rows = {
            r["case"]: r for r in csv.DictReader(f) if r["benchmark"] == "gpqa_diamond"
        }
    stats = collections.Counter()
    hashes = {}
    for i, (files, spec, ref) in mod.prepare(src, lock):
        cid = f"gpqa_diamond-{int(i):03}"
        r = rows[cid]
        need(
            files["instruction.md"] == prompts[cid].encode()
            and sha(files["instruction.md"]) == r["prompt_sha256"]
            and encoded(refs[cid]) == ref
        )
        verified = read(t4 / "runs" / r["source_run"] / "verified.json")
        (v,) = [v for v in verified["cases"] if v["id"] == cid]
        need(
            verified["run_id"] == r["run_id"]
            and v["sessionId"] == r["session_id"]
            and v["taskId"] == r["task_id"]
        )
        raw = (P / t4.name / "answers" / r["run_id"] / (cid + ".txt")).read_bytes()
        need(sha(raw) == v["answer_sha256"])
        result = mod.grade(
            pattern, json.loads(ref), raw.decode(), r["stop_reason"] == "length"
        )
        need(result["score"] == int(r["score"]) and result["label"] == r["reason"])
        hashes[cid] = [r["prompt_sha256"], sha(ref)]
        stats[result["label"]] += 1
    need(len(hashes) == 198 and hashes.keys() == rows.keys())
    evidence = dict(
        dataset="gpqa_diamond",
        matched=len(hashes),
        inputs_sha256=sha(encoded(hashes)),
        labels=stats,
        errors={},
    )
    freeze(D / "history/gpqa_diamond.json", evidence)
    return evidence


def run(b):
    if b == "gpqa_diamond":
        return gpqa()
    mod, lock, backend = adapter(b)
    grader = None
    if b in ("arxivmath", "apex"):
        mod.load(CACHE)
    if b == "office":
        grader = mod.load(SRC, lock)
    batches = (
        ["task8"]
        + (["official"] if backend == "dind" else [])
        + (["first"] if b == "automation" else [])
    )
    records = {
        n: {r["id"]: (f, r) for f, r in historical(n) if r["benchmark"] == b}
        for n in batches
    }
    stats = {n: collections.Counter() for n in batches}
    seen = set()
    errors = collections.Counter()
    hashes = {}
    for cid, (files, spec, ref) in mod.prepare(SRC, lock):
        if b == "apex":
            cid = f"apex-{int(cid):04}"
        need(cid not in seen)
        seen.add(cid)
        hashes[cid] = dict(
            files={k: sha(v) for k, v in files.items()}, reference=sha(ref)
        )
        for n in batches:
            try:
                folder, r = records[n][cid]
                private = P / folder.name
                for k, v in files.items():
                    need((private / "inputs" / cid / k).read_bytes() == v)
                if b != "deepswe":
                    need((private / "references" / (cid + ".json")).read_bytes() == ref)
                else:
                    receipt = read(folder / "runs" / r["run_id"] / "receipt.json")
                    need(receipt["inputs"][cid]["reference"] == sha(ref))
                stats[n]["inputs"] += 1
                result = score(mod, b, folder, r, json.loads(ref), grader)
                need(
                    result["score"] == r["score"]
                    and result["label"] == r["reason"]
                    and result.get("exact") == r.get("exact")
                    and not result.get("audit")
                )
                stats[n]["matched"] += 1
                stats[n]["sum"] += result["score"]
                stats[n]["label_" + result["label"]] += 1
                if "exact" in result:
                    stats[n]["exact"] += result["exact"]
            except Exception as exc:
                errors[n + ":" + failure(exc)] += 1
    need(seen and all(seen == set(rows) for rows in records.values()))
    evidence = dict(
        dataset=b,
        planned=len(seen),
        inputs_sha256=sha(encoded(hashes)),
        batches=stats,
        errors=errors,
    )
    if not errors:
        freeze(D / "history" / (b + ".json"), evidence)
    return evidence


def failure(e):
    return (
        type(e).__name__
        + "@"
        + ",".join(
            Path(x.filename).name + str(x.lineno)
            for x in traceback.extract_tb(e.__traceback__)[-3:]
        )
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            evidence = run(sys.argv[1])
        print(json.dumps(evidence))
        sys.exit(int(bool(evidence["errors"])))
    except Exception as exc:
        sys.exit(failure(exc))
