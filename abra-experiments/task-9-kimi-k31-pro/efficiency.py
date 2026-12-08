"""Recompute capacity and usage from local metadata. No requests or cloud writes."""
from collections import Counter,defaultdict
from datetime import datetime
import json
import os
from statistics import median
from usage import ROOT,read,save,distribution
from attempts import authorization,ledger,second

PRIVATE=ROOT.parents[1]/".private"


def ts(s):
    return datetime.fromisoformat(s).timestamp()


def events(p):
    return sorted((json.loads(l) for l in (p/'events.jsonl').read_bytes().splitlines() if l),key=lambda e:e['time'])


def capacity(log,start,end,ceiling=128):
    snaps=[ts(e['time']) for e in log if e['kind']=='snapshot']
    stale=3*median(b-a for a,b in zip(snaps,snaps[1:]))
    sums=Counter()
    s=act=None
    for e,n in zip(log,log[1:]):
        t=ts(e['time'])
        if e['kind']=='snapshot':
            s=e
            used=e['reserved']
            cap=e.get('admission_limit',ceiling)
        elif e['kind']=='reserve' and s:
            used+=e['count']
        elif e['kind']=='activity':act=e
        elif e['kind']=='activity_unknown':act=None
        a,b=max(start,t),min(end,ts(n['time']))
        if b<=a:continue
        valid=min(b,ts(s['time'])+stale) if s else a
        dt=max(0,valid-a)
        sums['missing_s']+=b-a-dt
        if not dt:continue
        sums['observed_s']+=dt
        free=max(0,cap-used)
        eligible=min(free,max(0,s['eligible']-(used-s['reserved'])))
        pending=sum(v['pending'] for v in s['benchmarks'].values())
        reason=s.get('blocked_by') or ('paused' if s.get('paused') else 'tail' if not pending else 'readiness')
        automation=s['benchmarks'].get('automation',{}).get('pending',0)
        if automation==pending==600 and s['submitted']==1709 and not eligible:
            reason='automation_deferred'
        elif reason=='quota' and (t<ts('2026-12-04T20:00:00+00:00') or
                ceiling==32 and s['submitted']==59 and s['scored']<=5):
            reason='operator_429_backoff'
        for k,v in [('reserved',used),('above_ceiling',max(0,used-ceiling)),('admission',cap),('draining_above_cap',max(0,used-cap)),
                    ('withheld',max(0,ceiling-max(used,cap))),('free',free),('eligible_idle',eligible),
                    (reason+'_idle',free-eligible),('queued',s['queued']),('running',s['running'])]:
            sums[k+'_slot_s']+=dt*v
        trace=max(0,min(valid,ts(act['time'])+120)-a) if act else 0
        sums['trace_s']+=trace
        if trace:
            for k in ('pending_response','missing_trace'):sums[k+'_slot_s']+=trace*act[k]
    if abs(sums['reserved_slot_s']+sums['free_slot_s']+sums['withheld_slot_s']-sums['above_ceiling_slot_s']-ceiling*sums['observed_s'])>.01:
        raise ValueError('capacity mismatch')
    if abs(sums['missing_s']+sums['observed_s']-(end-start))>.01:
        raise ValueError('time coverage mismatch')
    return dict(stale_s=stale,ceiling=ceiling,**sums)


def tool_windows():
    sessions=[v for v in read(ROOT/'task9-infron/transport.json').values()
              if v['benchmark'] in ('deepswe','office')]
    events=[e for v in sessions for e in v['events']]
    first=min(t for t,k,_,_ in events if k=='rate')
    before=[]
    prompts=defaultdict(list)
    for v in sessions:
        history=sorted(v['events'])
        rates=[t for t,k,_,_ in history if k=='rate']
        if rates:before.append(sum(t<rates[0] and k=='usage' for t,k,_,_ in history))
        if v['benchmark']=='deepswe':
            inputs=[i for _,k,i,_ in history if k=='usage']
            for n in (1,10,30,50):
                if len(inputs)>=n:prompts[n].append(inputs[n-1])
    windows=[]
    for start in (first-300,first,ts('2026-12-05T05:00:00+08:00')):
        batch=[e for e in events if start<=e[0]<start+300]
        windows.append(dict(start=start,seconds=300,counts=Counter(e[1] for e in batch),
                            input_tpm=sum(e[2] for e in batch)/5,output_tpm=sum(e[3] for e in batch)/5))
    return dict(first_rate=first,affected=len(before),no_prior_usage=before.count(0),
                prior_usage_median=median(before),windows=windows,
                deep_prompt={k:dict(n=len(v),median=median(v)) for k,v in prompts.items()})


def costs(rows,priced):
    valid=[r for r in rows if r['inputs'] is not None and r['outputs'] is not None]
    i=sum(r['inputs'] for r in valid)
    o=sum(r['outputs'] for r in valid)
    return dict(attempts=len(rows),paired_usage=len(valid),inputs=i,outputs=o,
                all_cache_read_usd=round((.2*i+10*o)/1e6,2) if priced else None,
                no_cache_usd=round((2*i+10*o)/1e6,2) if priced else None)


def judge(p):
    directory=PRIVATE/p.name/'judge'
    files=list(directory.glob('*/*.request'))
    totals=Counter()
    for f in files:
        result=f.with_suffix('.json')
        if not result.exists():
            totals['unconfirmed']+=1
            continue
        r=read(result)
        u=r.get('usage') or {}
        totals[str(r.get('finish',r.get('http','unknown')))]+=1
        for k in ('prompt_tokens','completion_tokens'):
            if u.get(k) is not None:
                totals[k]+=u[k]
                totals[k+'_covered']+=1
    return dict(requests=len(files),cases=len({f.parent for f in files}),**totals)


def collect(p,log,window,overlap):
    priced=p.name=='task9-infron'
    auth=authorization() if priced else {}
    current=ledger()[2] if priced else {}
    extra=second() if priced else {}
    groups=defaultdict(list)
    counted=defaultdict(list)
    missing=0
    for f in p.glob('runs/*/receipt.json'):
        path=f.parent/'usage.json'
        if not path.exists():
            missing+=1
            continue
        for i,r in read(path).items():
            retry=i in auth and auth[i]['run']!=f.parent.name
            if retry and current.get(i)!=f.parent.name and extra.get(i,{}).get('run')!=f.parent.name:raise ValueError('replacement')
            if not priced or current.get(i)==f.parent.name:
                counted[r['benchmark']].append(r)
            for k in ('all',r['benchmark'],'replacement' if retry else 'first'):
                groups[k].append(r)
    delays=defaultdict(list)
    for root in (p,p/'first-pass',p/'second-pass'):
        for path in root.glob('scores/*.json'):
            r=read(path)
            archive=PRIVATE/p.name/root.relative_to(p)/'answers'/path.name
            if r.get('graded') and archive.exists():
                dt=ts(r['graded'])-archive.stat().st_mtime
                delays[r['benchmark']].append(dt)
    def counts(w):
        return Counter(e['kind'] for e in log if w[0]<=ts(e['time'])<=w[1] and e['kind'] in ('graded','accepted','incident','resolved'))
    return dict(window=window,overlap=overlap,full=capacity(log,*window),shared=capacity(log,*overlap),
                events=counts(window),shared_events=counts(overlap),missing_or_active_runs=missing,
                selected={b:dict(n=len(rows),**{key:distribution([r[key] for r in rows])
                          for key in ('queue_ms','run_ms','model_ms','inputs','outputs')}) for b,rows in counted.items()},
                usage={k:costs(v,priced) for k,v in groups.items()},judge=judge(p),
                archive_mtime_to_grade_s={k:distribution(v) for k,v in delays.items()})


if __name__=='__main__':
    os.umask(0o077)
    logs={p:events(p) for p in ROOT.glob('task9-*')}
    windows={p:(next(ts(e['time']) for e in log if e['kind']=='reserve'),
                max(ts(e['time']) for e in log if e['kind']=='snapshot')) for p,log in logs.items()}
    overlap=(max(w[0] for w in windows.values()),min(w[1] for w in windows.values()))
    result={p.name:collect(p,log,windows[p],overlap) for p,log in logs.items()}
    result['task9-infron']['tool_windows']=tool_windows()
    for name,limit,target in [('k31-highspeed',32,161),('infron-hle',128,118),
                              ('infron-paired',128,161),('eas-automation',11,54)]:
        p=ROOT/('supplement-'+name)
        log=events(p)
        snapshots=[e for e in log if e['kind']=='snapshot']
        end=next((e for e in snapshots if e['scored']==target and not e['reserved']),snapshots[-1])
        window=(next(ts(e['time']) for e in log if e['kind']=='reserve'),ts(end['time']))
        save(p/'efficiency.json',dict(window=window,full=capacity(log,*window,ceiling=limit),judge=judge(p)))
    save(ROOT/'efficiency.json',result)
    for name,x in result.items():print(name,x['usage']['all'],x['judge'],x['missing_or_active_runs'])
