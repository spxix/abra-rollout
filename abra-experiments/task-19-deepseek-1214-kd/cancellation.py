"""Resolve explicitly reviewed stalled single-session Runs with original evidence."""

import os, sys, json, subprocess, shlex
from records import MAIN, CHECKS, require, ledger, read, freeze, encoded, sha
from backends import abra, analysis_host
from core import reconcile, controller

BASE = MAIN / "checks/cancellation"
CONFIG = read(MAIN / "config.json")
REMOTE = """
import sys,json,pathlib,hashlib,re
d=json.load(sys.stdin)
sid=d['sessionId']
assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
root=pathlib.Path(d['root'])
p=root/sid
assert p.resolve()==root.resolve()/sid
files=[*p.glob('work/outputs/sandbox_receipt.json'),*p.glob('.attempts/exe_*/work/outputs/sandbox_receipt.json')]
(f,)=files
assert f.resolve().is_relative_to(p.resolve())
raw=f.read_bytes()
r=json.loads(raw)
def lines(path):
 assert path.resolve().is_relative_to(p.resolve())
 with path.open('rb') as stream:
  for line in stream:
   assert line.endswith(b'\\n')
   yield json.loads(line)
events=[x['event'] for path in (p/'.puck/journal').glob('*.jsonl') for x in lines(path)]
(tid,)=[e['runId'] for e in events if e['type']=='run.started']
assert re.fullmatch('run_[A-Za-z0-9_-]+',tid)
ready=any(e['type']=='answer' and e['data'].get('status')=='ready' for e in events)
cancelled=any(e['type'] in ('run.canceled','run.cancelled') and e.get('runId')==tid for e in events)
final=False
pending=None
from datetime import datetime
for path in sorted((f.parents[2]/'state').glob('*.jsonl'),key=lambda x:x.stat().st_mtime):
 if path.name in ('events.jsonl','runner.jsonl'):continue
 for x in lines(path):
  if x.get('customType')=='abra.request':
   pending=datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp()
  elif x.get('customType')=='abra.response':
   pending=None
  m=x.get('message') or {}
  if m.get('role')=='assistant' and m.get('stopReason') in ('stop','length','end_turn','max_tokens'):final=True
patch=(f.parent/'model.patch')
n=patch.stat().st_size if patch.is_file() else 0
delivery=bool(ready or final or n or r.get('patch_bytes') or r.get('budget_exhausted') or r.get('step_limit_reached') or r.get('stop_reason') in ('stop','length','end_turn','max_tokens'))
print(json.dumps(dict(sessionId=sid,taskId=tid,ready=ready,final=final,pending=pending,patch_bytes=n,receipt=hashlib.sha256(raw).hexdigest(),delivery=delivery,cancelled=cancelled,**{k:r.get(k) for k in ['status','stop_reason','kill_ok','artifact_mode','export_ok','budget_exhausted','step_limit_reached']})))
"""


def inspect(rid, rec):
    require(rec["run_id"] == rid and rec["kind"] == "answer" and len(rec["ids"]) == 1)
    require(
        all(
            CONFIG[k] == rec[k]
            for k in ("owner", "tenant", "commit", "image", "revision")
        )
    )
    r = abra.cli("status", rid, "--json")
    (item,) = r.get("result") or r["progress"]["cases"]
    require(
        r["runId"] == rid
        and item["id"] == rec["ids"][0]
        and item["sample"] == 1
        and item["sessionId"]
    )
    req = dict(root=analysis_host.sessions(CONFIG), sessionId=item["sessionId"])
    v = json.loads(
        analysis_host.ssh("python3 -c " + shlex.quote(REMOTE), encoded(req), timeout=60)
    )
    require(not item.get("taskId") or item["taskId"] == v["taskId"])
    return dict(
        v,
        at=abra.now(),
        status_run=r["status"],
        state=item["state"],
        cleanup=r["cleanup"]["state"],
    )


def review(rid, rec):
    before = inspect(rid, rec)
    require(
        before["status_run"] == "RUNNING"
        and before["pending"]
        and before["status"] == "running"
        and not before["cancelled"]
        and not before["delivery"]
    )
    samples = [
        v
        for x in (CHECKS / "minutes.jsonl").read_text().splitlines()[-6:]
        for v in json.loads(x).get("watch", [])
        if v["run"] == rid
        and v["session"] == before["sessionId"]
        and v["pending"] == before["pending"]
    ]
    require(len(samples) >= 4 and samples[-1]["age"] >= 600)
    return dict(
        run=rid,
        receipt=sha(encoded(rec)),
        before=before,
        samples=samples,
        manifest=read(MAIN / "manifest.sha256"),
    )


def validate_with_journal(e, receipt, status, proof):
    # The canceled case may omit taskId. Bind it to the unique run.started
    # in the same session's journal and independently check run.cancelled.
    (item,) = status.get("result") or status["progress"]["cases"]
    if not item.get("taskId"):
        v = inspect(e["run"], receipt)
        require(
            v["sessionId"] == item["sessionId"]
            and v["receipt"] == proof["after"]["receipt"]
            and v["cancelled"]
            and not v["delivery"]
        )
        status = dict(status, result=[dict(item, taskId=v["taskId"])])
    ORIGINAL(e, receipt, status, proof)


ORIGINAL = reconcile.validate_cancellation


def cancel(rid, reason):
    records = controller.receipts(MAIN)
    rec = records[rid]
    cid = rec["ids"][0]
    s = ledger.Sample(**rec["inputs"][cid]["sample"])
    require(s.dataset in ("deepswe", "office", "browsecomp"))
    require(
        sum(
            m["sample"] == vars(s)
            for r in records.values()
            if r["kind"] == "answer"
            for m in r["inputs"].values()
        )
        <= 2
    )
    folder = BASE / rid
    intent = folder / "intent.json"
    if not intent.exists():
        data = review(rid, rec)
        require(reason in ("confirmed_header_stall", "confirmed_stream_stall"))
        require(
            (reason == "confirmed_header_stall")
            == (data["samples"][-1]["header"] is None)
        )
        freeze(intent, dict(data, reason=reason))
        subprocess.run(["abra", "cancel", rid], capture_output=True, timeout=300)
    data = read(intent)
    after = inspect(rid, rec)
    require(
        after["cleanup"] == "completed"
        and after["cancelled"]
        and after["status"] == "finished"
        and after["kill_ok"]
        and after["stop_reason"] in ("aborted", "cancelled")
        and not after["delivery"]
    )
    if s.dataset == "deepswe":
        require(
            after["artifact_mode"] == "git_patch"
            and after["export_ok"]
            and not after["patch_bytes"]
        )
    proof = folder / "proof.json"
    if not proof.exists():
        freeze(
            proof,
            dict(
                run=rid,
                id=cid,
                receipt=data["receipt"],
                intent=sha(intent.read_bytes()),
                before=data["before"],
                after=after,
                stalled=True,
                all_unfinished_stalled=True,
            ),
        )
    evidence = folder / "release.json"
    freeze(
        evidence,
        dict(
            run=rid,
            id=cid,
            infra_confirmed=True,
            failure="congestion_cancel",
            no_valid_answer=True,
            proof=str(proof.relative_to(MAIN))
            if proof.is_relative_to(MAIN)
            else str(proof),
            sha256=sha(proof.read_bytes()),
        ),
    )
    reconcile.validate_cancellation = validate_with_journal
    reconcile.release(MAIN, evidence)


if __name__ == "__main__":
    os.umask(0o077)
    action, rid = sys.argv[1:]
    abra.preflight(CONFIG)
    if action == "inspect":
        print(inspect(rid, controller.receipts(MAIN)[rid]))
    else:
        with ledger.locked(MAIN):
            require(
                (MAIN / "pause-controller").exists() and (CHECKS / "manual").exists()
            )
            cancel(rid, action)
