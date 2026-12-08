"""Audit the supplement without changing the regular scores or selecting by outcome."""
from collections import Counter
import os
import sys
from highspeed import HS,OUT,PRIVATE,G,MODEL,ORDER,selected,read,digest,require,TERMINAL
from efficiency import judge
from compare import load
from highspeed_ops import validate_plan,exclusions
from usage import save
from standard_hle import STD,boundary


def report(final=False,paired=False):
    timing,expected=selected()
    from standard_repeat import PAIR,cohort
    first=PAIR if paired else HS
    receipts={f.parent.name:read(f) for f in HS.glob("runs/*/receipt.json")}
    attempts=validate_plan()
    rejected=exclusions()
    no_session=sum(v.get("kind")=="template_failed" for v in rejected.values())
    raw=sum(len(r["ids"]) for r in receipts.values())
    require(raw==len(attempts)+len(rejected))
    high,ids,_=boundary()
    split=read(STD/"selection.json")
    require(high==attempts==split["highspeed"] and split["original"]==digest(HS/"selection.json"))
    if paired:
        require(high==cohort()[0] and read(first/"selection.json")["peer"]==digest(STD/"selection.json"))
        first_runs,_=load(first)
        require(first_runs.keys()<=high.keys())
        receipts={f.parent.name:read(f) for f in first.glob("runs/*/receipt.json")}
        require(all(r["identity"]==read(first/"selection.json")["identity"] and
                    all(expected[i]==r["inputs"][i] for i in r["ids"]) for r in receipts.values()))
        rejected={}
        no_session=0
        raw=len(first_runs)
    else:
        first_runs=high
    ordinary,ordinary_scores=load(STD)
    require(ordinary.keys()<=set(ids) and not ordinary.keys() & high.keys())
    attempts={**first_runs,**ordinary}
    owners={rid:first for rid in receipts}
    for f in STD.glob("runs/*/receipt.json"):
        r=read(f)
        require(r["identity"]==split["identity"] and f.parent.name not in receipts)
        require(all(expected[i]==r["inputs"][i] for i in r["ids"]))
        receipts[f.parent.name]=r
        owners[f.parent.name]=STD
        raw+=len(r["ids"])
    _,original=load(OUT)
    scores={p.stem:read(p) for p in first.glob("scores/*.json")}
    require(scores.keys()<=high.keys())
    scores.update(ordinary_scores)
    for i,r in scores.items():
        require(r["id"]==i and r["sample"]==1 and r["run_id"]==attempts[i])
    require(scores.keys()<=attempts.keys()<=timing.keys())
    groups={k:Counter() for k in [*ORDER,"early","near_1800","empty_original","partial","all","highspeed","standard","highspeed_hle","standard_hle"]}
    evidence={}
    wire={p:read(p/"wire-usage.json") for p in (first,STD) if (p/"wire-usage.json").exists()}
    breakdown={}
    for i,v in timing.items():
        b=v["benchmark"]
        kind=("early" if v["last_ms"]<1800000 else "near_1800") if v["thinking_only"] else "partial"
        require(original[i]["score"]==0 and original[i]["reason"]==("no" if kind=="partial" else "empty"))
        route="highspeed" if i in high and not paired else "standard"
        folder=first if i in high else STD
        counts=Counter(n=1,submitted=int(i in attempts))
        if i in scores:
            r=scores[i]
            path=PRIVATE/folder.name/"answers"/(i+".json")
            require(digest(path)==r["sha256"]==path.with_suffix(".sha256").read_text())
            record=read(path)
            require(all(r[k]==v for k,v in record["identity"].items()))
            a=record["archive"]
            require(a["model"]==read(folder/"config.json")["model"] and a["thinking"]=="max" and a["routes"] and set(a["routes"])=={"moonshotai"})
            visible=bool(a["answer"].strip())
            counts.update(dict(scored=1,visible=int(visible),empty_output=int(not visible),
                               delta=r["score"],inputs=r["input_tokens"],outputs=r["output_tokens"]))
            counts["reason_"+r["reason"]]+=1
            usage=wire.get(folder,{}).get(r["session_id"])
            if final:require(usage and usage.get("reported") and usage["reported"]==usage.get("route_ok"))
            if usage:
                counts.update({k:usage.get(k,0) for k in ("reported","priced","cost_nano")})
            evidence[i]=dict(route=route,original=v["run_id"],supplement=attempts[i],sample=1,session=r["session_id"],
                             task=r["task_id"],archive=r["sha256"],visible=visible,reason=r["reason"],score=r["score"],kind=kind)
        breakdown.setdefault("/".join((b,kind,route)),Counter()).update(counts)
        if kind!="partial":groups["empty_original"].update(counts)
        if b=="hle_diamond":groups[route+"_hle"].update(counts)
        for k in (b,kind,"all",route):groups[k].update(counts)
    mixed={}
    for b,n in ORDER.items():
        base=[r for r in original.values() if r["benchmark"]==b]
        require(len(base)==dict(arxivmath=151,apex=12,hle_diamond=1000)[b])
        points=sum(r["score"] for r in base)
        missing=n-groups[b]["scored"]
        mixed[b]=dict(n=len(base),ordinary=points,missing=missing,known=points+groups[b]["delta"],
                      combined=None if missing else points+groups[b]["delta"])
    out=dict(at=G["now"](),attempts=len(attempts),raw_attempts=raw,raw_sessions=raw-no_session,template_failures=no_session,excluded_rejections=len(rejected)-no_session,drained=False,groups=groups,mixed=mixed,judge={p.name:judge(p) for p in (first,STD)},
             audit=sum(1 for p in (first,STD) for _ in p.glob("audit/*.json")))
    out["by_benchmark_origin_route"]=breakdown
    out["wire_by_route"]={p.name:read(p/"wire-summary.json")["all"] for p in (first,STD) if (p/"wire-summary.json").exists()}
    out["wire"]=sum((Counter(v) for v in out["wire_by_route"].values()),Counter())
    if final:
        require(scores.keys()==attempts.keys()==timing.keys() and not out["audit"])
        states={r["runId"]:r for r in G["cli"]("list","--all")}
        for rid,r in receipts.items():
            require(states[rid]["status"] in TERMINAL and states[rid]["commit"]==r["commit"])
            require((owners[rid]/"runs"/rid/"settled.json").exists())
        w=Counter(out["wire"])
        require(w["sessions"]==raw-no_session and w["counter_mismatch"]==0 and w["reported"]==w["route_ok"])
        require(w["requests"]>=raw-no_session and w["limit_ok"]==w["requests"])
        require(all(groups["all"][k]==w[k] for k in ("reported","priced","cost_nano")))
        out["drained"]=True
    if paired:
        by_benchmark={b:Counter() for b in ORDER}
        for i in high.keys() & evidence.keys():
            old=read(HS/"scores"/(i+".json"))
            require(old["run_id"]==high[i] and old["session_id"]!=evidence[i]["session"])
            by_benchmark[old["benchmark"]][str(old["score"])+"->"+str(evidence[i]["score"])]+=1
        out["highspeed_to_ordinary"]=by_benchmark
        from efficiency import events
        used=peak=reserved=0
        waves=[]
        for e in events(first):
            if e["kind"]=="snapshot":
                used=e["reserved"]
                limit=e["admission_limit"]
            if e["kind"]=="reserve":
                used+=e["count"]
                reserved+=e["count"]
                require(used<=limit<=128)
                peak=max(peak,used+128-limit)
                waves.append(dict(at=e["time"],run=e["run"],new=e["count"],reserved=used,peer_upper_bound=128-limit))
        if final:require(reserved==161)
        out["shared_capacity"]=dict(peak_upper_bound=peak,waves=waves)
    save(first/"paired.json",evidence)
    save(first/("full-reconciliation.json" if final else "progress.json"),out)
    if final and paired:
        require(read(HS/"full-reconciliation.json")["drained"])
        # The running staged scheduler verifies the original 278-empty cohort.
        # Bind its release evidence to the completed expanded cohort as well.
        require(groups["empty_original"]["scored"]==278 and groups["partial"]["scored"]==1)
        save(HS/"reconciliation.json",dict(scope="original empty answers only",attempts=278,drained=True,
             full_attempts=279,full_sha256=digest(HS/"full-reconciliation.json"),ordinary_sha256=digest(first/"full-reconciliation.json")))
    print(out["attempts"],groups["all"],mixed)


def peek():
    import json,shlex
    from usage import WIRE
    from recover import ssh
    from highspeed import encoded
    c=read(HS/"config.json")
    first=min(HS.glob("runs/*/receipt.json"),key=lambda f:read(f)["prepared"])
    receipt=read(first)
    status=G["cli"]("status",receipt["run_id"],"--json")
    sessions=[x["sessionId"] for x in status.get("result") or status["progress"]["cases"] if x.get("sessionId")]
    payload=dict(root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",sessions=sessions,limit=131072,peek=True)
    got=json.loads(ssh("python3 -c "+shlex.quote(WIRE),encoded(payload),timeout=120))
    counts=Counter()
    for v in got.values():counts.update(v)
    result=dict(at=G["now"](),run=receipt["run_id"],platform=status["status"],sessions=len(sessions),**counts)
    print(result)
    require(counts["requests"]>0 and counts["requests"]==counts["limit_ok"])
    save(HS/"first-wire.json",result)


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1:]==["peek"]:peek();sys.exit()
    require(sys.argv[1:] in ([],["final"],["paired"],["paired","final"]))
    report("final" in sys.argv,"paired" in sys.argv)
