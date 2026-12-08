"""Verify terminal identities and replay exhausted judge journals without network."""

import fcntl, json, os, subprocess, sys, datetime
from pathlib import Path

D = Path(__file__).resolve().parents[1]
ROOT = D.parents[1]
P = ROOT / ".private" / D.name
sys.path.insert(0, str(ROOT / "general-eval"))
from benchmarks import knowledge
from math_cases import sha, encoded, freeze


def read(path):
    return json.loads(path.read_bytes())


def require(ok):
    if not ok:
        raise ValueError("terminal evidence mismatch")


def main():
    judge = read(D / "schedule.json")["judge"]["model"]
    for f in D.glob("runs/*/receipt.json"):
        settled = f.parent / "settled.json"
        if settled.exists():
            continue
        rec = read(f)
        rid = rec["run_id"]
        status = json.loads(
            subprocess.check_output(
                ["abra", "status", rid, "--json"], stderr=subprocess.DEVNULL, timeout=90
            )
        )
        require(status["runId"] == rid and status["status"] == "COMPLETED")
        require(sorted(r["id"] for r in status["result"]) == sorted(rec["ids"]))
        unresolved = []
        for row in status["result"]:
            cid = row["id"]
            file = cid + ".json"
            answer = P / "answers" / file
            digest = sha(answer.read_bytes())
            require(digest == answer.with_suffix(".sha256").read_text())
            ident = read(answer)["identity"]
            require(
                ident["run_id"] == rid
                and ident["session_id"] == row["sessionId"]
                and ident["task_id"] == row["taskId"]
                and row["sample"] == 1
            )
            score = D / "scores" / file
            if score.exists():
                require(read(score)["sha256"] == digest)
                continue
            path = D / "audit" / file
            audit = read(path)
            require(
                row["state"] == "completed"
                and rec["benchmark"] == "hle_diamond"
                and audit["run"] == rid
            )
            try:
                knowledge.judge(
                    P / "judge" / cid,
                    "hle_diamond",
                    read(P / "references" / file),
                    read(answer)["archive"]["answer"],
                    judge,
                    {},
                    lambda: True,
                    None,
                )
            except knowledge.JudgeExhausted:
                pass
            else:
                raise ValueError("unexpected verdict")
            audit.update(disposition="judge_exhausted", sha256=digest, retry_after=None)
            path.write_bytes(encoded(audit))
            unresolved.append(cid)
        freeze(
            settled,
            encoded(
                dict(
                    at=datetime.datetime.now(datetime.UTC).isoformat(),
                    unscored=unresolved,
                )
            ),
        )
        print(rid, len(unresolved))


if __name__ == "__main__":
    os.umask(0o077)
    with (D / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
