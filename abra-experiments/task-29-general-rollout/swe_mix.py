"""Adopt the 60 Gym / 80 Smith amendment without replacing an accepted Run."""
from supplement import *
from core.files import write
import os, sys, time, threading

T = HERE/"t29-b11-mix"
TMP = PRIVATE/T.name
QUEUE = image_queue.CACHE/T.name
B = R/(R.name+"-smith")
G = R/(R.name+"-gym")


def select():
    old=read(INDEX)
    require(sha(encoded(old))==read(R/"checks/draw.json")["index_sha256"])
    bad=set(read(R/"checks/draw.json")["excluded_repos"])
    k="swe_gym"
    prev=campaign.reserved_ids([k],exclude=campaign.private(T))[k]
    require(len(prev)==105)
    ref=assets.binding(k)
    skip=assets.adapter(k,ref)[1].get("compact",{})
    extra=[]
    for line in pool.records(k,ref["pool_index"]):
        x=json.loads(line)
        if x["id"] in prev or sha(x["id"].encode()) in skip or sha(x["reference"]["repo"].lower().encode()) in bad:
            continue
        if len(extra)<37:
            extra.append(dict(dataset=k,id=x["id"],item=k,material_sha256=sha(line)))
    kept=[r for r in old["rows"] if r["item"]==k]
    smith=[r for r in old["rows"] if r["item"]=="smith"]
    require(len(kept)==23 and len(smith)==117 and len(extra)==37)
    combined=kept+extra+smith[:80]
    require(len({x["id"] for x in combined})==len({x["material_sha256"] for x in combined})==140)
    allrows=dict(sources=old["sources"],rows=combined)
    index=dict(sources=old["sources"],rows=combined[23:])
    for name,value in [("combined",allrows),("index",index)]:
        assets.check_index(value)
        freeze(TMP/(name+".json"),value)
    freeze(T/"checks/draw.json",dict(counts=dict(swe_gym=37,smith=80),total=117,index_sha256=sha(encoded(index)),
          purpose="collection",formal_reservations=dict(swe_gym=105,smith=115),relative_path=str((TMP/"index.json").relative_to(WORK)),
          catalog=sha(assets.CATALOG.read_bytes()),combined=sha(encoded(allrows)),combined_counts=dict(swe_gym=60,smith=80),
          retained=sha(encoded(kept)),withdrawn=sha(encoded(smith[80:])),withdrawn_count=37))
    print(abra.now(),"combined",Counter(x["dataset"] for x in combined),sha(encoded(allrows)),flush=True)
    return T,TMP/"index.json"


def metadata():
    select()
    m.D=QUEUE/"sync"
    analysis_host.configure(read(R/"runtime.json"))
    h=read(T/"checks/draw.json")["index_sha256"]
    jobs=assets.jobs_for("swe_gym",[x["id"] for x in read(TMP/"index.json")["rows"] if x["item"]=="swe_gym"],h)
    banned=rejected_pins()
    def one(j):
        for i in range(4):
            try:
                path,item,ref=sync_queue.source_info(m.D,j)
                pin=item["dev"]["manifest"]["sha256"]
                require(ref.endswith("@sha256:"+pin) and pin not in banned)
                require(m.digest(m.CACHE/"manifests"/pin)=="sha256:"+pin)
                return pin
            except Exception as e:
                failure(e)
                if i==3:raise
                time.sleep(5)
    with ThreadPoolExecutor(4) as executor:
        pins=list(executor.map(one,jobs))
    print(abra.now(),"resolved",len(pins),len(set(pins)),flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        configure()
        if sys.argv[1]=="metadata":metadata()
    except Exception as e:
        failure(e)
        sys.exit(1)


def amend():
    alias=R/"checks/t29-b11-issued"
    old=campaign.private(R)
    retired=old/"original-draw"
    select()
    original=read(INDEX)
    kept=dict(sources={k:v for k,v in original["sources"].items() if k!="smith"},rows=original["rows"][:23])
    replacements=read(TMP/"index.json")
    assets.check_index(kept)
    require(read(T/"checks/draw.json")["retained"]==sha(encoded(kept["rows"])))
    with ledger.locked(B),campaign.reservation_lock():
        status=scheduler.snapshot(B)
        require((B/"pause-controller").exists() and status["idle_reason"]=="paused" and not status["unknown"]
                and not status["reserved_runs"] and status["waiting"]=={"smith":117} and not list(B.glob("runs/*")))
        original_rows={x["id"] for x in kept["rows"]}
        submitted=[x["sample"]["case"] for f in G.glob("runs/*/receipt.json") if read(f)["kind"]=="answer"
                    for x in read(f)["inputs"].values()]
        require(len(submitted)==23 and set(submitted)==original_rows)
        require(sha(INDEX.read_bytes())==campaign.experiment(R)["config"]["index_sha256"])
        claimed={k:set() for k in GROUPS}
        for p in campaign.indexes():
            if p.parent in {old,campaign.private(alias),campaign.private(T)}:continue
            for x in read(p)["rows"]:
                if x["dataset"] in claimed:claimed[x["dataset"]].add(x["id"])
        require([len(claimed[k]) for k in GROUPS]==[82,115])
        require(all(x["id"] not in claimed[x["dataset"]] for x in kept["rows"]+replacements["rows"]))
        rec=dict(reason="user_requested_60_gym_80_smith",initial=sha(INDEX.read_bytes()),
            issued=sha(encoded(kept)),second=sha(encoded(replacements)),issued_owner=str(alias.relative_to(WORK)),
            withdrawn=read(T/"checks/draw.json")["withdrawn"],withdrawn_count=37,smith_attempts=0)
        freeze(B/"checks/withdrawn.json",rec)
        for root,idx in ((alias,kept),(T,replacements)):
            folder=campaign.private(root)
            freeze(folder/"owner.json",dict(path=str(root)))
            freeze(folder/"purpose.json",campaign.purpose_record(folder,"collection",sha(encoded(idx))))
            freeze(folder/"index.json",idx)
        retired.mkdir(mode=0o700,exist_ok=True)
        for name in ("index.json","purpose.json"):
            target=retired/name
            if not target.exists():
                require(read(old/name)==(original if name=="index.json" else campaign.purpose_record(old,"collection",rec["initial"])))
                os.rename(old/name,target)
        require((retired/"index.json").read_bytes()==INDEX.read_bytes())
        require([len(v) for v in campaign.reserved_ids(GROUPS).values()]==[142,195])
        freeze(T/"checks/amendment.json",rec)
    print(abra.now(),"reserved",60,80,flush=True)


def activate():
    require(read(T/"checks/amendment.json")==read(B/"checks/withdrawn.json") and (B/"pause-controller").exists())
    advance.PHASES=rolling.parts(10)
    advance.phase=rolling.phase
    advance.draw=lambda n,p:(T,TMP/"index.json")
    with ledger.locked(TMP/"advance"):
        require(advance.prepared(11,"lead")==T)
        jobs=campaign.job_list(T)
        unique={}
        for j in jobs:
            unique.setdefault(assets.identity(j)["source_sha256"],j)
        freeze(QUEUE/"jobs.json",list(unique.values()))
        freeze(T/"checks/image-queue.json",dict(sha256=sha(encoded(list(unique.values()))),
            pool=sha(assets.CATALOG.read_bytes()),unique_current=len(unique),basis=T.name,current=read(T/"checks/draw.json")["counts"]))
        folder=campaign.private(T)/"images"
        for j in jobs:
            if j["group"]!="smith":continue
            identity=assets.identity(j)
            src=identity["source_sha256"]
            dev=read(OUT/"sync/requests"/src/"source.json")["dev"]
            pin=dev["manifest"]["sha256"]
            require(pin not in rejected_pins())
            freeze(QUEUE/"sync/requests"/src/"source.json",dict(assets.identity(unique[src]),dev=dev))
            freeze(folder/"bindings"/j["group"]/j["case_sha256"]/"source.json",dict(identity,dev=dev))
        print(abra.now(),"prepared",len(jobs),len(unique),flush=True)


def route(n):
    return T if n==11 else root_for(n)


def native(slot):
    import native_queue
    image_queue.root_for=subscription.root_for=route
    native_queue.root_for=route
    folder=subscription.BASE/("slot-"+str(slot))
    with ledger.locked(TMP/("slot-"+str(slot))):
        while True:
            with m.locked(TMP/"claim"):
                pooljobs=image_queue.queue(11)[0]
                current=list(j for j in pooljobs if j["group"]=="swe_gym")
                before=read(campaign.private(T)/"images/before.json")["repos"]["swe-gym"]["tags"]
                active=False
                candidate=None
                for j in current:
                    f=QUEUE/"sync/requests"/assets.identity(j)["source_sha256"]/"source.json"
                    if not f.exists():
                        active=True
                        continue
                    data=read(f)
                    pin=data["dev"]["manifest"]["sha256"]
                    require(all(data[k]==v for k,v in assets.identity(j).items()) and j["image"].endswith("@sha256:"+pin))
                    require(pin not in rejected_pins())
                    freeze(campaign.private(T)/"images/bindings/swe_gym"/j["case_sha256"]/"source.json",data)
                    if before.get("sha-"+pin[:24])=="sha256:"+pin or (f.parent/"ready.json").exists():
                        continue
                    ownership=TMP/"claim"/(pin+".json")
                    if ownership.exists() and read(ownership)["slot"]!=slot:
                        continue
                    if not ownership.exists():
                        require(not list(subscription.BASE.glob("slot-*/"+pin+"/receipt.json")))
                        freeze(ownership,dict(slot=slot,pin=pin))
                    candidate=pin
                    break
            if candidate:
                subscription.run_one(11,slot,candidate)
            elif active:
                time.sleep(3)
            else:
                return


def bind(group):
    m.D=campaign.private(T)/"images"
    m.DEST=m.D/"bindings"
    jobs=[j for j in campaign.job_list(T) if j["group"]==group]
    require(sha((m.D/"before.json").read_bytes())==read(T/"preflight.json")["before"])
    def one(j):
        ident=assets.identity(j)
        loc=m.DEST/group/j["case_sha256"]
        src=QUEUE/"sync/requests"/ident["source_sha256"]/"source.json"
        if not src.exists():return False
        item=read(src)
        require(all(item[k]==v for k,v in ident.items() if k!="case_sha256"))
        item=dict(ident,dev=item["dev"])
        freeze(loc/"source.json",item)
        pin=item["dev"]["manifest"]["sha256"]
        repo=j["repo"]
        tag="sha-"+pin[:24]
        if m.inventory_tag(repo,tag)=="sha256:"+pin or (src.parent/"ready.json").exists():
            require(m.sync(j))
        elif group=="smith":
            # This digest was already being published by the initial phase at snapshot time.
            donor=campaign.private(R)/"images"
            proof=donor/"mirror"/repo/tag/"published.json"
            if not proof.exists():return False
            owner=read(proof.parent/"receipt.json")
            require(owner["batch"]==sha(INDEX.read_bytes()) and read(proof)["digest"]=="sha256:"+pin)
            acr=subscription.api.ACR()
            rid=acr.repository("spx-sandbox/"+repo)
            require(rid==read(proof)["repo_id"]==read(m.D/"before.json")["repos"][repo]["rid"])
            require(acr.tag(rid,tag)["digest"]=="sha256:"+pin)
            with m.locked(loc):
                freeze(loc/"publisher.json",dict(owner=R.name,source=sha(proof.read_bytes()),receipt=sha(encoded(owner))))
                if not (loc/"bound.json").exists():
                    freeze(loc/"bound.json",dict(ident,at=m.now(),image=dict(repo="spx-sandbox/"+repo,tag=tag,digest="sha256:"+pin)))
        else:return False
        assets.binding_for(j,m.DEST)
        return True
    with ledger.locked(TMP/("bind-"+group)),ThreadPoolExecutor(6) as workers:
        while jobs:
            jobs=[j for j,ready in zip(jobs,workers.map(one,jobs),strict=True) if not ready]
            if jobs:time.sleep(3)


def lane(group):
    from relay import worker
    import relay
    relay.predecessors=lambda _:rolling.roots(10)
    b=T/(T.name+"-"+group)
    for j in campaign.job_list(T):
        if j["group"]==("smith" if group=="smith" else "swe_gym"):
            path=campaign.private(T)/"images/bindings"/j["group"]/j["case_sha256"]/"source.json"
            while not path.exists():time.sleep(2)
    worker(b)


def grants():
    import flow
    from contextlib import ExitStack
    roots=(T,R)
    with ledger.locked(PRIVATE/"flow"):
        require((B/"pause-controller").is_file() and (B/"checks/withdrawn.json").is_file())
        require(all(allocation.totals(read(r/"allocation.json"))==allocation.ZERO
                    for n in range(1,11) for r in rolling.roots(n)))
        s=scheduler.snapshot(B)
        with ledger.locked(B):
            require(not any(B.glob("runs/*")) and s["idle_reason"]=="paused" and not s["unknown"])
            allocation.acquire(B,s,done=True)
        specs={r/k:v for r in roots for k,v in campaign.experiment(r)["config"]["grants"].items() if r/k!=B}
        probes=[flow.Probe(r,flow.LEVELS) for r in roots]
        log=T/"checks/global.jsonl"
        cap=LIMIT["slots"] if not log.exists() else json.loads(log.read_text().splitlines()[-1])["target"]
        probes[0].ceiling=cap
        next_measure=0
        while True:
            with ExitStack() as stack:
                tx={r:stack.enter_context(allocation.transaction(r)) for r in roots}
                require(all(limits==LIMIT for _,limits in tx.values()))
                state={r/k:v for r,(st,_) in tx.items() for k,v in st.items()}
                meta={b:(spec,scheduler.snapshot(b)) for b,spec in specs.items()}
                flow.assign(state,meta,dict(LIMIT,slots=cap),cap)
                booked=allocation.totals(state)
                require(all(v<=LIMIT[k] for k,v in booked.items()) and allocation.charge(state[B])==allocation.ZERO)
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
                    print(json.dumps(dict(at=abra.now(),slots=cap,target=target,booked=booked,reason=reason,
                        counts=counts,window=window,done=done)),file=out,flush=True)
                    os.fsync(out.fileno())
                cap=target
            if done:return
            time.sleep(3)
