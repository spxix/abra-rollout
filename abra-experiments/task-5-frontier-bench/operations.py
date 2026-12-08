"""Public telemetry. Only explicitly selected receipt fields enter the event log."""
import collections,fcntl,inspect,json,os,shlex,time
from probe import HERE,now,save,read,encoded,check_public,archive_sample
from deep import FORMAL,AB
from runtime import ssh

OPS=HERE/'operations'


def event(kind,**fields):
    data=json.dumps(dict(at=now(),event=kind,**fields),ensure_ascii=False,separators=(',',':')).encode()+b'\n'
    check_public(data)
    OPS.mkdir(exist_ok=True)
    with (OPS/'events.jsonl').open('a+b') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        stream.seek(0,2)
        if stream.tell():
            stream.seek(-1,2)
            if stream.read()!=b'\n':
                stream.seek(0)
                stream.truncate(stream.read().rfind(b'\n')+1)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def remote_diagnostics():
    import contextlib,io,json,sys
    rows=json.load(sys.stdin)
    result=[]
    for row in rows:
        sys.stdin=io.StringIO(json.dumps(row))
        output=io.StringIO()
        try:
            with contextlib.redirect_stdout(output):archive_sample()
            receipt=json.loads(output.getvalue()).get('receipt') or {}
        except (OSError,ValueError,KeyError):continue
        if receipt.get('instance_id')!=row['id']:continue
        diag=receipt.get('initialization') or {}
        if not diag:continue
        result.append(dict(id=row['id'],session_id=row['sessionId'],initialization=diag,
            attempts=receipt.get('creation_attempts',[]),creation_id=receipt.get('creation_id'),
            sandbox_id=receipt.get('sandbox_id'),prompt_sha256=receipt['prompt_sha256']))
    print(json.dumps(result))


def capture(batch,record,rows):
    rid=record['run_id']
    folder=batch/'initialization'/rid
    pending=[{k:row[k] for k in ('id','sessionId','taskId','executionId') if row.get(k)}
             for cid,row in rows.items() if row.get('sessionId') and not (folder/(cid+'.json')).exists()]
    if not pending:return
    code=inspect.getsource(archive_sample)+'\n'+inspect.getsource(remote_diagnostics)+'\nremote_diagnostics()'
    for start in range(0,len(pending),32):
        data=json.loads(ssh('python3 -c '+shlex.quote(code),encoded(pending[start:start+32]),timeout=180))
        for item in data:
            cid=item['id']
            assert item['session_id']==rows[cid]['sessionId']
            assert item['prompt_sha256']==record['inputs'][cid]['instruction.md']
            if not item['initialization'].get('finished_ms'):
                stages=item['initialization'].get('stages') or []
                if stages:
                    save(batch/'preparing'/rid/(cid+'.json'),dict(observed_at=now(),stage=stages[-1]['name']))
                continue
            assert 1<=len(item['attempts'])<=3
            save(folder/(cid+'.json'),item,True)
            event('initialization',run_id=rid,**item)


def policy_steps(groups,high,low):
    """Replay ordered evidence deterministically after restart."""
    width=high;clean=0;previous_limited=False
    for rid,items,complete in groups:
        limited=sum(a.get('http')==429 for x in items for a in x['attempts'])
        affected=[x['id'] for x in items if x['initialization']['failed_stage'] or
                  any(a['outcome']!='created' for a in x['attempts'])]
        old=width
        if limited>=2 or (limited and previous_limited) or len(affected)>=2:
            width=low;clean=0
        elif affected:clean=0
        elif complete:
            clean+=len(items)
            if clean>=low:width=high
        if complete or limited:previous_limited=bool(limited)
        if old!=width:
            yield dict(run_id=rid,before=old,after=width,limited_requests=limited,
                       affected=affected,clean_since_failure=clean,
                       reason='clean_window' if width==high else 'repeated_throttling_or_cluster')
            clean=0


def adaptive(policy,groups):
    if policy['selected']!='A':return policy
    b=read(AB/'B/design.json')
    assert read(AB/'B/summary.json')['success']==110
    width=policy['width']
    for change in policy_steps(groups,width,b['width']):
        path=OPS/'decisions'/(change['run_id']+'-'+str(change['after'])+'.json')
        if not path.exists():
            save(path,change,True)
            event('creation_window',**change)
        width=change['after']
    return policy if width==policy['width'] else dict(policy,selected='B',width=width,spacing_s=b['spacing_s'])


def rates(items):
    first=recovered=final=actual=0;events=[];seconds=collections.Counter()
    for item in items:
        rows=item['attempts']
        first_ok=rows[0]['outcome']=='created'
        ok=rows[-1]['outcome'] in ('created','reconnected')
        first+=first_ok;recovered+=ok and not first_ok;final+=ok;actual+=len(rows)
        for a in rows:
            t=a.get('started_ms') or a['began_ms']
            seconds[t//1000]+=1
            if a.get('ended_ms') is not None:events.extend([(t,1),(a['ended_ms'],-1)])
    active=peak=0
    for _,delta in sorted(events):
        active+=delta;peak=max(peak,active)
    n=len(items)
    def rate(k,total):return dict(success=k,total=total,rate=round(k/total,6) if total else None)
    return dict(observed=n,create_requests=actual,internal_retries=actual-n,
                first=rate(first,n),recovery=rate(recovered,n-first),final=rate(final,n),
                initialized=sum(not r['initialization']['failed_stage'] for r in items),
                measured_peak_creating=peak,peak_starts_per_second=max(seconds.values(),default=0))


def observations(owners,history,states):
    groups=[]
    for rec,(_,rows) in sorted(zip(history,states,strict=True),key=lambda pair:pair[0]['prepared_at']):
        folder=owners[rec['case_ids'][0]]/'initialization'/rec['run_id']
        items=[read(p) for p in sorted(folder.glob('*.json'))]
        groups.append((rec['run_id'],items,len(items)==len(rec['case_ids'])))
    return groups


def current(owners,history,states,live,policy,reserved,starting,pending,groups,target=128):
    import datetime
    latest={}
    for rec,(_,rows) in zip(history,states,strict=True):
        for cid in rec['case_ids']:latest[cid]=rows.get(cid,{})
    finished=sum(r.get('state') in ('completed','failed') for r in latest.values())
    queued=sum(not r.get('sessionId') and r.get('state') not in ('completed','failed') for r in latest.values())
    elapsed=time.time()-min((datetime.datetime.fromisoformat(r['prepared_at']).timestamp() for r in history),default=time.time())
    items=[x for _,group,_ in groups for x in group]
    preparing=0
    for rec,(_,rows) in zip(history,states,strict=True):
        rid=rec['run_id']
        for cid,row in rows.items():
            path=owners[cid]/'preparing'/rid/(cid+'.json')
            if (cid not in live and row.get('state') not in ('completed','failed') and path.exists()
                and not (owners[cid]/'initialization'/rid/path.name).exists() and read(path)['stage']=='create'):
                preparing+=1
    data=dict(observed_at=now(),runs=[r['run_id'] for r in history],outer_target=target,
              creation_window=policy['width'],reserved=reserved,active_fc=len(live),observed_creating=preparing,queued_without_session=queued,
              awaiting_creation_or_terminal=starting,remaining_to_dispatch=len(pending),terminal_cases=finished,
              terminal_per_minute=round(60*finished/max(1,elapsed),3),creation=rates(items))
    save(OPS/'current.json',data)
    event('occupancy',**{k:v for k,v in data.items() if k not in ('runs','creation')})
    return data


def snapshot(live=True):
    from deep import RELEASE
    from recovery import records,status
    from shared import G3
    from templates import live_sandboxes
    data=dict(observed_at=now(),source='local',last_sample=None,batches=[])
    for field,name in [('last_sample','current'),('workflow','workflow'),('summary','summary')]:
        path=OPS/(name+'.json')
        if path.exists():data[field]=read(path)
    if live:
        from probe import active_runs
        data.update(source='eval-pre and FC',active_runs=active_runs(),active_fc=len(live_sandboxes()))
    for owner in (FORMAL,G3/'office',G3/'automation'):
        for phase in ('pilot','scale'):
            batch=owner/phase
            if not batch.exists():continue
            history=records(batch)
            row=dict(benchmark=owner.name,phase=phase,run_ids=[r['run_id'] for r in history],
                     archived=len(list((batch/'answers').glob('*.json'))),
                     graded=len({p.relative_to(batch/'replays').parts[0] for p in (batch/'replays').rglob('grade.json')}))
            if (batch/'verified.json').exists():
                proof=read(batch/'verified.json')
                row.update(graded=proof['count'],correct=proof['correct'],verified=True)
            elif live:
                latest={}
                for rec in history:
                    _,rows=status(rec)
                    for cid in rec['case_ids']:latest[cid]=rows.get(cid,{})
                row['states']=dict(collections.Counter(x.get('state','unassigned') for x in latest.values()))
            data['batches'].append(row)
    return data


def totals(final=False):
    from shared import G3
    from recovery import records
    result={};cases=[]
    for owner in (FORMAL,G3/'office',G3/'automation'):
        attempts=[];counts=collections.Counter();rows=[]
        for phase in ('pilot','scale'):
            batch=owner/phase
            for rec in records(batch):counts.update(rec['case_ids'])
            attempts.extend(read(p) for p in (batch/'initialization').glob('*/*.json'))
            if (batch/'verified.json').exists():rows.extend(read(batch/'results.json'))
        if not counts:continue
        scores=collections.Counter(x['reason'] for x in rows)
        result[owner.name]=dict(submitted=len(counts),scored=len(rows),correct=sum(x['score'] for x in rows),
            reasons=dict(scores),creation=rates(attempts),outer_retries=sum(counts.values())-len(counts),
            grade_replays=sum(x.get('replay_retries',0) for x in rows))
        for row in rows:
            cases.append(dict(benchmark=owner.name,**row))
        if final:
            assert len(attempts)==sum(counts.values()) and len(counts)==len(rows)
            assert all(x['termination_http']==404 for x in rows)
    if final:
        assert len(cases)==844
        save(OPS/'cases.json',cases,True)
    save(OPS/'summary.json',result)
    return result


def final_metrics():
    """Reconcile fixed denominators and publish only allowlisted per-case fields."""
    import math
    from recovery import records
    from shared import G3
    from suite import NAMES,SIZES
    from probe import sha
    from deep import G2
    def distribution(values):
        values=sorted(v for v in values if v is not None)
        if not values:return dict(n=0)
        return dict(n=len(values),p50=values[math.ceil(len(values)*.50)-1],
                    p95=values[math.ceil(len(values)*.95)-1],maximum=values[-1])
    groups={b:[] for b in SIZES}
    for line in (HERE/'g1/results.jsonl').read_text().splitlines():
        row=json.loads(line)
        groups[NAMES[row['benchmark']]].append(row)
    events=[json.loads(line) for line in (OPS/'events.jsonl').read_text().splitlines()]
    metrics={};public=[]
    for b,owner in [('deepswe',FORMAL),('office',G3/'office'),('automation',G3/'automation')]:
        rows=groups[b]
        runs=[]
        for phase in ('pilot','scale'):
            batch=owner/phase
            assert read(batch/'verified.json')['results_sha256']==sha((batch/'results.json').read_bytes())
            rows.extend(read(batch/'results.json'))
            runs.extend(records(batch))
        submitted={(r['run_id'],c) for r in runs for c in r['case_ids']}
        counted={(r['run_id'],r['id']) for r in rows}
        failures=[read(p) for phase in ('pilot','scale') for p in (owner/phase/'failures').glob('*/*.json')]
        excluded={(r['run_id'],r['id']) for r in failures}
        assert submitted==counted|excluded and counted.isdisjoint(excluded)
        assert all(not r.get('reconstruction') for r in rows)
        for loss in failures:
            assert loss['kind']=='required_export_lost' and loss['termination_http']==404
            replacement,=[r for r in rows if r['id']==loss['id']]
            assert replacement['files'][loss['required_file']] and replacement['outer_retries']>0
            assert next(r['inputs'][loss['id']] for r in runs if r['run_id']==replacement['run_id'])==loss['inputs']
        assert all(r['termination_http']==404 for r in rows)
        metrics[b]=dict(runs=len(runs),excluded_attempts=len(excluded),first_prepared_at=min(r['prepared_at'] for r in runs),
            last_archived_at=max(r['archived_at'] for r in rows),
            creation_ms=distribution(a['ended_ms']-a['started_ms'] for r in rows for a in r['creation_attempts'] if a.get('started_ms') and a.get('ended_ms')),
            initialization_ms=distribution(r['initialization']['finished_ms']-r['initialization']['started_ms'] for r in rows),
            archive_ms=distribution(r['archive_ms'] for r in rows),
            shutdown_ms=distribution(r['kill_finished_ms']-r['kill_started_ms'] for r in rows if r.get('kill_finished_ms') and r.get('kill_started_ms')),
            step_limit=sum(bool(r['step_limit']) for r in rows),timeout=sum(bool(r['timeout']) for r in rows),
            budget_terminal=sum(bool(r.get('budget_terminal')) for r in rows),
            rejected_tools=sum(r.get('rejected_tools',0) for r in rows),
            reconstructed=[r['id'] for r in rows if r.get('reconstruction')])
        if b=='deepswe':
            metrics[b]['replay_ms']=distribution(e['elapsed_ms'] for e in events if e['event']=='grade_end')
        else:
            metrics[b]['offline_grade_batches']=[dict(n=e['count'],elapsed_ms=e['elapsed_ms']) for e in events if e['event']=='offline_grade' and e['benchmark']==b]
        if b=='office':metrics[b]['exact']=sum(r['exact'] for r in rows)
        for r in rows:
            assert not r.get('reconstruction')
    prior=read(OPS/'prior-terminal.json')['sessions']
    for rows in groups.values():
        for r in rows:
            if 'platform_state' not in r:
                item=prior[r['session_id']]
                assert item['task_id']==r['task_id']
                r['platform_state']=item['state']
            assert r['platform_state']=='completed' or r.get('budget_terminal')
    occupancy=[e for e in events if e['event']=='occupancy' and e['at']>='2026-12-03T09:15:55+00:00']
    attempts=[read(p) for b in ('office','automation') for p in (G3/b/'scale/initialization').glob('*/*.json')]
    metrics['shared_scale']=dict(creation=rates(attempts),peak_reserved=max(e['reserved'] for e in occupancy),
        peak_active=max(e['active_fc'] for e in occupancy),first_observation=occupancy[0]['at'],last_observation=occupancy[-1]['at'])
    fields='id run_id session_id task_id sample score reason exact partial step_limit timeout length stop_reason run_ms input_tokens output_tokens outer_retries replay_retries termination_http platform_state budget_terminal rejected_tools'.split()
    for b,rows in groups.items():
        assert len(rows)==len({r['id'] for r in rows})==SIZES[b]
        metrics.setdefault(b,{}).update(evaluated=len(rows),denominator=113 if b=='deepswe' else len(rows),
            points=sum(r['score'] for r in rows),reasons=dict(collections.Counter(r['reason'] for r in rows)),
            platform_run_ms=distribution(r.get('run_ms') for r in rows))
        for r in rows:
            assert r['sample']==1 and r['session_id'] and r['task_id']
            public.append(dict(benchmark=b,status='scored',reconstructed=bool(r.get('reconstruction')),
                               **{k:r[k] for k in fields if k in r}))
        if b=='deepswe':
            for r in read(G2/'scope.json')['skipped']:
                assert r['score'] is None
                public.append(dict(benchmark=b,id=r['id'],status='excluded',score=None))
    assert len(public)==len({(x['benchmark'],x['id']) for x in public})==2309
    assert len({x['session_id'] for x in public if x['status']=='scored'})==2309
    save(OPS/'metrics.json',metrics)
    save(HERE/'results.jsonl',b''.join(json.dumps(r,ensure_ascii=False,separators=(',',':')).encode()+b'\n' for r in public))
