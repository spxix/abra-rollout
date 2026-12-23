"""Restore a reserved but unaccepted submission under the original UUID only."""
from wave import *
from core import reconcile
from core.errors import RolloutError
from core.dispatch import TERMINAL
from backends import platform
from sequence import busy
from datetime import datetime
import account,lane,time,re,urllib.parse,uuid


def absent(b,rid,cfg):
    try:
        abra.cli("status",rid,"--json")
    except RolloutError as e:
        require(e.http_status==404)
    else:raise ValueError()
    folder=b/"runs"/rid
    rec=read(folder/"receipt.json")
    baseline=read(root_for(1)/"checks/account-5431740752f3.json")
    require(baseline["active"]==0 and baseline["image"]==cfg["image"])
    since=datetime.fromisoformat(baseline["time"])
    page,seen,cur="runs",{},set()
    while True:
        data=platform.get(page)
        for x in data["runs"]:
            k=x["runId"]
            require(k!=rid)
            if k in seen:
                require(all(x[f]==seen[k][f] for f in ("startedAt","commit")))
            seen[k]=x
        if not data.get("cursor") or max(datetime.fromisoformat(x["startedAt"]) for x in data["runs"])<since:
            break
        require(data["cursor"] not in cur)
        cur.add(data["cursor"])
        page="runs?"+urllib.parse.urlencode({"cursor":data["cursor"]})
    live=[x for x in seen.values() if x["status"] not in TERMINAL]
    account.receipts(live,cfg)
    require(abra.reconcile_absent(b,cfg,rid)==rec)
    return dict(at=abra.now(),receipt=sha(encoded(rec)),absent=404,active=len(live),seen=len(seen),since=baseline["time"])


def run(rid):
    require(str(uuid.UUID(rid))==rid)
    (folder,)=HERE.glob("t29-b*/t29-*/runs/"+rid)
    b=folder.parents[1]
    cfg=read(b/"config.json")
    rec=read(folder/"receipt.json")
    kind=rec["kind"]
    require(kind in ("answer","verify") and rec["run_id"]==rid)
    require(read(b/"checks/dispatch.json")==lane.verify_live(b))
    def check():
        st=scheduler.snapshot(b)
        require(busy(b) and busy(PRIVATE/"flow") and rid in st["reserved_runs"] and st["unobserved"]>=len(rec["ids"]))
        require(not grade.quota(cfg).paused() and not (b/"pause-controller").exists())
        require(not (folder/"observed.json").exists() and not (folder/"settled.json").exists())
        submissions=list(folder.glob("submit-*.json"))
        require(1<=len(submissions)<3 and not any(read(f)["accepted"] for f in submissions))
        require(time.time()-max(f.stat().st_mtime for f in submissions)>30)
        require(st["reserved"][kind]>=len(rec["ids"]))
        grant=allocation.charge(read(b.parent/"allocation.json")[b.name])
        require(grant["slots" if kind=="answer" else "verification_slots"]>=st["reserved"][kind])
        return len(submissions)
    attempt=check()
    stamp=absent(b,rid,cfg)
    require(attempt==check())
    freeze(b/"checks/resume"/rid/f"attempt-{attempt}.json",dict(stamp,kind=kind,attempt=attempt))
    # Capture only HTTP status numbers for a failed transport, never the body.
    execute=abra.subprocess.run
    def observed(args,*pos,**kw):
        result=execute(args,*pos,**kw)
        if args[:3]==["abra","submit",rid] and result.returncode:
            statuses=sorted(set(re.findall(rb"\b[45][0-9]{2}\b",result.stderr)))
            freeze(b/"checks/resume"/rid/f"failure-{attempt}.json",
                   dict(at=abra.now(),statuses=[x.decode() for x in statuses],checked_absence=True,accepted=False))
        return result
    abra.subprocess.run=observed
    try:reconcile.resume(b,rid)
    finally:abra.subprocess.run=execute
    state=abra.cli("status",rid,"--json")
    require(state["runId"]==rid)
    print(abra.now(),b.name,rid,kind,state["status"],flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        rid=str(uuid.UUID(sys.argv[1]))
        with ledger.locked(PRIVATE/"resume"/rid):
            run(rid)
    except Exception as e:
        failure(e)
        sys.exit(1)
