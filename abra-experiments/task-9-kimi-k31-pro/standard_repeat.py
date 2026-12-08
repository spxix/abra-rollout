"""Paired ordinary run for the complete HighSpeed allocation, sharing 128 slots."""
import types
import standard_hle as prior
from standard_hle import *

PAIR=ROOT/'supplement-infron-paired'
PIN='74ff11f6df8af4affd46a900010c69b0eb35b99a3fcc80a145c9eaac6daf949a'

def cohort():
    high,other,expected=boundary()
    ids=[i for i in read(HS/'schedule.json')['ids'] if i in high]
    require(high.keys()=={f.stem for f in HS.glob('scores/*.json')})
    require(sha(('\n'.join(sorted(ids))+'\n').encode())==PIN)
    require(collections.Counter(expected[i]['benchmark'] for i in ids)==dict(arxivmath=64,apex=9,hle_diamond=88))
    require(other==read(STD/'schedule.json')['ids'] and not high.keys() & set(other))
    require(set(ids+other)==expected.keys() and len(ids+other)==279)
    return high,ids,expected

def capacity():
    s=read(STD/'status.json')
    require(s['submitted']==118 and not s['benchmarks']['hle_diamond']['pending'])
    cap=read(PAIR/'admission.json')['slots']
    require(0<=cap<=128 and read(HS/'admission.json')['slots']==0)
    return max(0,cap-s['reserved'])

def setup_pair():
    high,ids,expected=cohort()
    require(not (OUT/'resume-automation.json').exists())
    PAIR.mkdir(mode=0o700,exist_ok=True)
    p=PRIVATE/PAIR.name
    p.mkdir(mode=0o700,exist_ok=True)
    service.private_dir(p)
    link=p/'sources'
    if not link.exists():link.symlink_to(PRIVATE/OUT.name/'sources',target_is_directory=True)
    require(link.resolve()==(PRIVATE/OUT.name/'sources').resolve())
    rows=prepare(p,Path.home()/'.cache/abra-leaderboard-official/sources')
    rows.update(knowledge.prepare(p,'hle_diamond'))
    require(all(rows[i]==expected[i] for i in ids))
    for name in ('config.json','models.json'):freeze(PAIR/name,(STD/name).read_bytes())
    c=read(PAIR/'config.json')
    j=read(STD/'schedule.json')['judge']
    freeze(PAIR/'schedule.json',encoded(dict(order=list(ORDER),ids=ids,judge=j,validated={b:'Task-9 ordinary paired replication' for b in ORDER})))
    for v in (c,j):
        provider=service.model_config(v['service'],v['model'],specs=PAIR/'models.json')['providers'][v['service']]
        require(not G['Quota'](PRIVATE/'evaluation-quota',v['quota'],provider).paused())
    peers,unknown=external_runs(PAIR,c,{},G['cli']('list','--all'))
    require(not unknown and all(r['experiment'] in (STD.name,'supplement-eas-automation') for r in peers.values()))
    ck=json.loads(subprocess.check_output([sys.executable,'-B',ENTRY,'check',PAIR],stderr=subprocess.DEVNULL))
    require(ck['selected']==161)
    a=read(STD/'versions'/(read(STD/'selection.json')['identity']+'.json'))
    b=read(PAIR/'versions'/(ck['identity']+'.json'))
    h=read(HS/'versions'/(read(HS/'selection.json')['identity']+'.json'))
    a['files']['manifest.json']=h['files']['manifest.json']
    require(a['endpoint']==b['endpoint'] and all(a['files'][k]==v for k,v in b['files'].items() if k!='schedule.json'))
    freeze(PAIR/'selection.json',encoded(dict(**ck,highspeed=high,ids_sha256=PIN,attempts_per_case=1,peer=digest(STD/'selection.json'))))
    freeze(PAIR/'admission.json',encoded(dict(slots=128)))
    save(PAIR/'preflight.json',dict(at=G['now'](),peer_runs=len(peers),quota_paused=False,available=capacity()))
    print(ck,capacity(),flush=True)

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['setup-run']:setup_pair()
    else:require(sys.argv[1:]==['run'])
    # Reuse the pinned controller entry with this allocation and shared capacity.
    types.FunctionType(prior.run.__code__,dict(vars(prior),STD=PAIR,boundary=cohort,capacity=capacity))()
