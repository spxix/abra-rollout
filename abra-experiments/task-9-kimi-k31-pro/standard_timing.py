"""Check outgoing fingerprints and per-request duration without copying response text."""
from standard_hle import STD,read,encoded
from recover import ssh
from usage import save,distribution
from collections import Counter
import json,os,shlex,time
REMOTE=r"""
import json,time,sys,re,hashlib,datetime
from pathlib import Path
q=json.load(sys.stdin)
out={}
for sid in q['sessions']:
 assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
 root=Path(q['root'])/sid
 rows=[]
 for f in [*root.glob('state/*.jsonl'),*root.glob('.attempts/exe_*/state/*.jsonl')]:
  if f.name in ('runner.jsonl','events.jsonl'):continue
  assert f.resolve().is_relative_to(root.resolve())
  for line in f.open('rb'):
   if not line.endswith(b'\n') or not any(k in line for k in (b'abra.request',b'abra.http',b'abra.response',b'stopReason')):continue
   x=json.loads(line);k=x.get('customType');d=x.get('data') or {};m=x.get('message') or {}
   t=datetime.datetime.fromisoformat(x['timestamp'].replace('Z','+00:00')).timestamp() if x.get('timestamp') else None
   if k=='abra.request':
    p=d['params']
    match=lambda k,v:p.get(k)==hashlib.sha256(v.encode()).hexdigest()
    rows.append(dict(start=t,cap=match('max_tokens','131072'),model=match('model','moonshotai/kimi-k3.1-pro'),effort=match('reasoning','{"effort":"xhigh"}')))
   if not rows:continue
   a=rows[-1]
   if k=='abra.http':a.update(http=d.get('status'),headers=t)
   if k=='abra.response':a.update(end=t,seconds=round(t-a['start'],3),outputs=d.get('completion_tokens'),route=d.get('provider')=='moonshotai' and d.get('service_tier')=='standard',cost=d.get('cost'))
   if m.get('role')=='assistant':
    parts=m.get('content') or []
    text=parts if isinstance(parts,str) else ''.join(p.get('text','') for p in parts if p.get('type')=='text')
    err=m.get('errorMessage','') or ''
    stop=m.get('rawStopReason') or m.get('stopReason')
    a.update(stop=stop if stop in ('stop','length','error','aborted','content_filter') else 'other',visible=bool(text.strip()),characters=len(text),rate=err.startswith('429'),quota=bool(re.search('insufficient.balance|quota.exhausted|insufficient.quota',err,re.I)))
 out[sid]=rows
print(json.dumps(out))
"""

def sample(STD=STD):
    c=read(STD/'config.json')
    path=STD/'request-times.json'
    data=read(path) if path.exists() else {}
    sessions={v['sessionId']:v for f in STD.glob('runs/*/observed.json') for v in read(f)['cases'] if v.get('sessionId')}
    pending=[sid for sid,v in sessions.items() if not data.get(sid,{}).get('terminal')]
    for j in range(0,len(pending),48):
        ids=pending[j:j+48]
        q=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=ids)
        got=json.loads(ssh('python3 -c '+shlex.quote(REMOTE),encoded(q),timeout=150))
        assert got.keys()==set(ids)
        for sid,rows in got.items():
            v=sessions[sid]
            data[sid]=dict(id=v['id'],task=v['taskId'],rows=rows,terminal=v['state'] in ('completed','failed','canceled') and bool(rows and 'stop' in rows[-1]))
    save(path,data)
    rows=[a for v in data.values() for a in v['rows']]
    done=[a for a in rows if 'end' in a]
    active=[a for a in rows if 'end' not in a]
    rates=[a['outputs']/a['seconds'] for a in done if a.get('outputs') and a['seconds']>0]
    now=time.time()
    out=dict(at=now,sessions=len(sessions),requests=len(rows),verified=sum(a['cap'] and a['model'] and a['effort'] for a in rows),
        http=Counter(a.get('http') for a in rows),stops=Counter(a.get('stop') for a in done),waiting=len(active),
        oldest_wait_s=round(max([now-a['start'] for a in active] or [0])),waiting_over_1800=sum(now-a['start']>1800 for a in active),
        rate=sum(bool(a.get('rate')) for a in rows),quota=sum(bool(a.get('quota')) for a in rows),
        visible=sum(bool(a.get('visible')) for a in done),route_ok=sum(a['route'] for a in done),completed=len(done),
        ended_over_1800=sum(a['seconds']>1800 for a in done),visible_over_1800=sum(a['seconds']>1800 and bool(a.get('visible')) for a in done),
        near_1800=sum(1800<=a['seconds']<1805 for a in done),near_7200=sum(7200<=a['seconds']<7205 for a in done),
        near_10800=sum(10800<=a['seconds']<10805 for a in done),
        duration=distribution([a['seconds'] for a in done]),effective_tps=distribution(rates))
    with (STD/'timing-history.jsonl').open('a') as f:f.write(json.dumps(out)+'\n')
    return out

if __name__=='__main__':
    os.umask(0o077)
    print(json.dumps(sample()))
