"""Share Task-29 capacity across concurrent work, giving new SWE submissions priority."""
from service_retry import *
from swe_mix import B,R,T
from contextlib import ExitStack
import flow,signal

VERIFY=SCOPE/"verification"
ROOTS=(T,R)
PRIOR=(root_for(2),root_for(4))


def take_over(pid):
    # Only replace this task's sole allocation writer, between transactions.
    # Applied and retained capacity remains in force throughout the handoff.
    with ExitStack() as stack:
        for r in ROOTS:stack.enter_context(allocation.transaction(r))
        path=Path("/proc")/str(pid)
        require((path/"cwd").resolve()==WORK and (path/"fd/3").resolve()==PRIVATE/"flow/lock")
        require((path/"cmdline").read_bytes().split(b"\0")[1:]==[b"-Bu",b"-",b""])
        require(not (path/"task"/str(pid)/"children").read_text().strip())
        os.kill(pid,signal.SIGTERM)
        for _ in range(50):
            if not path.exists():return
            time.sleep(.05)
        require(not (path/"fd/3").exists())


def watch(cases):
    specs={r/k:v for r in ROOTS for k,v in campaign.experiment(r)["config"]["grants"].items() if r/k!=B}
    probes=[flow.Probe(r,flow.LEVELS) for r in ROOTS]
    log=T/"checks/global.jsonl"
    cap=json.loads(log.read_text().splitlines()[-1])["target"]
    probes[0].ceiling=cap
    targets={x["sample_sha256"]:directory(b,x) for b,s,x,m in cases}
    positions={x["sample_sha256"]:s for b,s,x,m in cases}
    next_measure=0
    while True:
        with ExitStack() as stack:
            old=[stack.enter_context(allocation.transaction(r))[0] for r in PRIOR]
            tx={r:stack.enter_context(allocation.transaction(r)) for r in ROOTS}
            credits=stack.enter_context(allocation.transaction(VERIFY))[0]
            require(all(limits==LIMIT for _,limits in tx.values()))
            state={r/k:v for r,(st,_) in tx.items() for k,v in st.items()}
            meta={b:(spec,scheduler.snapshot(b)) for b,spec in specs.items()}
            active=sum((Counter(allocation.totals(st)) for st in old+[credits]),Counter())
            space={k:n-active[k] for k,n in dict(LIMIT,slots=cap).items()}
            flow.assign(state,meta,space,cap)
            booked=allocation.totals(state)
            require(all(v+active[k]<=LIMIT[k] for k,v in booked.items()) and allocation.charge(state[B])==allocation.ZERO)
            spare=min(space[k]-booked[k] for k in ("verification_slots","sandbox_slots"))
            for h,folder in targets.items():
                path=folder/positions[h].path
                if (path/"score.json").exists():
                    credits[h]["target"]=allocation.ZERO
                elif (path/"verify-ready.json").exists() and spare>0 and allocation.charge(credits[h])==allocation.ZERO:
                    credits[h]["target"]=dict(allocation.ZERO,verification_slots=1,sandbox_slots=1)
                    spare-=1
        done=all(scheduler.finished(v) for _,v in meta.values()) and booked==allocation.ZERO
        if done or time.monotonic()>=next_measure:
            next_measure=time.monotonic()+15
            counts=sum((p.counters() for p in probes),Counter())
            counts["ready"]=0
            for _,v in meta.values():
                if not v:continue
                counts.update(scored=v["scored"],archive=v["archive_backlog"],verify_wait=v["verify_backlog"],
                              unobserved=v["unobserved"],judge_paused=int(v["judge_paused"]),
                              ready=sum(u["waiting"] for u in v["unit_status"].values() if not u["blocked"]))
                counts.update({"platform_"+k:v for k,v in v["states_by_lane"].get("answer",{}).items()})
            target,reason,window=probes[0].evaluate(cap,time.monotonic(),counts)
            with log.open("a") as out:
                print(json.dumps(dict(at=abra.now(),slots=cap,target=target,booked=booked,prior=active,reason=reason,
                    counts=counts,window=window,done=done)),file=out,flush=True)
                os.fsync(out.fileno())
            cap=target
        if done and not sum(active.values()) and all((p/positions[h].path/"score.json").exists() for h,p in targets.items()):
            return
        time.sleep(3)


def verify(z):
    b,s,x,meta=z
    h=x["sample_sha256"]
    folder=directory(b,x)
    while not (folder/s.path/"score.json").exists():
        credit=allocation.charge(read(VERIFY/"allocation.json")[h])
        if credit["verification_slots"]==credit["sandbox_slots"]==1:
            require((folder/s.path/"verify-ready.json").exists() and (folder/s.path/"answer.json").exists())
            attempt(z,"verify")
            return
        time.sleep(5)


if __name__=="__main__":
    os.umask(0o077)
    try:
        configure()
        cases=list(samples())
        require(Counter(s.dataset for b,s,x,m in cases)==SOURCES)
        require(all(read(directory(b,x)/"parent.json")["first"]==x["identity"] for b,s,x,m in cases))
        if sys.argv[1]=="watch":
            VERIFY.mkdir(mode=0o700,exist_ok=True)
            allocation.init(VERIFY,[x["sample_sha256"] for b,s,x,m in cases],LIMIT)
            if len(sys.argv)>2:take_over(int(sys.argv[2]))
            with ledger.locked(PRIVATE/"flow"):watch(cases)
        elif sys.argv[1]=="verify":
            with ThreadPoolExecutor(6) as workers:list(workers.map(verify,cases))
    except Exception as e:
        failure(e)
        sys.exit(1)
