"""Reconcile the user-ended AutomationBench cohort, preserving missing observations."""
import collections,concurrent.futures,json,os,shlex,subprocess
from attempts import OUT,read,require,digest,ledger
from infrastructure import api,ssh,save

P=OUT/'budget-stop'
REMOTE=r"""
import sys,json,hashlib,re
from pathlib import Path
q=json.load(sys.stdin)
res={}
for sid in q['sessions']:
 assert re.fullmatch('ses_[A-Za-z0-9_-]+',sid)
 p=Path(q['root'])/sid
 assert p.is_dir()
 paths=list(p.rglob('work/outputs/sandbox_receipt.json'))
 assert len(paths)<=1
 v={}
 if paths:
  f=paths[0]
  r=json.loads(f.read_bytes())
  v={k:r.get(k) for k in ('instance_id','template_id','sandbox_id','status','kill_ok','export_ok','budget_exhausted')}
  v['receipt_sha256']=hashlib.sha256(f.read_bytes()).hexdigest()
 v['world_files']=len(list(p.rglob('work/outputs/world_state.json')))
 res[sid]=v
print(json.dumps(res))
"""

def status(rid):
    x=json.loads(subprocess.check_output(['abra','status',rid,'--json'],stderr=subprocess.DEVNULL,timeout=120))
    require(x['runId']==rid and x['status']=='CANCELED')
    return rid,x

def audit():
    records,first,selected=ledger()
    require(not (OUT/'resume-automation.json').exists() and read(OUT/'admission.json')['slots']==0 and not read(P/'decision.json')['resume'])
    ids={i for i,r in records.items() if r['benchmark']=='automation'}
    require(ids==read(P/'before.json').keys() and len(ids)==10)
    with concurrent.futures.ThreadPoolExecutor(5) as pool:states=dict(pool.map(status,ids))
    platform={r['runId']:r for r in json.loads(subprocess.check_output(['abra','list','--all'],stderr=subprocess.DEVNULL,timeout=120))}
    canceled={}
    done={}
    for rid,x in states.items():
        require(read(P/(rid+'.json'))['exit']==0 and platform[rid]['status']=='CANCELED' and platform[rid]['commit']==records[rid]['commit'])
        obs=read(OUT/'runs'/rid/'observed.json')
        require(obs['status']=='CANCELED')
        seen={r['id']:r for r in obs['cases']}
        require(seen.keys()==set(records[rid]['ids']) and len(x['result'])==len(seen))
        for r in x['result']:
            i=r['id']
            require(all(r.get(k)==v for k,v in seen.pop(i).items()) and selected[i]==rid and r['sample']==1)
            path=OUT/'scores'/(i+'.json')
            if r['state']=='completed':
                s=read(path)
                require(s['run_id']==rid and s['session_id']==r['sessionId'] and s['termination_http']==404)
                done[i]=s['score']
            else:
                require(r['state']=='canceled' and not path.exists())
                canceled[i]=dict(run=rid,session=r.get('sessionId'),task=r.get('taskId'),sample=1,
                    failure_code=(r.get('failure') or {}).get('code'),disposition='user_budget_cancel')
        require(not seen)
    require(len(done)==14 and len(canceled)==27)
    c=read(OUT/'config.json')
    sessions=[r['session'] for r in canceled.values() if r['session']]
    q=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=sessions)
    proof=json.loads(ssh('python3 -c '+shlex.quote(REMOTE),json.dumps(q).encode(),timeout=120))
    require(set(sessions)==proof.keys())
    tid=next(iter(read(OUT/'automation/templates.json')['items'].values()))['template_id']
    require(tid not in api.live_sandboxes().values())
    for i,r in canceled.items():
        v=proof.get(r['session'],{})
        require(records[r['run']]['inputs'][i]['template_id']==tid)
        if v.get('sandbox_id'):
            require(v['template_id']==tid and v['instance_id']==i)
            v['termination_http']=api.gone(v['sandbox_id'])
        r['evidence']=v
    print('completed',len(done),sum(done.values()),'canceled',len(canceled),'sessions',len(sessions),
          collections.Counter((v.get('status'),v.get('export_ok'),v.get('world_files'),v.get('termination_http')) for v in proof.values()),flush=True)
    save(P/'terminal.json',dict(at=api.now(),completed=done,canceled=canceled,never_submitted=559,owned_live=0))
    return canceled

SNAPSHOT=r"""
import sys,json,base64,hashlib
from pathlib import Path
q=json.load(sys.stdin)
p=Path(q['root'])/q['session']
f,=p.rglob('work/outputs/sandbox_receipt.json')
assert f.resolve().is_relative_to(p.resolve())
assert hashlib.sha256(f.read_bytes()).hexdigest()==q['receipt']
r=json.loads(f.read_bytes())
w=f.with_name('world_state.json')
assert w.resolve().is_relative_to(p.resolve())
b=w.read_bytes()
assert r['export_ok'] and r['world_state_bytes']==len(b) and r['world_state_sha256']==hashlib.sha256(b).hexdigest()
assert r['prompt_sha256']==q['prompt'] and r['instance_id']==q['id']
length=r.get('stop_reason') in ('length','max_tokens')
for t in f.parents[2].glob('state/*.jsonl'):
 for line in t.open('rb'):
  if b'stopReason' not in line:continue
  a=json.loads(line)
  length |= (a.get('message') or {}).get('stopReason')=='length' or ((a.get('event') or {}).get('data') or {}).get('stopReason') in ('length','max_tokens')
print(json.dumps(dict(world=base64.b64encode(b).decode(),sha256=r['world_state_sha256'],length=length,stop=r.get('stop_reason'))))
"""

def snapshots(canceled):
    import base64
    from cloud import cases
    private=api.PRIVATE/OUT.name
    c=read(OUT/'config.json')
    lock=cases.lock('automation')
    def one(pair):
        i,r=pair
        v=r['evidence']
        require(v['termination_http']==404 and v['export_ok'] and v['world_files']==1)
        meta=read(OUT/'runs'/r['run']/'receipt.json')['inputs'][i]
        spec=private/'inputs'/i/'task_spec.json'
        ref=private/'references'/(i+'.json')
        require(digest(spec)==meta['files']['task_spec.json'] and digest(ref)==lock['tasks'][i])
        q=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",session=r['session'],
               receipt=v['receipt_sha256'],prompt=read(spec)['prompt_sha256'],id=i)
        x=json.loads(ssh('python3 -c '+shlex.quote(SNAPSHOT),json.dumps(q).encode(),timeout=120))
        raw=base64.b64decode(x.pop('world'),validate=True)
        require(api.sha(raw)==x['sha256'])
        dest=private/'budget-stop'/r['session']
        dest.mkdir(mode=0o700,parents=True,exist_ok=True)
        f=dest/'world_state.json'
        if not f.exists():f.write_bytes(raw)
        require(digest(f)==x['sha256'])
        code='import json,sys;from scoring import automation;print(json.dumps(automation(json.load(open(sys.argv[1])),sys.stdin.buffer.read(),sys.argv[2]=="1")))'
        proc=subprocess.run([private/'automation-env/bin/python','-B','-c',code,ref,str(int(x['length']))],input=raw,
            env=dict(os.environ,PYTHONPATH=os.pathsep.join(map(str,[OUT.parents[2]/'general-eval',private/'sources/automation']))),
            capture_output=True,timeout=180)
        require(proc.returncode==0)
        return i,dict(**x,session=r['session'],run=r['run'],task=r['task'],sample=1,partial_state_pass=json.loads(proc.stdout)['score'])
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        result=dict(pool.map(one,[(i,r) for i,r in canceled.items() if r['session']]))
    require(len(result)==19)
    save(P/'interrupted-states.json',result)
    print('interrupted only',len(result),sum(r['partial_state_pass'] for r in result.values()),collections.Counter(r['stop'] for r in result.values()))

if __name__=='__main__':
    os.umask(0o077)
    snapshots(audit())
