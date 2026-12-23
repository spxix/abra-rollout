"""Prefetch two batches of immutable contest fixtures without reserving questions."""
from batch import HERE,PRIVATE,available,ledger,read,require,sha,encoded,freeze,root_for,campaign,assets
from benchmarks import adapter,contests
from prefix import quotas,phase
from concurrent.futures import ThreadPoolExecutor
from backends import abra
from subscription import failure
import sys,os,math


def ahead(n):
    require(3<=n<=10 and (root_for(n)/'runtime.json').exists())
    r=root_for(n)
    count=quotas(n-1)["contests"]
    taken=read(r/"checks/draw.json")["counts"].get("contests",0)
    size=sum(math.ceil(count*1.1**(2*i)) for i in range(1,min(11-n,2)+1))-taken
    size=min(size,read(assets.CATALOG)["pools"]["contests"]["count"]-len(campaign.reserved_ids(["contests"])["contests"]))
    if size<=0:return
    folder=PRIVATE/r.name/"ahead"
    with ledger.locked(PRIVATE/"fixture-worker"):
        index=folder/"contests.json"
        proof=folder/"selection.json"
        if not proof.exists():
            available.ready(["contests="+str(size)],output=(index,proof))
        require(read(proof)["index_sha256"]==sha(index.read_bytes()))
        ids=[v["id"] for v in read(index)["rows"]]
        require(len(set(ids))==len(ids))
        _,lock,_=adapter("contests",assets.binding("contests"))
        def one(key):
            try:
                require(sum(1 for cid,_ in contests.prepare(None,lock,{key}) if cid==key)==1)
                return True
            except Exception as exc:
                failure(exc)
                return False
        with ThreadPoolExecutor(2) as pool:
            ready=sum(pool.map(one,ids))
        stamp=dict(fixture_candidates=len(ids),prepared=ready,reservations=0,index=read(proof)["index_sha256"])
        freeze(r/"checks"/("materials-"+sha(encoded(stamp))[:12]+".json"),stamp)
        print(abra.now(),r.name,stamp,flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        ahead(int(sys.argv[1]))
    except Exception as exc:
        failure(exc)
        sys.exit(1)
