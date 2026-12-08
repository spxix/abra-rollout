"""Reconcile the original UUID and retry only proven pre-model FC initialization failures."""
import inspect
import json
import shlex
import time
from concurrent.futures import ThreadPoolExecutor

from probe import abra_json,active_runs,archive_sample,encoded,now,read,save,sha
from deep import G2,FORMAL,AB,RUNTIME,approved
from fc_replay import restricted
from fc_run import archive,profile,submit
from runtime import ssh
from templates import live_sandboxes

TERMINAL={'COMPLETED','FAILED','TIMED_OUT'}


def status(record):
    result=abra_json('status',record['run_id'],'--json')
    if result['runId']!=record['run_id'] or result['status'] in ('CANCELLED','CANCELED','TERMINATED'):
        raise ValueError('Unresolved Run identity or cancellation')
    final=result['status'] in TERMINAL
    rows=result.get('result') if final else (result.get('progress') or {}).get('cases')
    rows=rows or []
    if final and (len(rows)!=len(record['case_ids']) or {r['id'] for r in rows}!=set(record['case_ids'])):
        raise ValueError('Incomplete terminal Run')
    return final,{r['id']:r for r in rows}


def candidate(row):
    stats=row.get('stats') or {}
    return (row.get('state')=='failed' and row.get('sample')==1
            and row.get('failure')=={'source':'sandbox','code':'harness_error'}
            and 'FC sandbox initialization failed' in row.get('error','')
            and (stats.get('model') or {}).get('calls')==0
            and (stats.get('tools') or {}).get('calls')==0)


def remote_proof():
    import contextlib,io,json,sys
    cases=json.load(sys.stdin)
    result=[]
    for case in cases:
        sys.stdin=io.StringIO(json.dumps(case))
        output=io.StringIO()
        with contextlib.redirect_stdout(output):archive_sample()
        data=json.loads(output.getvalue())
        r=data['receipt']
        t=data['trace']
        if (r['instance_id']!=case['id'] or r['execution_env']!='fc' or r.get('steps',0)!=0
            or r.get('sandbox_id') or r.get('base_sha') or r.get('export_ok') or r.get('budget_exhausted')
            or t['stop_reasons'] or t['tools'] or data.get('patch64') is not None
            or t['output_names']!=['sandbox_receipt.json']):
            raise ValueError('Not an unambiguous pre-model initialization failure')
        result.append(dict(id=case['id'],session_id=case['sessionId'],task_id=case['taskId'],
                           template_id=r['template_id'],prompt_sha256=r['prompt_sha256'],model_calls=0,
                           initialization=r.get('initialization'),creation_attempts=r.get('creation_attempts',[]),
                           tool_calls=0,steps=0,receipt_steps_present='steps' in r,sandbox_id=None,answer_artifact=False,reason='fc_initialization'))
    print(json.dumps(result))


def attest(batch,record,rows):
    if not rows or not all(candidate(r) and r['image']==record['image'] for r in rows):
        raise ValueError('Ineligible retry')
    code=inspect.getsource(archive_sample)+'\n'+inspect.getsource(remote_proof)+'\nremote_proof()'
    cases=[{k:r[k] for k in ('id','sessionId','taskId','executionId') if r.get(k)} for r in rows]
    proofs=json.loads(ssh('python3 -c '+shlex.quote(code),encoded(cases),timeout=420))
    if len(proofs)!=len(rows):raise ValueError('Missing failure evidence')
    for proof,row in zip(proofs,rows,strict=True):
        cid=row['id']
        spec=read(restricted(batch)/cid/'inputs/task_spec.json')
        assert proof['id']==cid and proof['template_id']==spec['template_id']
        assert proof['prompt_sha256']==record['inputs'][cid]['instruction.md']
        assert not (batch/'answers'/(cid+'.json')).exists()
        proof.update(run_id=record['run_id'],sample=1,run_ms=row['stats'].get('runMs'))
        save(batch/'failures'/record['run_id']/(cid+'.json'),proof,True)
        diag=proof['initialization']
        if not diag or diag['failed_stage']!='create':
            raise RuntimeError('Review initialization stage before recovery')
        response=diag['create']
        attempts=proof['creation_attempts']
        if len(attempts)!=3 or attempts[-1]['outcome']!='exhausted' or attempts[-1]['reason'] not in ('transient','before_send'):
            raise RuntimeError('Unresolved creation, authorization or quota requires review')
        if any(a.get('sandbox_id') or a.get('lookups',0)<2 for a in attempts):
            raise RuntimeError('Missing ownership checks')
    return proofs


def records(batch):
    paths=[batch/'receipt.json',*batch.glob('retry-*/receipt.json'),*batch.glob('wave-*/receipt.json')]
    return sorted((read(p) for p in paths if p.exists()),key=lambda r:r['prepared_at'])


def settle_terminal(batch,record,row,sid):
    """Recover a missing kill acknowledgement only after terminal Run and archive proof."""
    from probe import remote
    from templates import fc,gone
    cid=row['id']
    if cid not in record['case_ids'] or row.get('state') not in ('completed','failed'):
        raise ValueError('Nonterminal or foreign case')
    data=remote(archive_sample,{k:row[k] for k in ('sessionId','taskId','executionId') if row.get(k)})
    return settle_verified(batch,record,row,sid,data['receipt'])


def settle_verified(batch,record,row,sid,r):
    from templates import fc,gone
    cid=row['id']
    assert cid in record['case_ids'] and row.get('state') in ('completed','failed')
    if (r['instance_id']!=cid or r['status']!='finished' or r.get('sandbox_id')!=sid
        or r['prompt_sha256']!=record['inputs'][cid]['instruction.md']):
        raise ValueError('Unconfirmed terminal sandbox')
    path=batch/'shutdown'/(sid+'.json')
    proof=read(path) if path.exists() else dict(run_id=record['run_id'],session_id=row['sessionId'],
        id=cid,sandbox_id=sid,template_id=r['template_id'],delete_http=[])
    if (proof['run_id'],proof['session_id'],proof['sandbox_id'])!=(record['run_id'],row['sessionId'],sid):
        raise ValueError('Shutdown ledger mismatch')
    for delay in (0,2,5,10,20):
        time.sleep(delay)
        try:detail=fc('GET','/sandboxes/'+sid)
        except RuntimeError as exc:
            if str(exc)=='FC GET HTTP 404':break
            if str(exc) in ('FC GET HTTP 503','FC GET HTTP 429'):continue
            raise
        meta=detail.get('metadata') or {}
        if detail['sandboxID']!=sid or meta.get('abra_session')!=r['session_id'] or meta.get('instance_id')!=cid:
            raise ValueError('Live sandbox ownership mismatch')
        proof['delete_requested_at']=now()
        save(path,proof)
        try:code=fc('DELETE','/sandboxes/'+sid)
        except RuntimeError as exc:
            if str(exc) not in ('FC DELETE HTTP 404','FC DELETE HTTP 429','FC DELETE HTTP 503'):raise
            code=int(str(exc).split()[-1])
        proof['delete_http'].append(code)
        save(path,proof)
    proof.update(termination_http=gone(sid),ended_at=now())
    save(path,proof)


def live_cases(owners=None,verification_root=G2):
    from fc_inventory import Sandbox,SandboxQuery,SandboxState,fc_options
    pager=Sandbox.list(query=SandboxQuery(state=[SandboxState.RUNNING,SandboxState.PAUSED]),limit=100,**fc_options())
    result={}
    while pager.has_next:
        for box in pager.next_items():
            meta=box.metadata or {}
            if meta.get('verification'):
                ledgers=verification_root.rglob('sandbox.json')
                if any(read(path).get('id')==meta['verification'] for path in ledgers):
                    continue
                raise RuntimeError('Unrecognized verifier')
            if meta.get('frontier_probe'):
                raise RuntimeError('Wait for probe reconciliation')
            cid=meta.get('instance_id')
            if not cid or cid in result:raise ValueError('Unknown or overlapping live case')
            result[cid]=box.sandbox_id
            if owners is not None:
                path=owners[cid]/'starts'/(box.sandbox_id+'.json')
                if not path.exists():
                    save(path,dict(id=cid,sandbox_id=box.sandbox_id,started_at=box.started_at.isoformat(),
                                   first_observed_at=now()),True)
    return result


def allocation(ids,history,states,live,width,observed=frozenset()):
    latest={}
    for record,(_,rows) in zip(history,states,strict=True):
        for cid in record['case_ids']:
            latest[cid]=(record,rows.get(cid))
    if set(latest)-set(ids) or set(live)-set(latest):
        raise ValueError('Unexpected case identity')
    unfinished={cid for cid,(_,row) in latest.items()
                if not row or row.get('state') not in ('completed','failed')}
    failed=[cid for cid,(_,row) in latest.items() if row and candidate(row)]
    pending=failed+[cid for cid in ids if cid not in latest]
    # A submitted case owns a slot even before the platform creates its session.
    # Release creation slots as soon as FC reports the instance, not after grading.
    starting={cid for cid in unfinished-set(live) if (latest[cid][0]['run_id'],cid) not in observed}
    free=max(0,128-len(unfinished|set(live)))
    available=min(free,max(0,width-len(starting)))
    selected=[c for c in pending if c not in live][:available]
    return latest,pending,selected,len(unfinished),len(starting)


def schedule_policy():
    root=AB
    policy=read(root/'policy.json')
    assert policy['target']==128 and 0<policy['width']<=128 and policy['spacing_s']>=0
    for name in ('A','B'):
        path=root/name/'summary.json'
        assert sha(path.read_bytes())==policy[name+'_sha256']
        result=read(path)
        assert result['attempts']==110 and result['created']==result['confirmed_404']
        design=read(root/name/'design.json')
        assert design['commit']==read(RUNTIME/'receipt.json')['commit'] and design['image']==read(RUNTIME/'verified.json')['image']
        if name==policy['selected']:
            assert result['success']==110 and policy['width']==design['width'] and policy['spacing_s']==design['spacing_s']
    assert policy['selected'] in ('A','B')
    assert list(read(root/'A/design.json')['assignment'].values())==list(read(root/'B/design.json')['assignment'].values())
    return policy


def dispatch(folder,batch,history,states,selected,latest,policy):
    path=batch/('wave-%03d'%(len(history)+1))
    if (path/'eligibility.json').exists():
        original=read(path/'eligibility.json')['case_ids']
        if not set(original)<=set(selected):
            raise ValueError('Prepared wave no longer eligible')
        selected=original
    previous={}
    for record,(_,rows) in zip(history,states,strict=True):
        subset=[rows[c] for c in selected if c in latest and latest[c][0]['run_id']==record['run_id']]
        if not subset:continue
        if any(sum(row['id'] in r['case_ids'] for r in history)>2 for row in subset):
            raise RuntimeError('Formal per-sample retry limit reached')
        profile(record)
        for proof in attest(batch,record,subset):previous[proof['id']]=record['run_id']
    plan=dict(case_ids=selected,previous=previous,creation_width=policy['width'],
              spacing_s=policy['spacing_s'],outer_target=128,known_runs=[r['run_id'] for r in history])
    save(path/'eligibility.json',plan,True)
    rid=submit(folder,batch,wave=path)
    print('Rolling Run',rid,len(selected),'retries',len(previous),flush=True)


def reconcile(folder,batch):
    return reconcile_many([(folder,batch)])[batch]


def reconcile_many(pairs):
    """One creation window and 128 total reservations across disjoint queues."""
    from shared import selection
    owners={}
    folders={}
    for folder,batch in pairs:
        folders[batch]=folder
        if folder.parent in (G2,FORMAL):
            ids=list(approved()[:1] if batch.name=='pilot' else approved()[1:])
        else:ids=selection(folder,batch.name)
        for cid in ids:
            if cid in owners:raise ValueError('Overlapping case queues')
            owners[cid]=batch
    ids=list(owners)
    completed={}
    peaks={}
    observed=set()
    for batch in folders:
        path=batch/'occupancy.json'
        peaks[batch]=read(path)['observed_peak'] if path.exists() else 0
        for entry in (batch/'admitted').glob('*.json'):
            proof=read(entry)
            observed.add((proof['run_id'],proof['id']))
    while True:
        groups={batch:records(batch) for batch in folders}
        history=[r for group in groups.values() for r in group]
        if any(owners[cid]!=batch for batch,group in groups.items() for r in group for cid in r['case_ids']):
            raise ValueError('Run outside its queue')
        with ThreadPoolExecutor(5) as pool:
            states=list(pool.map(lambda r:completed.get(r['run_id']) or status(r),history))
        for record,state in zip(history,states,strict=True):
            if state[0]:completed[record['run_id']]=state
        live=live_cases(owners)
        policy_path=AB/'policy.json'
        policy=schedule_policy() if policy_path.exists() else None
        import operations as ops
        for rec,(_,rows) in zip(history,states,strict=True):
            visible={c:r for c,r in rows.items() if r.get('sessionId')}
            ops.capture(owners[rec['case_ids'][0]],rec,visible)
        evidence=ops.observations(owners,history,states)
        policy=ops.adaptive(policy,evidence)
        latest,pending,selected,reserved,starting=allocation(ids,history,states,live,policy['width'] if policy else 0,observed)
        for cid,sid in live.items():
            record,row=latest[cid]
            key=(record['run_id'],cid)
            if key not in observed:
                save(owners[cid]/'admitted'/(sid+'.json'),dict(run_id=key[0],id=cid,sandbox_id=sid),True)
                observed.add(key)
            if record['run_id'] in completed:
                settle_terminal(owners[cid],record,row,sid)
        for batch in folders:
            active=sum(owners[c]==batch for c in live)
            peaks[batch]=max(peaks[batch],active)
            sample=dict(observed_at=now(),observed_peak=peaks[batch],active=active,global_active=len(live),
                        global_reserved=reserved,global_awaiting_creation=starting,
                        pending=sum(owners[c]==batch for c in pending),runs=len(groups[batch]))
            save(batch/'occupancy.json',sample)
            with (batch/'occupancy.jsonl').open('a') as stream:
                stream.write(json.dumps(sample)+'\n')
        ops.current(owners,history,states,live,policy,reserved,starting,pending,evidence)
        if not pending and all(done for done,_ in states) and not live:
            if not all(complete for _,_,complete in evidence):raise TimeoutError('Missing initialization telemetry')
            break
        if pending and policy is None:raise RuntimeError('Measured creation policy required')
        if selected:
            # Diagnose initialization failures before admitting further work,
            # even when untouched cases precede the failures in the queue.
            for record,(_,rows) in zip(history,states,strict=True):
                failed=[row for cid,row in rows.items() if candidate(row) and cid not in selected
                        and latest[cid][0]['run_id']==record['run_id']]
                if failed:
                    attest(owners[failed[0]['id']],record,failed)
            batch=owners[selected[0]]
            folder=folders[batch]
            if folder.parent==G2:raise ValueError('Engineering submissions closed')
            selected=[c for c in selected if owners[c]==batch]
            local=[state for r,state in zip(history,states,strict=True) if r in groups[batch]]
            # Wait after the last observed creation. Sessions may be on different hosts.
            time.sleep(policy['spacing_s'])
            dispatch(folder,batch,groups[batch],local,selected,latest,policy)
            continue
        time.sleep(5 if pending else 35)
    for record in history:profile(record)
    def collect_one(cid):
        record,row=latest[cid]
        result=archive(owners[cid],record,row)
        return dict(**result,outer_retries=sum(cid in r['case_ids'] for r in history)-1)
    with ThreadPoolExecutor(6) as pool:
        answers={batch:[] for batch in folders}
        for row in pool.map(collect_one,ids):answers[owners[row['id']]].append(row)
        return answers


def replay_ready(batch=FORMAL/'scale'):
    """Only settle terminal case archives. The full gate rechecks the same hashes."""
    from frontier import grade_deep
    if batch not in (FORMAL/'scale',G2/'scale'):raise ValueError('Unexpected replay batch')
    if read(batch/'templates.json')['status']!='ready':raise ValueError('No open scale batch')
    current={}
    for record in records(batch):
        profile(record)
        _,rows=status(record)
        for cid in record['case_ids']:current[cid]=(record,rows.get(cid))
    from fc_replay import corrected
    def due(cid):
        root=batch/'replays'/cid
        path=root/'retry-1' if corrected(root) else root
        return not (path/'sandbox.json').exists()
    selected=[(record,row) for cid,(record,row) in current.items()
              if row and row.get('state')=='completed' and due(cid)]
    ongoing=sum(not read(p).get('termination_http') for p in (batch/'replays').rglob('sandbox.json'))
    if ongoing>=25:return
    import threading
    ssh_slots=threading.BoundedSemaphore(6)
    def one(pair):
        record,row=pair
        with ssh_slots:item=archive(batch,record,row)
        return grade_deep(batch,item)
    failures=[]
    with ThreadPoolExecutor(25-ongoing) as pool:
        jobs={pool.submit(one,pair):pair[1]['id'] for pair in selected}
        for job in __import__('concurrent.futures').futures.as_completed(jobs):
            try:
                result=job.result()
                print('Verified replay',result['id'],result['score'],flush=True)
            except Exception as exc:
                import traceback
                frame=traceback.extract_tb(exc.__traceback__)[-1]
                failures.append((jobs[job],type(exc).__name__,frame.name,frame.lineno))
    if failures:
        print('Review',failures,flush=True)
        raise RuntimeError('Review unsettled replays')


def verify_loss(batch,record,cid,proof):
    from templates import gone
    assert proof['kind']=='required_export_lost' and proof['id']==cid and proof['run_id']==record['run_id']
    assert proof['inputs']==record['inputs'][cid] and proof['termination_http']==404
    assert not proof['original_available'] and proof['retry_authorized'] and gone(proof['sandbox_id'])==404
    assert not (batch/'answers'/(cid+'.json')).exists()
    assert not (restricted(batch)/cid/proof['required_file']).exists()


def exclude_reconstruction(batch,cid):
    # Preserve all diagnostic material, then reopen only an irrecoverable export.
    from templates import gone
    from fc_run import extra_sample,remote_files,rejected_tools
    rec,=[r for r in records(batch) if cid in r['case_ids']]
    done,rows=status(rec)
    assert done
    row=rows[cid]
    code='\n'.join(inspect.getsource(fn) for fn in (archive_sample,extra_sample,rejected_tools,remote_files))+'\nremote_files()'
    data=json.loads(ssh('python3 -c '+shlex.quote(code),encoded({k:row[k] for k in ('sessionId','taskId','executionId') if row.get(k)}),timeout=480))
    r=data['receipt']
    assert row['sample']==1 and row['image']==rec['image'] and r['instance_id']==cid
    assert r['prompt_sha256']==rec['inputs'][cid]['instruction.md'] and r['status']=='finished'
    assert not data['files'] and r['export_ok'] is False and r.get('export_error')=='patch_export_failed'
    assert gone(r['sandbox_id'])==404
    original=batch/'answers'/(cid+'.json')
    diagnostic=batch/'reconstruction'/(cid+'-excluded.json')
    if not diagnostic.exists():original.rename(diagnostic)
    old=read(diagnostic)
    assert old['run_id']==rec['run_id'] and old['reconstruction']['session_id']==row['sessionId']
    root=restricted(batch)/cid
    retained=root/'reconstruction/excluded-world.json'
    if not retained.exists():(root/'world_state.json').rename(retained)
    assert sha(retained.read_bytes())==old['reconstruction']['state_sha256']
    proof=dict(kind='required_export_lost',id=cid,run_id=rec['run_id'],session_id=row['sessionId'],task_id=row['taskId'],
        inputs=rec['inputs'][cid],sandbox_id=r['sandbox_id'],termination_http=404,required_file='world_state.json',
        original_available=False,retry_authorized=True,diagnostic_only=True,export_error=r['export_error'],
        model_calls=row['stats']['model']['calls'],steps=r['steps'],excluded_sha256=sha(diagnostic.read_bytes()))
    verify_loss(batch,rec,cid,proof)
    save(batch/'failures'/rec['run_id']/(cid+'.json'),proof,True)
    return rec
