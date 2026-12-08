from measure import *
remote="""
import json,sys
from pathlib import Path
root,rows=json.load(sys.stdin)
for v in rows:
 s=Path(root)/v['sessionId']
 if v.get('executionId'):s=s/'.attempts'/v['executionId']
 elif (s/'.attempts').exists():s,=(s/'.attempts').glob('exe_*')
 p=s/'work/outputs/sandbox_receipt.json'
 if not p.exists():
  print(json.dumps(dict(instance_id=v['id'],missing=True)));continue
 a=json.loads(p.read_bytes());z={k:a.get(k) for k in ['instance_id','template_id','session_id','sandbox_id','status','steps','kill_started_ms','kill_finished_ms','kill_ok','prompt_sha256']}
 init=a['initialization'];z.update(start=init['started_ms'],ready=init['finished_ms'],failure=init['failed_stage'],http=[t['http'] for t in a['creation_attempts']])
 print(json.dumps(z))
"""
root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions"
for out,rec in receipts():
    if not (out/'terminal.json').exists() or (out/'verified.json').exists():continue
    s=read(out/'terminal.json');rows=s['rows']
    assert {v['id'] for v in rows}==set(rec['ids']) and len(rows)==len(rec['ids'])
    profile=cli('profile','--run',rec['run_id'],'--json')
    assert profile['image']==c['image']
    result=[]
    for pos in range(0,len(rows),32):
        part=rows[pos:pos+32]
        raw=r['ssh']('python3 -c '+shlex.quote(remote),enc([root,part]))
        for v,z in zip(part,map(json.loads,raw.splitlines()),strict=True):
            assert v['id']==z['instance_id'] and not v['model'] and not v['tools']
            if not z.get('missing'):
                assert z['template_id']==tid and not z['steps'] and z['prompt_sha256']==rec['inputs'][v['id']]['files']['instruction.md']
            z['ok']=bool(v['image']==c['image'] and v['state']=='completed' and z.get('status')=='finished' and z.get('sandbox_id') and z.get('ready') and z.get('kill_started_ms') and not z.get('failure'))
            result.append(z)
    summary=dict(at=now(),run=rec['run_id'],success=sum(x['ok'] for x in result),total=len(rows))
    save(out/'verified.json',dict(**summary,rows=result));print(summary)
