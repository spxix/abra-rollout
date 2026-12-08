"""One locked, resumable Task-5 workflow. Public output is allowlisted."""
import argparse,contextlib,json,sys,threading,time,traceback
from pathlib import Path
from probe import HERE,ROOT,account,active_runs,now,read,save,sha,validate_release
from deep import AB,FORMAL,G2,RELEASE,locked
from shared import G3
from operations import OPS,event,snapshot,totals
import frontier,progress,recovery


def transient_error(exc):
    transient=isinstance(exc,(TimeoutError,ConnectionError)) or type(exc).__name__ in (
        'ReadTimeout','ConnectTimeout','ConnectError','RemoteProtocolError','ReadError','TimeoutExpired')
    if isinstance(exc,RuntimeError):
        import re
        transient=bool(re.fullmatch(r'FC (?:GET|DELETE) HTTP (?:408|429|500|502|503|504)|Git ls-remote failed \(128\)|Abra (?:status|list|profile) failed \(exit [0-9]+\)|Analysis host command failed \(exit 255\)|Submission unconfirmed.*',str(exc)))
    return transient


def stage(name,fn,output=None):
    journal=(output or OPS)/"workflow.json"
    for attempt,delay in enumerate((0,5,15,45)):
        if delay:time.sleep(delay)
        state=dict(stage=name,status='running',attempt=attempt+1,started_at=now())
        save(journal,state)
        event('stage_start',**state)
        start=time.monotonic()
        try:
            result=fn()
        except Exception as exc:
            frames=[dict(file=Path(f.filename).name,line=f.lineno,function=f.name) for f in traceback.extract_tb(exc.__traceback__)[-6:]]
            transient=transient_error(exc)
            retry=transient and attempt<3
            state.update(status='retrying' if retry else 'blocked',error=type(exc).__name__,frames=frames,
                         elapsed_ms=round(1000*(time.monotonic()-start)),backoff_s=(5,15,45)[attempt] if retry else 0)
            save(journal,state)
            event('stage_failure',**state)
            if retry:continue
            raise
        state.update(status='completed',ended_at=now(),elapsed_ms=round(1000*(time.monotonic()-start)))
        save(journal,state)
        event('stage_end',**state)
        return result


def smoke():
    from abra_creation import send,collect,recovery_drill
    from templates import live_sandboxes
    from fc_run import profile
    folder=RELEASE/'smoke'
    if (folder/'verified.json').exists():return
    recovery_drill()
    assert read(RELEASE/'reconnect/ended.json')['termination_http']==404
    test=read(RELEASE/'reconnect/result.json')
    assert test['calls']==1 and test['ok'] and test['attempts'][0]['outcome']=='reconnected'
    tid=read(FORMAL/'pilot/templates.json')['items'][0]['template_id']
    cid='fc-recovery-smoke'
    assignment={cid:tid}
    if not recovery.records(folder):
        if active_runs() or live_sandboxes():raise ValueError('Unexpected load')
        send(folder,folder/'wave-001',[cid],assignment,0)
    record,=recovery.records(folder)
    while True:
        done,rows=recovery.status(record)
        if done:break
        time.sleep(10)
    profile(record)
    recovery_result=collect(folder,assignment,record,rows[cid])
    assert recovery_result['success'] and recovery_result['termination_http']==404
    from operations import capture
    capture(folder,record,rows)
    trace=read(folder/'initialization'/record['run_id']/(cid+'.json'))
    assert len(trace['attempts'])==1 and trace['attempts'][0]['request_id']
    save(folder/'verified.json',dict(passed=True,run_id=record['run_id'],commit=record['commit'],
         image=record['image'],observed_at=now(),termination_http=404),True)


def fill_worker(batch,stop):
    failures=0
    while not stop.wait(35):
        if (batch/'verified.json').exists():return
        try:
            ids={r['run_id'] for r in recovery.records(batch)}
            accepted={read(p)['run_id'] for p in [batch/'accepted.json',*batch.glob('*/accepted.json')] if p.exists()}
            if not ids or not ids.issubset(accepted):continue
            with locked('replay-fill'):recovery.replay_ready(batch)
            if failures:event('early_replay_resumed',failures=failures)
            failures=0
        except BlockingIOError:continue
        except Exception as exc:
            failures+=1
            retry=transient_error(exc) and failures<=3
            frame=traceback.extract_tb(exc.__traceback__)[-1]
            event('early_replay_retry' if retry else 'early_replay_deferred',
                  error=type(exc).__name__,function=frame.name,line=frame.lineno,
                  failures=failures,backoff_s=35 if retry else 0)
            if not retry:return


@contextlib.contextmanager
def fill():
    stop=threading.Event()
    def worker():fill_worker(FORMAL/'scale',stop)
    thread=threading.Thread(target=worker,daemon=True)
    thread.start()
    try:yield
    finally:stop.set();thread.join()


def checkpoint(name):
    from probe import ROOT
    progress.refresh()
    result=totals()
    evidence={'runtime':RELEASE/'smoke/verified.json','pilot':FORMAL/'pilot/verified.json',
              'G2':G2/'gate.json','G3':G3/'gate.json','closeout':G3/'rotation/verified.json'}[name]
    proof=read(evidence)
    if name!='closeout':assert proof['passed']
    runtime=read(RELEASE/'receipt.json')
    image=read(RELEASE/'verified.json')['image'].split('@')[-1]
    path=ROOT/'abra-ops/state.json'
    with locked('state',wait=True):
        state=read(path);task=state['tasks'][HERE.name]
        task.update(pushed_commit=runtime['commit'],image_digest=image,gate_evidence=str(evidence.relative_to(ROOT)),
                    workflow='abra-experiments/'+HERE.name+'/workflow.py',fc_summary=result)
        task.setdefault('automation_gates',{})[name]=dict(at=now(),evidence=task['gate_evidence'],sha256=sha(evidence.read_bytes()))
        if name=='runtime':task.update(g2_stage='formal_pilot',g2_calibration=read(FORMAL/'pilot/calibration.json')['scores'])
        if name=='pilot':task.update(pilot_verified=True,pilot_retired_at=read(FORMAL/'pilot/templates.json')['retired_at'],g2_stage='formal_scale')
        if name in ('G2','G3') and name not in task['completed_gates']:task['completed_gates'].append(name)
        if name=='G2':task.update(current_gate='G3',g2_stage='passed',g3_stage='pilots_and_scale')
        if name=='G3':task.update(current_gate='closeout',g3_stage='passed')
        if name=='closeout':task.update(fc_key_rotation='verified old 401, new 200',current_gate='report')
        task['next_step']=dict(runtime='Fresh Pilot',pilot='Formal DeepSWE scale',G2='G3',G3='Final inventory and rotation',closeout='Report and checksums')[name]
        state['updated_at']=now()
        save(path,state)
    plan=ROOT/'abra-tasks'/HERE.name/'plan.md'
    text=plan.read_text()
    marker='<!-- automation-'+name+' -->'
    if marker not in text:
        ids=[r['run_id'] for owner in (FORMAL,G3/'office',G3/'automation') for phase in ('pilot','scale') for r in recovery.records(owner/phase)]
        if name=='runtime':ids=[runtime['run_id'],proof['run_id']]
        entry=marker+'\n**'+name+' 验收通过。** '+now()+'，冻结提交 `'+runtime['commit']+'`，镜像 `'+image+'`。'
        entry+='[验收证据](../../'+str(evidence.relative_to(ROOT))+')。'
        entry+='累计 Run '+('、'.join('`'+x+'`' for x in ids) if len(ids)<=8 else '见[机器账本](../../abra-ops/state.json)')+'。\n\n'
        plan.write_text(text.replace('### 原轮记录与沿用条件',entry+'### 原轮记录与沿用条件',1))
    event('gate',gate=name,evidence=str(evidence.relative_to(ROOT)))


@contextlib.contextmanager
def monitor():
    stop=threading.Event()
    def observe():
        while not stop.is_set():
            try:
                progress.refresh()
            except Exception as exc:
                event('inventory_refresh_failed',error=type(exc).__name__)
            stop.wait(180)
    thread=threading.Thread(target=observe,daemon=True)
    thread.start()
    try:yield
    finally:stop.set();thread.join()


def finish_resources():
    import closeout
    with locked('import'),locked('run'),locked('docker-office'),locked('docker-automation'):
        closeout.rotate()
        save(G3/'final-inventory.json',closeout.inventory_check())


def completed(name):
    task=read(ROOT/'abra-ops/state.json')['tasks'][HERE.name]
    record=task.get('automation_gates',{}).get(name)
    if not record:return False
    assert sha((ROOT/record['evidence']).read_bytes())==record['sha256']
    plan=(ROOT/'abra-tasks'/HERE.name/'plan.md').read_text()
    return '<!-- automation-'+name+' -->' in plan


def run():
    import shared
    account()
    with monitor():
        if not completed('runtime'):
            stage('release',lambda:validate_release(read(RELEASE/'local.json')['commit']))
            stage('smoke',smoke)
            stage('runtime_checkpoint',lambda:checkpoint('runtime'))
        if not completed('pilot'):
            stage('pilot',lambda:frontier.deep_stage('pilot'))
            stage('pilot_checkpoint',lambda:checkpoint('pilot'))
        if not completed('G2'):
            with fill():
                stage('deep_scale',lambda:frontier.deep_stage('scale'))
            stage('deep_inventory',frontier.gate)
            stage('G2_checkpoint',lambda:checkpoint('G2'))
        if not completed('G3'):
            assert read(G2/'gate.json')['passed']
            stage('shared',shared.execute)
            stage('G3_checkpoint',lambda:checkpoint('G3'))
    if not completed('closeout'):
        totals(final=True)
        stage('closeout',finish_resources)
        checkpoint('closeout')
    publish()


def publish():
    from operations import final_metrics
    import hashlib
    result=totals(final=True)
    assert completed('closeout')
    final_metrics()
    lines=['## 自动核算明细','','| 基准 | 得分 / 实测 | FC 首次成功 | 首次失败后恢复 | 最终创建成功 | 内部追加创建 | 外层补跑 | 判分重放 |',
           '|---|---:|---:|---:|---:|---:|---:|---:|']
    for key,row in result.items():
        c=row['creation']
        ratios=['{success}/{total}'.format(**c[k]) if c[k]['total'] else '无适用样本' for k in ('first','recovery','final')]
        lines.append('| '+' | '.join([dict(formal='DeepSWE',office='OfficeQA Pro',automation='AutomationBench')[key],
                     str(row['correct'])+'/'+str(row['scored']),*ratios,str(c['internal_retries']),
                     str(row['outer_retries']),str(row['grade_replays'])])+' |')
    lines+=['','FC 以每次外层作答的创建流程为分母，恢复率只统计首次失败的流程。模型分数按题计，基础设施补跑不增加分母。DeepSWE 原题集另有两题未评测。','']
    path=ROOT/'abra-tasks'/HERE.name/'report.md'
    body=path.read_text().split('<!-- generated-metrics -->')[0].rstrip()
    path.write_text(body+'\n\n<!-- generated-metrics -->\n'+'\n'.join(lines))
    save(OPS/'workflow.json',dict(stage='complete',status='completed',ended_at=now()))
    checks=[]
    for file in sorted(HERE.rglob('*')):
        if file==HERE/'checksums.sha256' or '__pycache__' in file.parts or not file.is_file():continue
        if file.is_symlink() or not file.resolve().is_relative_to(HERE):raise ValueError('Unexpected link')
        with file.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
        checks.append(digest+'  '+str(file.relative_to(HERE)))
    save(HERE/'checksums.sha256',('\n'.join(checks)+'\n').encode())


def main():
    global OPS
    if any(arg.split('=',1)[0] in ('--env','--output','--benchmarks','--concurrency','--suite-help') for arg in sys.argv[1:]):
        import suite
        return suite.main(stage)
    parser=argparse.ArgumentParser(description=__doc__,epilog='Seven built-in benchmarks: ./evaluate --suite-help')
    parser.add_argument('action',choices=['run','resume','status','events','publish'])
    parser.add_argument('--offline',action='store_true')
    parser.add_argument('--last',type=int,default=12)
    parser.add_argument('--campaign',type=Path,help='Trusted adapter manifest in a separate experiment directory')
    args=parser.parse_args()
    if args.campaign:
        import campaign,operations
        path=args.campaign.resolve(strict=True)
        OPS=path.parent/'operations'
        if OPS.resolve()==operations.OPS.resolve():raise ValueError('Use an independent campaign directory')
        operations.OPS=OPS
        if args.action=='status':
            print(json.dumps(campaign.report(OPS),ensure_ascii=False,indent=2))
            return
        if args.action in ('run','resume'):
            if not __debug__:raise RuntimeError('Assertions required')
            campaign.execute(path,stage)
            return
        if args.action!='events':raise ValueError('Campaign publication belongs to its summarize gate')
    if not __debug__:raise RuntimeError('Assertions required')
    if args.action=='status':
        print(json.dumps(snapshot(not args.offline),ensure_ascii=False,indent=2))
    elif args.action=='events':
        from collections import deque
        with (OPS/'events.jsonl').open() as stream:
            for line in deque(stream,maxlen=args.last):
                if line.endswith('\n'):print(line,end='')
    else:
        with locked('evaluation'):
            if args.action=='publish':publish()
            else:run()


if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(type(exc).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)][-8:],file=sys.stderr)
        sys.exit(1)
