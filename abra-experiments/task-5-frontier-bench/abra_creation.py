"""Paired model-free initialization through the frozen Abra runtime."""
import collections, concurrent.futures, json, math, sys, time, traceback
from probe import account,active_runs,archive_sample,encoded,now,read,remote,save,sha
from deep import AB,G2,RUNTIME,locked,approved
from fc_inventory import Sandbox,SandboxQuery,SandboxState,fc_options
from fc_run import launch,profile
from recovery import records,status,settle_terminal
from templates import inventory,PROTECTED,gone


def templates():
    from deep import retained,tags
    from templates import ACR
    m=read(G2/'scale/templates.json')
    live=inventory()
    expected=retained()
    assert m['original_digests']==expected
    expected=dict(expected)
    assert m['status']=='ready' and {r['instance_id'] for r in m['items']}==set(approved()[1:])
    assert set(live)==set(PROTECTED)|{r['template_id'] for r in m['items']}
    for r in m['items']:
        obj=live[r['template_id']]
        assert not obj['public'] and obj['build_id']==r['build_id'] and r['template_alias'] in obj['aliases']
        assert r['source_digest']==expected[r['instance_id']]
        for name,digest in [('tag','derived_digest'),('fc_build_tag','fc_build_digest')]:
            assert r[name] not in expected
            expected[r[name]]=r[digest]
    assert tags(ACR(),m['repo_id'])==expected
    return [r['template_id'] for r in m['items']]


def observe(folder,assignment):
    pager=Sandbox.list(query=SandboxQuery(state=[SandboxState.RUNNING,SandboxState.PAUSED]),limit=100,**fc_options())
    live={};background=[]
    items=read(G2/'scale/templates.json')['items']
    aliases={r['template_alias']:r['template_id'] for r in items}
    legacy={r['instance_id']:r['template_id'] for r in items}
    verifiers={read(p)['id'] for p in (G2/'scale').rglob('sandbox.json')}
    while pager.has_next:
        for box in pager.next_items():
            meta=box.metadata or {}
            cid=meta.get('instance_id')
            name=box.template_id.removesuffix(':latest')
            tid=aliases.get(name,name)
            if (cid in legacy and meta.get('abra_session') and tid==legacy[cid]) or meta.get('verification') in verifiers:
                background.append(box.sandbox_id)
                continue
            if cid not in assignment or assignment[cid]!=tid or cid in live or not meta.get('abra_session'):
                raise ValueError('Unexpected live instance')
            live[cid]=box.sandbox_id
            save(folder/'seen'/(cid+'.json'),dict(sandbox_id=box.sandbox_id,session=meta['abra_session'],
                started_at=box.started_at.isoformat()),True)
    with (folder/'occupancy.jsonl').open('a') as out:
        out.write(json.dumps(dict(at=now(),active=len(live),background=len(background)))+'\n')
    if len(background)+len(assignment)>300:raise ValueError('Insufficient capacity')
    return live


def send(folder,wave,selected,assignment,hold):
    path=wave/'schedule.json'
    if not path.exists():
        save(path,dict(selected=selected,start_ms=int(time.time()*1000)+150000 if folder.name=='A' else 0,
                       hold_ms=hold),True)
    schedule=read(path)
    assert schedule['selected']==selected and schedule['hold_ms']==hold
    uploads=[];hashes={}
    prompt=b'Synthetic initialization measurement. No model request.'
    for cid in selected:
        spec=dict(mode='initialization_probe',execution_env='fc',artifact_mode='git_patch',
                  patch_source='committed',instance_id=cid,template_id=assignment[cid],cwd='/app',
                  tools=['read','bash','edit','write'],enable_subagent=False,prompt_sha256=sha(prompt),
                  timeout_sec=1200,probe={k:schedule[k] for k in ('start_ms','hold_ms')})
        files=[];hashes[cid]={}
        for name,data in [('instruction.md',prompt),('task_spec.json',encoded(spec))]:
            dest=wave/'inputs'/cid/name
            save(dest,data,True)
            files.append(dict(src=str(dest),dest=name))
            hashes[cid][name]=sha(data)
        uploads.append(dict(id=cid,query='Use the attached instruction.md.',files=files))
    return launch(wave,folder.name,uploads,hashes,len(uploads),1800)


def collect(folder,assignment,record,row):
    cid=row['id']
    path=folder/'results'/(cid+'.json')
    if path.exists():return read(path)
    data=remote(archive_sample,{k:row[k] for k in ('sessionId','taskId','executionId') if row.get(k)})
    r=data['receipt'];trace=data['trace'];stats=row.get('stats') or {}
    assert row['image']==record['image'] and row['sample']==1
    assert not any((stats.get(k) or {}).get('calls') for k in ('model','tools'))
    assert not trace['stop_reasons'] and not trace['tools'] and not data.get('patch64')
    assert r['instance_id']==cid and r['template_id']==assignment[cid] and not r.get('steps')
    assert r['prompt_sha256']==record['inputs'][cid]['instruction.md'] and r['status']=='finished'
    diag=r['initialization'];create=diag['create']
    assert diag['finished_ms'] and create['started_ms']
    seen=folder/'seen'/(cid+'.json')
    sid=r.get('sandbox_id')
    if seen.exists():
        proof=read(seen)
        assert proof['session']==r['session_id'] and (not sid or sid==proof['sandbox_id'])
        sid=proof['sandbox_id']
    ok=not diag['failed_stage']
    if ok:assert sid and create['http']==201 and r.get('base_sha') and r.get('image_path_sha256')
    if not sid and (not create['http'] or create['http']<400):raise ValueError('Ambiguous creation')
    result=dict(id=cid,run_id=record['run_id'],session_id=row['sessionId'],task_id=row['taskId'],
                platform_state=row['state'],template_id=assignment[cid],initialization=diag,success=ok,
                sandbox_id=sid,kill_ack=r.get('kill_ok'),kill_started_ms=r.get('kill_started_ms'),
                kill_finished_ms=r.get('kill_finished_ms'),termination_http=gone(sid) if sid else None,
                model_calls=0,tool_calls=0)
    save(path,result,True)
    return result

def summary(folder,rows):
    starts=collections.Counter();http=collections.Counter();failures=collections.Counter()
    events=[];durations=[];init=[];ids=[];platform=collections.Counter()
    for row in rows:
        d=row['initialization'];c=d['create'];t=c['started_ms']
        end=next(x for x in d['stages'] if x['name']=='create')
        finish=end['started_ms']+end['elapsed_ms']
        starts[t//1000]+=1;http[str(c['http'])]+=1
        events.extend([(t,1),(finish,-1)])
        durations.append(finish-t)
        init.append(d['finished_ms']-end['started_ms'])
        platform[row['platform_state']]+=1
        if c['request_id']:ids.append(c['request_id'])
        if not row['success']:
            failures[str((d['failed_stage'],c['http'],c['service_code'],d['sdk_exception'],d['transport_code']))]+=1
    peak=active=0
    for _,delta in sorted(events):
        active+=delta;peak=max(peak,active)
    def dist(values):return {str(q):sorted(values)[math.ceil(len(values)*q/100)-1] for q in (50,95,100)}
    samples=[json.loads(line) for line in (folder/'occupancy.jsonl').read_text().splitlines()]
    observed=max(x['active'] for x in samples)
    background=[x.get('background',0) for x in samples]
    created=[r['sandbox_id'] for r in rows if r['sandbox_id']]
    assert len(set(created))==len(created)==sum(r['termination_http']==404 for r in rows)
    return dict(attempts=len(rows),success=sum(r['success'] for r in rows),http=dict(http),failures=dict(failures),
                platform=dict(platform),request_ids=len(set(ids)),per_epoch_second=dict(starts),
                peak_creating=peak,observed_peak_resident=observed,background_range=[min(background),max(background)],create_ms=dist(durations),initialization_ms=dist(init),
                created=len(created),confirmed_404=len(created),model_calls=0,formal_retries=0,
                run_ids=[r['run_id'] for r in records(folder)],observed_at=now())


def execute(name):
    account()
    folder=AB/name
    if (folder/'summary.json').exists():return
    tids=templates()
    if name=='canary':tids=tids[:1]
    else:assert read(AB/'canary/summary.json')['success']==1
    if name=='B':assert read(AB/'A/summary.json')['attempts']==110
    control=G2/'creation-probes/paced'
    measured=read(control/'receipt.json')
    assert read(control/'summary.json')['confirmed_404']==110
    width=measured['width'] if name=='B' else len(tids)
    spacing=measured['spacing_s'] if name=='B' else 0
    assignment={'fc-'+name.lower()+'-%03d'%i:tid for i,tid in enumerate(tids)}
    save(folder/'design.json',dict(assignment=assignment,width=width,spacing_s=spacing,
         commit=read(RUNTIME/'receipt.json')['commit'],image=read(RUNTIME/'verified.json')['image']),True)
    terminal={}
    while True:
        history=records(folder)
        known={r['run_id'] for r in history+records(G2/'scale')}
        if set(active_runs())-known:raise ValueError('Unrelated active Run')
        live=observe(folder,assignment)
        allocated=[];starting=[];jobs=[]
        for record in history:
            rid=record['run_id']
            done,rows=terminal.get(rid) or status(record)
            if done:terminal[rid]=(done,rows)
            for cid in record['case_ids']:
                allocated.append(cid)
                row=rows.get(cid) or {}
                if not (folder/'seen'/(cid+'.json')).exists() and row.get('state') not in ('completed','failed'):
                    starting.append(cid)
                if done:
                    jobs.append((record,row))
                    if cid in live:settle_terminal(folder,record,row,live[cid])
        assert allocated==list(assignment)[:len(allocated)]
        if not starting and len(allocated)<len(tids):
            time.sleep(spacing)
            selected=list(assignment)[len(allocated):len(allocated)+width]
            wave=folder/('wave-%03d'%(len(history)+1))
            print(name,send(folder,wave,selected,assignment,0 if name=='canary' else 360000),len(selected),flush=True)
            continue
        if len(jobs)==len(tids) and not live:break
        time.sleep(3 if starting or live else 8)
    for record in history:profile(record)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        rows=list(pool.map(lambda pair:collect(folder,assignment,*pair),jobs))
    assert not observe(folder,assignment) and not set(active_runs())-{r['run_id'] for r in records(G2/'scale')}
    result=summary(folder,rows)
    save(folder/'summary.json',result,True)
    print(result,flush=True)


def validate_controls():
    """Reconcile both transports before releasing any of the shared templates."""
    expected={r['template_id'] for r in read(G2/'scale/templates.json')['items']}
    seen=set()
    for root,names in ((G2/'creation-probes',('single','burst','paced')),(AB,('canary','A','B'))):
        for i,name in enumerate(names):
            folder=root/name
            result=read(folder/'summary.json')
            rows=[read(path) for path in (folder/('results' if root==AB else 'requests')).glob('*.json')]
            assert len(rows)==result['attempts']==(110 if i else 1)
            tids={row['template_id'] for row in rows}
            assert tids==expected if i else tids<=expected
            count=0
            for row in rows:
                sid=row.get('sandbox_id')
                if sid:
                    assert sid not in seen and row['termination_http']==404
                    seen.add(sid)
                    count+=1
                else:
                    code=row['initialization']['create']['http'] if root==AB else row['http']
                    assert code>=400
                if root==AB:
                    assert row['model_calls']==row['tool_calls']==0
                    assert row['run_id'] in result['run_ids']
            assert result['confirmed_404']==count


def choose(name,reason):
    from recovery import schedule_policy
    validate_controls()
    assert name in ('A','B') and reason.strip()
    design=read(AB/name/'design.json')
    policy=dict(target=128,selected=name,width=design['width'],spacing_s=design['spacing_s'],reason=reason)
    for arm in ('A','B'):
        path=AB/arm/'summary.json'
        data=read(path)
        assert data['attempts']==110 and data['created']==data['confirmed_404']
        assert data['model_calls']==0 and data['formal_retries']==0
        if arm==name:assert data['success']==110
        policy[arm+'_sha256']=sha(path.read_bytes())
    save(AB/'policy.json',policy,True)
    schedule_policy()


if __name__=='__main__':
    try:
        with locked('evaluation'):
            if len(sys.argv)==4 and sys.argv[1]=='choose':choose(*sys.argv[2:])
            elif len(sys.argv)==1:
                for name in ('canary','A','B'):execute(name)
            else:raise ValueError('Expected no arguments or choose ARM REASON')
    except Exception as exc:
        print(type(exc).__name__,[(f.name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)][-6:])
        sys.exit(1)



def recovery_drill():
    """Inject one local 429 and lose the one real creation reply. Never invoke a model."""
    import subprocess,uuid
    from probe import REPO,source_git
    from deep import FORMAL,RELEASE
    from templates import fc,live_sandboxes
    folder=RELEASE/'drill'
    if (folder/'verified.json').exists():return
    path=folder/'receipt.json'
    if not path.exists():
        account()
        assert not live_sandboxes()
        commit=read(RELEASE/'local.json')['commit']
        assert source_git('rev-parse','HEAD')==commit and not source_git('status','--porcelain')
        tid=read(FORMAL/'pilot/templates.json')['items'][0]['template_id']
        assert not inventory()[tid]['public']
        uid=str(uuid.uuid4())
        save(path,dict(id=uid,template_id=tid,commit=commit,prepared_at=now(),model_calls=0),True)
        script="""
import {Sandbox} from 'e2b';
import {channel} from 'node:diagnostics_channel';
import {readFileSync} from 'node:fs';
import {createFC} from './packages/pi/abra-core/general/fc-create.ts';
import {Initialization} from './packages/pi/abra-core/general/fc-diagnostics.ts';
const [key,tid,uid,domain]=JSON.parse(readFileSync(0,'utf8'));
const original=Sandbox.create.bind(Sandbox);
let box,calls=0,ok=false;const receipt={};
Sandbox.create=async(t,o)=>{
  if(++calls===1){
    const request={origin:'https://api.'+domain,method:'POST',path:'/sandboxes'};
    channel('undici:request:create').publish({request});
    channel('undici:request:headers').publish({request,response:{statusCode:429,headers:[Buffer.from('x-request-id'),Buffer.from('synthetic-429')]}});
    throw new Error('simulated rejection');
  }
  if(calls>2)throw new Error('unexpected duplicate');
  box=await original(t,o);
  throw new Error('simulated lost response');
};
try{
  const recovered=await createFC(tid,domain,key,uid,uid,new Initialization(),receipt,async()=>{});
  ok=recovered.sandboxId===box.sandboxId && await recovered.isRunning();
}catch{}
console.log(JSON.stringify({calls,ok,sid:box?.sandboxId,creation_id:receipt.creation_id,attempts:receipt.creation_attempts}));
"""
        from sync_and_build import DOMAIN
        result=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',script],
            cwd=REPO,input=json.dumps([fc_options()['api_key'],tid,uid,DOMAIN]).encode(),
            capture_output=True,timeout=240)
        if result.returncode:raise RuntimeError('Reconcile recorded drill before proceeding')
        save(folder/'result.json',json.loads(result.stdout),True)
    receipt=read(path)
    if not (folder/'result.json').exists():raise RuntimeError('Reconcile drill UUID')
    result=read(folder/'result.json')
    sid=result['sid']
    for delay in (0,2,5,10,20,40):
        time.sleep(delay)
        try:detail=fc('GET','/sandboxes/'+sid)
        except RuntimeError as exc:
            if str(exc)=='FC GET HTTP 404':break
            raise
        meta=detail['metadata']
        assert detail['sandboxID']==sid and meta['abra_session']==meta['instance_id']==receipt['id']
        assert meta['abra_template']==receipt['template_id'] and meta['abra_creation']==result['creation_id']
        save(folder/'shutdown.json',dict(sandbox_id=sid,requested_at=now()))
        try:fc('DELETE','/sandboxes/'+sid)
        except RuntimeError as exc:
            if str(exc) not in ('FC DELETE HTTP 404','FC DELETE HTTP 503','FC DELETE HTTP 429'):raise
    assert gone(sid)==404 and result['calls']==2 and result['ok']
    first,second=result['attempts']
    assert first['http']==429 and first['outcome']=='retry' and first['backoff_ms']>0
    assert second['http']==201 and second['outcome']=='reconnected' and second['sandbox_id']==sid
    save(folder/'verified.json',dict(passed=True,synthetic_429=1,real_create_requests=1,
         reconnected=True,model_calls=0,termination_http=404,observed_at=now()),True)
