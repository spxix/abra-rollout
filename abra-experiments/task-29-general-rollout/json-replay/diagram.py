"""Apply the shared extraction correction to the additional documented diagram cases."""

from json_scores import *
from collections import defaultdict
from increment import screen, export


def jobs():
    for n in range(1, 11):
        for r in st.roots(n):
            for name in campaign.experiment(r)["shards"]:
                if "vision" not in name:
                    continue
                b = r / name
                path = b / "decisions.json"
                if path.exists():
                    require(sha(path.read_bytes()) == read(b / "decisions.sha256"))
                else:
                    path = b / "checks/interim-decisions.json"
                cases = ledger.manifest(b, campaign.BASE, archived=True)
                for s, old in zip(cases, read(path), strict=True):
                    if (
                        s.dataset == "geometry"
                        and (old.get("result") or {}).get("label") == "schema"
                    ):
                        require(
                            old["sample_sha256"] == sha(encoded(vars(s)))
                            and old["protocol"] == read(b / "manifest.sha256")
                        )
                        yield n, b, s, old, cases[s]


def grade_one(j):
    n, b, s, old, meta = j
    dest = BASE / "decisions/geometry" / (old["sample_sha256"] + ".json")
    if dest.exists():
        row = read(dest)
        require(row["evidence"]["prior"] == sha(encoded(old)))
        return row
    require(
        old["score"] == 0
        and old["archive_verified"]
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
    a, _ = grade.original(b, s, proof, "answer")
    raw = (grade.material(b, s) / "reference.json").read_bytes()
    require(sha(raw) == meta["reference"])
    ref = json.loads(raw)
    cfg = read(b / "config.json").get("scoring", {})
    require(grade.stop(a, require_complete=cfg.get("require_complete", False)) is None)
    mod, lock, _ = benchmarks.adapter("geometry")
    require(Path(mod.__file__).parent == TREE / "geometry")
    text = a["answer"]
    ev = dict(
        old["evidence"],
        prior=sha(encoded(old)),
        parser=sha((TREE / "_answer_json.py").read_bytes()),
        adapter=sha(Path(mod.__file__).read_bytes()),
        answer=sha(text.encode()),
        reference=sha(raw),
    )
    result = mod.score_answer(grade.SOURCES, lock, ref, text)
    try:
        obj = load_answer(text)
    except ValueError:
        require(old["result"] == result)
    else:
        ev["parsed"] = sha(encoded(obj))
        require(result == mod.score_answer(grade.SOURCES, lock, ref, json.dumps(obj)))
    result = grade.metric(result, s.dataset, cfg.get("binary_full_credit", []))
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


def main():
    audit = read(OUT / "audit.json")["checks"]["geometry"]
    entries = list(jobs())
    require(len(entries) == sum(audit.values()))
    cfg = campaign.experiment(v.root_for(1))
    version = post.policy(cfg["config"]["judge"])
    require(version == cfg["post_rollout"])
    archive._archives = Batch(6, 0.15)
    with ThreadPoolExecutor(60) as pool, ThreadPoolExecutor(3) as writer:
        tasks = [pool.submit(grade_one, j) for j in entries]
        exports = []
        for n in range(1, 11):
            group = [
                j
                for j, t in zip(entries, tasks, strict=True)
                if j[0] == n and t.result()
            ]
            info = screen("geometry", group, n, version)
            exports.append(writer.submit(export, "geometry", n, info))
        require(
            sum("parsed" in f.result()["evidence"] for f in tasks) == audit["fenced"]
        )
        freeze(
            OUT / "geometry-scores.json",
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
                for j, f in zip(entries, tasks, strict=True)
            ],
        )
        for t in exports:
            t.result()


if __name__ == "__main__":
    try:
        setup()
        with ledger.locked(BASE / "locks/geometry"):
            main()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
