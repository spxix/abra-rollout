"""Admit a second proven prefix, then the exact remaining allocation, in source order."""
import os,sys,time,subprocess
from collections import Counter
import advance, prefix, relay
from batch import HERE, PRIVATE, FIRST, campaign, ledger, require, read, sha, encoded, freeze, assets, available, root_for
from backends import abra
from subscription import failure
from core import scheduler


def proof(n):
    return root_for(n)/"checks/tight-bound.json"


def revised(n):
    return root_for(n)/"checks/revised-bound.json"


def parts(n):
    if n==1:return ("lead",)
    path=proof(n)
    if path.exists() and read(path)["count"]>read(root_for(n)/"checks/lower-bound.json")["count"]:
        if revised(n).exists() and read(path)["count"]<read(revised(n))["count"]<1000:
            return ("lead","middle","late","fill")
        return ("lead","middle","fill")
    return prefix.PHASES


def phase(n,part):
    if part=="lead":return root_for(n)
    if part=="late":return HERE/(root_for(n).name+"-late")
    if part=="middle":return HERE/(root_for(n).name+"-mid")
    return prefix.phase(n,part)


def roots(n):
    return [phase(n,p) for p in parts(n)]


def issued(r):
    for name in campaign.experiment(r)["shards"]:
        status=scheduler.snapshot(r/name)
        if not status or status["unknown"] or any(status["waiting"].values()):
            return False
    return True


def draw(n,part):
    if part=="lead" or "middle" not in parts(n):
        return prefix.draw(n,part)
    from headroom import endpoints
    path_used=revised(n) if "late" in parts(n) and part in ("late","fill") else proof(n)
    tight=read(path_used)
    base=prefix.bound(n)
    require(base==read(root_for(n)/"checks/lower-bound.json"))
    replay=endpoints(n,tight["low"],tight["high"])
    require(all(encoded(tight[k])==encoded(v) for k,v in replay.items() if k!="algorithm"))
    original=root_for(n-1)/"post-rollout/whole-v1.1/sealed"/tight["cohort"]/"report.json"
    require(sha(original.read_bytes())==tight["screening"])
    before=Counter()
    for p in parts(n):
        if p==part:break
        other=phase(n,p)
        campaign.experiment(other)
        before.update(read(other/"checks/draw.json")["counts"])
    if part in ("middle","late"):
        last=base if part=="middle" else read(proof(n))
        require(before==Counter(last["take"]))
        after=tight["take"]
    else:
        require(part=="fill" and before==Counter(tight["take"]))
        after=prefix.quotas(n)
        require(sum(after.values())==1000)
        realized=read(root_for(n)/"checks/forecast.json")["sources"]
        require(all(tight["low"][k]<=realized[k]["actual"]<=tight["high"][k] for k in FIRST))
    require(all(after[k]>=before[k] for k in FIRST))
    take={k:after[k]-before[k] for k in FIRST if after[k]>before[k]}
    require(take)
    r=phase(n,part)
    target=PRIVATE/r.name/"index.json"
    path=r/"checks/draw.json"
    with ledger.locked(PRIVATE/r.name):
        if not path.exists():
            used=campaign.reserved_ids(FIRST)
            require(all(len(used[k])==base["reserved"][k]+before[k] for k in FIRST))
            available.ready([f"{k}={v}" for k,v in take.items()],output=(target,path))
        rec=read(path)
        require(target.stat().st_mode&0o777==0o600 and target.parent.stat().st_mode&0o777==0o700)
        require(rec["index_sha256"]==sha(target.read_bytes()) and rec["counts"]==take and rec["total"]==sum(take.values()))
        assets.check_index(read(target))
        freeze(r/"checks/precedence.json",dict(bound=sha(path_used.read_bytes()),previous=before,through=after))
        print(abra.now(),r.name,part,rec["total"],rec["index_sha256"],flush=True)
        return r,target


def predecessors(r):
    n=int(r.name[5:7])
    seq=roots(n)
    if r==root_for(n):return roots(n-1)
    return seq[:seq.index(r)]


def start(r):
    jobs={}
    def spawn(key,*args):
        with (PRIVATE/r.name/(key+".log")).open("ab") as log:
            jobs[key]=subprocess.Popen([sys.executable,"-Bu",__file__,*args],stdout=log,stderr=subprocess.STDOUT)
    names=list(campaign.experiment(r)["shards"])
    require(not any((r/b/"checks/dispatch.json").exists() for b in names))
    for b in names:spawn(b,"lane",r.name,b)
    spawn("bindings","bind",r.name)
    print(abra.now(),r.name,"started",{k:p.pid for k,p in jobs.items()},flush=True)
    failed=[]
    while jobs:
        for key,p in list(jobs.items()):
            if p.poll() is not None:
                print(abra.now(),key,"exit",p.returncode,flush=True)
                if p.returncode:failed.append(key)
                del jobs[key]
        time.sleep(4)
    require(not failed)


def bind(r):
    # Only reuse a tag that was in the immutable campaign inventory.
    # A transient inventory read failure can be retried without creating a tag.
    for i in range(4):
        try:
            return advance.bind(r)
        except Exception as e:
            failure(e)
            if i==3:raise
            time.sleep(10*(i+1))


if __name__=="__main__":
    os.umask(0o077)
    try:
        action=sys.argv[1]
        if action=="lane":
            relay.predecessors=predecessors
            relay.worker(HERE/sys.argv[2]/sys.argv[3])
        elif action=="bind":
            bind(HERE/sys.argv[2])
        else:
            n=int(sys.argv[2])
            require(action in parts(n))
            advance.PHASES=parts(n-1)
            advance.phase=phase
            advance.draw=draw
            with ledger.locked(PRIVATE/phase(n,action).name/"advance"):
                r=advance.prepared(n,action)
                if r:start(r)
    except Exception as e:
        failure(e)
        sys.exit(1)
