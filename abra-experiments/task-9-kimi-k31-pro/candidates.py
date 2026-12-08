"""Read-only 429 review. No admission, resampling or changes to first scores."""
import collections
import datetime as dt
import fcntl
import json
import os
import shlex
import time
from recover import ROOT, read, ssh, sha

P=ROOT/"task9-infron"
REMOTE=r"""
import hashlib,json,sys
from pathlib import Path
x=json.load(sys.stdin)
result={}
for sid,task in x['sessions'].items():
    try:
        root=Path(x['root'])/sid
        receipts=list(root.rglob('work/outputs/sandbox_receipt.json'))
        f,=receipts
        r=json.loads(f.read_bytes())
        folder=f.parents[2]
        flags=[]
        for path in (folder/'state').glob('*.jsonl'):
            if path.name in ('events.jsonl','runner.jsonl'):continue
            with path.open() as stream:
                for line in stream:
                    if '"assistant"' not in line:continue
                    m=json.loads(line).get('message') or {}
                    if m.get('role')!='assistant':continue
                    e=(m.get('errorMessage') or '').lower()
                    flags.append((m.get('stopReason'),'429' in e and 'rate' in e))
        ready=False
        for path in (root/'.puck/journal').glob('*.jsonl'):
            with path.open() as stream:
                for line in stream:
                    if '"answer"' not in line:continue
                    ev=json.loads(line).get('event',{})
                    if ev.get('runId')==task and ev.get('type')=='answer':
                        d=ev.get('data') or {}
                        ready |= d.get('status')=='ready' and bool((d.get('text') or '').strip())
        trailing=0
        for _,limited in reversed(flags):
            if not limited:break
            trailing+=1
        item=dict(receipt_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),ready_answer=ready,
                  trailing_429=trailing,rate_errors=sum(v for _,v in flags),instance=r.get('instance_id'),
                  stop=r.get('stop_reason'),budget=r.get('budget_exhausted'),export_ok=r.get('export_ok'),
                  patch_bytes=r.get('patch_bytes'),patch_sha256=r.get('patch_sha256'),
                  state_sha256=r.get('world_state_sha256'),length=any(k=='length' for k,_ in flags))
        result[sid]=item
    except Exception as e:result[sid]=dict(error=type(e).__name__)
print(json.dumps(result))
"""


def save(path,data):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2)+'\n')
    tmp.replace(path)


def classify(row):
    if row['state'] not in ('completed','failed','canceled'):return 'in_flight'
    e=row.get('evidence',{})
    if not e or e.get('error') or e['instance']!=row['id']:return 'review'
    if e['length']:return 'retain_length'
    if e['rate_errors']!=row['rate_errors']:return 'review'
    b=row['benchmark']
    interrupted=e['trailing_429']>0 and e['stop']=='error' and row['state']=='failed'
    if b=='deepswe':
        if row.get('patch_bytes') is None:return 'recover_artifact'
        if row['patch_bytes']>0:return 'retain_patch'
        if interrupted:return 'candidate_429_empty_patch'
    elif b=='automation':
        if not e['state_sha256'] and not row.get('rescued'):return 'recover_artifact'
        return 'retain_state'
    elif interrupted and not e['ready_answer']:
        if b=='office' and row.get('infra_verified'):return 'candidate_429_no_answer'
        return 'review'
    if e['budget'] and not e['ready_answer']:return 'review_budget'
    if row['state']=='completed' or row.get('score') is not None:return 'retain_first'
    return 'review'


def refresh():
    c=read(P/'config.json')
    trace=read(P/'transport.json')
    authorized=read(P/'authorized-retry.json')['cases']
    extra=read(P/'authorized-second.json')['cases']
    target=P/'rate-candidates.json'
    previous=read(target)['cases'] if target.exists() else {}
    cases={}
    pending={}
    for f in P.glob('runs/*/observed.json'):
        rid=f.parent.name
        for v in read(f)['cases']:
            sid=v.get('sessionId')
            if sid not in trace:continue
            t=trace[sid]
            events=sorted(t['events'])
            errors=[ts for ts,k,*_ in events if k=='rate']
            if not errors:continue
            cid=v['id']
            if t['run']!=rid or t['id']!=cid or sid in cases:raise ValueError('identity')
            row=dict(id=cid,sample=v['sample'],run=rid,task=v['taskId'],state=v['state'],benchmark=t['benchmark'],
                     rate_errors=len(errors),last_429_utc=dt.datetime.fromtimestamp(max(errors),dt.timezone.utc).isoformat(),
                     usage_after_last_429=any(ts>max(errors) and k=='usage' for ts,k,*_ in events),
                     input_tokens=sum(i for _,_,i,_ in events),output_tokens=sum(o for _,_,_,o in events))
            e=previous.get(sid,{}).get('evidence')
            if e and not e.get('error'):row['evidence']=e
            elif v['state'] in ('completed','failed','canceled'):pending[sid]=v['taskId']
            original=authorized.get(cid,{}).get('session')==sid
            row['authorized_once']=original
            row['replacement_attempt']=cid in authorized and not original
            base=P/'first-pass' if original and (P/'first-pass/ready.json').exists() else P
            if extra.get(cid,{}).get('session')==sid:base=P/'second-pass'
            row['attempt']=1 if not row['replacement_attempt'] else 2 if cid not in extra or base==P/'second-pass' else 3
            score=base/'scores'/(cid+'.json')
            if score.exists():
                r=read(score)
                if r['session_id']!=sid or r['task_id']!=v['taskId']:raise ValueError('score identity')
                row.update(score=r['score'],reason=r['reason'],score_sha256=sha(score.read_bytes()))
            infra=P/'infrastructure'/cid/(rid+'.json')
            row['infra_verified']=infra.exists() and read(infra).get('reason')=='office_upstream_429_no_answer'
            lease=base/'recovery'/cid/'lease.json'
            if lease.exists():
                proof=read(lease)
                if proof['session']!=sid:raise ValueError('lease identity')
                row.update(rescued=True,patch_sha256=proof['sha256'],patch_bytes=proof['bytes'])
            cases[sid]=row
    ids=list(pending)
    for i in range(0,len(ids),16):
        payload=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
                     sessions={sid:pending[sid] for sid in ids[i:i+16]})
        response=json.loads(ssh("python3 -c "+shlex.quote(REMOTE),json.dumps(payload).encode(),timeout=120))
        for sid,e in response.items():cases[sid]['evidence']=e
    totals=collections.defaultdict(collections.Counter)
    for row in cases.values():
        e=row.get('evidence',{})
        if e.get('export_ok') and e.get('patch_sha256'):
            row.update(patch_bytes=e['patch_bytes'],patch_sha256=e['patch_sha256'])
        row['classification']=classify(row)
        g=totals[row['benchmark']]
        if row['replacement_attempt']:row['classification']='superseded_interruption' if row['attempt']==2 and row['id'] in extra else 'replacement_no_further_retry'
        g['affected']+=1
        g[row['classification']]+=1
        g['usage_after_last_429']+=row['usage_after_last_429']
        g['failed']+=row['state']=='failed'
        g['scored']+='score' in row
        if row['classification'].startswith('candidate_'):
            g['candidate_scored_zero']+=row.get('score')==0
            g['candidate_input']+=row['input_tokens']
            g['candidate_output']+=row['output_tokens']
    at=dt.datetime.now(dt.timezone.utc).isoformat()
    save(target,dict(at=at,authorization='authorized-retry.json only',scope='Observed upstream 429; original evidence preserved',benchmarks=totals,cases=cases))
    with (P/'candidate-history.jsonl').open('a') as f:f.write(json.dumps(dict(at=at,benchmarks=totals))+'\n')


if __name__=='__main__':
    os.umask(0o077)
    with (P/'candidates.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while True:
            try:
                refresh()
                import subprocess,sys
                subprocess.run([sys.executable,'-B',ROOT/'budget.py'],stdout=subprocess.DEVNULL,check=True)
            except Exception as e:print(type(e).__name__,flush=True)
            time.sleep(60)
