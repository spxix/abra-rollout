"""Watch FC incidents, preserve leased artifacts first, then verify original outputs."""
import concurrent.futures as futures
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from rescue import ROOT, read, rescue, api, save

PYTHON=Path.home()/".cache/abra-leaderboard-official/venv/bin/python"


def record(p,sid,stage,**fields):
    with (p/"maintenance.jsonl").open("a") as f:
        f.write(json.dumps(dict(at=api.now(),session=sid,stage=stage,**fields))+"\n")


def grade(p,a):
    sid=a["session"]
    r=subprocess.run([PYTHON,"-B",ROOT/"fc_recovery.py",p.name,sid],capture_output=True,timeout=2800)
    return r.returncode, r.stdout.decode().strip()[:320]


def scan(p,pool,jobs,checked,attempted):
    for sid,job in list(jobs.items()):
        if job.done():
            try:
                code,result=job.result()
                record(p,sid,"finished",code=code,result=result)
            except Exception as e:
                record(p,sid,"worker_error",error=type(e).__name__)
            del jobs[sid]
    s=read(p/"status.json")
    backlog=sum(x["awaiting_grade"] for x in s["benchmarks"].values())
    for f in p.glob("audit/*.json"):
        if not f.exists():continue
        a=read(f)
        sid=a["session"]
        b=read(p/"runs"/a["run"]/"receipt.json")["benchmark"]
        if b not in ("deepswe","automation","office"):continue
        proof=p/"recovery"/a["id"]
        if sid not in checked and b!="office":
            try:
                rescue(p,a)
                checked.add(sid)
                record(p,sid,"lease_checked",preserved=(proof/"lease.json").exists())
            except Exception as e:
                record(p,sid,"lease_error",error=type(e).__name__)
                continue
        if a["disposition"]!="audit" or a["stage"]!="archive" or sid in attempted or sid in jobs:continue
        if (p/"infrastructure"/a["id"]/(a["run"]+".json")).exists():continue
        if (proof/"verification.json").exists():continue
        if len(jobs)>=min(4,16-backlog):continue
        attempted.add(sid)
        record(p,sid,"start")
        jobs[sid]=pool.submit(grade,p,a)


if __name__=="__main__":
    os.umask(0o077)
    single=ROOT/"supplement-eas-automation" if sys.argv[1:]==["--eas-automation"] else ROOT/"supplement-eas-timeout" if sys.argv[1:]==["--eas-timeout"] else None
    with ((single or ROOT)/"maintenance.lock").open("a") as lock, futures.ThreadPoolExecutor(max_workers=8) as pool:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state={}
        for p in ([single] if single else ROOT.glob("task9-*")):
            log=p/"maintenance.jsonl"
            events=[json.loads(x) for x in log.read_bytes().splitlines()] if log.exists() else []
            state[p]=({},set(),{e["session"] for e in events if e["stage"]=="start"})
        while True:
            for p,args in state.items():
                try:scan(p,pool,*args)
                except Exception as e:record(p,None,"scan_error",error=type(e).__name__)
            time.sleep(25)
