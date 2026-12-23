"""Run the fixed ten-batch sequence under existing flow grants and shard locks."""
from pathlib import Path
import sys, os, time, fcntl, subprocess, json
from batch import HERE, PRIVATE, ledger, campaign, root_for, read, freeze, sha, encoded, require
from rolling import phase, parts, issued, proof, revised, roots
from core import grade, scheduler, allocation
from core.files import write
from backends import abra
from subscription import failure
from forecast import checkpoint
import disk_queue
from wave import configure

LOG=PRIVATE/"sequence"
HOME=Path.home()/".cache/abra-leaderboard-official/venv/bin/python"
PROCS={}
ERRORS={}
SEEN=set()


def busy(root):
    lock=root/"lock"
    if not lock.exists():return False
    with lock.open('rb') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return True
    return False


def start(key,script,*args,light=False):
    if key in PROCS or key in ERRORS:return
    cmd=[HOME,"-Bu"] if light else [sys.executable,"-Bu"]
    with (LOG/(key+".log")).open("ab") as stream:
        p=subprocess.Popen([*cmd,HERE/script,*map(str,args)],stdout=stream,stderr=subprocess.STDOUT)
    PROCS[key]=p
    print(abra.now(),"started",key,p.pid,flush=True)


def reap():
    for k,p in list(PROCS.items()):
        if p.poll() is not None:
            print(abra.now(),"exit",k,p.returncode,flush=True)
            if p.returncode:ERRORS[k]=dict(at=abra.now(),code=p.returncode)
            del PROCS[k]
    for k in list(ERRORS):
        marker=LOG/(k+".resume")
        if marker.exists():
            marker.rename(marker.with_name(k+"."+str(time.time_ns())+".resumed"))
            del ERRORS[k]


def complete(b):
    return ((b/"report.json").exists() and (b/"evaluation.json").exists()) or (b/"checks/interim-decisions.json").exists()


def drain(r):
    if not (r/"runtime.json").is_file():return False
    pending=False
    for name in campaign.experiment(r)["shards"]:
        b=r/name
        if complete(b):continue
        pending=True
        snap=scheduler.snapshot(b)
        if scheduler.finished(snap) and not (busy(b) or busy(PRIVATE/r.name/"finish"/b.name)):
            if sum(k.startswith("finish-") for k in PROCS)<4:
                start("finish-"+name,"finish_shard.py",r.name,name)
    return not pending and allocation.totals(read(r/"allocation.json"))==allocation.ZERO


def schedule(paused):
    for n in range(2,11):
        main=root_for(n)
        if checkpoint(n).exists():
            if not (main/"checks/interim-coverage.json").exists() and not busy_delivery():
                start("stage-"+main.name,"stage.py",n)
            continue
        ready=[]
        segments=parts(n)
        for part in segments:
            r=phase(n,part)
            if (r/"runtime.json").is_file():
                if part=="lead" and n>3 and not any(r.glob("checks/materials-*.json")) and not busy(PRIVATE/"fixture-worker"):
                    start("fixture-"+r.name,"materials.py",n,light=True)
                try:ready.append(drain(r))
                except Exception as e:
                    failure(e)
                    ready.append(False)
                continue
            if paused or busy(PRIVATE/r.name/"advance"):break
            if part=="fill" and n>=3 and not proof(n).exists() and not checkpoint(n-1).exists():
                if (main/"runtime.json").exists() and not busy(root_for(n-1)) and issued(main) and all(issued(t) for t in roots(n-1)):
                    start("bound-"+main.name,"headroom.py",n)
                break
            if part=="fill":
                if ("middle" in segments and not revised(n).exists() and not checkpoint(n-1).exists()
                    and not busy(root_for(n-1)) and issued(phase(n,"middle"))
                    and "bound-"+main.name not in PROCS):
                    # Tighten once more when the guaranteed work has been issued
                    # and the previous cohort has more sealed decisions.
                    closed=sum(read(b/"status.json")["planned"] for p in roots(n-1)
                               for b in p.glob("t29-*") if complete(b))
                    earlier=read(proof(n))["observed"].get("sealed",0)
                    live=allocation.totals(read(main/"allocation.json"))["slots"]
                    if closed>earlier and live<read(main/"limits.json")["limits"]["slots"]//4:
                        start("revise-"+main.name,"headroom.py",n,"revise")
                prior=checkpoint(n-1).exists() and not any(k+main.name in PROCS for k in ("bound-","revise-"))
            elif part in ("middle","late"):
                prior=issued(main) and (part=="middle" or issued(phase(n,"middle")))
            else:
                prior=n>2 and (phase(n-1,"fill")/"runtime.json").is_file()
            if prior and busy(PRIVATE/"flow"):
                start("advance-"+r.name,"rolling.py",part,n,light=True)
            break
        if len(ready)==len(segments) and all(ready) and checkpoint(n-1).exists() and not busy(main):
            start("merge-"+main.name,"settlement.py","interim",n)


def busy_delivery():
    return any(k.startswith("stage-") for k in PROCS)


def run():
    configure()
    old=campaign.experiment(root_for(1))["config"]
    q={k:grade.quota(v) for k,v in [("teacher",old["teachers"]["gemini"]["provider"]),("judge",old["judge"])]}
    seen=None
    scan=0
    while True:
        reap()
        paused=[k for k,v in q.items() if v.paused()]
        if time.monotonic()>scan:
            scan=time.monotonic()+45
            try:
                with ledger.locked(PRIVATE/"disk-monitor"):
                    for p in sorted(HERE.glob("t29-b*/runtime.json")):
                        r=p.parent
                        if r==root_for(1) or (r/"checks/interim.json").exists():continue
                        disk_queue.root_for=lambda _:r
                        disk_queue.scan(0,SEEN)
            except Exception as e:failure(e)
        schedule(bool(paused))
        trouble=dict(paused=paused,flow=busy(PRIVATE/"flow"),errors=ERRORS.copy())
        if trouble!=seen:
            state=dict(at=abra.now(),**trouble)
            write(HERE/"checks/sequence.json",encoded(state),replace=True)
            print(json.dumps(state),flush=True)
            seen=trouble
        if (HERE/"checks/2026-12-22-v1-published.json").is_file():return
        time.sleep(6)


if __name__=="__main__":
    os.umask(0o077)
    with ledger.locked(LOG):
        run()
