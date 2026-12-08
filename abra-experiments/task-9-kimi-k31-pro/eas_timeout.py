"""Independent, paired low-concurrency DeepSWE follow-up. Keep the original scores."""
from highspeed import ROOT,OUT,HS,PRIVATE,G,ENTRY,service,external_runs,read,digest,require,freeze,encoded,sha
from usage import collect,save
from statistics import median
from collections import Counter
import json,os,sys,subprocess

E=ROOT/'task9-eas'
P=ROOT/'supplement-eas-timeout'

def metric(p,i):
    s=read(p/'scores'/(i+'.json'))
    f=PRIVATE/p.name/'answers'/(i+'.json')
    require(digest(f)==s['sha256'] and s['sample']==1 and s['termination_http']==404)
    r=read(f)['archive']['receipt']
    u=read(p/'runs'/s['run_id']/'usage.json')[i]
    require(u['session']==s['session_id'] and u['task']==s['task_id'])
    require((r.get('max_steps'),r['timeout_sec'])==((500,10800) if s['benchmark']=='deepswe' else (None,3600)))
    return dict(benchmark=s["benchmark"],exact=s.get("exact"),run=s['run_id'],session=s['session_id'],task=s['task_id'],sample=1,archive=s['sha256'],
        score=s['score'],reason=s['reason'],stop=s['stop'],budget=r['budget_exhausted'],steps=r['steps'],
        model_min=u['model_ms']/60000,run_min=u['run_ms']/60000,outputs=u['outputs'],
        effective_tps=u['outputs']*1000/u['model_ms'])

def cohort():
    rows={f.stem:metric(E,f.stem) for f in (E/'scores').glob('*.json') if read(f)['benchmark']=='deepswe'}
    require(len(rows)==113 and sum(x['score'] for x in rows.values())==77)
    ids=sorted(i for i,v in rows.items() if v['budget'] is True)
    require(Counter(rows[i]['stop'] for i in ids)=={'aborted':10,'error':1})
    require(all(rows[i]['reason']=='empty_patch' and rows[i]['steps']<500 for i in ids))
    office={f.stem:metric(E,f.stem) for f in (E/'scores').glob('*.json') if read(f)['benchmark']=='office'}
    require(len(office)==133 and sum(x['score'] for x in office.values())==93 and sum(x['exact'] for x in office.values())==82)
    more=sorted(i for i,v in office.items() if v['reason']=='budget_timeout')
    require(len(more)==9 and all(office[i]['budget'] and not office[i]['score'] and not office[i]['exact'] for i in more))
    rows.update(office)
    ids.extend(more)
    return {i:dict(original=rows[i],infron=metric(OUT,i)) for i in ids}

def stats(rows):
    return dict(n=len(rows),passed=sum(v['score'] for v in rows),budget=sum(v['budget'] for v in rows),
        medians={k:round(median(v[k] for v in rows),3) for k in ('steps','model_min','run_min','outputs','effective_tps')})

def setup():
    pairs=cohort()
    for b in ('deepswe','office'):
        for k in ('original','infron'):print(b,k,stats([x[k] for x in pairs.values() if x[k]['benchmark']==b]))
    require(read(E/'retirement.json')['readback'])
    P.mkdir(mode=0o700,exist_ok=True)
    private=PRIVATE/P.name
    (private/'sources').mkdir(mode=0o700,parents=True,exist_ok=True)
    service.private_dir(private)
    service.private_dir(private/'sources')
    for name in ('deep','office'):
        src=PRIVATE/E.name/'sources'/name
        link=private/'sources'/name
        if not link.exists():link.symlink_to(src,target_is_directory=True)
        require(link.resolve()==src.resolve())
    c=dict(read(E/'config.json'),slots=11)
    freeze(P/'config.json',encoded(c))
    freeze(P/'models.json',(E/'models.json').read_bytes())
    freeze(P/'schedule.json',encoded(dict(order=['deepswe','office'],ids=list(pairs),validated=dict.fromkeys(['deepswe','office'],'Task-9 EAS original full run'))))
    subprocess.run([sys.executable,'-B',ENTRY.parent/'setup/sources.py',P],check=True,capture_output=True)
    a=service.model_config(c['service'],c['model'],specs=P/'models.json')['providers'][c['service']]
    require(not G['Quota'](PRIVATE/'evaluation-quota',c['quota'],a).paused())
    peers,unknown=external_runs(P,c,{},G['cli']('list','--all'))
    require(not unknown and all(v['experiment']==HS.name for v in peers.values()))
    check=json.loads(subprocess.check_output([sys.executable,'-B',ENTRY,'check',P],stderr=subprocess.DEVNULL))
    require(check['selected']==20)
    orig=read(E/'versions'/'c659d8dc8180bda870bb8c5d7995385318988e007b87ca8555018be76fdecb28.json')
    new=read(P/'versions'/(check['identity']+'.json'))
    require(new['endpoint']==orig['endpoint'])
    require(all(v==orig['files'][k] for k,v in new['files'].items() if k not in ('config.json','schedule.json')))
    freeze(P/'selection.json',encoded(dict(**check,pairs=pairs,ids_sha256=sha(encoded(list(pairs))),attempts_per_case=1)))
    save(P/'preflight.json',dict(at=G['now'](),peer_runs=len(peers),peer_slots=sum(len(r['ids']) for r in peers.values()),quota_paused=False))
    print(check,sha(encoded(list(pairs))))

def report():
    pairs=cohort()
    require(pairs==read(P/'selection.json')['pairs'])
    collect(P)
    seen=set()
    for f in P.glob('runs/*/receipt.json'):
        r=read(f)
        require(r['identity']==read(P/'selection.json')['identity'] and r['run_id']==f.parent.name)
        for i in r['ids']:
            require(i in pairs and i not in seen)
            seen.add(i)
            old=read(E/'runs'/pairs[i]['original']['run']/'receipt.json')['inputs'][i]
            new=r['inputs'][i]
            require(old['template_id']!=new['template_id'])
            require(old['reference']==new['reference'])
            require(old['files']['instruction.md']==new['files']['instruction.md'])
            a,b=[read(PRIVATE/p.name/'inputs'/i/'task_spec.json') for p in (E,P)]
            require(a==dict(b,template_id=a['template_id']))
            if (P/'scores'/(i+'.json')).exists() and (f.parent/'usage.json').exists():
                pairs[i]['repeat']=metric(P,i)
    result=dict(at=G['now'](),pairs=pairs,submitted=len(seen),groups={})
    for b,n,base in [('deepswe',113,77),('office',133,93)]:
        group=[v for v in pairs.values() if v['original']['benchmark']==b]
        rows=[v['repeat'] for v in group if 'repeat' in v]
        result['groups'][b]=dict(scored=len(rows),original=base,n=n,
            replaced=base+sum(v['score'] for v in rows) if len(rows)==len(group) else None,
            office_exact=82+sum(v['exact'] for v in rows) if b=='office' and len(rows)==len(group) else None,
            statistics={k:stats([v[k] for v in group if k in v]) for k in ('original','infron','repeat') if any(k in v for v in group)})
    save(P/'paired.json',result)
    print({k:v for k,v in result.items() if k!='pairs'})

if __name__=='__main__':
    os.umask(0o077)
    {'setup':setup,'report':report}[sys.argv[1]]()
