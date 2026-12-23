"""Tighten only mathematically guaranteed quotas using immutable K3 measurements."""
from collections import Counter
from pathlib import Path
import os, sys
from batch import FIRST, HERE, PILOTS, root_for, campaign, require, ledger, read, sha, encoded, freeze, assets
from prefix import bound, quotas, phase
from forecast import predict, OLD, bump, allocate, DOMAIN, CATEGORIES, TARGET, checkpoint
from core import decisions
from backends import analysis_host, abra
from subscription import failure


def endpoints(n, low, high):
    base=bound(n)
    used,prev=base["reserved"],base["previous"]
    catalog=read(assets.CATALOG)
    remaining={k:catalog["pools"][k]["count"]-used[k] for k in FIRST}
    old=read(HERE/"checks"/(OLD+".json"))["sources"]
    def supply(tokens):
        detail=predict(n-1,prev,used,tokens,old,remaining)["sources"]
        return {k:v["supply"] for k,v in detail.items()}
    lo,hi=supply(low),supply(high)
    require(all(0<=lo[k]<=hi[k] for k in lo))
    def interval(keys,goal):
        a,b=sum(lo[k] for k in keys),sum(hi[k] for k in keys)
        # The item's share is largest with its own maximum and the
        # minimum of everything else. The weight decreases with share.
        return (bump(goal,b/(b+sum(lo.values())-a)),bump(goal,a/(a+sum(hi.values())-b)))
    groups={g:[k for k in FIRST if DOMAIN[k]==g] for g in CATEGORIES}
    caps=base["capacity"]
    floor={k:4 for k in PILOTS.values()}
    def sums(y):return {g:sum(y.get(k,0) for k in members) for g,members in groups.items()}
    def lower(total,weights,limits,c,m):
        return {k:allocate(total,{j:w*limits[j][int(j!=k)] for j,w in weights.items()},c,m)[k] for k in weights}
    gi={g:interval([k for k in lo if DOMAIN[k]==g],v/100) for g,v in CATEGORIES.items()}
    classes=lower(1000,sums(prev),gi,sums(caps),sums(floor))
    level={k:interval([k],TARGET[k]/80000000) for k in FIRST}
    take={}
    for g,members in groups.items():
        take.update(lower(classes[g],{k:prev[k] for k in members},level,caps,floor))
    require(all(take[k]>=base["take"][k] for k in FIRST))
    return dict(batch=n,classes=classes,take=take,count=sum(take.values()),low=low,high=high,
                previous=base["previous"],reserved=base["reserved"],capacity=caps,
                groups=gi,weights=level,algorithm=sha(Path(__file__).read_bytes()))


def calculate(n,roots):
    import training
    analysis_host.configure(read(root_for(n-1)/"runtime.json"))
    low,hi,observed=Counter(),Counter(),Counter()
    for j in range(1,n-1):
        for k,c in read(checkpoint(j))["sources"].items():
            low[k]+=c.get("supervision_tokens",0)
    hi.update(low)
    stamps={}
    eligible=[]
    stats=Counter()
    for r in roots:
        for name in campaign.experiment(r)["shards"]:
            b=r/name
            rows=ledger.manifest(b,campaign.BASE,archived=True)
            final=decisions.effective(b,rows) if (b/"decisions.sha256").exists() else {}
            partial=b/"checks/interim-decisions.json"
            if not final and partial.exists():
                final=dict(zip(rows,read(partial),strict=True))
                require(all(row["sample_sha256"]==sha(encoded(vars(s))) and
                            (not row["selected"] or all(decisions.select(row).values())) for s,row in final.items()))
            sources={s:read(b/s.path/"answer.json")["artifacts"]["source"] for s in rows if not final and (b/s.path/"answer.json").exists()}
            measured=dict(training.measure(sources,b/"checks/counts"))
            for s in rows:
                key=sha(encoded(vars(s)))
                require(key not in stamps)
                observed[s.dataset]+=1
                if final:
                    row=final[s]
                    v=row["k3"]["supervision_tokens"] if row["selected"] else 0
                    if row["selected"]:eligible.append((b,s,row))
                    stats["sealed"]+=1
                    evidence=sha(encoded(row))
                elif s in measured:
                    m=measured[s]
                    v=m["k3"]["supervision_tokens"] if m["k3"] and m["k3"]["full_tokens"]<=400000 else 0
                    evidence=sha(encoded(m))
                    stats["measured"]+=1
                else:
                    v=400000
                    evidence=None
                    stats["open"]+=1
                require(0<=v<=400000)
                hi[s.dataset]+=v
                stamps[key]=[v,evidence]
    require(observed==Counter(quotas(n-1)) and sum(observed.values())==1000)
    from training import post_rollout
    from core.files import write
    r=root_for(n-1)
    active=r/"post-rollout"/post_rollout.VERSION
    require(not (active/"interim"/"protocol.json").exists())
    version=campaign.experiment(r)["post_rollout"]
    src=root_for(1)/"post-rollout"/post_rollout.VERSION/"review-workers.json"
    write(active/"review-workers.json",src.read_bytes())
    earlier=root_for(n)/"checks/tight-bound.json"
    if earlier.exists():
        # Only previously screened and sealed verdicts contribute a positive
        # lower bound. All later eligible trajectories remain optional here.
        old=read(earlier)
        cohort=old["cohort"]
        folder=active/"sealed"/cohort
        report=read(folder/"report.json")
        verdicts=read(folder/"decisions.json")
        require(sha(encoded(report))==old["screening"] and sha(encoded(verdicts))==report["decisions_sha256"])
        lookup={row["sample_sha256"]:row for _,_,row in eligible}
        require(sha(encoded([v["sample_sha256"] for v in verdicts]))==cohort)
        for v in verdicts:
            row=lookup[v["sample_sha256"]]
            require(v["tokens"]==row["k3"]["supervision_tokens"] and v["projection_sha256"]==row["projection_sha256"] and v["item"]==row["item"])
            if v["action"]=="DROP":
                hi[row["item"]]-=v["tokens"]
            else:
                require(v["action"]=="KEEP")
                low[row["item"]]+=v["tokens"]
        require(low==Counter(old["low"]))
        return dict(endpoints(n,low,hi),cohort=cohort,screening=old["screening"],evidence=sha(encoded(sorted(stamps.items()))),observed=stats)
    cohort=sha(encoded([row["sample_sha256"] for _,_,row in eligible]))
    folder=active/"sealed"/cohort
    write(folder/"review-workers.json",src.read_bytes())
    for item in (active/"interim"/"cache").glob("*.json"):
        write(folder/"cache"/item.name,item.read_bytes())
    try:
        import screening
        chosen,report=screening.screen(folder,version,eligible,offline=(folder/"report.json").is_file())
    finally:
        for item in (folder/"cache").glob("*.json"):
            write(active/"interim"/"cache"/item.name,item.read_bytes())
    for _,s,row in eligible:hi[s.dataset]-=row["k3"]["supervision_tokens"]
    for _,s,row in chosen:
        v=row["k3"]["supervision_tokens"]
        low[s.dataset]+=v
        hi[s.dataset]+=v
    return dict(endpoints(n,low,hi),cohort=cohort,screening=sha(encoded(report)),evidence=sha(encoded(sorted(stamps.items()))),observed=stats)


if __name__=="__main__":
    os.umask(0o077)
    try:
        n=int(sys.argv[1])
        with ledger.locked(root_for(n-1)):
            require(not checkpoint(n-1).exists())
            from rolling import roots
            proof=calculate(n,roots(n-1))
            path=root_for(n)/"checks"/"tight-bound.json"
            if sys.argv[2:]==["revise"]:
                old=read(path)
                require(all(proof["low"][k]>=old["low"][k] and proof["high"][k]<=old["high"][k] and proof["take"][k]>=old["take"][k] for k in FIRST))
                path=path.with_name("revised-bound.json")
            freeze(path,proof)
        print(abra.now(),proof["observed"],proof["count"],Counter(proof["take"])-Counter(bound(n)["take"]))
    except Exception as e:
        failure(e)
        sys.exit(1)
