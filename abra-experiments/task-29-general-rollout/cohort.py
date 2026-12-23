"""Reconcile screened batches with their original draws and independent segment readback."""
from settlement import *
from core import controller
from subscription import failure
from datetime import datetime,timezone
from forecast import DOMAIN
from wave import configure


def audit(n):
    configure()
    root=root_for(n)
    interim=read(root/"checks/interim.json")
    require(interim["state"]=="interim" and interim["identities"]==identities(n))
    summary=interim["training"]
    summary_file=HERE/"checks"/(root.name+"-interim.json")
    readback=read(summary_file)
    coverage=read(root/"checks/interim-coverage.json")
    folder=root/"post-rollout/whole-v1.1/interim"
    screening=read(folder/"report.json")
    verdicts=read(folder/"decisions.json")
    require(sha(encoded(screening))==interim["screening"])
    require(sha(encoded(verdicts))==screening["decisions_sha256"]==read(folder/"decisions.sha256"))
    idx=FRAMEWORK/"experiments"/root.name/"exports"/("training-"+summary["sha256"]+".jsonl")
    d.protected(idx,0o600)
    require(sha(idx.read_bytes())==summary["sha256"])
    chosen=list(map(json.loads,idx.read_bytes().splitlines()))
    require(len(chosen)==screening["kept"]==summary["rows"]==readback["totals"]["tracks"])
    require(sum(x["k3"]["supervision_tokens"] for x in chosen)==readback["totals"]["supervision_tokens"]==summary["supervision_tokens"])
    selected=iter(chosen)
    audited=iter(verdicts)
    cases={}
    snapshots={}
    sessions=set()
    firsts={}
    timing_by_phase={}
    replays={}
    for r in roots(n):
        require(allocation.totals(read(r/"allocation.json"))==allocation.ZERO)
        timing_by_phase[r.name]=release.timeline(r)
        for name in campaign.experiment(r)["shards"]:
            b=r/name
            items=ledger.manifest(b,campaign.BASE,archived=True)
            rows=decisions.effective(b,items)
            if rows is None:
                path=b/"checks/interim-decisions.json"
                rows=dict(zip(items,read(path),strict=True))
            for sample,row in rows.items():
                require(sample not in cases and row["sample_sha256"]==sha(encoded(vars(sample))))
                cases[sample]=(b,row,items[sample])
            for rid,rec in controller.receipts(b).items():
                if rec["kind"]!="answer":continue
                for value in rec["inputs"].values():
                    sample=ledger.Sample(**value["sample"])
                    stamp=rec["prepared"]
                    firsts[sample]=min(firsts.get(sample,stamp),stamp)
        replays.update(office_readback(r))
    require(len(cases)==len(firsts)==1000)
    counts=defaultdict(Counter)
    missing=Counter()
    limits=defaultdict(Counter)
    retention=defaultdict(Counter)
    examples={}
    archived=[]
    for item in merged(n):
        sample=ledger.Sample(item["dataset"],item["id"],1)
        b,row,meta=cases.pop(sample)
        k=sample.dataset
        key=row["sample_sha256"]
        left=interim["pending"].get(key)
        who=row.get("identity") or left
        require(who and row["item"]==k)
        ids={x:who[x] for x in ("run","session","task")}
        require(ids["session"] not in sessions)
        sessions.add(ids["session"])
        c=counts[k]
        c["reserved"]+=1
        c["dispatched"]+=1
        c["scored"]+=int(row["score"] is not None)
        c["full_score"]+=int(row["score"]==1)
        c["base_eligible"]+=int(row["selected"])
        if not (b/sample.path/"answer.json").exists():
            require(row["score"] is None and not row["selected"])
            closed=read(b/"runs"/ids["run"]/"settled.json")["at"]
        else:
            c["archived"]+=1
            ts=(b/sample.path/"answer.json").stat().st_mtime
            closed=datetime.fromtimestamp(ts,timezone.utc).isoformat()
            require(read(b/sample.path/"answer.json")["identity"]["run"]==ids["run"])
            limits[k].update(budget(b,sample,row,meta))
        archived.append(closed)
        if row["score"] is None:
            issue=(left or {}).get("status") or row["review"]["issue"]
            missing[issue]+=1
            stage="pending"
        elif row["score"]!=1:
            stage="loss"
            c["partial" if row["score"] else "zero"]+=1
        elif not row["selected"]:stage="base_excluded"
        else:
            verdict=next(audited)
            require(verdict["sample_sha256"]==key and verdict["projection_sha256"]==row["projection_sha256"])
            require(verdict["tokens"]==row["k3"]["supervision_tokens"] and all(decisions.select(row).values()))
            require(verdict["action"] in ("DROP","KEEP"))
            if verdict["action"]=="KEEP":
                value=next(selected)
                require(all(value[x]==row[x] for x in ("sample_sha256","source_sha256","projection_sha256","identity","k3","spans")))
                c["supervision_tokens"]+=row["k3"]["supervision_tokens"]
                stage="retained"
            else:
                stage="screen_excluded"
                if "REVIEW_UNRESOLVED" in verdict["reasons"]:
                    proof=read(folder/"unresolved"/(key+".json"))
                    require(sha(encoded(proof))==verdict["review_pending"] and proof["projection"]==row["projection_sha256"])
                    require(proof["identity"]==row["identity"] and len(proof["attempts"])>=3)
                    c["review_pending"]+=1
        c[stage]+=1
        measure_stage(retention[k],"total",row)
        measure_stage(retention[k],stage,row)
        examples.setdefault(k+"/"+stage,dict(case_sha256=sha(sample.case.encode()),sample=sample.index,identity=ids,
                    termination=row.get("termination"),score=row["score"],evidence=key))
    require(not cases and next(audited,None) is None and next(selected,None) is None)
    stages=("pending","loss","base_excluded","screen_excluded","retained")
    totals=Counter()
    categories=defaultdict(Counter)
    for k,c in counts.items():
        require(c["reserved"]==sum(c[x] for x in stages))
        require(c["full_score"]==c["base_excluded"]+c["base_eligible"])
        require(c["scored"]==c["full_score"]+c["loss"])
        proof=interim["sources"][k]
        require(all(c[x]==proof.get(x,0) for x in ("reserved","dispatched","scored","pending","retained","supervision_tokens")))
        track=readback["sources"].get(k,{})
        require(track.get("tracks",0)==c["retained"]==coverage["sources"].get(k,{}).get("tracks",0))
        require(track.get("supervision_tokens",0)==c["supervision_tokens"])
        for x in ("segments","turns","full_tokens","original_tokens","images"):c[x]=track.get(x,0)
        for x in ("rows","output","output_missing","supervision","supervision_missing"):
            m=retention[k]
            require(m["total_"+x]==sum(m[a+"_"+x] for a in stages))
        totals.update(c)
        categories[DOMAIN[k]].update(c)
    require(totals["reserved"]==1000 and totals["retained"]==len(chosen) and totals["pending"]==sum(missing.values()))
    require(totals["base_eligible"]==screening["eligible"] and totals["screen_excluded"]==screening["dropped"])
    require(totals["review_pending"]==screening["reasons"].get("REVIEW_UNRESOLVED",0))
    times=dict(first_prepared=min(firsts.values()),last_first_prepared=max(firsts.values()),
               archived_950=sorted(archived)[949],archived_1000=max(archived),phase_evidence=timing_by_phase)
    result=dict(identities=interim["identities"],totals=totals,categories=categories,sources=counts,retention=retention,
                budgets=limits,examples=examples,unresolved=missing,archive_timing=times,unique_sessions=len(sessions),
                office_replays=replays,readback=sha(summary_file.read_bytes()),screening=interim["screening"])
    freeze(root/"checks/cohort.json",result)
    print(now(),root.name,dict(totals),dict(missing),flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        for n in map(int,sys.argv[1:]):audit(n)
    except Exception as e:
        failure(e)
        sys.exit(1)
