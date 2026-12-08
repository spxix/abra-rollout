"""Freeze and submit the two G0 probes, then attest the published image and session archives."""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPO = ROOT.parent / 'AbraNext'
PRIVATE = ROOT / '.private' / HERE.name
sys.path.insert(0, str(HERE.parent / 'task-4-general-eval'))
from evidence import encoded, check_public, read, now, sha, model_config, MODEL, SERVICE
from runtime import abra_json, active_runs
from run import account
from archive_run import remote, archive_sample, extra_sample
from sync_and_build import image_identity
from service import private_text

BRANCH = 'wndai/frontier-bench-eval'
INPUT = HERE / 'g0' / 'inputs'


def save(path, data, frozen=False):
    if not isinstance(data, bytes):
        data = encoded(data)
    check_public(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    # The runner uses umask 077 for restricted inputs. The experiment directory
    # contains only checked public evidence and must remain traversable by the owner.
    if path.is_relative_to(HERE):
        for directory in path.parents:
            if directory == HERE: break
            if directory.is_symlink() or not directory.resolve().is_relative_to(HERE):
                raise ValueError('Unexpected public evidence path')
            if directory.stat().st_mode & 0o777 == 0o700: directory.chmod(0o755)
    if frozen and path.exists():
        if path.read_bytes() != data:
            raise ValueError('Frozen input or receipt changed')
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(), 0o644)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)


def source_git(*args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_ASKPASS='/bin/false')
    env['GH_TOKEN'] = next(s[4:] for s in private_text(REPO/'.env.user').splitlines() if s.startswith('PAT='))
    git = ['git','-c','credential.helper=','-c','credential.https://github.com.helper=!gh auth git-credential']
    p = subprocess.run([*git,*args],cwd=REPO,env=env,capture_output=True,timeout=120)
    if p.returncode: raise RuntimeError(f'Git {args[0]} failed ({p.returncode})')
    return p.stdout.decode().strip()


def cases(final_image=False):
    prepared=[]
    for name, prompt in [('vision','Read the digits in the image. Reply with those digits only.'),
                         (('fc-image-bind','Calculate 13 times 29. Reply with the integer only.') if final_image else
                          ('fc','Calculate 37 times 19. Reply with the integer only.'))]:
        path=INPUT/name
        path.mkdir(parents=True,exist_ok=True)
        spec={'instance_id':name,'mode':'solve' if name=='vision' else 'connectivity_probe',
              'execution_env':'local' if name=='vision' else 'fc','artifact_mode':'final_message',
              'cwd':'/workspace/work' if name=='vision' else '/app','tools':[],'enable_subagent':False,
              'timeout_sec':10800,'prompt_sha256':sha(prompt.encode())}
        files=['instruction.md','task_spec.json']
        if name=='vision':
            chart=path/'chart.png'
            if not chart.exists():
                img=subprocess.run(['convert','-size','2400x500','xc:white','-gravity','center',
                    '-font','DejaVu-Sans-Bold','-pointsize','285','-fill','black','-annotate','0','839716',
                    '-strip','PNG24:-'],capture_output=True,check=True)
                save(chart,img.stdout,frozen=True)
            image=chart.read_bytes()
            if int.from_bytes(image[16:20],'big')!=2400: raise ValueError('Image dimensions changed')
            spec['images']=[{'filename':chart.name,'mime_type':'image/png','sha256':sha(image)}]
            files.append(chart.name)
        save(path/'instruction.md',prompt.encode(),True)
        save(path/'task_spec.json',spec,True)
        prepared.append({'id':name,'query':'Use the attached instruction.md.',
                         'files':[{'src':str(path/n),'dest':n} for n in files]})
    return prepared


def submit(folder, commit, previous=None, final_image=False, authorized_retry=False, revalidate=False):
    receipt=folder/'receipt.json'
    account()
    if receipt.exists():
        record=read(receipt)
        if record['commit']!=commit: raise ValueError('Commit changed')
        status=abra_json('status',record['run_id'],'--json')
        if status['runId']!=record['run_id']: raise ValueError('Run identity mismatch')
        return record['run_id']
    permitted=set()
    if revalidate:
        from recovery import records
        permitted={r['run_id'] for r in records(HERE/'g2/scale')}
        if folder==HERE/'g2/formal/export-runtime':
            permitted={r['run_id'] for name in ('office','automation') for r in records(HERE/'g3'/name/'scale')}
            if read(HERE/'operations/current.json')['reserved']>126:raise ValueError('No probe capacity')
    if not re.fullmatch('[a-f0-9]{40}',commit) or source_git('ls-remote','--exit-code','origin','refs/heads/'+BRANCH).split()[0]!=commit or set(active_runs())-permitted:
        raise ValueError('Frozen remote commit or capacity mismatch')
    template=abra_json('profile','--json')
    config={k:dict.fromkeys(template['agentConfig'][k]) for k in ['env','secretEnv']}
    if (len(config['env']),len(config['secretEnv']))!=(29,24) or template.get('startupEnv'):
        raise ValueError('Review platform template changes')
    models=model_config(SERVICE,MODEL)
    model=models['providers'][SERVICE]['models'][0]
    model.update(input=['text','image'],contextWindow=1048576,maxTokens=262144)
    payload=dict(mode='rollout',sandbox='v2',commit=commit,buildFlags={'disable-dag-filter':True},
                 concurrency=1,samplesPerCase=1,episodeTimeoutS=12000,deadlineS=27600,
                 cases=cases(final_image),config={'agentConfig':config},env={'ABRA_HARNESS_MODE':'general'})
    record=dict(run_id=str(uuid.uuid4()),prepared_at=now(),commit=commit,service=SERVICE,model=model,
                profile_revision=template['revision'],submission=json.loads(json.dumps(payload)))
    if final_image:
        old = read(previous/'receipt.json')
        proof = read(previous/('verified.json' if revalidate else 'platform.json'))
        status = abra_json('status',old['run_id'],'--json')
        if revalidate:
            assert status['status']=='COMPLETED' and status['runId']==proof['run_id']==old['run_id']
            assert old['commit']!=commit and source_git('merge-base',commit,old['commit'])==old['commit']
            assert old['submission']['cases']==record['submission']['cases']
            record['purpose']='FC instrumentation regression and closed-book equivalence'
        elif authorized_retry:
            assert status['runId']==proof['run_id']==old['run_id']
            assert status['status']=='FAILED' and status['cleanup']['state']=='completed'
            assert status['failure']['code']=='ci_request_failed'
            assert status['failure']['refs'].get('upstreamCode')=='SYSTEM_NOT_FOUND_ERROR'
            assert len(status['result'])==2 and all(not c.get('sessionId') and not c.get('taskId') for c in status['result'])
            assert old['commit']==commit and old['submission']['cases']==record['submission']['cases']
            record['authorized_extra_attempt']=1
            record['previous_verified_fc_session']=old['previous_verified_fc_session']
        else:
            assert status['status']=='COMPLETED' and status['cleanup']['state']=='completed'
            assert proof['run_id']==old['run_id'] and proof['vision_failed_before_first_model_call']
            assert proof['fc']['probe_http_status']==401
            assert old['commit']!=commit and source_git('rev-parse',commit+'^')==old['commit']
            assert old['submission']['cases'][0]==record['submission']['cases'][0]
            record['previous_verified_fc_session']=proof['fc']['session_id']
        record['previous_run_id']=old['run_id']
        record['submission']['env']['ABRA_GENERAL_IMAGE_MODEL']=MODEL
        payload['env']['ABRA_GENERAL_IMAGE_MODEL']=MODEL
        models['providers'][SERVICE]['models']=[{k:v for k,v in model.items() if k!='input'}]
    elif previous is not None:
        old = read(previous/'receipt.json')
        status = abra_json('status',old['run_id'],'--json')
        assert status['status']=='FAILED' and status.get('cleanup',{}).get('state')=='completed'
        assert status['failure']['code']=='config_invalid' and 'model.input is not supported on sandbox v2' in status['failure']['message']
        assert len(status['result']) == 2 and all(not r.get('sessionId') and not r.get('taskId') for r in status['result'])
        assert commit==old['commit'] and old['submission']['cases']==record['submission']['cases']
        record['previous_run_id']=old['run_id']
        entry={**model,'compat':{**models['providers'][SERVICE]['compat'],**model['compat']}}
        record['submission']['config']['agentConfig']['harnessSettings']={'models':[entry]}
        payload['config']['agentConfig']['harnessSettings']={'models':[entry]}
        models['providers'][SERVICE]['models']=[{k:v for k,v in model.items() if k!='input'}]
    payload['env']['ABRA_MODELS_JSON']=json.dumps(models,separators=(',',':'))
    data=encoded(payload)
    record['payload_sha256']=sha(data)
    if authorized_retry and (record['payload_sha256']!=old['payload_sha256'] or record['submission']!=old['submission']):
        raise ValueError('Authorized probe must replay the exact frozen payload')
    save(receipt,record,True)
    with tempfile.TemporaryFile(dir='/dev/shm') as f:
        f.write(data);f.flush();f.seek(0)
        p=subprocess.run(['abra','submit',record['run_id'],f'/proc/self/fd/{f.fileno()}'],capture_output=True,
                         pass_fds=(f.fileno(),),timeout=600)
    if p.returncode or p.stdout.decode().strip()!=record['run_id']:
        raise RuntimeError('Submission unconfirmed; query receipt UUID')
    save(folder/'accepted.json',{'run_id':record['run_id'],'accepted_at':now()},True)
    return record['run_id']


def image_hashes():
    import base64,json,hashlib,sys
    from pathlib import Path
    c=json.load(sys.stdin);root=Path(c['attempt'])
    out=[]
    for p in (root/'state').glob('*.jsonl'):
        with p.open() as f:
            header=json.loads(next(f,'{}'))
            if header.get('type')!='session' or header.get('parentSession'): continue
            active=False
            for line in f:
                row=json.loads(line)
                if row.get('customType')=='runner_request_start':
                    active=row['data']['id']==c['task']
                m=row.get('message') or {}
                if active and m.get('role')=='user' and isinstance(m.get('content'),list):
                    for part in m['content']:
                        if part.get('type')=='image':
                            out.append(hashlib.sha256(base64.b64decode(part['data'],validate=True)).hexdigest())
    print(json.dumps(out))


def verify_case(row, profile):
    name=row['id']; assert row['state']=='completed' and row['sample']==1 and row['image']==profile['image']
    result=remote(archive_sample,row);tr=result['trace'];r=result['receipt']
    path=Path(tr['path']); session=path.parents[1] if path.parent.name=='.attempts' else path
    extra=remote(extra_sample,dict(attempt=str(path),session=str(session),taskId=row['taskId']))
    assert extra['ready'] and extra['answer'].strip()=={'vision':'839716','fc':'703','fc-image-bind':'377'}[name]
    assert (r['uid'],r['status'],r['stop_reason'],r['active_tools'])==(1001,'finished','stop',[])
    assert not r.get('sandbox_id') and r['steps']==1 and r['timeout_sec']==10800
    assert row['stats']['model']['calls']==1 and row['stats']['tools']['calls']==0 and not tr['tools'] and not extra['puck_tools']
    spec=read(INPUT/name/'task_spec.json')
    assert r['prompt_sha256']==spec['prompt_sha256'] and tr['user_hashes']==[spec['prompt_sha256']]
    hashes=remote(image_hashes,dict(attempt=str(path),task=row['taskId']))
    assert r['image_sha256s']==hashes==[v['sha256'] for v in spec.get('images',[])]
    if name.startswith('fc'): assert r['probe_http_status']==401
    assert tr['model_ids']==[MODEL] and extra['thinking_levels']==['max'] and tr['stop_reasons']==['stop']
    return dict(id=name,sample=1,session_id=row['sessionId'],task_id=row['taskId'],stats=row['stats'],
                           image_sha256s=hashes,uid=r['uid'],probe_http_status=r.get('probe_http_status'),
                           answer_sha256=sha(extra['answer'].strip().encode()))


def verify(folder):
    record=read(folder/'receipt.json')
    rid=record['run_id']; status=abra_json('status',rid,'--json')
    if status['status']!='COMPLETED': raise ValueError('Run not completed')
    profile=abra_json('profile','--run',rid,'--json'); agent=profile['agentConfig']
    oci=image_identity(profile['image'])
    assert [oci.get(k) for k in ('revision','architecture','os')]==[record['commit'],'amd64','linux']
    for k in ('env','secretEnv'):
        cleared = record['submission']['config']['agentConfig'][k]
        assert all((agent.get(k) or {}).get(name) is None for name in cleared)
    assert all('E2B_SANDBOX_API_KEY' not in (v or {}) for v in [agent.get('env'),agent.get('secretEnv'),profile.get('startupEnv')])
    ms=[m for m in agent['harnessSettings']['models'] if m['id']==MODEL]
    assert len(ms)==1
    image_model=record['submission']['env'].get('ABRA_GENERAL_IMAGE_MODEL')
    if image_model:
        assert image_model==MODEL and any((v or {}).get('ABRA_GENERAL_IMAGE_MODEL')==MODEL for v in [agent.get('env'),profile.get('startupEnv')])
        assert 'input' not in ms[0] or ms[0]['input']==record['model']['input']
    else:
        assert ms[0].get('input')==record['model']['input']
    assert all(ms[0].get(k)==record['model'][k] for k in ['contextWindow','maxTokens','reasoning','thinkingLevelMap'])
    assert ms[0]['compat']['requiresReasoningContentOnAssistantMessages'] and agent['model']['id']==MODEL
    rows=status.get('result') or status['progress']['cases']
    expected={c['id'] for c in record['submission']['cases']}
    assert len(rows)==2 and {r['id'] for r in rows}==expected
    proofs=[verify_case(row,profile) for row in rows]
    save(folder/'verified.json',dict(observed_at=now(),run_id=rid,oci=oci,image=profile['image'],cases=proofs),True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['submit','verify'])
    parser.add_argument('--commit')
    parser.add_argument('--attempt',choices=[1,2,3,4],type=int,default=1)
    args=parser.parse_args()
    with open(PRIVATE/'run.lock','a',opener=lambda p,f:os.open(p,f,0o600)) as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        folder=HERE/'g0'
        previous = folder if args.attempt == 2 else None
        if previous: folder = folder/'profile-input'
        if args.attempt==3: previous,folder=folder/'profile-input',folder/'bound-model'
        if args.attempt==4: previous,folder=folder/'bound-model',folder/'ci-retry'
        if args.action=='submit': print(submit(folder,args.commit,previous,args.attempt>=3,args.attempt==4))
        else: verify(folder)


def validate_release(commit,*,export=False):
    """Resume the exact synthetic regression. Retry only a confirmed pre-session CI rejection."""
    import time
    from deep import RELEASE as folder,RUNTIME,locked
    from operations import event
    if export:
        RUNTIME,folder=folder,folder.parent/'export-runtime'
    with locked('run',wait=True):
        if (folder/'verified.json').exists():
            assert read(folder/'receipt.json')['commit']==commit
            return
        for i in range(3):
            failed=folder/('ci-%03d'%(i+1))
            if (failed/'platform.json').exists():
                for name in ('receipt.json','accepted.json'):
                    if (folder/name).exists() and not (failed/name).exists() and read(folder/name)['run_id']==read(failed/'platform.json')['run_id']:
                        (folder/name).rename(failed/name)
                continue
            rid=submit(folder,commit,RUNTIME,True,revalidate=True)
            if i:assert read(folder/'receipt.json')['payload_sha256']==read(folder/'ci-001/receipt.json')['payload_sha256']
            event('runtime_probe',run_id=rid,commit=commit,attempt=i+1)
            print('Runtime probe',rid,flush=True)
            while True:
                status=abra_json('status',rid,'--json')
                if status['status'] in ('COMPLETED','FAILED','TIMED_OUT','CANCELLED','TERMINATED'):break
                time.sleep(20)
            if status['status']=='COMPLETED':
                verify(folder)
                proof=read(folder/'verified.json')
                save(folder/'image.json',dict(run_id=rid,image_digest=proof['image'].split('@')[-1],oci=proof['oci']),True)
                return
            failure=status.get('failure') or {}
            refs=failure.get('refs') or {}
            if not (failure.get('code')=='ci_request_failed' and refs.get('upstreamCode')=='SYSTEM_NOT_FOUND_ERROR'
                    and status['cleanup']['state']=='completed' and len(status['result'])==2
                    and all(not r.get('sessionId') and not r.get('taskId') for r in status['result'])):
                raise RuntimeError('Review runtime probe failure')
            save(failed/'platform.json',dict(run_id=rid,status='FAILED',sessions=0,cleanup='completed',
                http=refs.get('httpStatus'),code=refs['upstreamCode'],observed_at=now()),True)
            for name in ('receipt.json','accepted.json'):
                if (folder/name).exists():(folder/name).rename(failed/name)
            time.sleep(15*2**i)
        raise RuntimeError('CI request retry limit')
