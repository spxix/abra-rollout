"""Isolate exhausted whole-trajectory reviews. No replacement labels or additional attempts."""
from collections import defaultdict
from pathlib import Path
from core.files import sha,encoded,read,freeze
from backends.abra import require
from training import post_rollout as policy


def failures(active):
    records=defaultdict(list)
    for p in sorted(active.glob("**/attempts/*.end")):
        if read(p).get("status")!="invalid":
            continue
        q=p.with_suffix(".start")
        start=read(q)
        records[start["mode"],start["request"]].append(dict(
            path=str(p.relative_to(active)),start=sha(q.read_bytes()),end=sha(p.read_bytes())))
    return records


def screen(folder,version,ordered,*,offline=False):
    active=next(p for p in folder.parents if p.name==policy.VERSION)
    history=failures(active)
    original=policy.decide

    def pending(row,features,vote,mode,digest,evidence):
        require(len(evidence)>=3)
        record=dict(sample_sha256=row["sample_sha256"],projection=row["projection_sha256"],
                    identity=row["identity"],policy=sha(encoded(version)),mode=mode,request=digest,
                    attempts=evidence,action="exclude_pending",additional_generation=0)
        freeze(folder/"unresolved"/(row["sample_sha256"]+".json"),record)
        return dict(meta=features["meta"],credential=features["credential"],
                    all_unseen_404=features["all_unseen_404"],votes=vote,
                    anchored=None,confirmed_bins=None,reasons=["REVIEW_UNRESOLVED"],
                    review_pending=sha(encoded(record)))

    def check(row,features,records):
        require(features["projection"]==row["projection_sha256"])
        if features["credential"] or features["meta"]<15 or policy.post_scan.blind(features["all_unseen_404"]):
            return
        valid={}
        for mode in policy.PROMPTS:
            views=features["views"][mode]
            h=sha(policy.request(version["judge"]["model"],mode,views))
            path=policy.cache_path(folder,policy.cache_key(row,mode,h,version))
            if path.exists():
                valid[mode]=policy.classify(folder,version,row,mode,views,True)
            elif len(records.get((mode,h),()))>=3:
                return pending(row,features,valid,mode,h,records[mode,h])

    def decide(base,v,row,features,only_cache):
        require(base==folder and v==version and only_cache==offline)
        if history:
            outcome=check(row,features,history)
            if outcome:return outcome
        try:
            return original(base,v,row,features,only_cache)
        except ValueError as exc:
            if str(exc)!="no valid post-rollout judgment":raise
            outcome=check(row,features,failures(active))
            if not outcome:raise
            return outcome

    policy.decide=decide
    try:
        selected,report=policy.screen(folder,version,ordered,offline=offline)
    finally:policy.decide=original
    excluded={read(x)["sample_sha256"] for x in folder.glob("unresolved/*.json")}
    require(not excluded.intersection(row["sample_sha256"] for _,_,row in selected))
    require(report["reasons"].get("REVIEW_UNRESOLVED",0)==len(excluded))
    return selected,report
