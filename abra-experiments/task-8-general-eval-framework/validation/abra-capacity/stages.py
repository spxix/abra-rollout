"""Record only aggregate session allocation and state, since queued can overlap live FC."""
from measure import *
while True:
    active=False
    for out,rec in receipts():
        if out.name=='pilot' or (out/'terminal.json').exists():continue
        active=True
        s=cli('status',rec['run_id'],'--json')
        p=s.get('progress') or {}
        rows=s.get('result') or p.get('cases') or []
        row=dict(at=now(),run=rec['run_id'],stage=p.get('stage'),states=dict(collections.Counter(v.get('state') for v in rows)),sessions=len({v['sessionId'] for v in rows if v.get('sessionId')}))
        with (out/'stages.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
    if not active:break
    time.sleep(15)
