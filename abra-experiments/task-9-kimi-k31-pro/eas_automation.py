"""Repeat only the authorized AutomationBench time-budget zeros on EAS."""
from eas_timeout import E
from highspeed import *
from compare import load
from usage import save

P=ROOT/'supplement-eas-automation'
B='automation'
PIN='2d639c5097819c1dbe4733b97860234da383051718bac4a13f45e432c8905152'

def cohort():
    _,scores=load(E)
    group={i:v for i,v in scores.items() if v['benchmark']==B}
    require(len(group)==600 and sum(v['score'] for v in group.values())==373)
    audit=[v for v in read(E/'termination-audit.json')['exceptions'] if v['benchmark']==B]
    require(collections.Counter((v['kind'],v['score']) for v in audit)=={('time_budget',0):54,('time_budget',1):23,('step_budget',1):1})
    ids=sorted(v['id'] for v in audit if v['kind']=='time_budget' and v['score']==0)
    require(len(set(ids))==54 and sha(('\n'.join(ids)+'\n').encode())==PIN)
    for i in ids:
        v=group[i]
        f=PRIVATE/E.name/'answers'/(i+'.json')
        require(v['score']==0 and v['sample']==1 and digest(f)==v['sha256'])
        r=read(f)['archive']['receipt']
        require(r['budget_exhausted'] is True and not r['step_limit_reached'] and r['timeout_sec']==3600 and r['max_steps']==50)
    return {i:group[i] for i in ids}

def setup():
    original=cohort()
    require(read(E/'retirement.json')['readback'])
    P.mkdir(mode=0o700,exist_ok=True)
    private=PRIVATE/P.name
    (private/'sources').mkdir(mode=0o700,parents=True,exist_ok=True)
    service.private_dir(private)
    src=PRIVATE/E.name/'sources'/B
    link=private/'sources'/B
    if not link.exists():link.symlink_to(src,target_is_directory=True)
    require(link.resolve()==src.resolve())
    c=dict(read(E/'config.json'),slots=11)
    freeze(P/'config.json',encoded(c))
    freeze(P/'models.json',(E/'models.json').read_bytes())
    freeze(P/'schedule.json',encoded(dict(order=[B],ids=list(original),validated={B:'Task-9 EAS original full run'})))
    subprocess.run([sys.executable,'-B',ENTRY.parent/'setup/sources.py',P],check=True,capture_output=True)
    a=service.model_config(c['service'],c['model'],specs=P/'models.json')['providers'][c['service']]
    require(not G['Quota'](PRIVATE/'evaluation-quota',c['quota'],a).paused())
    peers,unknown=external_runs(P,c,{},G['cli']('list','--all'))
    require(not unknown and all(r['experiment']=='supplement-infron-hle' for r in peers.values()))
    ck=json.loads(subprocess.check_output([sys.executable,'-B',ENTRY,'check',P],stderr=subprocess.DEVNULL))
    require(ck['selected']==54)
    orig=read(E/'versions'/'c659d8dc8180bda870bb8c5d7995385318988e007b87ca8555018be76fdecb28.json')
    new=read(P/'versions'/(ck['identity']+'.json'))
    require(new['endpoint']==orig['endpoint'] and all(v==orig['files'][k] for k,v in new['files'].items() if k not in ('config.json','schedule.json')))
    freeze(P/'selection.json',encoded(dict(**ck,original=original,ids_sha256=PIN,attempts_per_case=1)))
    save(P/'preflight.json',dict(at=G['now'](),peer_runs=len(peers),quota_paused=False))
    print(ck,flush=True)

def report():
    original=cohort()
    sel=read(P/'selection.json')
    require(original==sel['original'])
    runs,scores=load(P)
    require(scores.keys()<=runs.keys()<=original.keys())
    counts=collections.Counter()
    for i,rid in runs.items():
        rec=read(P/'runs'/rid/'receipt.json')
        require(rec['identity']==sel['identity'])
        new=rec['inputs'][i]
        old=read(E/'runs'/original[i]['run_id']/'receipt.json')['inputs'][i]
        require(new['reference']==old['reference'] and old['template_id']!=new['template_id'])
        require(all(new['files'][k]==v for k,v in old['files'].items() if k!='task_spec.json'))
        a,b=[read(PRIVATE/p.name/'inputs'/i/'task_spec.json') for p in (E,P)]
        require(a==dict(b,template_id=a['template_id']))
        if i not in scores:continue
        s=scores[i]
        f=PRIVATE/P.name/'answers'/(i+'.json')
        require(s['termination_http']==404 and digest(f)==s['sha256'])
        r=read(f)['archive']['receipt']
        require(r['timeout_sec']==3600 and r['max_steps']==50)
        counts['passed']+=s['score']
        counts['budget_zero']+=bool(r['budget_exhausted'] and not s['score'])
        counts['budget_pass']+=bool(r['budget_exhausted'] and s['score'])
        counts['step_zero']+=bool(r['step_limit_reached'] and not s['score'])
    out=dict(at=G['now'](),n=600,original=373,submitted=len(runs),scored=len(scores),counts=counts,
        replaced=373+counts['passed'] if len(scores)==54 else None,repeat=scores)
    save(P/'paired.json',out)
    print({k:v for k,v in out.items() if k!='repeat'})

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['setup-run']:
        setup()
        os.execv(sys.executable,[sys.executable,'-B',str(ENTRY),'run',str(P)])
    else:
        require(sys.argv[1:]==['report'])
        report()
