"""Cache allowlisted terminal counters and compute per-benchmark timing distributions."""
import collections
import concurrent.futures
import json
import math
import os
from pathlib import Path
import statistics
import subprocess

ROOT=Path(__file__).resolve().parent
TERMINAL={"COMPLETED","FAILED","CANCELED","CANCELLED","TIMED_OUT","TERMINATED"}


def read(p):
    return json.loads(p.read_bytes())


def save(p,x):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(x,indent=2)+'\n')
    tmp.replace(p)


def counters(f):
    folder=f.parent
    target=folder/'usage.json'
    if target.exists():return read(target)
    rec=read(f)
    obs=folder/'observed.json'
    if not obs.exists() or read(obs)['status'] not in TERMINAL:return {}
    x=json.loads(subprocess.check_output(['abra','status',folder.name,'--json'],stderr=subprocess.DEVNULL,timeout=90))
    if x['runId']!=rec['run_id'] or x['status'] not in TERMINAL:raise ValueError('run')
    data={}
    for r in x['result']:
        cid=r['id']
        if cid in data or r['sample']!=1 or cid not in rec['ids']:raise ValueError('membership')
        s=r.get('stats') or {}
        m=s.get('model') or {}
        data[cid]=dict(benchmark=rec['benchmark'],state=r['state'],session=r.get('sessionId'),task=r.get('taskId'),
            queue_ms=s.get('queuedMs'),run_ms=s.get('runMs'),model_ms=m.get('durationMs'),
            calls=m.get('calls'),errors=m.get('errors'),inputs=m.get('inputTokens'),outputs=m.get('outputTokens'))
    if set(data)!=set(rec['ids']):raise ValueError('incomplete')
    save(target,data)
    return data


def distribution(values):
    ordered=sorted(v for v in values if v is not None)
    if not ordered:return dict(n=0)
    return dict(n=len(ordered),total=sum(ordered),median=statistics.median(ordered),
                p90=ordered[math.ceil(.9*len(ordered))-1],maximum=max(ordered))


def collect(p):
    by=collections.defaultdict(list)
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        jobs={pool.submit(counters,f):f for f in p.glob('runs/*/receipt.json')}
        for job in concurrent.futures.as_completed(jobs):
            try:rows=job.result()
            except Exception as exc:
                errors.append(dict(run=jobs[job].parent.name,error=type(exc).__name__))
                continue
            for row in rows.values():by[row['benchmark']].append(row)
    groups={}
    for b,rows in by.items():
        groups[b]=dict(n=len(rows),states=collections.Counter(r['state'] for r in rows),
            **{k:distribution([r[k] for r in rows]) for k in ('queue_ms','run_ms','model_ms','calls','errors','inputs','outputs')})
    save(p/'usage-summary.json',dict(scope='terminal attempts only',benchmarks=groups,missing_runs=errors))
    print(p.name,sum(len(v) for v in by.values()),len(errors),flush=True)


# Only allowlisted numeric counters and route checks leave AgenticFS.
WIRE = r"""
from collections import Counter
from pathlib import Path
import json,sys,re,hashlib
q=json.load(sys.stdin)
out={}
for sid in q['sessions']:
    assert re.fullmatch(r'ses_[A-Za-z0-9_-]+',sid)
    root=Path(q['root'])/sid
    counts=Counter()
    for f in [*root.glob('state/*.jsonl'),*root.glob('.attempts/exe_*/state/*.jsonl')]:
        if f.name in ('runner.jsonl','events.jsonl'):continue
        assert f.resolve().is_relative_to(root.resolve())
        for line in f.open('rb'):
            if not any(k in line for k in (b'abra.response',b'abra.request',b'cacheRead')):continue
            x=json.loads(line)
            m=x.get('message') or {}
            if m.get('role')=='assistant':
                u=m.get('usage') or {}
                counts['cache_read']+=int(u.get('cacheRead') or 0)
                counts['cache_write']+=int(u.get('cacheWrite') or 0)
            if x.get('customType')=='abra.request':
                counts['requests']+=1
                if q.get('limit'):
                    expected=hashlib.sha256(str(q['limit']).encode()).hexdigest()
                    counts['limit_ok']+=int(x['data']['params'].get('max_tokens')==expected)
                    if q.get('peek'):break
            if x.get('customType')!='abra.response':continue
            d=x['data']
            counts['responses']+=1
            if d.get('completion_tokens') is None:continue
            counts['reported']+=1
            counts['inputs']+=int(d.get('prompt_tokens') or 0)
            counts['outputs']+=int(d['completion_tokens'])
            counts['route_ok']+=int(d.get('provider')=='moonshotai' and d.get('service_tier')=='standard')
            if type(d.get('cost')) in (float,int):
                counts['priced']+=1
                counts['cost_nano']+=round(d['cost']*1e9)
    out[sid]=counts
print(json.dumps(out))
"""


def wire(p=ROOT/"task9-infron"):
    import shlex
    from recover import ssh
    from attempts import authorization
    auth=authorization() if p.name=='task9-infron' else {}
    c=read(p/'config.json')
    target=p/'wire-usage.json'
    data=read(target) if target.exists() else {}
    sessions={}
    for f in p.glob('runs/*/usage.json'):
        for i,row in read(f).items():
            sid=row['session']
            if not sid:continue
            if sid in sessions:raise ValueError('duplicate session')
            sessions[sid]=(i,f.parent.name,row)
    pending=sorted(set(sessions)-data.keys())
    for j in range(0,len(pending),32):
        batch=pending[j:j+32]
        payload=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=batch,limit=131072 if p.name in ('supplement-k31-highspeed','supplement-eas-hle','supplement-infron-hle','supplement-infron-paired') else None)
        got=json.loads(ssh('python3 -c '+shlex.quote(WIRE),json.dumps(payload).encode(),timeout=240))
        if set(got)!=set(batch):raise ValueError('coverage')
        data.update(got)
        save(target,data)
    groups=collections.defaultdict(collections.Counter)
    for sid,(i,rid,r) in sessions.items():
        d=data[sid]
        label='replacement' if i in auth and rid!=auth[i]['run'] else 'first'
        for k in ('all',label,r['benchmark'],label+'_'+r['benchmark']):
            groups[k].update(d)
            groups[k]['sessions']+=1
            groups[k]['counter_mismatch']+=any(d.get(f,0)!=(r[f] or 0) for f in ('inputs','outputs'))
            groups[k]['no_journal_requests']+=not d.get('requests')
    save(p/'wire-summary.json',groups)
    print(groups['all'])


if __name__=='__main__':
    import sys
    os.umask(0o077)
    if sys.argv[1:]==['wire']:wire()
    elif sys.argv[1:]==['standard-paired']:
        p=ROOT/'supplement-infron-paired'
        collect(p)
        wire(p)
    elif sys.argv[1:]==['standard-hle']:
        p=ROOT/'supplement-infron-hle'
        collect(p)
        wire(p)
    elif sys.argv[1:]==['eas-hle']:
        p=ROOT/'supplement-eas-hle'
        collect(p)
        wire(p)
    elif sys.argv[1:]==['highspeed']:
        p=ROOT/'supplement-k31-highspeed'
        collect(p)
        wire(p)
    else:
        for p in sorted(ROOT.glob('task9-*')):collect(p)
