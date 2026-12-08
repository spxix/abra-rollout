"""Count zero scores by observed timeout class on each designated attempt."""
import os,json,shlex,re
from collections import Counter
from datetime import datetime,timezone
from compare import ROOT,BASE,load,read,check
from attempts import digest
from recover import PRIVATE,ssh,encoded
from usage import save

E,I,T,H,S=[ROOT/k for k in ('task9-eas','task9-infron','supplement-eas-timeout','supplement-eas-hle','supplement-k31-highspeed')]
N=ROOT/"supplement-infron-hle"
A=ROOT/"supplement-eas-automation"
P=ROOT/"supplement-infron-paired"
REMOTE=r"""
import json,sys,datetime,re
from pathlib import Path
q=json.load(sys.stdin)
out={}
for sid in q['sessions']:
 assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
 root=Path(q['root'])/sid
 req=[];res=[]
 for f in [*root.glob('state/*.jsonl'),*root.glob('.attempts/exe_*/state/*.jsonl')]:
  if f.name in ('runner.jsonl','events.jsonl'):continue
  assert f.resolve().is_relative_to(root.resolve())
  for line in f.open('rb'):
   if b'abra.request' not in line and b'abra.response' not in line:continue
   x=json.loads(line);k=x.get('customType')
   if k in ('abra.request','abra.response'):
    (req if k=='abra.request' else res).append(datetime.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp())
 out[sid]=round(1000*(max(res)-max(req))) if req and len(req)==len(res) and max(res)>=max(req) else None
print(json.dumps(out))
"""

def timings(p,rows):
    f=ROOT/'last-request-ms.json'
    data=read(f) if f.exists() else {}
    c=read(p/'config.json')
    pending=[v['session_id'] for v in rows.values() if (v['score']==0 or v.get('exact')==0) and v['session_id'] not in data]
    for j in range(0,len(pending),48):
        batch=pending[j:j+48]
        q=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=batch)
        got=json.loads(ssh('python3 -c '+shlex.quote(REMOTE),encoded(q),timeout=240))
        check(set(got)==set(batch))
        data.update(got)
        save(f,data)
    return data

def audit(p):
    rows=load(p)[1] if p!=S else {f.stem:read(f) for f in p.glob('scores/*.json')}
    times=timings(p,rows)
    known={v['id']:v for v in read(I/'empty-timing.json').values()}
    partial=read(S/'partial.json')
    ordinary=read(p/'request-times.json') if p in (N,P) else {}
    proof={}
    for i,r in rows.items():
        f=PRIVATE/p.name/'answers'/(i+'.json')
        check(digest(f)==r['sha256'])
        a=read(f)['archive'];b=r['benchmark']
        receipt=a.get('receipt',{})
        if b in ('deepswe','office','automation'):check(type(receipt.get('budget_exhausted')) is bool)
        budget=bool(receipt.get('budget_exhausted') or a.get('budget_timeout'))
        test=r['reason']=='tests_timeout'
        if test:
            d=read(p/'deep'/i/'formal/result.json')
            log=PRIVATE/p.name/'deep'/i/'formal/test-stdout.txt'
            check(d['exit']==124 and d['reason']==r['reason'] and digest(log)==d['files']['test-stdout.txt'])
        ms=times.get(r['session_id'])
        near=ms is not None and 1800000<=ms<1805000
        suspect=early=False
        if p==I and (r['reason']=='empty' or i==partial['id']):
            v=partial if i==partial['id'] else known[i]
            check(v['sha256']==r['sha256'] and v['last_ms']==ms)
            suspect=near
            early=not near
        if p in (N,P):
            v=ordinary[r['session_id']]['rows']
            check(v and v[-1].get('stop'))
            if v[-1]['stop']=='stop' and not v[-1].get('visible'):
                # Only the old 1,800 s boundary has independent reproduction.
                suspect=near
                early=ms is not None and ms<1800000
                check(suspect or early)  # review any new cutoff before classification
        zero=r['score']==0 or r.get('exact')==0
        proof[i]=dict(benchmark=b,run=r['run_id'],session=r['session_id'],task=r['task_id'],sample=1,score=r['score'],
            exact=r.get('exact'),reason=r['reason'],budget_zero=budget and r['score']==0,budget_pass=budget and r['score']!=0,
            tests_zero=test,suspected_zero=suspect,early_empty=early,unclassified_near=zero and near and not suspect,
            missing_last_ms=zero and ms is None,last_ms=ms)
    return proof

def group(rows,base):
    result={}
    for b in sorted(set(v['benchmark'] for v in base.values())):
        g=[v for v in rows.values() if v['benchmark']==b]
        n=sum(v['benchmark']==b for v in base.values())
        result[b]=dict(n=n,checked=len(g),pending=n-len(g),**{k:sum(v[k] for v in g) for k in
            ('budget_zero','budget_pass','tests_zero','suspected_zero','early_empty','unclassified_near','missing_last_ms')})
    return result

if __name__=='__main__':
    os.umask(0o077)
    data={p:audit(p) for p in (BASE,E,I,T,H,S,N,A,P)}
    merged={}
    for p,extra,label in ((E,[T,H,A],'replaced'),(I,[S,N],'replaced'),(I,[P,N],'ordinary')):
        rows=data[p].copy()
        for q in extra:
            sel=read(q/'selection.json')
            ids=sel['pairs'].keys() if q==T else sel['original'].keys() if q in (H,A) else read(N/'selection.json')['highspeed'].keys() if q in (S,P) else read(N/'schedule.json')['ids']
            check(data[q].keys()<=set(ids))
            for i in ids:rows.pop(i)
            rows.update(data[q])
        merged[p.name+'-'+label]=group(rows,data[BASE])
    groups={p.name:group(data[p],data[BASE]) for p in (BASE,E,I)}
    groups.update(merged)
    save(ROOT/'timeout-audit.json',dict(at=datetime.now(timezone.utc).isoformat(),groups=groups,attempts={p.name:v for p,v in data.items()}))
    for p,g in groups.items():print(p,{b:tuple(v[k] for k in ('pending','budget_zero','tests_zero','suspected_zero','unclassified_near','missing_last_ms')) for b,v in g.items()})
