"""Immutable prefix and complement of one logical 1000-item draw."""
from collections import Counter
from pathlib import Path
import os, sys, traceback
from batch import (root_for,HERE,PRIVATE,FIRST,PILOTS,assets,read,freeze,sha,encoded,
                   available,ledger,campaign,require,PIN,HARNESS,T28)
from forecast import CATEGORIES, DOMAIN, allocate
from backends import abra,analysis_host
from core import build,allocation,scheduler,inventory,grade
from core.files import write

LIMIT=dict(slots=256,verification_slots=32,judge_workers=32,service_slots=0,sandbox_slots=288)
REPOS=dict(swe_gym='swe-gym',smith='swe-smith-python',feature='featurebench')
PHASES=('lead','fill')
def phase(n,part):
    require(n>=2 and part in PHASES)
    return root_for(n) if part=='lead' else HERE/(root_for(n).name+'-fill')

def quotas(n):
    return FIRST if n==1 else read(root_for(n)/'checks/forecast.json')['take']

def bound(n):
    # All continuations use the exact same clipped weights, fixed inventory
    # and integer priority order as forecast.predict. Give the source under
    # examination the least favorable endpoints at BOTH allocation levels.
    prev=quotas(n-1)
    used=Counter()
    for i in range(1,n):used.update(quotas(i))
    cat=read(assets.CATALOG)
    minimum={k:4 for k in PILOTS.values()}
    cap={k:cat["pools"][k]["count"]-used[k]-minimum.get(k,0)*(10-n) for k in FIRST}
    def lower(total,w,c,m):
        return {k:allocate(total,{j:v*(0.90 if j==k else 1.10) for j,v in w.items()},c,m)[k] for k in w}
    groups={g:[k for k in FIRST if DOMAIN[k]==g] for g in CATEGORIES}
    def totals(w):return {g:sum(w.get(k,0) for k in members)for g,members in groups.items()}
    classes=lower(1000,totals(prev),totals(cap),totals(minimum))
    take={}
    for g,members in groups.items():
        take.update(lower(classes[g],{k:prev[k] for k in members},{k:cap[k] for k in members},{k:minimum.get(k,0) for k in members}))
    return dict(batch=n,previous=prev,reserved=used,capacity=cap,classes=classes,take=take,
                range=[0.90,1.10],count=sum(take.values()),algorithm=sha(Path(__file__).read_bytes()))

def draw(n,part):
    r=phase(n,part)
    proof=root_for(n)/'checks/lower-bound.json'
    if not proof.exists():freeze(proof,bound(n))
    limits=read(proof)
    require(limits['batch']==n and limits['previous']==quotas(n-1) and limits['take']==bound(n)['take'])
    prefix=limits['take']
    take=prefix if part=='lead' else {k:quotas(n)[k]-prefix[k] for k in FIRST}
    require(all(v>=0 for v in take.values()) and (part=='lead' or sum(take.values())+sum(prefix.values())==1000))
    if not sum(take.values()):return
    target=PRIVATE/r.name/'index.json'; path=r/'checks/draw.json'
    with ledger.locked(PRIVATE/r.name):
        if not path.exists():
            reserved=campaign.reserved_ids(FIRST)
            require(all(len(reserved[k])==limits['reserved'][k]+(prefix[k] if part=='fill' else 0) for k in FIRST))
            available.ready([f"{k}={take[k]}" for k in FIRST if take[k]],output=(target,path))
        rec=read(path)
        require(target.stat().st_mode&0o777==0o600 and target.parent.stat().st_mode&0o777==0o700)
        require(rec['index_sha256']==sha(target.read_bytes()) and rec['counts']=={k:v for k,v in take.items() if v})
        require(rec['total']==sum(take.values()))
        assets.check_index(read(target))
        print(abra.now(),r.name,part,rec['total'],rec['index_sha256'],flush=True)
        return r,target

if __name__=='__main__':
    os.umask(0o077)
    try:draw(int(sys.argv[1]),sys.argv[2])
    except Exception as e: print(type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)]);sys.exit(1)
