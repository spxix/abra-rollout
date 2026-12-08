"""Historical comparison. Never used to construct a new answer."""

import argparse, fcntl, json, os, sys, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "general-eval"))
from cloud import api, resources, verify
from cloud.resources import require, save

P = ROOT / ".private" / HERE.name
OLD = HERE.parent / "task-5-frontier-bench"
REPO = "spx-sandbox/deep-swe-v1.1"


def replay(row):
    cid = row["id"]
    require(cid in verify.LOCK)
    folder = HERE / "deep" / cid
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (path,) = (ROOT / ".private" / OLD.name / "verification/g2/formal").glob(
            "*/" + cid + "/model.patch"
        )
        patch = path.read_bytes()
        require(api.sha(patch) == row["files"]["model.patch"])
        ledger = resources.create(
            folder / "templates.json", REPO, {cid: verify.LOCK[cid]["image"]}
        )
        tid = ledger["items"][cid]["template_id"]
        result = verify.verify(
            folder / "historical",
            P / "deep" / cid / "historical",
            P / "sources/deep",
            cid,
            tid,
            patch,
            row["base_sha"],
        )
        save(
            folder / "comparison.json",
            dict(
                id=cid,
                old=row["score"],
                score=result["reward"],
                match=result["reward"] == row["score"],
                patch=result["patch"],
                run_id=row["run_id"],
                session_id=row["session_id"],
                task_id=row["task_id"],
                sample=row["sample"],
            ),
        )
        print(cid, "verified", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="+")
    args = parser.parse_args()
    rows = {r["id"]: r for r in json.loads((OLD / "g2/results.json").read_bytes())}
    from concurrent.futures import ThreadPoolExecutor

    def process(cid):
        try:
            replay(rows[cid])
            audit = HERE / "deep" / cid / "audit.json"
            if audit.exists():
                audit.rename(
                    audit.with_name(
                        "resolved-" + str(audit.stat().st_mtime_ns) + ".json"
                    )
                )
        except Exception as exc:
            error = dict(
                at=api.now(),
                error=type(exc).__name__,
                frames=[
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
            )
            print(cid, error, flush=True)
            if cid in verify.LOCK:
                save(HERE / "deep" / cid / "audit.json", error)
            return False
        return True

    ids = list(verify.LOCK) if args.ids == ["all"] else args.ids
    require(len(set(ids)) == len(ids) and set(ids) <= verify.LOCK.keys())
    with ThreadPoolExecutor(max_workers=5) as pool:
        done = list(pool.map(process, ids))
    sys.exit(int(not all(done)))
