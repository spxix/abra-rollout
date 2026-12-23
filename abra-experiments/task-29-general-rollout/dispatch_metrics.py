"""Validate the first submission for each unique question, including phase order."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter,defaultdict
from batch import HERE,read,sha,encoded,freeze,campaign,ledger,assets,require,root_for
from backends import abra
from core import allocation,controller,build
from prefix import quotas
from rolling import parts,phase
from subscription import failure
from wave import configure
import sys,os


def audit(n):
    configure()
    r=root_for(n)
    cfg=read(r/"runtime.json")
    abra.preflight(cfg)
    ids=set()
    pilots=0
    first={}
    attempts=Counter()
    runs={}
    material={}
    refs=defaultdict(set)
    issued=defaultdict(list)
    counts=Counter()
    unique=set()
    for part in parts(n):
        base=phase(n,part)
        control=campaign.experiment(base)
        require(build.verified(base,cfg["commit"])==cfg["image"])
        require(control["config"]["limits"]==read(base/"limits.json")["limits"])
        inp=campaign.private(base)/"index.json"
        require(sha(inp.read_bytes())==read(base/"checks/draw.json")["index_sha256"])
        rows=read(inp)["rows"]
        expected=Counter((x["dataset"],x["id"]) for x in rows)
        require(len(rows)==len(expected) and not ids.intersection(expected))
        ids.update(expected)
        observed=Counter()
        for name,shard in control["shards"].items():
            require(not shard["pilot"])
            b=base/name
            source=ledger.manifest(b,campaign.BASE,archived=True)
            recs=controller.receipts(b)
            owners=controller.owners(b,recs,source)
            require(all(("answer",s) in owners for s in source))
            for rid,rec in recs.items():
                if rec["kind"]!="answer":continue
                require(rid not in runs and rec["run_id"]==rid and rec["experiment"]==name)
                require(all(rec[k]==cfg[k] for k in ("owner","tenant","commit","image")))
                runs[rid]=rec["prepared"]
                for cid,item in rec["inputs"].items():
                    s=ledger.Sample(**item["sample"])
                    require(s in source and s.index==1)
                    key=sha(encoded(vars(s)))
                    attempts[key]+=1
                    if owners["answer",s]!=rid:
                        old=read(b/"runs"/rid/(cid+".released.json"))
                        require(old["infra_confirmed"] and old["no_valid_answer"] and sha((b/old["proof"]).read_bytes())==old["sha256"])
                    else:
                        require(key not in unique)
                        unique.add(key)
                    first[key]=min(first.get(key,(rec["prepared"],rid)),(rec["prepared"],rid))
            for s in source:
                key=sha(encoded(vars(s)))
                observed[s.dataset,s.case]+=1
                counts[s.dataset]+=1
                issued[s.dataset].append((part,*first[key]))
        require(expected==observed)
        folder=campaign.private(base)/"images/bindings"
        for j in campaign.job_list(base):
            attached=assets.binding_for(j,folder)
            refs[j["group"]].add(attached["image"]["digest"])
            material[j["case_sha256"]]=attached["binding_sha256"]
    require(counts==Counter(quotas(n)) and len(ids)==len(first)==len(unique)==1000)
    require(max(attempts.values())<=3)
    for records in issued.values():
        last=None
        for label in parts(n):
            times=[ts for part,ts,_ in records if part==label]
            if times:
                require(last is None or last<=min(times))
                last=max(times)
    def check(rid):
        x=abra.cli("status",rid,"--json")
        require(x["runId"]==rid and x["startedAt"])
        return rid,x["startedAt"]
    with ThreadPoolExecutor(6) as pool:
        accepted=dict(pool.map(check,sorted(runs)))
    times=sorted((accepted[rid],rid) for _,rid in first.values())
    out=dict(count=len(ids),items=sha(encoded(sorted(ids))),samples=sha(encoded(sorted(unique))),
             sources=counts,answer_runs=len(runs),extra_attempts=sum(attempts.values())-len(first),
             accepted=sha(encoded(accepted)),first=times[0],last_first_submission=times[-1],
             image_cases=len(material),bindings=sha(encoded(sorted(material.items()))),
             unique_digests={k:len(v) for k,v in refs.items()},new_pilots=pilots)
    freeze(r/"checks/formal-dispatch.json",out)
    print(abra.now(),r.name,out,flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:audit(int(sys.argv[1]))
    except Exception as e:
        failure(e)
        sys.exit(1)
