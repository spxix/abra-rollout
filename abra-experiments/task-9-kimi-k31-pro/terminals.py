"""Cross-check platform termination against archived assistant and sandbox states for every attempt."""
from collections import Counter
from datetime import datetime,timezone
import os
from attempts import ROOT,OUT,authorization,second,ledger,read,digest,require
from usage import save

PRIVATE=ROOT.parents[1]/'.private'


def audit(p):
    auth=authorization() if p==OUT else {}
    extra=second() if p==OUT else {}
    if p==OUT:ledger()
    end=p/'budget-stop/terminal.json'
    canceled=read(end)['canceled'] if end.exists() else {}
    counts=Counter()
    exceptional=[]
    totals=Counter()
    seen=set()
    for f in p.glob('runs/*/receipt.json'):
        r=read(f)
        rid=r['run_id']
        obs=f.parent/'observed.json'
        rows={x['id']:x for x in read(obs)['cases']} if obs.exists() else {}
        require(rows.keys()<=set(r['ids']))
        for i in r['ids']:
            folder='first-pass' if auth.get(i,{}).get('run')==rid else 'second-pass' if extra.get(i,{}).get('run')==rid else '.'
            require((folder,i) not in seen)
            seen.add((folder,i))
            b=r['benchmark']
            v=rows.get(i,{})
            state=v.get('state','unobserved')
            totals[state]+=1
            if state not in ('completed','failed','canceled'):continue
            path=p/folder/'scores'/(i+'.json')
            evidence=dict(id=i,sample=1,benchmark=b,run=rid,session=v.get('sessionId'),task=v.get('taskId'),state=state,folder=folder)
            if not path.exists():
                infra=p/'infrastructure'/i/(rid+'.json')
                if i in canceled and canceled[i]['run']==rid:
                    require(state=='canceled' and canceled[i]['session']==v.get('sessionId'))
                    kind='user_budget_cancel'
                elif infra.exists() and read(infra)['session']==v.get('sessionId'):
                    kind='superseded_infrastructure'
                else:kind='awaiting_evidence'
                counts[(b,kind)]+=1
                exceptional.append(dict(**evidence,kind=kind))
                continue
            score=read(path)
            require(score['run_id']==rid and score['session_id']==v['sessionId'] and score['task_id']==v['taskId'])
            require(score['platform_state']==state and score['sample']==v['sample']==1)
            raw=PRIVATE/p.name/folder/'answers'/path.name
            require(digest(raw)==score['sha256'])
            record=read(raw)
            require(all(score[k]==val for k,val in record['identity'].items()))
            arc=record['archive']
            receipt=arc.get('receipt',{})
            stop=arc['stop']
            require(stop==score['stop'])
            if b in ('office','deepswe','automation'):
                require(receipt['sandbox_id']==score['sandbox_id'] and score['termination_http']==404)
            if arc['length']:kind='length'
            elif arc.get('filtered'):kind='content_filter'
            elif receipt.get('budget_exhausted') or arc.get('budget_timeout'):kind='time_budget'
            elif receipt.get('step_limit_reached'):kind='step_budget'
            elif state!='completed' or stop not in ('stop','end_turn') or receipt.get('stop_reason','stop') not in ('stop','end_turn'):
                kind='superseded_interruption' if folder!='.' else 'review_termination'
            elif score['reason']=='empty':kind='empty_stop'
            elif score['reason']=='judge_failed':kind='judge_failed'
            else:kind='completed'
            counts[(b,kind)]+=1
            if kind!='completed':
                exceptional.append(dict(**evidence,kind=kind,assistant=stop,sandbox=receipt.get('stop_reason'),
                    reason=score['reason'],score=score['score'],archive=score['sha256']))
    result=dict(at=datetime.now(timezone.utc).isoformat(),attempts=len(seen),states=totals,
                groups={b:{k:n for (bb,k),n in counts.items() if b==bb} for b,_ in counts},exceptions=exceptional)
    save(p/'termination-audit.json',result)
    print(p.name,totals,Counter(v['kind'] for v in exceptional))


if __name__=='__main__':
    os.umask(0o077)
    for p in sorted(ROOT.glob('task9-*')):audit(p)
