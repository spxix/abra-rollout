"""Time-weighted, cross-phase telemetry. Visible sessions can also be marked queued."""
from batch import HERE,read,encoded,sha,freeze,require,root_for
from collections import Counter, defaultdict
from datetime import datetime
from itertools import pairwise
from statistics import median
import sys,os,json,math

LOG=HERE/"checks/global.jsonl"


def elapsed(a,b):
    return (datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds()


def integrate(records, last_issue=None):
    pairs=list(pairwise(records))
    gaps=[elapsed(a["at"],b["at"]) for a,b in pairs]
    require(min(gaps)>=0)
    stale=3*median(gaps)
    acc=Counter()
    why=Counter()
    peak=Counter()
    portions=Counter()
    alerts=Counter()
    overlap=Counter()
    examples={}
    for (a,b),dt in zip(pairs,gaps,strict=True):
        if dt>stale:
            acc["missing_seconds"]+=dt
            continue
        acc["seconds"]+=dt
        c=Counter(a["counts"])
        alerts.update({k:1 for k in ("limits","paused","unknown","held") if c[k]})
        charged=a["booked"]["slots"]
        cap=a["slots"]
        # The sampled grant precedes the workers' asynchronous snapshots.
        # Integrate separately, without subtracting the two as if simultaneous.
        fields=dict(limit=cap,charged=charged,request_reserved=c["answer"],queued=c["queued"],
                    visible=c["visible"],pending=c["pending"],trace_missing=c["missing"],
                    unobserved=c["unobserved"],ready=c["ready"],ungranted=max(0,cap-charged),
                    free=max(0,cap-c["answer"]),verification=c["verify"],judges=c["judge"])
        peak |= Counter(fields)
        acc.update({k:v*dt for k,v in fields.items()})
        ids=sorted({name[:7] for name,row in a["phases"].items() if row.get("answer")})
        for l,r in pairwise(ids):
            tag=l+"/"+r
            overlap[tag]+=dt
            examples.setdefault(tag,dict(at=a["at"],reserved={k:v.get("answer",0) for k,v in a["phases"].items() if v.get("answer")}))
        idle=fields["free"]
        if not idle:
            portions["full_seconds"] += dt
        if last_issue:
            after = min(dt, max(0, elapsed(last_issue,b["at"])))
            portions["after_dispatch_idle_slot_seconds"] += idle * after
            portions["before_dispatch_idle_slot_seconds"] += idle * (dt - after)
            if not c["ready"] and not c["paused"] and not c["unknown"]:
                portions["before_dispatch_no_ready_slot_seconds"] += idle * (dt - after)
                if 0 < c["answer"] <= 8:
                    portions["before_dispatch_few_active_slot_seconds"] += idle * (dt - after)
        if idle:
            if c["paused"]:why["quota_or_payment"]+=idle*dt
            elif c["unknown"]:why["unconfirmed"]+=idle*dt
            else:
                why["reported_ready"]+=min(idle,c["ready"])*dt
                why["no_reported_ready"]+=max(0,idle-c["ready"])*dt
    require(math.isclose(sum(why.values()),acc["free"],abs_tol=.001))
    start,end=records[0],records[-1]
    sec=acc["seconds"]
    return dict(first=start["at"],last=end["at"],samples=len(records),observed_seconds=sec,
        missing_seconds=acc["missing_seconds"],max_interval=stale,peak=peak,
        time_weighted={k:round(acc[k]/sec,3) for k in peak},
        reservation_pct=round(100*acc["request_reserved"]/acc["limit"],3),
        booked_pct=round(100*acc["charged"]/acc["limit"],3),
        idle_slot_seconds=why,windows=portions,alert_samples=alerts,
        slot_targets=sorted({x["target"] for x in records}),
        adjacent_overlap_seconds=overlap,examples=examples,
        archives_delta=end["counts"].get("answers",0)-start["counts"].get("answers",0))


def summarize(seal=False):
    with LOG.open("rb") as f:
        data=f.read()
    records=[json.loads(line) for line in data.splitlines(keepends=True) if line.endswith(b"\n")]
    if seal:
        a=read(root_for(2)/"checks/cohort.json")["archive_timing"]["first_prepared"]
        z=read(root_for(10)/"checks/cohort.json")["archive_timing"]["archived_1000"]
        records=[x for x in records if a<=x["at"]<=z]
        last_issue=read(root_for(10)/"checks/cohort.json")["archive_timing"]["last_first_prepared"]
        value=integrate(records,last_issue)
        value["before_first_sample_seconds"]=elapsed(a,value["first"])
        value["after_last_sample_seconds"]=elapsed(value["last"],z)
        value["samples_sha256"]=sha(encoded(records))
        freeze(HERE/"checks/pace.json",value)
    else:value=integrate(records)
    print({k:v for k,v in value.items() if k not in ("examples","samples_sha256")})


if __name__=="__main__":
    os.umask(0o077)
    summarize(sys.argv[1:]==["seal"])
