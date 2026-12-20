"""Recover independent verification for an exported, hash-bound native patch after an interrupted stream."""

import os
import subprocess
import sys
import time

from backends import abra, analysis_host, audit
from backends.abra import require
from core import archive, grade, ledger
from core.files import freeze, read, sha

import native
import terminal
from fleet import cohort
from history import HERE, remote

TRACE = r"""
root,(identity,src,h)=json.load(sys.stdin)
(name,)=src
p=Path(root)/identity['session']/'state'/name
need(p.resolve()==p)
raw=p.read_bytes()
need(digest(raw)==src[name])
data=[json.loads(line) for line in raw.splitlines() if line.strip()]
need([e['data']['id'] for e in data if e.get('customType')=='runner_request_start']==[identity['task']])
events=[(e.get('customType'),e.get('data')) for e in data]
acts=[j['function']['name'] for k,v in events if k=='abra.native.actions' for j in v]
if h=='agy':
 declared={it['function']['name']for k,v in events if k=='abra.context' for it in v['tools']}
 need('run_command' in acts and set(acts)<=declared and len(declared)<=128)
else:
 need(acts and set(acts)=={'bash'})
errors=[v['kind'] for k,v in events if k=='abra.native.incident']
failures=[v for k,v in events if k=='abra.native.failure']
if failures:
 (failure,)=failures
 need(h in ('mini','agy') and errors==['RuntimeError'] and failure['status']==502 and failure['quota'] is False)
 need([k for k,v in events[-3:]]==['abra.http.start','abra.native.failure','abra.native.incident'])
 status=502
else:
 need(h=='dsh' and errors==['AssertionError'])
 need([k for k,v in events[-4:]]==['abra.http.start','abra.http.headers','abra.http','abra.native.incident'])
 status=200
sys.stdout.buffer.write(gzip.compress(json.dumps([len(acts),status,errors[0]]).encode()))
"""


def inspect(label, rid):
    require(label in ("terminal-gen", "terminal-kd", "mini-kd", "mini-gen", "agy-kd"))
    h, m = label.split("-")
    if h == "terminal":
        terminal.bind()
        h = "dsh"
    b, c = cohort(label)
    cfg = read(b / "config.json")
    analysis_host.configure(cfg)
    native.align(h, m)
    native.install(h, m)
    d = b / "runs" / rid
    rec = read(d / "receipt.json")
    (cid,) = rec["ids"]
    require(
        rec["kind"] == "answer"
        and rec["run_id"] == rid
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
    require(not (b / s.path / "score.json").exists())
    proof = read(d / (cid + ".archive.json"))
    ident = proof["identity"]
    require(ident["run"] == rid)
    raw, files = grade.original(b, s, proof, "answer")
    rc = raw["receipt"]
    n = rc["native"]
    require(
        n["harness"] == h
        and n["version"] == {"dsh": "0.3.0rc2", "mini": "3.1.0", "agy": "1.6.1"}[h]
        and n["reason"] == "running"
        and not n["quota"]
    )
    require(raw["source"]["verified"] and n["calls"] == len(raw["assistants"]) > 0)
    require(
        rc["network"] == "none"
        and rc["solve_user"] == rc["image_user"]
        and rc["kill_ok"]
        and not rc["oom_observed"]
    )
    require(
        rc["required_artifact"] == "model.patch"
        and rc["export_ok"]
        and rc["archive_verified"]
        and rc["patch_bytes"] == len(files["model.patch"])
    )
    require(
        proof["stop"] == rc["stop_reason"] == "error"
        and not rc["budget_exhausted"]
        and not raw["ready_conflict"]
    )
    require(grade.stop(raw, require_complete=True) is None)
    actions, status, kind = remote(TRACE, [ident, raw["source"]["sources"], h])
    require(actions == n["actions"])
    if status == 502:
        require(
            raw["wire"][-1][0] == "abra.request"
            and raw["http_attempts"][-1]["status"] is None
        )
    else:
        require(
            [k for k, v in raw["wire"][-2:]] == ["abra.request", "abra.http"]
            and raw["http_attempts"][-1]["status"] == 200
        )
    require(all(t["status"] == 200 for t in raw["http_attempts"][:-1]))
    st = abra.cli("status", rid, "--json")
    require(
        st["status"] in ("COMPLETED", "FAILED")
        and st["cleanup"]["state"] == "completed"
    )
    require(st["runId"] == rid)
    (item,) = st["result"]
    require(
        item["id"] == cid
        and item["sessionId"] == ident["session"]
        and item["taskId"] == ident["task"]
    )
    evidence = dict(
        case=sha(s.case.encode()),
        sample=s.index,
        identity=ident,
        archive=proof["archive_sha256"],
        stage=e["stage"],
        incident=sha(path.read_bytes()),
        at=e["at"],
        kind=kind,
        last_http=status,
        missing_complete_response=True,
        stop=proof["stop"],
        actions=n["actions"],
        turns=n["calls"],
        patch_bytes=rc["patch_bytes"],
        patch=sha(files["model.patch"]),
        worktree_bytes=rc["worktree_bytes"],
        decision="verify_archived_patch",
        additional_answers=0,
    )
    print(label, rid, evidence["case"][:12], evidence["patch_bytes"], flush=True)
    return rec, item, proof, path, evidence


def review(label, rid, apply):
    b, c = cohort(label)
    with ledger.locked(c / "audit"):
        rec, item, proof, path, ev = inspect(label, rid)
        if not apply:
            return
        # Validate in the original ledger. The extra proof above covers the
        # terminal-state check. All general and native wire checks still apply.
        flag = b / "pause-controller"
        require(not flag.exists())
        flag.touch()
        locked = False
        try:
            for _ in range(180):
                try:
                    with ledger.locked(b):
                        locked = True
                        require(sha(path.read_bytes()) == ev["incident"])
                        archive.audit = audit.audit
                        archive.validate(b, rec, item, proof)
                        require(
                            read(b / "runs" / rid / (item["id"] + ".validated.json"))
                            == proof
                        )
                        freeze(c / "audit" / (rid + ".json"), ev)
                        stored = b / "incidents" / rid
                        stored.mkdir(parents=True, exist_ok=True)
                        require(not (stored / path.name).exists())
                        path.rename(stored / path.name)
                        print("validated", rid, flush=True)
                        break
                except BlockingIOError:
                    if locked:
                        raise
                    time.sleep(1)
            else:
                raise TimeoutError
        finally:
            if locked:
                worker = subprocess.Popen(
                    [sys.executable, "isolated.py", label],
                    cwd=HERE,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                time.sleep(3)
                require(worker.poll() is None and not flag.exists())
                freeze(
                    c / "audit" / (rid + f"-{worker.pid}-resume.json"),
                    dict(
                        at=abra.now(),
                        controller=worker.pid,
                        source=sha((HERE / "isolated.py").read_bytes()),
                    ),
                )
                print("resumed", worker.pid, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    review(sys.argv[1], sys.argv[2], "--verify" in sys.argv)
