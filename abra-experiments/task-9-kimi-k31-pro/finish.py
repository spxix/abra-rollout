"""Reconcile all attempts before invoking the unchanged whole-batch FC retirement."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from attempts import ROOT, OUT, PIN, authorization, digest, ledger, read, reader, require
from compare import BASE, load

CODE = ROOT.parents[1] / "general-eval"
sys.path.insert(0, str(CODE))
from cloud import api, retire
from cloud.resources import save
from dispatch import TERMINAL
import summary


def reconcile():
    stop=OUT/"budget-stop"
    ended=(stop/"decision.json").exists()
    records, first, selected = ledger(complete=not ended)
    total=sum(len(r["ids"]) for r in records.values())
    require(total==(1858 if ended else 2417))
    require({i for i in first if first[i] != selected[i]} == set(authorization()))
    version = OUT/"versions"/(PIN+".json")
    require(digest(version)==PIN)
    for path in (CODE/"summary.py", CODE/"dispatch.py", *sorted((CODE/"cloud").glob("*.py"))):
        require(digest(path)==read(version)["files"][path.name])
    subprocess.run([Path.home()/".cache/abra-leaderboard-official/venv/bin/python","-B","-c",
                    f"from retry import verify; verify(complete={not ended})"], cwd=ROOT, check=True)
    _, baseline = load(BASE)
    rows = {i: records[rid]["inputs"][i] for i,rid in selected.items()}
    canceled={}
    if ended:
        from cancellation import audit
        canceled=audit()
        partial=read(stop/"interrupted-states.json")
        require(partial.keys()=={i for i,v in canceled.items() if v["session"]})
        require(all(v["session"]==canceled[i]["session"] and v["run"]==selected[i] and
                    digest(api.PRIVATE/OUT.name/"budget-stop"/v["session"]/"world_state.json")==v["sha256"]
                    for i,v in partial.items()))
        missing=baseline.keys()-rows.keys()
        require(len(missing)==559 and all(baseline[i]["benchmark"]=="automation" for i in missing))
        rows.update({i:dict(benchmark="automation") for i in missing})
    require(rows.keys()==baseline.keys())
    require(all(meta["benchmark"]==baseline[i]["benchmark"] for i,meta in rows.items()))
    runs = json.loads(subprocess.check_output(["abra","list","--all"],stderr=subprocess.DEVNULL,timeout=120))
    states = {r["runId"]:r for r in runs}
    for rid,r in records.items():
        require(states[rid]["status"] in TERMINAL and states[rid]["commit"]==r["commit"])
        folder=OUT/"runs"/rid
        settled=folder/"settled.json"
        require(settled.exists() or (ended and r["benchmark"]=="automation"))
        obs=read(folder/"observed.json")
        require(obs["status"] in TERMINAL)
        require(len(obs["cases"])==len(r["ids"]) and {x["id"] for x in obs["cases"]}==set(r["ids"]))
        for case in obs["cases"]:
            i=case["id"]
            require(case["sample"]==1)
            if selected[i]!=rid:continue
            path=OUT/"scores"/(i+".json")
            if i in canceled:
                require(case["state"]=="canceled" and canceled[i]["run"]==rid and not path.exists())
                continue
            if not path.exists():
                require(read(OUT/"audit"/path.name)["disposition"]=="judge_exhausted")
                continue
            score=read(path)
            require(score["run_id"]==rid and score["session_id"]==case["sessionId"] and score["task_id"]==case["taskId"])
            archive=api.PRIVATE/OUT.name/"answers"/path.name
            require(archive.with_suffix(".sha256").read_text()==score["sha256"])
        if not settled.exists():
            save(settled,dict(at=api.now(),reason="user_budget_stop",canceled=sum(i in canceled for i in r["ids"])))
    summary.read=retire.read=reader()
    if ended:
        resolved=stop/"resolved"
        resolved.mkdir(exist_ok=True)
        for i,v in canceled.items():
            src=OUT/"audit"/(i+".json")
            dst=resolved/src.name
            require(src.exists()!=dst.exists())
            incident=read(src if src.exists() else dst)
            require(incident["id"]==i and incident["run"]==v["run"] and incident["state"]=="canceled")
            if src.exists():src.rename(dst)
        require(not list((OUT/"audit").glob("*.json")))
        scored=selected.keys()-canceled.keys()
        require(scored=={f.stem for f in OUT.glob("scores/*.json")} and len(scored)==1723)
        # Retirement requires scores only for completed slots. Keep every Run
        # and every resource ledger in the original ownership and live checks.
        projected=reader()
        def completed(path):
            value=projected(path)
            if path==OUT/"schedule.json":return dict(value,ids=sorted(scored))
            if path.name=="receipt.json" and path.parent.parent==OUT/"runs":
                ids=[i for i in value["ids"] if i in scored]
                return dict(value,ids=ids,inputs={i:value["inputs"][i] for i in ids})
            return value
        retire.read=completed
    result=summary.summary(OUT,api.PRIVATE/OUT.name,rows)
    if ended:
        g=result["benchmarks"]["automation"]
        require((g["n"],g["submitted"],g["scored"],g["points"])==(600,41,14,12))
        g.update(canceled=27,never_submitted=559,ended_by_user=True,projected_ungraded_tokens=None)
        result.update(scope_closed=True,resume=False)
    require(sum(g["missing"] for g in result["benchmarks"].values())==result["audit_files"]+(586 if ended else 0))
    save(OUT/"summary.json",result)
    save(OUT/"attempt-reconciliation.json",dict(at=api.now(),runs=len(records),attempts=total,selected=len(selected),
         canceled=len(canceled),scored=len(selected)-len(canceled),never_submitted=len(rows)-len(selected),
         selected_sha256=hashlib.sha256(json.dumps(selected,sort_keys=True).encode()).hexdigest(),
         first_sha256=hashlib.sha256(json.dumps(first,sort_keys=True).encode()).hexdigest()))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("check","retire"))
    args=parser.parse_args()
    os.umask(0o077)
    with (OUT/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        report=reconcile()
        if args.action=="retire" and not report["retirement"]:
            retire.retire(OUT)
            require(read(OUT/"retirement.json")["readback"] is True)
            report["retirement"]=True
            save(OUT/"summary.json",report)
        print("reconciled",report["sampled_and_scored"],"retired",report["retirement"])


if __name__=="__main__":
    main()
