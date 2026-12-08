"""Adjudicate a verified simulator export when the platform reports budget cancellation."""

import base64, datetime, fcntl, hashlib, json, os, subprocess, sys
from pathlib import Path

D = Path(__file__).resolve().parents[1]
ROOT = D.parents[1]
P = ROOT / ".private" / D.name
sys.path.insert(0, str(ROOT / "general-eval"))
from cloud.answer import score
from cloud.resources import save, require


def read(p):
    return json.loads(p.read_bytes())


def sha(x):
    return hashlib.sha256(x).hexdigest()


def check(cid):
    audit = read(D / "audit" / (cid + ".json"))
    rid = audit["run"]
    rec = read(D / "runs" / rid / "receipt.json")
    meta = rec["inputs"][cid]
    require(meta["benchmark"] == "automation")
    status = json.loads(
        subprocess.check_output(
            ["abra", "status", rid, "--json"], stderr=subprocess.DEVNULL, timeout=90
        )
    )
    require(status["runId"] == rid)
    (row,) = [
        x
        for x in (status.get("result") or status["progress"]["cases"])
        if x["id"] == cid
    ]
    require(
        row["state"] == "canceled"
        and row["failure"] == {"source": "sandbox", "code": "run_canceled"}
        and row["image"] == rec["image"]
    )
    raw = P / "answers" / (cid + ".json")
    digest = sha(raw.read_bytes())
    require(digest == raw.with_suffix(".sha256").read_text())
    identity = dict(
        id=cid,
        sample=1,
        benchmark="automation",
        run_id=rid,
        session_id=row["sessionId"],
        task_id=row["taskId"],
    )
    require(read(raw)["identity"] == identity and row["sample"] == 1)
    a = read(raw)["archive"]
    r = a["receipt"]
    spec = P / "inputs" / cid / "task_spec.json"
    require(sha(spec.read_bytes()) == meta["files"]["task_spec.json"])
    require(
        r["instance_id"] == cid
        and r["template_id"] == meta["template_id"]
        and r["status"] == "finished"
        and r["budget_exhausted"] is True
        and r["timeout_sec"] == read(spec)["timeout_sec"]
    )
    data = base64.b64decode(a["artifact"], validate=True)
    require(
        r["export_ok"]
        and r["archive_verified"]
        and r["kill_ok"]
        and len(data) == r["world_state_bytes"]
        and sha(data) == r["world_state_sha256"]
    )
    path = D / "validation/terminal" / (cid + ".json")
    if not path.exists():
        result = score(D, cid, "automation")
        save(
            path,
            dict(
                **identity,
                **result,
                sha256=digest,
                stop=a["stop"],
                requests=a["requests"],
                replay_checks=a["replay_checks"],
                images=a["images"],
                input_tokens=row["stats"]["model"]["inputTokens"],
                output_tokens=row["stats"]["model"]["outputTokens"],
                graded=datetime.datetime.now(datetime.UTC).isoformat(),
                platform_state="canceled",
                failure="run_canceled",
                budget_exhausted=True,
                world_sha256=sha(data),
            ),
        )
    v = read(path)
    require(
        all(v[k] == z for k, z in identity.items())
        and v["sha256"] == digest
        and v["world_sha256"] == sha(data)
        and v["termination_http"] == 404
    )
    print(cid, v["score"], v["steps"])
    return path


if __name__ == "__main__":
    os.umask(0o077)
    for cid in sys.argv[2:]:
        path = check(cid)
        if sys.argv[1] == "adopt":
            with (D / "lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                target = D / "scores" / path.name
                if target.exists():
                    require(read(target) == read(path))
                else:
                    save(target, read(path))
                (D / "audit" / path.name).rename(path.with_suffix(".incident.json"))
