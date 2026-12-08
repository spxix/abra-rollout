"""Check failed FC creations against platform counters, remote receipts and live inventory."""
import collections

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]/"general-eval"))
from analysis_host import ssh
from cloud import api
from cloud.resources import save, require

REMOTE = r"""
import hashlib,json,sys
from pathlib import Path
x=json.load(sys.stdin)
root=Path(x['root'])/x['session']
if x.get('execution'):root=root/'.attempts'/x['execution']
f=root/'work/outputs/sandbox_receipt.json'
d=json.loads(f.read_bytes())
attempts=d.get('creation_attempts',[])
rows=[json.loads(line) for path in (root/'state').glob('*.jsonl') if path.name not in ('runner.jsonl','events.jsonl') for line in path.open() if line.strip()]
seen=sum(row.get('customType')=='abra.request' for row in rows)
msgs=[row['message'] for row in rows if (row.get('message') or {}).get('role')=='assistant']
def rate(m):
    e=m.get('errorMessage','').lower()
    return m.get('stopReason')=='error' and '429' in e and 'rate' in e and 'limit' in e and not m.get('content')
only_tools_or_rate=all(m.get('stopReason')=='toolUse' or rate(m) for m in msgs)
ready=sum(1 for path in (Path(x['root'])/x['session']/'.puck/journal').glob('*.jsonl') for line in path.open() if line.strip() and (ev:=json.loads(line).get('event',{})).get('runId')==x['task'] and ev.get('type')=='answer' and (ev.get('data',{}).get('status')=='ready' or ev.get('data',{}).get('text')))
print(json.dumps(dict(receipt_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
    pi_session=d.get('session_id'),final_rate=bool(msgs and rate(msgs[-1])),only_tools_or_rate=only_tools_or_rate,ready_answers=ready,rate_errors=sum(rate(m) for m in msgs),budget=d.get('budget_exhausted'),stop=d.get('stop_reason'),instance=d.get('instance_id'),template=d.get('template_id'),
    creation=d.get('creation_id'),stage=d.get('initialization',{}).get('failed_stage'),
    sandbox=d.get('sandbox_id'),requests=seen,steps=d.get('steps'),export=d.get('export_ok'),
    artifact_exists=any((root/'work/outputs'/n).exists() for n in ('model.patch','world_state.json')),
    attempts=[{k:a.get(k) for k in ('http','outcome','request_id','reason','service_code','started_ms')} for a in attempts])))
"""


def read(p):
    return json.loads(p.read_bytes())


def inspect(p, live):
    c = read(p/"config.json")
    cache = {}
    counts = collections.Counter()
    for f in p.glob("audit/*.json"):
        a = read(f)
        if a["state"] != "failed" or a["stage"] != "archive":
            continue
        rid, cid = a["run"], a["id"]
        rec = read(p/"runs"/rid/"receipt.json")
        if rec["benchmark"] not in ("deepswe","office","automation"):
            continue
        target = p/"infrastructure"/cid/(rid+".json")
        if target.exists():
            counts["verified_before"] += 1
            continue
        try:
            if rid not in cache:
                status = json.loads(subprocess.check_output(["abra","status",rid,"--json"],stderr=subprocess.DEVNULL,timeout=90))
                require(status["runId"] == rid)
                cache[rid] = status.get("result") or status["progress"]["cases"]
            (r,) = [i for i in cache[rid] if i["id"] == cid]
            require(r["state"] == "failed" and r["sample"] == 1 and r["taskId"] == a["task"] and r["sessionId"] == a["session"])
            calls=r["stats"]["model"]["calls"]
            tools=r["stats"]["tools"]["calls"]
            if calls and rec["benchmark"]!="office":continue
            x = dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
                     session=a["session"],task=a["task"],execution=r.get("executionId"))
            d = json.loads(ssh("python3 -c "+shlex.quote(REMOTE),json.dumps(x).encode(),timeout=45))
            require(d["pi_session"] and d["instance"] == cid and d["template"] == rec["inputs"][cid]["template_id"])
            require(d["creation"] and not d["ready_answers"] and not d["artifact_exists"])
            if calls:
                require(d["stop"]=="error" and d["final_rate"] and d["only_tools_or_rate"] and not d["budget"])
                require(d["requests"]>0 and d["sandbox"] and api.gone(d["sandbox"])==404)
                d.update(reason="office_upstream_429_no_answer",termination_http=404)
            else:
                require(not tools and d["stage"]=="create" and not any(d[k] for k in ("sandbox","requests","steps","export")))
                require(d["attempts"] and all(t["http"]==400 and t["outcome"]=="failed" and t["request_id"] for t in d["attempts"]))
                d.update(reason="creation_400")
            require(not any(m.get("abra_creation") == d["creation"] or m.get("abra_session") == d["pi_session"] for m in live))
            save(target,dict(at=api.now(),run=rid,session=a["session"],task=a["task"],sample=1,benchmark=rec["benchmark"],
                 platform_model_calls=calls,platform_tool_calls=tools,live_matches=0,**d))
            counts["verified_now"] += 1
        except Exception as exc:
            import traceback
            counts[(type(exc).__name__,traceback.extract_tb(exc.__traceback__)[-2].lineno)] += 1
    print(p.name,counts)


if __name__ == "__main__":
    os.umask(0o077)
    pager = api.Sandbox.list(limit=100,**api.fc_options())
    live = []
    while pager.has_next:
        live.extend(b.metadata or {} for b in pager.next_items())
    for p in ROOT.glob("task9-*"):
        inspect(p,live)
