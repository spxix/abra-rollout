"""Preserve a finished FC export inside its lease. Never change the original receipt."""
import base64
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path
from infrastructure import ROOT, read, ssh, api, require, save
from cloud import recovery, verify

QUIET = """
import glob,os,json
n=0
for f in glob.glob('/proc/[0-9]*/environ'):
    try:
        with open(f,'rb') as s:n+=any(x.startswith(b'ABRA_TOOL_SESSION=') for x in s.read().split(b'\\0'))
    except (FileNotFoundError,ProcessLookupError):pass
print(n)
"""
REMOTE = """
import json,sys,pathlib
root=pathlib.Path(sys.argv[1])
paths=list(root.rglob('work/outputs/sandbox_receipt.json'))
assert len(paths)==1
print(json.dumps(json.loads(paths[0].read_bytes())))
"""


def rescue(p,a):
    c=read(p/'config.json')
    cid=a['id']
    meta=read(p/'runs'/a['run']/'receipt.json')['inputs'][cid]
    root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions/{a['session']}"
    r=json.loads(ssh('python3 -c '+shlex.quote(REMOTE)+' '+shlex.quote(root),b'',timeout=40))
    if not r.get('recovery') or r.get('export_ok'):return
    private=api.PRIVATE/p.name
    specpath=private/'inputs'/cid/'task_spec.json'
    require(api.sha(specpath.read_bytes())==meta['files']['task_spec.json'])
    spec=read(specpath)
    require(r['status']=='finished' and r['answer_finished_ms'] and r['instance_id']==cid)
    require(r['template_id']==meta['template_id']==spec['template_id'] and r['prompt_sha256']==spec['prompt_sha256'])
    path=private/'rescued'/a['session']
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    if (path/'proof.json').exists():return
    save(path/'receipt.json',r)
    recovery.owned(r)
    seconds=int(r['recovery']['deadline_ms']/1000-time.time())
    require(seconds>0)
    box=api.Sandbox.connect(r['sandbox_id'],timeout=seconds,**api.fc_options())
    env=verify.environment(box)
    def run(cmd):return verify.run(box,cmd,env)
    def quiet():require(run('python3 -c '+shlex.quote(QUIET))=='0')
    quiet()
    head=None
    if spec['artifact_mode']=='git_patch':
        require(spec['patch_source']=='committed' and re.fullmatch('[0-9a-f]{40}',r['base_sha']))
        git='git -c safe.directory=/app '
        head=run(git+'rev-parse HEAD')
        require(re.fullmatch('[0-9a-f]{40}',head))
        f=run('mktemp /tmp/recover.XXXXXXXX')
        require(re.fullmatch('/tmp/recover[.][A-Za-z0-9]+',f))
        run(git+'diff --binary --no-ext-diff --no-textconv '+r['base_sha']+' '+head+' > '+f)
        key='patch'
    else:
        require(spec.get('tool_profile')=='automationbench_api')
        f='/tmp/abra-automationbench/world_state.json'
        key='world_state'
    size=int(run('stat -c %s '+f))
    require(0<=size<=33554432)
    data=verify.pull(box,f)
    digest=api.sha(data)
    require(len(data)==size and run('sha256sum '+f).split()[0]==digest)
    require(r.get(key+'_sha256') in (None,digest) and r.get(key+'_bytes') in (None,size))
    quiet()
    if head:require(run(git+'rev-parse HEAD')==head)
    require(time.time()*1000<r['recovery']['deadline_ms'])
    save(path/'artifact.json',dict(artifact=base64.b64encode(data).decode()))
    require(api.sha(base64.b64decode(read(path/'artifact.json')['artifact']))==digest)
    proof=dict(at=api.now(),session=a['session'],task=a['task'],run=a['run'],id=cid,
               sandbox_id=r['sandbox_id'],template_id=r['template_id'],head=head,
               tagged_processes_before_after=[0,0],sha256=digest,bytes=size,
               deadline_ms=r['recovery']['deadline_ms'],original_quiesced=r.get('quiesced'))
    save(path/'proof.json',proof)
    save(p/'recovery'/cid/'lease.json',proof)
    print('preserved',a['session'],size)


if __name__=='__main__':
    import traceback
    os.umask(0o077)
    for p in ROOT.glob('task9-*'):
        for f in p.glob('audit/*.json'):
            a=read(f)
            if a['session'] not in sys.argv[1:] and '--pending' not in sys.argv:continue
            if (p/'recovery'/a['id']/'lease.json').exists():continue
            if read(p/'runs'/a['run']/'receipt.json')['benchmark'] not in ('deepswe','automation'):continue
            try:rescue(p,a)
            except Exception as e:print(a['session'],type(e).__name__,[(Path(t.filename).name,t.lineno) for t in traceback.extract_tb(e.__traceback__)[-4:]])
