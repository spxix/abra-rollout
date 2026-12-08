"""Refresh only Task-5 live identities without acquiring the long-running evaluation lock."""
import json
import os
import tempfile
from probe import HERE,ROOT,active_runs,account,now,read,save
from deep import AB,FORMAL,RELEASE,G2,locked,retained,tags
from templates import ACR,inventory,live_sandboxes,PROTECTED


def evaluation_state(task):
    from collections import Counter
    from recovery import records
    def ref(path):return str(path.relative_to(ROOT))
    receipts=[]
    for root in (FORMAL,AB,HERE/'g3'):
        for path in root.rglob('receipt.json'):
            row=read(path)
            if row.get('run_id'):receipts.append((row['prepared_at'],row['run_id'],path))
    for _,rid,_ in sorted(receipts):
        if rid not in task['run_ids']:task['run_ids'].append(rid)
    if receipts:
        _,rid,path=max(receipts)
        task.update(latest_run_id=rid,latest_receipt=ref(path))
    if (RELEASE/'verified.json').exists():
        runtime=read(RELEASE/'verified.json')
        task.update(image_digest=runtime['image'].split('@')[-1],ci_stage='verified',
                    runtime_evidence=ref(RELEASE/'verified.json'))
    task['scheduling']['abra_controls']={name:ref(AB/name/'summary.json') for name in ('canary','A','B')
                                        if (AB/name/'summary.json').exists()}
    if (AB/'policy.json').exists():task['scheduling']['creation_policy']=ref(AB/'policy.json')
    attempts=Counter()
    scored=1463
    for owner in (FORMAL,HERE/'g3/office',HERE/'g3/automation'):
        for phase in ('pilot','scale'):
            batch=owner/phase
            for record in records(batch):
                attempts.update((owner.name,cid) for cid in record['case_ids'])
            if (batch/'verified.json').exists():scored+=read(batch/'verified.json')['count']
    retries=sum(attempts.values())-len(attempts)
    task.update(formal_cases_submitted=1463+len(attempts),formal_cases_scored=scored,
                remaining_unscored=2309-scored,remaining_in_scope=2309-scored,
                formal_infra_retries_used=retries,infra_retries_used=retries,
                formal_retry_cases=sum(n>1 for n in attempts.values()),
                formal_max_retries_used_per_case=max(attempts.values(),default=1)-1)


def refresh():
    account()
    path=ROOT/'abra-ops/state.json'
    runs=active_runs()
    live=inventory()
    sandboxes=list(live_sandboxes())
    acr=ACR()
    counts={}
    repos={}
    for name in ('swe-bench-pro-v2','deep-swe-v1.1','officeqa-pro-v1','automation-bench-v1.0.6'):
        obj=acr.call('get_repository',repo_namespace_name='spx-sandbox',repo_name=name)
        if obj.code=='REPO_NOT_EXIST':
            counts[name]=0
            continue
        assert obj.code=='success' and obj.repo_type=='PRIVATE' and obj.tag_immutability
        repos[name]=tags(acr,obj.repo_id)
        counts[name]=len(repos[name])
    originals=retained()
    current=repos['deep-swe-v1.1']
    assert all(current[k]==originals[k] for k in current.keys()&originals.keys())
    observed=now()
    folders=[G2/'pilot',G2/'scale',G2/'formal/pilot',G2/'formal/scale',HERE/'g3/office',HERE/'g3/automation']
    ledgers=[]
    temp=[]
    for folder in folders:
        ledger=folder/'templates.json'
        if not ledger.exists():continue
        m=read(ledger)
        if m['status'] in ('retired','transferred'):continue
        ledgers.append(str(ledger.relative_to(ROOT)))
        for row in m['items']:
            for key in ('tag','fc_build_tag'):
                if row.get(key) in repos[m['repo'].split('/')[-1]]:temp.append(row[key])
    evidence=G2/'live.json' if not (G2/'gate.json').exists() else HERE/'g3/live.json'
    save(evidence,dict(observed_at=observed,active_runs=runs,templates=live,sandboxes=sandboxes,
                       acr= repos,ledgers=ledgers))
    with locked('state',wait=True):
        s=read(path)
        task=s['tasks'][HERE.name]
        evaluation_state(task)
        from probe import abra_json
        task['latest_run_status']=abra_json('status',task['latest_run_id'],'--json')['status']
        task.update(observed_at=observed,run_observed_at=observed,in_flight_run_ids=runs,
                    g2_retained_verified=len(current.keys()&originals.keys()),live_evidence=str(evidence.relative_to(ROOT)))
        snapshot=s['cloud_resources_snapshot']
        snapshot.update(observed_at=observed,is_historical_snapshot=False,fc_active_sandbox_ids=sandboxes,
                        fc_ephemeral_templates_pending_cleanup=sorted(set(live)-PROTECTED),
                        acr_ephemeral_tags_pending_cleanup=temp,acr_tag_counts=counts,
                        sandbox_observed_at=observed,acr_observed_at=observed,evidence=str(evidence.relative_to(ROOT)),
                        active_ledgers=ledgers)
        s.update(updated_at=now(),active_runs=runs)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            f.write((json.dumps(s,ensure_ascii=False,indent=2)+'\n').encode())
            os.fchmod(f.fileno(),0o644)
        os.replace(f.name,path)
    print(observed,'runs',len(runs),'sandboxes',len(sandboxes),'templates',len(live),'tags',counts,flush=True)


if __name__=='__main__':
    try:refresh()
    except Exception as e:raise SystemExit(type(e).__name__) from None

