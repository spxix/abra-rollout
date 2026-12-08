"""Verify pure upstream rejections separately from valid model responses."""
import collections
import fcntl
import json
import os
import shlex
import sys
from highspeed import HS,PRIVATE,ENTRY,G,MODEL,read,require,digest,freeze,encoded,selected,service
from recover import ssh

REMOTE=r"""
import json,sys,pathlib,hashlib,re
q=json.load(sys.stdin)
out={}
for sid,tid in q['sessions'].items():
    assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
    root=pathlib.Path(q['root'])/sid
    files=[p for p in root.rglob('state/*.jsonl') if p.name not in ('runner.jsonl','events.jsonl')]
    (f,)=files
    assert f.resolve().is_relative_to(root.resolve())
    data=f.read_bytes()
    rows=[json.loads(l) for l in data.splitlines() if l.strip()]
    requests=[x['data'] for x in rows if x.get('customType')=='abra.request']
    responses=[x['data'] for x in rows if x.get('customType')=='abra.response']
    http=[x['data'].get('status') for x in rows if x.get('customType')=='abra.http']
    msgs=[x['message'] for x in rows if (x.get('message') or {}).get('role')=='assistant']
    events=[x for p in (root/'.puck/journal').glob('*.jsonl') for l in p.open() if (x:=json.loads(l)['event']).get('runId')==tid]
    flags=dict(matched_count=len(requests)==len(responses)==len(msgs)>0,
        cap=all(x['params'].get('max_tokens')==hashlib.sha256(b'131072').hexdigest() for x in requests),
        upstream=all(m.get('stopReason')=='error' and m.get('errorMessage','').startswith('429') and 'upstream' in m['errorMessage'].lower() for m in msgs),
        no_http_success=all(v==429 for v in http),
        no_content=all(not m.get('content') or all(p.get('type') in ('thinking','text') and not p.get('thinking') and not p.get('text') for p in m['content']) for m in msgs),
        no_usage=all(not any((m.get('usage') or {}).get(k) for k in ('input','output','totalTokens','cacheRead','cacheWrite')) for m in msgs)
                 and all(not any(x.get(k) for k in ('prompt_tokens','completion_tokens','total_tokens','cost')) for x in responses),
        no_answer=bool(events) and not any(x['type']=='answer' and (x['data'].get('status')=='ready' or x['data'].get('text')) for x in events))
    out[sid]=dict(flags=flags,requests=len(requests),journal_sha256=hashlib.sha256(data).hexdigest())
print(json.dumps(out))
"""


def inspect():
    c=read(HS/'config.json')
    pending={}
    cases={}
    for f in HS.glob('runs/*/observed.json'):
        rec=read(f.parent/'receipt.json')
        for v in read(f)['cases']:
            if v['state']!='failed':continue
            i=v['id']
            sid=v['sessionId']
            require(v['sample']==1 and i in rec['ids'] and sid not in cases)
            pending[sid]=v['taskId']
            cases[sid]=dict(id=i,run=f.parent.name,task=v['taskId'],session=sid,sample=1,receipt=digest(f.parent/'receipt.json'))
    payload=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=pending)
    proof=json.loads(ssh("python3 -c "+shlex.quote(REMOTE),encoded(payload),timeout=180))
    require(proof.keys()==cases.keys())
    for sid,e in proof.items():
        cases[sid].update(e,pure=all(e['flags'].values()))
    G['save'](HS/'rejections.json',dict(at=G['now'](),cases=cases))
    print('checked',len(cases),'pure',sum(v['pure'] for v in cases.values()),
          'unmatched',collections.Counter(k for v in cases.values() for k,ok in v['flags'].items() if not ok))




def projection(receipt,excluded):
    ids=[i for i in receipt['ids'] if excluded.get(i,{}).get('run')!=receipt['run_id']]
    return dict(receipt,ids=ids,inputs={i:receipt['inputs'][i] for i in ids})


def projected_read(path):
    x=read(path)
    if path.name=='receipt.json' and path.parent.parent==HS/'runs':
        return projection(x,exclusions())
    return x


def exclusions():
    p=HS/'rejected'/'manifest.json'
    if not p.exists():return {}
    require((HS/'rejected'/'ready.json').exists())
    require(read(HS/'rejected'/'ready.json')['manifest']==digest(p))
    return read(p)['cases']


def checked_rows(rid,rows):
    skip=exclusions()
    keep=[]
    for r in rows:
        e=skip.get(r['id'],{})
        if e.get('run')!=rid:keep.append(r);continue
        require(r['sessionId']==e['session'] and r['taskId']==e['task'] and r['state']=='failed' and r['sample']==1)
    return keep


def attempts():
    skip=exclusions()
    valid={}
    seen=set()
    for f in HS.glob('runs/*/receipt.json'):
        r=read(f)
        require(f.parent.name==r['run_id'] and r['identity']==read(HS/'selection.json')['identity'])
        require(len(r['ids'])==len(r['inputs']) and set(r['ids'])==r['inputs'].keys())
        for i in r['ids']:
            e=skip.get(i,{})
            if e.get('run')==r['run_id']:
                require(e['pure'] and all(e['flags'].values()) and digest(f)==e['receipt'])
                require(not (HS/'rejected'/'scores'/(i+'.json')).exists())
                seen.add(i)
            else:
                require(i not in valid)
                valid[i]=r['run_id']
    require(seen==skip.keys())
    return valid


def validate_plan():
    _,expected=selected()
    skip=exclusions()
    valid=attempts()
    require(set(valid)<=expected.keys() and set(skip)<=expected.keys())
    for f in HS.glob('runs/*/receipt.json'):
        r=read(f)
        require(r['experiment']==HS.name and r['run_id']==f.parent.name)
        require(all(expected[i]==r['inputs'][i] for i in r['ids']))
    for i,e in skip.items():
        incident=read(HS/'rejected'/'audit'/(i+'.json'))
        require(incident['run']==e['run'] and incident['session']==e['session'] and incident['task']==e['task'])
    return valid


def prepare_rejections(approved_digest):
    """Only called after explicit approval and native handover, under the controller lock."""
    path=HS/'rejections.json'
    require(digest(path)==approved_digest)
    require((HS/'pause-controller').exists() and not (HS/'rejected'/'ready.json').exists())
    status=read(HS/'status.json')
    require(status['reserved']==0 and status['paused'] and status['submitted']==59 and status['scored']==5)
    cases={}
    for sid,e in read(path)['cases'].items():
        i=e['id']
        require(i not in cases and sid==e['session'] and e['pure'] and all(e['flags'].values()))
        run=HS/'runs'/e['run']
        require(digest(run/'receipt.json')==e['receipt'])
        (v,)=[x for x in read(run/'observed.json')['cases'] if x['id']==i]
        require(v['state']=='failed' and v['sessionId']==sid and v['taskId']==e['task'])
        require(not (HS/'scores'/(i+'.json')).exists() and not (PRIVATE/HS.name/'answers'/(i+'.json')).exists())
        a=read(HS/'audit'/(i+'.json'))
        require(a['session']==sid and a['stage']=='archive' and a['disposition']=='audit')
        cases[i]=e
    require(len(cases)==54 and set(cases)=={p.stem for p in HS.glob('audit/*.json')})
    dest=HS/'rejected'
    freeze(dest/'manifest.json',encoded(dict(source=approved_digest,cases=cases)))
    freeze(dest/'summary.json',(HS/'summary.json').read_bytes())
    (dest/'audit').mkdir(mode=0o700)
    for i in cases:(HS/'audit'/(i+'.json')).rename(dest/'audit'/(i+'.json'))
    freeze(dest/'ready.json',encoded(dict(manifest=digest(dest/'manifest.json'))))
    require(len(validate_plan())==5)


def capacity(busy):
    n=read(HS/'admission.json')['slots']
    require(type(n) is int and 0<=n<=32)
    if (HS/'hold.json').exists():n=0
    return n,max(0,n-busy)


def checked_results(rid,rows):
    kept=checked_rows(rid,rows)
    if any(r['state']=='failed' for r in kept) and not (HS/'hold.json').exists():
        G['save'](HS/'hold.json',dict(at=G['now'](),reason='new failed session',run=rid))
    return kept


def guard(ids,rows):
    valid=validate_plan()
    require(ids and len(ids)==len(set(ids)) and not set(ids).intersection(valid))
    require(not (HS/'hold.json').exists() and len(ids)<=capacity(0)[0])
    _,expected=selected()
    require(all(rows[i]==expected[i] for i in ids))


def program():
    selection=read(HS/'selection.json')
    version=HS/'versions'/(selection['identity']+'.json')
    require(digest(version)==selection['identity'] and digest(ENTRY)==read(version)['files']['evaluate'])
    src=ENTRY.read_text()
    for old,new in [
        ('            jobs = {}','            check(version==pinned,"supplement identity")\n            read=projected_read\n            jobs = {}'),
        ('free = max(0, c["slots"] - len(busy))','admission_limit,free=capacity(len(busy))'),
        ('        reserved=len(busy),','        admission_limit=admission_limit,\n        reserved=len(busy),'),
        ('def submit(ids, clear):','def submit(ids, clear):\n    guard(ids,rows)'),
        ('            check(\n                len({r["id"] for r in result})','            result=checked_results(rid,result)\n            check(\n                len({r["id"] for r in result})')]:
        require(src.count(old)==1)
        src=src.replace(old,new)
    return compile(src,str(ENTRY),'exec')


def run():
    import summary
    validate_plan()
    require(not (HS/'pause-controller').exists())
    summary.read=projected_read
    sys.argv=[str(ENTRY),'run',str(HS)]
    exec(program(),dict(__name__='__main__',__file__=str(ENTRY),pinned=read(HS/'selection.json')['identity'],
        projected_read=projected_read,capacity=capacity,guard=guard,checked_results=checked_results))


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['inspect']:inspect()
    elif len(sys.argv)==3 and sys.argv[1]=='prepare':
        with (HS/'lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            prepare_rejections(sys.argv[2])
    elif sys.argv[1:]==['run']:run()
    else:raise SystemExit('expected inspect, prepare or run')
