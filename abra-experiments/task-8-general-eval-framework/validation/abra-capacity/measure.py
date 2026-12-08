"""Two independent, model-free Abra initialization Runs using the ordinary submit path."""
import collections, concurrent.futures, fcntl, json, os, runpy, sys, time, shlex
from pathlib import Path
os.umask(0o077)
d=Path(__file__).resolve().parent
g=d.parents[3]/'general-eval'
def runner():return runpy.run_path(str(g/'evaluate'))['submit'].__globals__
r=runner()
read,save,cli,sha,enc,now=[r[k] for k in ('read','save','cli','sha','encoded','now')]
c=read(g/'setup/config.json')
ledger=read(next(d.glob('deep/*/templates.json')))
item,=ledger['items'].values()
tid=item['template_id']
terminal={'COMPLETED','CANCELED','CANCELLED','FAILED','TERMINATED','TIMED_OUT'}
def send(label):
    n=1 if label=='pilot' else 128
    mode='eas' if label=='pilot' else label
    name='kimi-k31-pro-'+mode
    model,=read(g/'models.json')['providers'][name]['models']
    x=runner()
    out=d/label
    assert not list(out.glob('runs/*/receipt.json'))
    models=x['service'].model_config(name,model['id'],specs=g/'models.json')
    provider=models['providers'][name]
    config=dict(c,service=name,model=model['id'],slots=n,quota=name)
    rows={}
    pins=dict(at=now(),config=config,template=tid,build=item['build_id'],mode='initialization_probe',hold_ms=5000 if n==1 else 150000,source={p.name:sha(p.read_bytes()) for p in [g/'evaluate',g/'models.json',Path(__file__)]})
    save(out/'pins.json',pins)
    for i in range(n):
        cid=f'capacity-{ledger["batch"][:8]}-{label}-{i:03}'
        folder=out/'inputs'/cid
        folder.mkdir(parents=True,exist_ok=True)
        prompt=b'Synthetic initialization only. No model request.'
        spec=dict(mode=pins['mode'],execution_env='fc',artifact_mode='git_patch',patch_source='committed',instance_id=cid,template_id=tid,cwd='/app',tools=['read','bash','edit','write'],enable_subagent=False,prompt_sha256=sha(prompt),timeout_sec=600,probe=dict(start_ms=0,hold_ms=pins['hold_ms']))
        (folder/'instruction.md').write_bytes(prompt)
        save(folder/'task_spec.json',spec)
        rows[cid]=dict(benchmark='deepswe',files={f.name:sha(f.read_bytes()) for f in folder.iterdir()})
    x.update(c=config,out=out,private=out,models=models,rows=rows,version=sha(enc(pins)),quota=x['Quota'](x['PRIVATE']/'evaluation-quota',name,provider))
    x['submit'](list(rows),x['identity']())
def receipts():
    for f in sorted(d.glob('*/runs/*/receipt.json')):
        yield f.parents[2],read(f)
def status():
    active=False
    for out,rec in receipts():
        if (out/'terminal.json').exists():continue
        rid=rec['run_id'];s=cli('status',rid,'--json');assert s['runId']==rid
        cases=s.get('result') or (s.get('progress') or {}).get('cases') or []
        counts=dict(collections.Counter(v.get('state') for v in cases))
        snap=dict(at=now(),run=rid,status=s['status'],states=counts)
        print(out.name,snap,flush=True)
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps(snap)+'\n')
        if s['status'] not in terminal:active=True;continue
        rows=[]
        for v in cases:
            z={k:v.get(k) for k in ['id','sessionId','taskId','executionId','state','image','sample']}
            for k in ['model','tools']:z[k]=(v.get('stats') or {}).get(k,{}).get('calls',0)
            rows.append(z)
        save(out/'terminal.json',dict(**snap,rows=rows))
    return active
if __name__=='__main__':
    lock=(d/'lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    cmd=sys.argv[1]
    if cmd in ('pilot','pair'):
        assert ledger['state']=='ready' and all(v['status'] in terminal for v in cli('list','--all'))
        if cmd=='pilot':send('pilot')
        else:
            assert read(d/'pilot/verified.json')['success']==1
            with concurrent.futures.ThreadPoolExecutor(2) as pool:list(pool.map(send,['infron','eas']))
    while status():time.sleep(8)
