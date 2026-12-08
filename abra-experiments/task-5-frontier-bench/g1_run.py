"""Resume the G1 pilot and six sequential batches under their recorded identities."""
import collections
import fcntl
import os
import time
from g1 import BATCHES, G1, HERE, PRIVATE, ROOT, abra_json, active_runs, now, read, save, submit
from g1_collect import collect


def update(label, rec, state):
    file=ROOT/'abra-ops/state.json';ops=read(file);task=ops['tasks'][HERE.name]
    receipts=[read(p) for p in G1.glob('*/receipt.json')]
    scores=[v for p in G1.glob('*/results.json') for v in read(p)]
    task.update(latest_run_id=rec['run_id'],latest_run_status=state,latest_receipt=str((G1/label/'receipt.json').relative_to(ROOT)),
                formal_cases_submitted=len({cid for r in receipts for cid in r['case_ids']}),
                formal_cases_scored=len({v['id'] for v in scores}),g1_stage=label,run_observed_at=now())
    task['run_ids']=list(dict.fromkeys([*task['run_ids'],rec['run_id']]))
    ops.update(updated_at=now(),active_runs=active_runs());task['in_flight_run_ids']=ops['active_runs']
    save(file,ops)


def run():
    for label in BATCHES:
        folder=G1/label
        if (folder/'verified.json').exists():continue
        with open(PRIVATE/'run.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            rid=submit(label)
            r=read(folder/'receipt.json');assert rid==r['run_id']
            update(label,r,abra_json('status',rid,'--json')['status'])
        print(now(),label,rid,flush=True)
        prev=None
        while True:
            try:s=abra_json('status',rid,'--json')
            except RuntimeError:
                time.sleep(30);continue
            states=dict(collections.Counter(x['state'] for x in s['progress']['cases']))
            view=(s['status'],states)
            if view!=prev:print(now(),label,view,flush=True);prev=view
            if s['status'] in ('COMPLETED','FAILED','TIMED_OUT','TERMINATED','CANCELED','CANCELLED'):break
            time.sleep(25)
        with open(PRIVATE/'run.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            collect(label)
            update(label,r,s['status'])


if __name__=='__main__':
    os.umask(0o077)
    run()
