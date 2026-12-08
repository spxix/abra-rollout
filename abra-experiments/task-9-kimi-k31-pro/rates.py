"""Incremental FC transport accounting. Only timestamps, counts and classifications leave the host."""
import collections
import datetime as dt
import json
import os
import shlex
import time
from recover import ROOT, read, ssh

REMOTE=r"""
import json,sys,time,datetime as dt,re
from pathlib import Path
x=json.load(sys.stdin)
now=time.time()
result={}
for sid,state in x['sessions'].items():
    assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
    root=Path(x['root'])/sid
    offsets=state.get('offsets',{})
    changes=[]
    for f in [*root.glob('state/*.jsonl'),*root.glob('.attempts/exe_*/state/*.jsonl')]:
        if f.name in ('runner.jsonl','events.jsonl'):continue
        key=str(f.relative_to(root))
        offset=offsets.get(key,0)
        assert f.resolve().is_relative_to(root.resolve()) and f.stat().st_size>=offset
        if f.stat().st_size==offset:continue
        with f.open('rb') as stream:
            stream.seek(offset)
            while (line:=stream.readline()).endswith(b'\n'):
                if b'abra.response' not in line and b'errorMessage' not in line and b'abra.request' not in line:continue
                row=json.loads(line)
                if not row.get('timestamp'):continue
                t=dt.datetime.fromisoformat(row['timestamp'].replace('Z','+00:00')).timestamp()
                d=row.get('data') or {}
                e=((row.get('message') or {}).get('errorMessage') or '').lower()
                if row.get('customType')=='abra.request':changes.append([t,'request',0,0])
                elif row.get('customType')=='abra.response' and d.get('completion_tokens') is not None:
                    changes.append([t,'usage',int(d.get('prompt_tokens') or 0),int(d['completion_tokens'])])
                elif e:
                    kind='rate' if '429' in e and 'rate' in e else 'other'
                    if re.search(r'insufficient_quota|quota_exceeded|quota (?:is )?exhausted|额度已耗尽|insufficient balance',e):kind='quota'
                    changes.append([t,kind,0,0])
            offsets[key]=stream.tell()-len(line)
    result[sid]=dict(offsets=offsets,events=changes)
print(json.dumps(result))
"""


def save(path,data):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data)+'\n')
    tmp.replace(path)


def sample(p):
    c=read(p/"config.json")
    target=p/"transport.json"
    data=read(target) if target.exists() else {}
    pending={}
    for f in p.glob("runs/*/observed.json"):
        receipt=read(f.parent/"receipt.json")
        b=receipt["benchmark"]
        if b not in ("deepswe","office","automation"):continue
        for r in read(f)["cases"]:
            sid=r.get("sessionId")
            if not sid:continue
            item=data.setdefault(sid,dict(benchmark=b,run=receipt['run_id'],id=r['id'],events=[],offsets={}))
            if item['run']!=receipt['run_id'] or item['id']!=r['id']:raise ValueError("identity mismatch")
            item['state']=r['state']
            if not item.get('terminal_read'):pending[sid]=dict(offsets=item['offsets'])
    ids=sorted(pending,key=lambda i:bool(data[i]['offsets']))
    for start in range(0,len(ids),48):
        batch=ids[start:start+48]
        payload=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
                     sessions={sid:pending[sid] for sid in batch})
        result=json.loads(ssh("python3 -c "+shlex.quote(REMOTE),json.dumps(payload).encode(),timeout=150))
        if set(result)!=set(batch):raise ValueError("coverage")
        for sid,v in result.items():
            item=data[sid]
            item['events'].extend(v['events'])
            item['offsets']=v['offsets']
            item['terminal_read']=bool(v['offsets']) and item['state'] in ('completed','failed','canceled')
        save(target,data)
    now=time.time()
    totals=collections.defaultdict(collections.Counter)
    for item in data.values():
        counts=totals[item['benchmark']]
        counts['seen']+=1
        events=sorted(item['events'])
        limited=[t for t,k,_,_ in events if k=='rate']
        if limited:
            counts['affected_total']+=1
            counts['rate_total']+=len(limited)
            counts['later_usage']+=any(t>max(limited) and k=='usage' for t,k,_,_ in events)
            counts['affected_'+item['state']]+=1
            counts['affected_5m']+=max(limited)>=now-300
        for t,k,i,o in events:
            if k=='quota':counts['quota_total']+=1
            if t<now-300:continue
            counts[k]+=1
            counts['input']+=i
            counts['output']+=o
    result=dict(at=dt.datetime.now(dt.timezone.utc).isoformat(),window_s=300,benchmarks=totals)
    with (p/"rate-windows.jsonl").open("a") as f:f.write(json.dumps(result)+"\n")
    return result


if __name__=="__main__":
    import fcntl
    os.umask(0o077)
    with (ROOT/'rates.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while True:
            for p in ROOT.glob("task9-*"):
                try:
                    v=sample(p)
                    if v['benchmarks']:print(p.name,v,flush=True)
                except Exception as exc:print(p.name,type(exc).__name__,flush=True)
            time.sleep(50)
