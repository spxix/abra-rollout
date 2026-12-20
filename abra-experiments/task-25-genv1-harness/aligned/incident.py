"""Adjudicate an interrupted native solver by its committed patch, preserving the incident."""

import os
import sys
import time
import subprocess
from study import OUT, abra, ledger, cohort, read, grade, bind, require, sha, freeze
from backends import analysis_host, audit
from core import archive
import history
from verify import LOCAL

TRACE = r"""
from datetime import datetime
root,(ident,src,h)=json.load(sys.stdin)
(f,)=src
p=Path(root)/ident['session']/'state'/f
need(p.resolve()==p)
raw=p.read_bytes()
need(digest(raw)==src[f])
events=[json.loads(v) for v in raw.splitlines() if v.strip()]
need([e['data']['id'] for e in events if e.get('customType')=='runner_request_start']==[ident['task']])
tags=[(x.get("customType"),x.get("data")) for x in events]
acts=[a['function'] for k,v in tags if k=='abra.native.actions' for a in v]
declared={it['function']['name']for k,v in tags if k=='abra.context' for it in v['tools']}
batches=[v for k,v in tags if k=='abra.native.actions']
need(acts and batches and {t['function']['name'] for t in batches[-1]}<=declared)
unknown_prior=sum(a["name"] not in declared for a in acts)
need(not unknown_prior or (h=="dsh" and declared=={"bash"}))

errors=[v['kind'] for k,v in tags if k=='abra.native.incident']
failure=[(v['status'],v['quota']) for k,v in tags if k=='abra.native.failure']
def stamp(x):return datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp()
need(tags[-1][0]=='abra.native.incident' and len(errors)==1)
out=dict(actions=len(acts),undeclared_prior=unknown_prior,declared=sorted(declared),error=errors[0],failures=failure,
         last=[k for k,v in tags[-5:]],delay=round(stamp(events[-1])-stamp(events[-2]),3))
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def inspect(label, rid):
    b, c, cfg = bind(label)
    analysis_host.configure(cfg)
    h = label.split("-")[0]
    d = b / "runs" / rid
    rec = read(d / "receipt.json")
    (cid,) = rec["ids"]
    require(
        rec["run_id"] == rid
        and rec["kind"] == "answer"
        and (d / "settled.json").exists()
    )
    s = ledger.Sample(**rec["inputs"][cid]["sample"])
    path = b / "quarantine" / s.path / "incident.json"
    incident = read(path)
    e = incident["incident"]
    require(
        incident["sample"] == vars(s)
        and e["stage"] == "audit"
        and e["locations"][-2:] == [["native.py", 329], ["abra.py", 22]]
    )
    require(
        not (b / s.path / "score.json").exists()
        and not (d / (cid + ".validated.json")).is_file()
    )
    proof = read(d / (cid + ".archive.json"))
    ident = proof["identity"]
    require(ident["run"] == rid)
    a, files = grade.original(b, s, proof, "answer")
    r = a["receipt"]
    n = r["native"]
    require(
        n["harness"] == h
        and n["version"] == {"dsh": "0.3.0rc2", "mini": "3.1.0", "agy": "1.6.1"}[h]
    )
    require(
        n["reason"] == "running"
        and not n["quota"]
        and n["calls"] == len(a["assistants"]) > 0
    )
    require(
        a["source"]["verified"]
        and r["solve_user"] == r["image_user"]
        and r["network"] == "none"
    )
    require(
        r["kill_ok"]
        and r["archive_verified"]
        and r["export_ok"]
        and r["required_artifact"] == "model.patch"
    )
    require(
        r["patch_bytes"] == len(files["model.patch"])
        and r["patch_sha256"] == sha(files["model.patch"])
    )
    require(
        r["stop_reason"] == proof["stop"] == "error"
        and not r["budget_exhausted"]
        and not a["ready_conflict"]
    )
    require(grade.stop(a, require_complete=True) is None)
    extra = history.remote(TRACE, [ident, a["source"]["sources"], h])
    require(
        extra["actions"] == n["actions"]
        and set(extra["declared"]) == (LOCAL if h == "agy" else {"bash"})
    )
    q = [v for k, v in a["wire"] if k == "abra.request"]
    v = [v for k, v in a["wire"] if k == "abra.response"]
    require(
        len(v) == n["calls"]
        and all(t["status"] == 200 for t in a["http_attempts"][:-1])
    )
    require(all(t["finish_reason"] != "length" for t in v))
    if h == "dsh" and extra["error"] == "AssertionError" and not extra["failures"]:
        require(a["http_attempts"][-1]["status"] == 200)
        if extra["last"][-3:] == ["abra.response", None, "abra.native.incident"]:
            require(len(v) == len(q) and v[-1]["finish_reason"] == "tool_calls")
            reason = "dsh_exit_after_tool_request"
        else:
            require(
                extra["last"][-4:]
                == [
                    "abra.http.start",
                    "abra.http.headers",
                    "abra.http",
                    "abra.native.incident",
                ]
            )
            require(len(v) + 1 == len(q))
            reason = "dsh_unfinished_stream"
    elif extra["error"] == "RuntimeError" and extra["failures"] == [[502, False]]:
        require(
            extra["last"][-3:]
            == ["abra.http.start", "abra.native.failure", "abra.native.incident"]
        )
        require(len(v) + 1 == len(q) and a["http_attempts"][-1]["status"] is None)
        reason = "http_502"
    else:
        raise ValueError("unclassified interruption")
    st = abra.cli("status", rid, "--json")
    (item,) = st["result"]
    require(
        st["runId"] == rid
        and st["status"] in ("FAILED", "COMPLETED")
        and st["cleanup"]["state"] == "completed"
    )
    require(
        item["id"] == cid
        and item["sessionId"] == ident["session"]
        and item["taskId"] == ident["task"]
    )
    ev = dict(
        case=sha(s.case.encode()),
        sample=s.index,
        identity=ident,
        archive=proof["archive_sha256"],
        stage=e["stage"],
        at=e["at"],
        incident=sha(path.read_bytes()),
        reason=reason,
        trace=extra,
        stop=proof["stop"],
        responses=len(v),
        requests=len(q),
        patch_bytes=r["patch_bytes"],
        patch=r["patch_sha256"],
        worktree_bytes=r["worktree_bytes"],
        decision="verify_original_patch"
        if r["patch_bytes"]
        else "score_original_empty_patch",
    )
    return rec, item, proof, path, ev


def process(label, rid, apply):
    b, c = cohort(label)
    with ledger.locked(c / "audit"):
        rec, item, proof, path, ev = inspect(label, rid)
        print(label, rid, ev["reason"], ev["decision"], flush=True)
        if not apply:
            return
        paused = b / "pause-controller"
        paused.touch(exist_ok=False)
        for _ in range(180):
            try:
                with ledger.locked(b):
                    require(sha(path.read_bytes()) == ev["incident"])
                    # The strict end-marker assertion has already fired. Check its replacement
                    # above and retain all ordinary wire, isolation, identity and artifact tests.
                    archive.audit = audit.audit
                    archive.validate(b, rec, item, proof)
                    require(
                        read(b / "runs" / rid / (item["id"] + ".validated.json"))
                        == proof
                    )
                    freeze(c / "audit" / (rid + ".json"), ev)
                    target = b / "incidents" / rid / path.name
                    target.parent.mkdir(exist_ok=True, parents=True)
                    require(not target.exists())
                    path.rename(target)
                    paused.unlink()
                    break
            except BlockingIOError:
                time.sleep(1)
        else:
            raise TimeoutError
        worker = subprocess.Popen(
            [sys.executable, str(OUT / "study.py"), "run", label],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        time.sleep(3)
        require(worker.poll() is None or read(b / "status.json")["scored"] == 113)
        freeze(
            c / "audit" / (rid + "-resume.json"),
            dict(
                at=abra.now(),
                controller=worker.pid,
                worker=sha((OUT / "study.py").read_bytes()),
                review=sha((OUT / "incident.py").read_bytes()),
            ),
        )
        print("resumed", worker.pid, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    process(sys.argv[1], sys.argv[2], "--apply" in sys.argv)
