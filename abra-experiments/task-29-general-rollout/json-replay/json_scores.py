"""Immutable archived-answer replay. No teacher or rollout entry points."""

import sys, json, os, time, threading
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import benchmarks

HOME = Path(__file__).resolve().parent
TREE = HOME.parents[2] / ".local/task-29-json/general-rollout/benchmarks"
benchmarks.__path__.insert(0, str(TREE))
import versions as v, settlement as st
from core import grade, ledger, decisions, campaign, archive, replay
from core.quota import QuotaPaused
from benchmarks import _llm_judge as llm
from benchmarks._answer_json import load_answer
from core.files import sha, encoded, read, freeze
from backends.abra import require
from backends.batch import Batch
from backends import analysis_host
from subscription import failure
from training import post_rollout as post
import screening

BASE = v.PRIVATE / "json-replay"
OUT = v.CHECKS / "json-replay"
NAMES = ("orbit", "hotpot", "tatqa", "mechanics")


def setup():
    v.configure()
    analysis_host.configure(read(v.root_for(1) / "runtime.json"))
    archive._archives = Batch(24, 0.18)
    for folder in [v.PRIVATE, BASE]:
        folder.mkdir(mode=0o700, exist_ok=True)
        v.d.protected(folder, 0o700)


def records(k):
    for n in range(1, 11):
        for r in st.roots(n):
            for name in campaign.experiment(r)["shards"]:
                b = r / name
                if not name.endswith("science" if k == "mechanics" else "retrieval"):
                    continue
                path = b / "decisions.json"
                if path.exists():
                    require(sha(path.read_bytes()) == read(b / "decisions.sha256"))
                else:
                    path = b / "checks/interim-decisions.json"
                rows = read(path)
                cases = ledger.manifest(b, campaign.BASE, archived=True)
                for s, old in zip(cases, rows, strict=True):
                    if s.dataset != k or old["score"] != 0:
                        continue
                    if k != "orbit" and old["result"]["label"] != "format":
                        continue
                    if k == "orbit":
                        if not old["complete"]:
                            continue
                        folder = grade.material(b, s) / s.path.name / "judge"
                        if not (folder / "0.request").exists():
                            continue
                        ref = read(grade.material(b, s) / "reference.json")
                        model = read(b / "schedule.json")["judge"]["model"]
                        if (folder / "0.request").read_bytes() != sha(
                            encoded(llm.judge_payload(k, ref, "", model))
                        ).encode():
                            continue
                    require(
                        old["sample_sha256"] == sha(encoded(vars(s)))
                        and old["item"] == k
                        and old["protocol"] == read(b / "manifest.sha256")
                    )
                    yield n, b, s, old, cases[s]


def score(job):
    n, b, s, old, meta = job
    k = s.dataset
    h = old["sample_sha256"]
    dest = BASE / "decisions" / k / (h + ".json")
    prior = sha(encoded(old))
    if dest.exists():
        row = read(dest)
        require(row["evidence"]["prior"] == prior)
        return row
    require(
        old["archive_verified"]
        and old["replay_verified"]
        and old["complete"]
        and not old["selected"]
    )
    require(old["evidence"] == decisions.evidence(b, s))
    proof = read(b / s.path / "answer.json")["artifacts"]
    require(
        old["archive_sha256"] == proof["archive_sha256"]
        and old["identity"] == proof["identity"]
    )
    a, files = grade.original(b, s, proof, "answer")
    raw = (grade.material(b, s) / "reference.json").read_bytes()
    require(sha(raw) == meta["reference"])
    ref = json.loads(raw)
    scoring = read(b / "config.json").get("scoring", {})
    require(
        grade.stop(a, require_complete=scoring.get("require_complete", False)) is None
    )
    mod, lock, _ = benchmarks.adapter(k)
    require(Path(mod.__file__).parent == TREE / k)
    ev = dict(
        old["evidence"],
        prior=prior,
        parser=sha((TREE / "_answer_json.py").read_bytes()),
        adapter=sha(Path(mod.__file__).read_bytes()),
        answer=sha(a["answer"].encode()),
        reference=sha(raw),
    )
    try:
        json.loads(a["answer"])
    except (ValueError, TypeError):
        pass
    else:
        ev["bare"] = True
    try:
        ev["parsed"] = sha(encoded(load_answer(a["answer"])))
    except (TypeError, ValueError):
        pass
    if k == "orbit":
        cfg = dict(read(b / "schedule.json")["judge"], shared_workers=128)
        payload = llm.judge_payload(k, ref, a["answer"], cfg["model"])
        obj = json.loads(payload["messages"][1]["content"])
        if obj["submission"] is None:
            # No payload change. Verify the original recorded judgment without a call.
            require(old["result"] == replay.recorded_judge(b, s, ref, a["answer"]))
            ev.pop("parsed", None)
            ev.pop("bare", None)
            row = dict(old, evidence=dict(ev, unchanged=True))
            freeze(dest, row)
            return row
        require(obj["submission"] == load_answer(a["answer"]) and obj["pages"])
        folder = BASE / "judge" / h
        result = grade.routed_judge(
            folder, s, ref, a["answer"], cfg, proof, BASE / "judge-slots", archived=True
        )
        require(result == replay.recorded_judge(b, s, ref, a["answer"], folder=folder))
        ev["judge"] = {
            f.name: sha(f.read_bytes())
            for f in sorted(folder.glob("*"))
            if f.suffix in (".json", ".request", ".http")
        }
    else:
        result = mod.grade(ref, a, files, src=grade.SOURCES, lock=lock)
        require(result == mod.grade(ref, a, files, src=grade.SOURCES, lock=lock))
    result = grade.metric(result, k, scoring.get("binary_full_credit", []))
    row = dict(
        old,
        result=result,
        score=result["score"],
        raw=result.get("raw_score"),
        evidence=ev,
    )
    row["stages"] = decisions.select(row)
    row["selected"] = all(row["stages"].values())
    freeze(dest, row)
    return row


def run(k):
    jobs = list(records(k))
    print(k, len(jobs), flush=True)
    success = Counter()
    errors = Counter()
    with ThreadPoolExecutor(128 if k == "orbit" else 36) as pool:
        tasks = [pool.submit(score, j) for j in jobs]
        for f in as_completed(tasks):
            try:
                row = f.result()
                success[row["result"]["label"]] += 1
            except Exception as exc:
                if errors[type(exc).__name__] < 2:
                    failure(exc)
                errors[type(exc).__name__] += 1
            if (sum(success.values()) + sum(errors.values())) % 100 == 0:
                print(k, success, errors, flush=True)
    print(k, success, errors, flush=True)
    require(not errors)
    freeze(
        OUT / (k + "-scores.json"),
        [
            dict(
                batch=j[0],
                sample_sha256=j[3]["sample_sha256"],
                prior=j[3]["result"],
                result=f.result()["result"],
                selected=f.result()["selected"],
                sha256=sha(encoded(f.result())),
                evidence=f.result()["evidence"],
            )
            for j, f in zip(jobs, tasks, strict=True)
        ],
    )


if __name__ == "__main__":
    try:
        setup()
        with ledger.locked(BASE / "locks" / sys.argv[1]):
            run(sys.argv[1])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
