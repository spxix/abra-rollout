"""Verify probe receipts and release only this synthetic batch."""
from cloud import api,retire
import collections,concurrent.futures,fcntl,json,math,statistics,urllib.error,urllib.request
from pathlib import Path
d=Path(__file__).resolve().parent
lock=(d/'lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
read=retire.read
ledger=read(next(d.glob('deep/*/templates.json')))
item,=ledger['items'].values()
key=api.fc_options()['api_key']
def check(sid):
    try:
        api.fc('GET','/sandboxes/'+sid)
        return sid,200
    except RuntimeError as e:
        if str(e)!='FC GET HTTP 404':raise
        return sid,404
allids=set();events=[];rows=[];counts={}
for receipt in d.glob('*/runs/*/receipt.json'):
    folder=receipt.parents[2];label=folder.name
    data=read(folder/'verified.json');term=read(folder/'terminal.json')
    assert data['run']==read(receipt)['run_id']==term['run']
    assert term['status'] in ('COMPLETED','FAILED','CANCELED','CANCELLED','TIMED_OUT','TERMINATED')
    assert len(data['rows'])==len(read(receipt)['ids'])
    counts[label]=data['success']
    for x in data['rows']:
        sid=x.get('sandbox_id')
        if sid:
            assert sid not in allids
            allids.add(sid)
        if label=='pilot':continue
        rows.append(x)
        if x['ok']:
            events.extend([(x['ready'],1,label),(x['kill_started_ms'],-1,label)])
active=collections.Counter();peak=0;duration=0;last=0;atpeak={}
for t,delta,label in sorted(events):
    if sum(active.values())==256:duration+=t-last
    active[label]+=delta;last=t
    if sum(active.values())>peak:peak=sum(active.values());atpeak=dict(active)
obs=[json.loads(l) for l in (d/'occupancy.jsonl').read_text().splitlines()] if (d/'occupancy.jsonl').exists() else []
seen=set().union(*(x['live'] for x in obs))
assert seen<=allids
with concurrent.futures.ThreadPoolExecutor(16) as pool:codes=dict(pool.map(check,sorted(allids)))
assert not set(codes.values())-{404} and item['template_id'] not in api.live_sandboxes().values()
api_summary=dict(at=api.now(),success=counts,peak_initialized=peak,split=atpeak,full_overlap_ms=duration,peak_inventory=max([len(x['live']) for x in obs] or [0]),attempts=dict(collections.Counter(str(x.get('http')) for x in rows)),failures=dict(collections.Counter(str(x.get('failure')) for x in rows if not x['ok'])),terminated_404=len(codes))
print(api_summary,flush=True)
retire.save(d/'readback.json',codes);retire.save(d/'summary.json',api_summary)
# Synthetic runs have no benchmark scores. Verify the entire probe cohort and
# its released instances before using the normal batch ownership/deletion path.
def probe_references(out):
    import subprocess
    from cloud import verify
    assert out==d and counts==dict(pilot=1,eas=128,infron=128) and len(allids)==257
    path,=d.rglob('templates.json')
    assert path.parent.name=='abs-stepped-slices'
    assert ledger['repo']=='spx-sandbox/deep-swe-v1.1'
    assert ledger['originals']=={path.parent.name:verify.LOCK[path.parent.name]['image']}
    runs=json.loads(subprocess.check_output(['abra','list','--all'],stderr=subprocess.DEVNULL))
    assert all(x['status'] in ('COMPLETED','FAILED','TERMINATED','TIMED_OUT','CANCELED','CANCELLED') for x in runs)
    for label,n in counts.items():
        pins=read(d/label/'pins.json')
        assert pins['template']==item['template_id'] and pins['build']==item['build_id']
        term=read(d/label/'terminal.json')
        assert term['run'] in {x['runId'] for x in runs if x['status']=='COMPLETED'}
        assert len(term['rows'])==n and all(v['state']=='completed' and not v['model'] and not v['tools'] for v in term['rows'])
        assert all(x['ok'] and x['sandbox_id'] in allids and x['template_id']==item['template_id'] for x in read(d/label/'verified.json')['rows'])
    return {path:ledger}
from unittest.mock import patch
with patch.object(retire,'references',probe_references):
    retire.retire(d)
