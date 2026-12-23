"""One writer for Task-29 dispatch grants. Each controller acknowledges its own release."""
from contextlib import ExitStack
from lane import *
from throughput import Probe
import json
from datetime import datetime,timezone

LOG=HERE/'checks/global.jsonl'
LEVELS=[128,192,256]
def split(demand,weights,limit):
    out={b:0 for b in demand}
    for _ in range(max(limit,0)):
        ready=[b for b in out if out[b]<demand[b]]
        if not ready:break
        b=min(ready,key=lambda x:out[x]/weights[x])
        out[b]+=1
    return out

def assign(state,meta,space,cap):
    desire={}
    weights={}
    for b,(spec,s) in meta.items():
        if not s or scheduler.finished(s) or (b/'report.json').exists():continue
        ready=sum(u["waiting"] for u in s["unit_status"].values() if u["state"]=="approved" and not u["blocked"])
        if s['unknown'] or s["quota_paused"] or s["idle_reason"]=='paused':ready=0
        a=s['reserved'].get('answer',0)
        v=s['reserved'].get('verify',0)
        j=s['judge_reserved']
        # Keep every active stage supplied. An idle grant must not pin backlogged peers.
        desire[b]=dict(slots=a+ready,
          verification_slots=(max(v+s['verify_backlog'],min(2,v+1)) if spec["verification_slots"] else 0),
          judge_workers=(max(j+s['judge_backlog'],min(2,j+1)) if spec['judge_workers'] else 0))
        tag=b.name.split('-')[-1]
        weights[b]=dict(slots={'dialogue':18,'gym':10,'feature':9,'smith':9,'office':8}.get(tag,spec['weight']),
                    verification_slots=spec['verification_slots'],judge_workers=spec['judge_workers'])
    goals={k:split({b:v[k] for b,v in desire.items()},{b:v[k] for b,v in weights.items()},space[k]) for k in ('slots','verification_slots','judge_workers')}
    # Only re-assign capacity which was already free BEFORE this transaction.
    # Thus even a crash half-way through the sequence of fsyncs is safe.
    remaining={k:space[k]-n for k,n in allocation.totals(state).items()}
    for b,rec in state.items():
        target=dict(allocation.ZERO)
        old=allocation.charge(rec)
        for k in goals:
            target[k]=min(goals[k].get(b,0),old[k]+max(0,remaining[k]))
        target['sandbox_slots']=min(target['slots']+target['verification_slots'],old['sandbox_slots']+max(0,remaining['sandbox_slots']))
        rec['target']=target
        for k,v in allocation.charge(rec).items():remaining[k]-=v-old[k]

def rebalance(roots,cap):
    with ExitStack() as stack:
        campaigns={r:stack.enter_context(allocation.transaction(r))[0] for r in roots}
        base=allocation.totals(campaigns.pop(root_for(1)))
        state={r/k:rec for r,q in campaigns.items() for k,rec in q.items()}
        meta={b:(grants[b],scheduler.snapshot(b)) for b in state if b in grants}
        space={k:v-base[k] for k,v in dict(LIMIT,slots=cap).items()}
        assign(state,meta,space,cap)
        booked={k:v+base[k] for k,v in allocation.totals(state).items()}
        require(all(v<=LIMIT[k] for k,v in booked.items()))
        return booked

def watch():
    configure()
    probes={}
    comparison=Probe(root_for(2),LEVELS)
    cap=LEVELS[-1]
    if LOG.exists():
        row=json.loads(LOG.read_text().splitlines()[-1])
        cap=row['target']
        comparison.ceiling=row['ceiling']
    sample=0
    while True:
        roots=[p.parent for p in sorted(HERE.glob("t29-b*/runtime.json"))]
        for r in roots:
            if r not in probes:
                if r!=root_for(1):
                    cfg=campaign.experiment(r)['config']
                    require(cfg['limits']==LIMIT and read(r/'runtime.json')['source_commit']==campaign.source_version())
                    grants.update({r/k:v for k,v in cfg['grants'].items()})
                probes[r]=Probe(r,LEVELS)
        booked=rebalance(roots,cap)
        if time.monotonic()>=sample:
            sample=time.monotonic()+20
            per={}
            for r,p in probes.items():
                s=p.counters()
                for f in r.glob('t29-*/status.json'):
                    x=read(f)
                    s.update(scored=x['scored'],archive=x['archive_backlog'],judge_wait=x['judge_backlog'],verify_wait=x['verify_backlog'],unobserved=x['unobserved'])
                    s.update({'platform_'+k:v for k,v in x['states_by_lane'].get('answer',{}).items()})
                per[r.name]=s
            counts=sum(per.values(),Counter())
            target,reason,window=comparison.evaluate(cap,time.monotonic(),counts)
            row=dict(at=abra.now(),slots=cap,target=target,ceiling=comparison.ceiling,booked=booked,reason=reason,window=window,counts=counts,phases=per)
            with LOG.open('a') as f:
                print(json.dumps(row),file=f,flush=True)
                os.fsync(f.fileno())
            if target!=cap or counts['paused'] or counts['unknown'] or window:
                print(row["at"],cap,target,reason,counts['answer'],counts['visible'],counts['answers'],window,flush=True)
            if target!=cap:comparison.start=None
            cap=target
        if (HERE/'checks/2026-12-22-v1-published.json').exists():return
        time.sleep(4)

grants={}
if __name__=='__main__':
    os.umask(0o077)
    try:
        with ledger.locked(PRIVATE/"flow"):
            watch()
    except Exception as e:
        failure(e)
        sys.exit(1)
