import json,subprocess,os
from pathlib import Path
from core.files import encoded,sha,read
from .._closed import TASK
backend='dind'
dependencies=('_closed.py','workplace/score.py','workplace/bridge.py')
def material(row):
    params=row['responses_create_params']
    system,user=params['input']
    if [system['role'],user['role']]!=['system','user']:raise ValueError('workplace roles')
    definitions=[{k:t[k] for k in ('name','description','parameters')} for t in params['tools'] if t['type']=='function']
    names=[t['name'] for t in definitions]
    if len(set(names))!=len(params['tools']) or len(names) not in (26,27):raise ValueError('workplace tools')
    files={'instruction.md':user['content'].encode(),'system_prompt.md':system['content'].encode(),'tools.json':encoded(definitions),'allow.json':encoded(names)}
    invoke='python3 /app/bridge.py'
    guest=dict(mounts={'allow.json':dict(name='allow.json',mode='400',sha256=sha(files['allow.json']))},custom_tools=dict(file='tools.json',sha256=sha(files['tools.json']),init=invoke+' init',invoke=invoke),exports={'state.json':dict(name='state.json',required=True,max_bytes=33554432)})
    return files,dict(artifact_mode='final_message',tools=[],timeout_sec=3600,max_steps=80,system_prompt_sha256=sha(files['system_prompt.md']),guest=guest),encoded(dict(tools=names,ground_truth=row['reference']['ground_truth']))
def prepare(src,lock,wanted=None):
    from .._closed import digest
    path=TASK/'pools/workplace.jsonl'
    audit=read(TASK.parents[1]/'abra-experiments/task-13-omni/data/audit.json')['workplace']
    if audit['status']!='accepted' or audit['document_rescan_hits']!=0 or audit['sha256']!=lock['pool_sha256']:raise ValueError('workplace audit')
    if digest(path)!=lock['pool_sha256']:raise ValueError('workplace pool')
    with path.open() as f:
        for line in f:
            row=json.loads(line)
            if wanted is None or row['id'] in wanted:yield row['id'],material(row)
def grade(ref,a,files,*,src,lock):
    evidence=json.loads(files['state.json'])
    if [x['name'] for x in a['calls']]!=[x['name'] for x in evidence['actions']]:raise ValueError('action log mismatch')
    p=subprocess.run([TASK/'workplace-env/bin/python','-B',Path(__file__).with_name('score.py')],env=dict(os.environ,PYTHONPATH=str(TASK/'upstream/Gym')),input=encoded([ref,evidence]),capture_output=True,timeout=120)
    if p.returncode or p.stdout.strip() not in (b'0',b'1'):raise ValueError('workplace replay failed')
    return dict(score=int(p.stdout),label='correct' if int(p.stdout) else 'incorrect')
