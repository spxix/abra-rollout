"""Short Shanghai FC instance-count check. No rollout, model, template build or workload."""
import collections, concurrent.futures, fcntl, http.client, json, os, subprocess, threading, time, uuid
from pathlib import Path
from cloud import api
os.umask(0o077)
d=Path(__file__).resolve().parent/"formal"/"instances-test"
d.mkdir(exist_ok=True)
lock=(d/'lock').open('a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
ledger=json.loads((d.parent/'automation/templates.json').read_text())
item,=ledger['items'].values()
tid=item['template_id']
alias=item['template_alias']
key=api.fc_options()['api_key']
local=threading.local()
def request(method,path,data=None):
    try:
        if not getattr(local,'c',None):local.c=http.client.HTTPSConnection(api.API.split('//')[1],timeout=9)
        local.c.request(method,path,json.dumps(data) if data else None,{'X-API-Key':key,'Content-Type':'application/json'})
        r=local.c.getresponse();b=r.read()
        return r.status,json.loads(b) if r.status in (200,201) and b else {}
    except Exception as e:
        local.c=None
        return type(e).__name__,{}
def save(name,obj):
    p=d/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(obj,indent=2));t.replace(p)
def inventory():
    q=api.Sandbox.list(query=api.SandboxQuery(state=[api.SandboxState.RUNNING,api.SandboxState.PAUSED]),limit=100,**api.fc_options())
    a=[]
    while q.has_next:a.extend(q.next_items())
    return a
new=not (d/'receipt.json').exists()
if new:
    runs=json.loads(subprocess.check_output(['abra','list','--all'],stderr=subprocess.DEVNULL))
    assert all(r['status'] in ('COMPLETED','FAILED','CANCELED','CANCELLED','TERMINATED','TIMED_OUT') for r in runs)
    before=api.inventory();assert not inventory()
    t=api.fc('GET','/templates/'+tid)
    assert ledger['state']=='ready' and not t['public'] and alias in t['aliases'] and before[tid]['build_id']==item['build_id'] and t['cpuCount']==2 and t['memoryMB']==8192
    save('receipt.json',dict(at=api.now(),batch=str(uuid.uuid4()),ids=[str(uuid.uuid4()) for _ in range(272)],template=tid,build=before[tid]['build_id'],before_templates=list(before),before_live=[],cpu=2,memory_mb=8192,ttl=120,abra_active=0))
rec=json.loads((d/'receipt.json').read_text());batch=rec['batch'];ids=rec['ids']
def create(i):
    start=time.monotonic()
    code,x=request('POST','/sandboxes',dict(templateID=tid,timeout=120,secure=True,allowInternetAccess=False,metadata=dict(verification=ids[i],batch=batch)))
    row=dict(at=api.now(),i=i,http=code,sid=x.get('sandboxID'),ms=round(1000*(time.monotonic()-start)))
    save(f'instances/{i}.json',row)
    return row
def mine(a):
    return {x.sandbox_id:x for x in a if (x.metadata or {}).get('batch')==batch}
def check(a):
    assert len({x.metadata['verification'] for x in a.values()})==len(a)
    assert all(x.metadata['verification'] in ids and x.template_id.removesuffix(':latest') in (tid,alias) for x in a.values())
def end(s):
    code,_=request('DELETE','/sandboxes/'+s)
    return s,code
def confirm(s):return s,request('GET','/sandboxes/'+s)[0]
(d/'instances').mkdir(exist_ok=True)
start=time.monotonic()
with concurrent.futures.ThreadPoolExecutor(24) as pool:
    try:
        if new:
            n=0;waves=[]
            for target in (1,32,128,256,272):
                if time.monotonic()-start>70:break
                rows=list(pool.map(create,range(n,target)));n=target
                for _ in range(8):
                    allboxes=inventory();a=mine(allboxes);check(a)
                    if len(a)==n:break
                    time.sleep(1)
                wave=dict(at=api.now(),target=n,elapsed=round(time.monotonic()-start,2),owned=len(a),other=len(allboxes)-len(a),states=dict(collections.Counter(str(x.state) for x in a.values())),responses=dict(collections.Counter(str(r['http']) for r in rows)))
                print(wave,flush=True);waves.append(wave);save('waves.json',waves)
                if len(a)!=n or len(allboxes)!=n or any(r['http']!=201 or r['sid'] not in a for r in rows):break
    finally:
        a=mine(inventory());check(a)
        known={json.loads(f.read_text())['sid'] for f in (d/'instances').glob('*.json')}-{None}
        save('owned.json',dict(at=api.now(),ids=list(a)))
        stopped=dict(pool.map(end,a))
        codes=dict(pool.map(confirm,known|set(a)))
        for _ in range(3):
            if all(v==404 for v in codes.values()):break
            time.sleep(2);codes.update(pool.map(confirm,[s for s,v in codes.items() if v!=404]))
        left=mine(inventory())
        save('termination.json',dict(at=api.now(),termination=stopped,readback=codes,remaining=list(left)))
        print('readback',collections.Counter(codes.values()),'remaining',len(left),flush=True)
