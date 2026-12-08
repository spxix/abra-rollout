"""Share eleven EAS answer slots with the finite twenty-case FC supplement."""
import os,sys,json,subprocess
from eas_timeout import E,P
from highspeed import ROOT,HS,PRIVATE,G,ENTRY,service,external_runs,read,digest,require,freeze,encoded,sha,knowledge
from compare import load
from usage import save

H=ROOT/'supplement-eas-hle'
B='hle_diamond'

def selected():
    _,rows=load(E)
    trunc=read(ROOT/'truncation.json')
    sim=trunc['models']['eas']
    require(trunc['limit']==131072 and sim['groups'][B]['simulated']==352)
    ids=sorted(i for i,r in rows.items() if r['benchmark']==B and r['reason']=='budget_timeout')
    require(len(ids)==15)
    proof={}
    for i in ids:
        r=rows[i]
        v=sim['cases'][i]
        require(r['missing_usage'] and v['final_output'] is None and v['original']==v['simulated']==0)
        require(digest(PRIVATE/E.name/'answers'/(i+'.json'))==r['sha256']==v['archive'])
        proof[i]=v
    return proof

def setup():
    proof=selected()
    H.mkdir(mode=0o700,exist_ok=True)
    private=PRIVATE/H.name
    private.mkdir(mode=0o700,exist_ok=True)
    service.private_dir(private)
    link=private/'sources'
    if not link.exists():link.symlink_to(PRIVATE/E.name/'sources',target_is_directory=True)
    require(link.resolve()==(PRIVATE/E.name/'sources').resolve())
    rows=knowledge.prepare(private,B)
    for i,v in proof.items():require(rows[i]==read(E/'runs'/v['run']/'receipt.json')['inputs'][i])
    c=dict(read(E/'config.json'),slots=11)
    m=read(E/'models.json')
    (entry,)=m['providers'][c['service']]['models']
    require(entry['id']==c['model'] and entry['maxTokens']==262144)
    entry['maxTokens']=131072
    j=read(E/'schedule.json')['judge']
    freeze(H/'config.json',encoded(c))
    freeze(H/'models.json',encoded(m))
    freeze(H/'schedule.json',encoded(dict(order=[B],ids=list(proof),judge=j,validated={B:'Task-9 EAS full HLE and 131072 supplement'})))
    for v in (c,j):
        a=service.model_config(v['service'],v['model'],specs=H/'models.json')['providers'][v['service']]
        require(not G['Quota'](PRIVATE/'evaluation-quota',v['quota'],a).paused())
    peers,unknown=external_runs(H,c,{},G['cli']('list','--all'))
    require(not unknown and all(r['experiment'] in (P.name,HS.name) for r in peers.values()))
    ck=json.loads(subprocess.check_output([sys.executable,'-B',ENTRY,'check',H],stderr=subprocess.DEVNULL))
    require(ck['selected']==15)
    orig=read(E/'versions'/'c659d8dc8180bda870bb8c5d7995385318988e007b87ca8555018be76fdecb28.json')
    new=read(H/'versions'/(ck['identity']+'.json'))
    require(new['endpoint']==orig['endpoint'] and all(v==orig['files'][k] for k,v in new['files'].items() if k not in ('config.json','schedule.json','models.json')))
    freeze(H/'selection.json',encoded(dict(**ck,original=proof,ids_sha256=sha(encoded(list(proof))),attempts_per_case=1)))
    save(H/'preflight.json',dict(at=G['now'](),peer_runs=len(peers),quota_paused=False))
    print(ck)

def capacity():
    # Count every FC case not yet released, including unsubmitted cases. This
    # reserves capacity even if the other scheduler refills between snapshots.
    ids=read(P/'schedule.json')['ids']
    require(len(set(ids))==len(ids)==20 and read(P/'config.json')['slots']==11)
    released=0
    for i in ids:
        score=P/'scores'/(i+'.json')
        if score.exists():
            require(read(score)['termination_http']==404)
            released+=1
            continue
        f=PRIVATE/P.name/'answers'/(i+'.json')
        mark=f.with_suffix('.sha256')
        if mark.exists() and digest(f)==mark.read_text() and read(f)['archive']['receipt'].get('kill_ok') is True:
            released+=1
    return max(0,11-(20-released))

def run():
    pin=read(H/'selection.json')['identity']
    version=H/'versions'/(pin+'.json')
    require(digest(version)==pin and digest(ENTRY)==read(version)['files']['evaluate'])
    src=ENTRY.read_text()
    for old,new in [('            jobs = {}','            check(version==pin,"identity")\n            jobs = {}'),
                    ('free = max(0, c["slots"] - len(busy))','admission_limit=capacity()\n    free=max(0,admission_limit-len(busy))'),
                    ('        reserved=len(busy),','        admission_limit=admission_limit,\n        reserved=len(busy),')]:
        require(src.count(old)==1)
        src=src.replace(old,new)
    sys.argv=[str(ENTRY),'run',str(H)]
    exec(compile(src,str(ENTRY),'exec'),dict(__name__='__main__',__file__=str(ENTRY),pin=pin,capacity=capacity))

def report():
    proof=selected()
    require(proof==read(H/'selection.json')['original'])
    runs,scores=load(H)
    require(scores.keys()<=runs.keys()<=proof.keys())
    for i,rid in runs.items():
        rec=read(H/'runs'/rid/'receipt.json')
        require(rec['identity']==read(H/'selection.json')['identity'])
        require(rec['inputs'][i]==read(E/'runs'/proof[i]['run']/'receipt.json')['inputs'][i])
    for i,v in scores.items():
        require(digest(PRIVATE/H.name/'answers'/(i+'.json'))==v['sha256'])
    delta=sum(v['score'] for v in scores.values())
    out=dict(at=G['now'](),submitted=len(runs),scored=len(scores),n=1000,simulated=352,delta=delta,
        replaced=352+delta if len(scores)==15 else None,original=proof,repeat=scores)
    save(H/'paired.json',out)
    print({k:v for k,v in out.items() if k not in ('original','repeat')})

if __name__=='__main__':
    os.umask(0o077)
    dict(setup=setup,run=run,report=report)[sys.argv[1]]()
