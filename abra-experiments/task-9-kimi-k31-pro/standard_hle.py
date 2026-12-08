"""Continue the unsubmitted HLE cohort on ordinary Infron without overlapping HighSpeed."""
import os,sys,subprocess,json
from highspeed import *
from highspeed_ops import validate_plan,exclusions
from usage import save

STD=ROOT/'supplement-infron-hle'

def boundary():
    s=read(HS/'status.json')
    require(read(HS/'admission.json')['slots']==s['admission_limit']==0)
    assigned=validate_plan()
    timing,expected=selected()
    ids=[i for i in read(HS/'schedule.json')['ids'] if i not in assigned]
    require(len(ids)+len(assigned)==279 and len(ids)==len(set(ids)) and all(timing[i]['benchmark']=='hle_diamond' for i in ids))
    return assigned,ids,expected

def setup():
    assigned,ids,expected=boundary()
    require(ids and not (OUT/'resume-automation.json').exists())
    STD.mkdir(mode=0o700,exist_ok=True)
    private=PRIVATE/STD.name
    private.mkdir(mode=0o700,exist_ok=True)
    service.private_dir(private)
    link=private/'sources'
    if not link.exists():link.symlink_to(PRIVATE/OUT.name/'sources',target_is_directory=True)
    require(link.resolve()==(PRIVATE/OUT.name/'sources').resolve())
    rows=knowledge.prepare(private,'hle_diamond')
    require(all(rows[i]==expected[i] for i in ids))
    c=dict(read(OUT/'config.json'),slots=128)
    models=read(OUT/'models.json')
    (entry,)=[m for m in models['providers'][c['service']]['models'] if m['id']==c['model']]
    require(entry['id']=='moonshotai/kimi-k3.1-pro' and entry['maxTokens']==262144 and entry['thinkingLevelMap']['max']=='xhigh')
    require(entry['extra_body']['provider']==dict(service_tier='standard',only=['moonshotai'],allow_fallbacks=False))
    entry['maxTokens']=131072
    j=read(OUT/'schedule.json')['judge']
    freeze(STD/'config.json',encoded(c))
    freeze(STD/'models.json',encoded(models))
    freeze(STD/'schedule.json',encoded(dict(order=['hle_diamond'],ids=ids,judge=j,validated=dict(hle_diamond='Task-9 ordinary HLE and 131072 protocol'))))
    for v in (c,j):
        provider=service.model_config(v['service'],v['model'],specs=STD/'models.json')['providers'][v['service']]
        require(not G['Quota'](PRIVATE/'evaluation-quota',v['quota'],provider).paused())
    peers,unknown=external_runs(STD,c,{},G['cli']('list','--all'))
    require(not unknown and all(r['experiment']==HS.name for r in peers.values()))
    ck=json.loads(subprocess.check_output([sys.executable,'-B',ENTRY,'check',STD],stderr=subprocess.DEVNULL))
    require(ck['selected']==len(ids) and boundary()[0]==assigned)
    orig=read(OUT/'versions'/'8e11ac64b41f9e80c27fa66b00434b4411de2d6449df5cdf67c3356b5960a62c.json')
    new=read(STD/'versions'/(ck['identity']+'.json'))
    require(new['endpoint']==orig['endpoint'] and all(v==orig['files'][k] for k,v in new['files'].items() if k not in ('config.json','schedule.json','models.json')))
    freeze(STD/'selection.json',encoded(dict(**ck,highspeed=assigned,highspeed_sha256=sha(encoded(assigned)),ids_sha256=sha(encoded(ids)),original=digest(HS/'selection.json'),attempts_per_case=1)))
    freeze(STD/'admission.json',encoded(dict(slots=128)))
    save(STD/'preflight.json',dict(at=G['now'](),peer_runs=len(peers),quota_paused=False,highspeed=len(assigned),ordinary=len(ids)))
    print(ck,len(assigned),sha(encoded(ids)),flush=True)

def capacity():
    n=read(STD/'admission.json')['slots']
    require(n in (128,64,32,16,8,5,1,0) and read(HS/'admission.json')['slots']==0)
    return n

def run():
    selection=read(STD/'selection.json')
    assigned,ids,_=boundary()
    require(selection['highspeed']==assigned and ids==read(STD/'schedule.json')['ids'])
    pin=selection['identity']
    version=STD/'versions'/(pin+'.json')
    require(digest(version)==pin and digest(ENTRY)==read(version)['files']['evaluate'])
    src=ENTRY.read_text()
    for old,new in [('            jobs = {}','            check(version==pin,"identity")\n            jobs = {}'),
                    ('free = max(0, c["slots"] - len(busy))','admission_limit=capacity()\n    free=max(0,admission_limit-len(busy))'),
                    ('        reserved=len(busy),','        admission_limit=admission_limit,\n        reserved=len(busy),')]:
        require(src.count(old)==1)
        src=src.replace(old,new)
    sys.argv=[str(ENTRY),'run',str(STD)]
    exec(compile(src,str(ENTRY),'exec'),dict(__name__='__main__',__file__=str(ENTRY),pin=pin,capacity=capacity))

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['setup-run']:setup()
    else:require(sys.argv[1:]==['run'])
    run()
