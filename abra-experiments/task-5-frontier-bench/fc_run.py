"""Single-sample FC submission and immutable collection shared across G2 and G3."""
import base64
import inspect
import json
import math
import os
import shlex
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from probe import (MODEL, SERVICE, PRIVATE, abra_json, account, active_runs, archive_sample,
                   encoded, extra_sample, image_identity, model_config, now, read, save, sha)
from deep import FORMAL, RELEASE, G2, approved, checked, config, store_private
from g1 import FROZEN
from fc_replay import restricted
from runtime import secret, ssh
from templates import gone, inventory, live_sandboxes, protected, scope


def deep_case(cid,tid):
    task = config(cid)
    return dict(artifact_mode='git_patch',patch_source='committed',max_steps=500,
                timeout_sec=task['agent']['timeout_sec'],tools=['read','bash','edit','write']), {
                    'instruction.md':checked(cid,'instruction.md')}


def inputs(folder,batch,selected=None):
    manifest=read(folder/'templates.json')
    if manifest['status']!='ready':
        raise ValueError('Templates unavailable')
    ids=scope(folder)[2]
    tids={x['instance_id']:x['template_id'] for x in manifest['items']}
    if set(ids)!=set(tids):
        raise ValueError('Template assignment changed')
    if folder.parent==FORMAL:
        if folder!=batch or (folder.name=='pilot' and not read(folder/'calibration.json')['passed']):
            raise ValueError('G2 gate')
        rows=[(cid,tids[cid],deep_case(cid,tids[cid])) for cid in ids if selected is None or cid in selected]
        concurrency,timeout=len(rows),12000
    else:
        from shared import cases
        rows,concurrency,timeout=cases(folder,batch,tids[ids[0]],selected)
    return attachments(batch,rows,concurrency,timeout)


def attachments(batch,rows,concurrency,timeout):
    uploads=[]
    hashes={}
    for cid,tid,(opts,data) in rows:
        if cid in hashes or not cid.replace('-','').replace('_','').isalnum():
            raise ValueError('Invalid case ID')
        spec=dict(mode='solve',execution_env='fc',instance_id=cid,cwd='/app',template_id=tid,
                  enable_subagent=False,prompt_sha256=sha(data['instruction.md']),**opts)
        names={'instruction.md'}
        if spec.get('tool_profile')=='automationbench_api':
            names.update(['system_prompt.md','initial_state.json'])
            spec.update(system_prompt_sha256=sha(data['system_prompt.md']),initial_state_sha256=sha(data['initial_state.json']))
        if set(data)!=names:
            raise ValueError('Unexpected answer attachments')
        files=[]
        hashes[cid]={}
        for name,blob in dict(data,**{'task_spec.json':encoded(spec)}).items():
            path=restricted(batch)/cid/'inputs'/name
            store_private(path,blob)
            hashes[cid][name]=sha(blob)
            files.append(dict(src=str(path),dest=name))
        uploads.append(dict(id=cid,query='Use the attached instruction.md.',files=files))
    return uploads,hashes,concurrency,timeout


def submit(folder,batch,wave=None):
    account()
    if folder.parent==G2:raise ValueError('Engineering submissions closed')
    assert read(RELEASE/'drill/verified.json')['passed']
    proof=read(RELEASE/'smoke/verified.json')
    assert proof['passed'] and proof['commit']==read(RELEASE/'receipt.json')['commit']
    assert proof['image']==read(RELEASE/'verified.json')['image']
    if folder==FORMAL/'scale':
        assert read(FORMAL/'pilot/verified.json')['passed']
        assert read(FORMAL/'pilot/templates.json')['status']=='retired'
    from recovery import schedule_policy
    schedule_policy()
    dest=wave or batch
    path=dest/'receipt.json'
    if path.exists():
        rid=read(path)['run_id']
        status=abra_json('status',rid,'--json')
        if status['runId']!=rid:
            raise ValueError('Original UUID unresolved')
        return rid
    m=read(folder/'templates.json')
    live=inventory()
    runs=set(active_runs())
    boxes=live_sandboxes()
    if wave:
        from recovery import live_cases
        plan=read(wave/'eligibility.json')
        peers=set()
        if folder.parent.name=='g3' and batch.name=='scale':
            from recovery import records
            for name in ('office','automation'):
                other=folder.parent/name
                assert read(other/'pilot/verified.json')['passed']
                if other!=folder:peers.update(r['run_id'] for r in records(other/'scale'))
        if (wave.parent!=batch or runs-set(plan['known_runs'])-peers or len(boxes)+len(plan['case_ids'])>300
            or len(live_cases())+len(plan['case_ids'])>128
            or not plan['case_ids'] or len(plan['case_ids'])>plan['creation_width']):
            raise ValueError('Wave ownership or capacity mismatch')
    elif runs or boxes:
        raise ValueError('Unexpected outstanding work')
    if set(live)!=protected(folder)|{r['template_id'] for r in m['items']}:
        raise ValueError('Unexpected live inventory')
    for item in m['items']:
        obj=live[item['template_id']]
        if obj['public'] or obj['build_id']!=item['build_id'] or item['template_alias'] not in obj['aliases']:
            raise ValueError('Template changed')
    uploads,hashes,n,timeout=inputs(folder,batch,set(plan['case_ids']) if wave else None)
    if wave:
        from recovery import records
        history=records(batch)
        assert set(plan['known_runs'])=={r['run_id'] for r in history}
        assert set(hashes)==set(plan['case_ids']) and len(uploads)==len(plan['case_ids'])
        for cid in hashes:
            past=[r for r in history if cid in r['case_ids']]
            if (batch/'answers'/(cid+'.json')).exists():raise ValueError('Already archived')
            if not past:
                assert cid not in plan['previous']
                continue
            prior=plan['previous'][cid]
            evidence=read(batch/'failures'/prior/(cid+'.json'))
            if evidence.get('kind')=='required_export_lost':
                from recovery import verify_loss
                assert len(past)<=2 and prior==past[-1]['run_id'] and hashes[cid]==past[0]['inputs'][cid]
                verify_loss(batch,past[-1],cid,evidence)
                continue
            if (len(past)>2 or prior!=past[-1]['run_id'] or hashes[cid]!=past[0]['inputs'][cid]
                or evidence['id']!=cid or evidence['run_id']!=prior or evidence['model_calls']
                or evidence['steps'] or evidence['answer_artifact'] or evidence['sandbox_id']):
                raise ValueError('Retry evidence mismatch')
        n=len(uploads)
    return launch(dest,m['batch_id'],uploads,hashes,n,timeout)


def launch(dest,batch_id,uploads,hashes,n,timeout,release=RELEASE):
    path=dest/'receipt.json'
    if path.exists():
        record=read(path)
        assert record['batch_id']==batch_id and record['inputs']==hashes
        rid=record['run_id']
        assert abra_json('status',rid,'--json')['runId']==rid
        return rid
    old=read(release/'receipt.json')
    g0=read(release/'verified.json')
    actual=image_identity(g0['image'])
    if (actual['revision']!=old['commit'] or (actual['architecture'],actual['os'])!=('amd64','linux')
        or actual!=g0['oci'] or g0['run_id']!=old['run_id']):
        raise ValueError('Runtime changed')
    p=abra_json('profile','--json')
    clear={k:dict.fromkeys(p['agentConfig'][k]) for k in ('env','secretEnv')}
    if clear!=old['submission']['config']['agentConfig'] or p.get('startupEnv'):
        raise ValueError('Profile drift')
    models=model_config(SERVICE,MODEL)
    models['providers'][SERVICE]['models']=[{k:v for k,v in old['model'].items() if k!='input'}]
    payload=dict(old['submission'],cases=uploads,concurrency=n,episodeTimeoutS=timeout,
                 deadlineS=math.ceil(len(uploads)/n)*timeout+3600)
    payload['env']=dict(payload['env'],ABRA_MODELS_JSON=json.dumps(models,separators=(',',':')),
                        E2B_SANDBOX_API_KEY=secret('direct-e2b.key'))
    data=encoded(payload)
    rid=str(uuid.uuid4())
    scripts={p.name:sha(p.read_bytes()) for p in G2.parent.glob('*.py')}
    save(path,dict(run_id=rid,prepared_at=now(),batch_id=batch_id,commit=old['commit'],image=g0['image'],
                   driver_sha256=scripts,
                   inputs=hashes,case_ids=list(hashes),concurrency=n,samples_per_case=1,service=SERVICE,model=old['model'],
                   template_revision=p['revision'],episode_timeout_s=timeout,deadline_s=payload['deadlineS'],
                   fc_key_present=True,payload_sha256=sha(data)),True)
    with tempfile.TemporaryFile(dir='/dev/shm') as f:
        f.write(data)
        f.flush()
        f.seek(0)
        result=subprocess.run(['abra','submit',rid,f'/proc/self/fd/{f.fileno()}'],pass_fds=(f.fileno(),),
                              capture_output=True,timeout=900)
    if result.returncode or result.stdout.decode().strip()!=rid:
        raise RuntimeError('Submission unconfirmed. Check recorded UUID')
    save(dest/'accepted.json',dict(run_id=rid,accepted_at=now()),True)
    return rid


def rejected_tools(messages,allowed):
    """Count only exact Pi dispatcher rejections, paired with the original call ID."""
    pending={}
    rejected=0
    for msg in messages:
        if msg.get('role')=='assistant':
            for part in msg.get('content') or []:
                if isinstance(part,dict) and part.get('type')=='toolCall' and part['name'] not in allowed:
                    key=part['id']
                    if not key or key in pending:raise ValueError('Ambiguous call')
                    pending[key]=part['name']
        if msg.get('role')=='toolResult' and msg.get('toolName') not in allowed:
            name=pending.pop(msg['toolCallId'])
            if (msg.get('toolName')!=name or msg.get('isError') is not True or
                msg.get('content')!=[dict(type='text',text='Tool '+name+' not found')]):
                raise ValueError('Unexpected tool execution')
            rejected+=1
    if pending:raise ValueError('Unresolved tool call')
    return rejected


def remote_files():
    import base64,contextlib,hashlib,io,json,sys
    from pathlib import Path
    row=json.load(sys.stdin)
    def call(fn,obj):
        sys.stdin=io.StringIO(json.dumps(obj))
        pipe=io.StringIO()
        with contextlib.redirect_stdout(pipe):
            fn()
        return json.loads(pipe.getvalue())
    data=call(archive_sample,row)
    path=Path(data['trace']['path'])
    session=path.parents[1] if path.parent.name=='.attempts' else path
    data['extra']=call(extra_sample,dict(attempt=str(path),session=str(session),taskId=row['taskId']))
    data['files']={}
    for name in ('model.patch','worktree.patch','world_state.json'):
        p=path/'work/outputs'/name
        if p.is_file() and p.resolve().is_relative_to(path.resolve()):
            data['files'][name]=base64.b64encode(p.read_bytes()).decode()
    for name in ('initial_state.json','system_prompt.md'):
        p=path/'inputs'/name
        if p.is_file() and p.resolve().is_relative_to(path.resolve()):
            data['trace']['input_sha256'][name]=hashlib.sha256(p.read_bytes()).hexdigest()
    allowed=set((data.get('receipt') or {}).get('active_tools',[]))
    if set(data['trace']['tools'])-allowed:
        rejected=0
        for log in (path/'state').glob('*.jsonl'):
            if log.name in ('events.jsonl','runner.jsonl'):continue
            with log.open() as stream:
                header=json.loads(next(stream,'{}'))
                if header.get('type')!='session' or header.get('parentSession'):continue
                rejected+=rejected_tools((json.loads(line).get('message') or {} for line in stream),allowed)
        data['rejected']=rejected
    data.pop('patch64',None)
    print(json.dumps(data))


def profile(record):
    p=abra_json('profile','--run',record['run_id'],'--json')
    a=p['agentConfig']
    envs=[a.get('env') or {},a.get('secretEnv') or {},p.get('startupEnv') or {}]
    model=next(v for v in a['harnessSettings']['models'] if v['id']==MODEL)
    provider=model_config(SERVICE,MODEL)['providers'][SERVICE]
    assert p['image']==record['image'] and a['model']['id']==MODEL and a['model']['baseUrl']==provider['baseUrl']
    assert (model['contextWindow'],model['maxTokens'],model['reasoning'])==(1048576,262144,True)
    assert model['thinkingLevelMap']==record['model']['thinkingLevelMap']
    assert model['compat']['requiresReasoningContentOnAssistantMessages']
    for key,names in read(FROZEN/'receipt.json')['submission']['config']['agentConfig'].items():
        assert all((a.get(key) or {}).get(n) is None for n in names if n!='E2B_SANDBOX_API_KEY')
    assert any(e.get('ABRA_GENERAL_IMAGE_MODEL')==MODEL for e in envs)
    assert any(e.get('E2B_SANDBOX_API_KEY') for e in envs)


def archive(batch,record,row):
    from deep import locked
    with locked('archive-'+sha(str(batch/row['id']).encode())[:24],wait=True):
        return archive_locked(batch,record,row)


def budget_terminal(row,spec,receipt):
    # Pi aborts the pending tool on the last turn. Abra can mark the session
    # failed even though the harness exported a complete, verifiable state.
    if row.get('state')!='failed' or row.get('failure')!={'source':'sandbox','code':'harness_error'}:
        return False
    if receipt.get('status')!='finished':return False
    timed=receipt.get('budget_exhausted') is True
    if spec.get('tool_profile')=='automationbench_api':
        limited=(receipt.get('step_limit_reached') is True and receipt.get('steps')==spec.get('max_steps')==50)
        return (limited or timed) and receipt.get('export_ok') is True and bool(receipt.get('world_state_sha256'))
    return timed and spec.get('artifact_mode')=='final_message' and not spec.get('tool_profile')


def archive_locked(batch,record,row):
    cid=row['id']
    path=batch/'answers'/(cid+'.json')
    dest=restricted(batch)/cid
    if path.exists():
        old=read(path)
        if (old['run_id'],old['session_id'],old['task_id'])!=(record['run_id'],row['sessionId'],row['taskId']):
            raise ValueError('Attempt changed')
        assert not old.get('reconstruction')
        for name,digest in old['files'].items():
            if sha((dest/name).read_bytes())!=digest:
                raise ValueError('Corrupt answer archive')
        return old
    archive_start=time.monotonic()
    code='\n'.join(inspect.getsource(fn) for fn in (archive_sample,extra_sample,rejected_tools,remote_files))+'\nremote_files()'
    payload=encoded({k:row[k] for k in ('sessionId','taskId','executionId') if row.get(k)})
    for delay in (0,10,30,60):
        time.sleep(delay)
        try:
            data=json.loads(ssh('python3 -c '+shlex.quote(code),payload,timeout=480))
            break
        except RuntimeError:
            if delay==60:raise
    r,t,x=data['receipt'],data['trace'],data['extra']
    spec=read(dest/'inputs/task_spec.json')
    frozen=record['inputs'][cid]
    assert {p.name:sha(p.read_bytes()) for p in (dest/'inputs').iterdir()}==frozen
    # AgenticFS may retain work and state only. Check every surviving attachment
    # and independently attest the consumed prompt and settings from the receipt.
    assert all(frozen.get(k)==v for k,v in t['input_sha256'].items())
    assert r['instance_id']==cid and spec['prompt_sha256']==frozen['instruction.md']
    assert spec.get('system_prompt_sha256')==frozen.get('system_prompt.md')
    assert spec.get('initial_state_sha256')==frozen.get('initial_state.json')
    assert row['image']==record['image'] and row['sample']==1
    assert r['uid']==1001 and r['status']=='finished' and r['execution_env']=='fc'
    for key in ('instance_id','template_id','artifact_mode','prompt_sha256','system_prompt_sha256','timeout_sec','max_steps'):
        assert r.get(key)==spec.get(key)
    assert t['user_hashes']==[spec['prompt_sha256']] and t['root_journals']==1 and not t['has_final_answer_forks']
    assert t['model_ids']==[record['model']['id']] and x['thinking_levels']==['max']
    tools=['api_search','api_fetch','base64_encode'] if spec.get('tool_profile') else spec['tools']
    assert set(r['active_tools'])==set(tools)
    rejected=sum(v for k,v in t['tools'].items() if k not in tools)
    assert rejected==data.get('rejected',0)
    if rejected:assert spec.get('tool_profile')=='automationbench_api'
    assert 0<r['steps']<=spec.get('max_steps',float('inf'))
    if spec.get('tool_profile'):
        assert r['step_limit_reached']==(r['steps']==50)
        assert len([v for v in t['stop_reasons'] if v!='error'])<=50
    length='length' in t['stop_reasons'] or r.get('stop_reason') in ('length','max_tokens') or x['puck_stop'] in ('length','max_tokens')
    files={k:base64.b64decode(v,validate=True) for k,v in data['files'].items()}
    from exports import overlay
    export_proof=overlay(batch,record,row,r,files)
    if not length and row['state']!='completed' and not budget_terminal(row,spec,r):
        raise ValueError('Review original session before grading')
    if spec['artifact_mode']=='git_patch':
        assert r['base_sha'].startswith(config(cid)['metadata']['base_commit_hash']) and r['export_ok']
        required={'model.patch':'patch'}
        if 'worktree.patch' in files:required['worktree.patch']='worktree'
        elif not export_proof:raise ValueError('Missing diagnostic patch without export reconciliation')
    elif spec.get('tool_profile'):
        required={'world_state.json':'world_state'}
    else:
        required={}
    assert set(files)==set(required)
    if required:assert r.get('export_ok') is True
    for name,key in required.items():
        assert sha(files[name])==r[key+'_sha256'] and len(files[name])==r[key+'_bytes']
    if not required:
        if not length and not r.get('budget_exhausted') and (not x['ready'] or (x['answer'] or '').strip()!=(x['pi_visible'] or '').strip()):
            raise ValueError('Answer archive needs review')
        files['answer.txt']=(x['pi_visible'] or '').encode()
    for name,blob in files.items():
        store_private(dest/name,blob)
    stats=row.get('stats') or {}
    result=dict(id=cid,run_id=record['run_id'],session_id=row['sessionId'],task_id=row['taskId'],sample=1,
                template_id=r['template_id'],sandbox_id=r['sandbox_id'],termination_http=gone(r['sandbox_id']),
                kill_ack=r.get('kill_ok'),archived_input_hashes=sorted(t['input_sha256']),base_sha=r.get('base_sha'),length=length,steps=r['steps'],step_limit=r.get('step_limit_reached'),
                timeout=r.get('budget_exhausted'),tool_calls={k:v for k,v in t['tools'].items() if k in tools},rejected_tools=rejected,run_ms=stats.get('runMs'),
                provider_errors=(stats.get('model') or {}).get('errors'),transport_warning=bool(x['infra_cause']),
                input_tokens=(stats.get('model') or {}).get('inputTokens'),output_tokens=(stats.get('model') or {}).get('outputTokens'),
                files={k:sha(v) for k,v in files.items()})
    if record['commit']!=read(FROZEN/'receipt.json')['commit']:
        diag=r['initialization']
        attempts=r['creation_attempts']
        assert not diag['failed_stage'] and r['image_path_sha256']
        assert attempts[-1]['outcome']=='reconnected' or (attempts[-1]['outcome']=='created' and diag['create']['http']==201)
        assert attempts[-1]['sandbox_id']==r['sandbox_id']
        result.update(creation_attempts=attempts,creation_id=r['creation_id'],kill_started_ms=r.get('kill_started_ms'),kill_finished_ms=r.get('kill_finished_ms'))
        result.update(initialization=diag,image_path_sha256=r['image_path_sha256'])
    if export_proof:result.update(export_recovery_attempts=len(export_proof['recovery_attempts']),original_export_ok=export_proof['export_ok'])
    result.update(platform_state=row['state'],budget_terminal=budget_terminal(row,spec,r))
    result.update(archived_at=now(),archive_ms=round(1000*(time.monotonic()-archive_start)))
    save(path,result,True)
    from operations import event
    event('archived',id=cid,run_id=record['run_id'],session_id=row['sessionId'],run_ms=result['run_ms'],
          archive_ms=result['archive_ms'],termination_http=result['termination_http'])
    return result


def collect(batch):
    record=read(batch/'receipt.json')
    status=abra_json('status',record['run_id'],'--json')
    if status['status'] not in ('COMPLETED','FAILED','TIMED_OUT'):
        raise RuntimeError('Run still active')
    profile(record)
    rows=status['result']
    if len(rows)!=len(record['case_ids']) or {r['id'] for r in rows}!=set(record['case_ids']):
        raise ValueError('Incomplete batch')
    with ThreadPoolExecutor(6) as pool:
        return list(pool.map(lambda row:archive(batch,record,row),rows))

