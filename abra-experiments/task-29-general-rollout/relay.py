"""Keep all guaranteed work runnable, preserving source order across phases."""
import os, sys, time, subprocess
from pathlib import Path
import advance, lane
from advance import HERE, PRIVATE, phase, root_for, ledger, campaign, read, require, scheduler, abra, failure


def predecessors(r):
    n=int(r.name[5:7])
    if r.name.endswith("-fill"):
        return [phase(n,"lead")]
    return [phase(n-1,"lead"),phase(n-1,"fill")]


def worker(b):
    # Original lead and early allocations keep their original admission
    # protocol. Enable the digest ledger only for new launches.
    if int(b.parent.name[5:7])>=4 or b.parent.name=="t29-b03-fill":
        import disk_admission
        stamp=b/"checks/disk-admission.json"
        advance.freeze(stamp,dict(adapter=advance.sha(Path(disk_admission.__file__).read_bytes())))
        disk_admission.install(b)
    gates=[]
    for r in predecessors(b.parent):
        other=r/(r.name+"-"+b.name.split("-")[-1])
        units=campaign.experiment(r)["shards"].get(other.name,{}).get("units",{})
        for k,u in units.items():
            gates.append((other,k,u["dataset"]))
    original=lane.units.candidates
    def ordered(root,groups,progress,blocked,*args,**kwargs):
        wait=set()
        for other,k,dataset in gates[:]:
            s=scheduler.snapshot(other)
            if k not in groups or (s and s["waiting"].get(dataset)==0 and not s.get("unknown")):
                gates.remove((other,k,dataset))
            else:
                wait.add(dataset)
        return original(root,groups,progress,set(blocked)|wait,*args,**kwargs)
    lane.units.candidates=ordered
    lane.run(b)


def start(r):
    folder=PRIVATE/r.name
    jobs={}
    def spawn(tag,script,*args):
        with (folder/(tag+".log")).open("ab") as log:
            jobs[tag]=subprocess.Popen([sys.executable,"-Bu",HERE/script,*args],stdout=log,stderr=subprocess.STDOUT)
    cfg=campaign.experiment(r)
    require(not any((r/b/"checks/dispatch.json").exists() for b in cfg["shards"]))
    for b in cfg["shards"]:
        spawn(b,"relay.py","lane",r.name,b)
    spawn("bindings","advance.py","bind",r.name)
    print(abra.now(),r.name,"started",{k:p.pid for k,p in jobs.items()},flush=True)
    while jobs:
        for tag,p in list(jobs.items()):
            if p.poll() is not None:
                print(abra.now(),tag,"exit",p.returncode,flush=True)
                del jobs[tag]
        time.sleep(5)


if __name__=="__main__":
    os.umask(0o077)
    try:
        if sys.argv[1]=="lane":
            worker(HERE/sys.argv[2]/sys.argv[3])
        else:
            n=int(sys.argv[2])
            part=sys.argv[1]
            with ledger.locked(PRIVATE/phase(n,part).name/"advance"):
                r=advance.prepared(n,part)
                if r:start(r)
    except Exception as e:
        failure(e)
        sys.exit(1)
