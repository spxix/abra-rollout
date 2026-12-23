"""Locked, model-free comparison of the 07:09 UTC cohort and four pre-existing cases."""
import collections, json, os, re, sys, time, traceback, urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
from functools import lru_cache
from backends import abra, platform, analysis_host
from core import archive, build, ledger, prepare, controller, allocation, grade
from core.files import read, sha, encoded, freeze, write, declared
from core.dispatch import TERMINAL
from backends.abra import require

HERE=Path(__file__).resolve().parent
D=HERE.parent
OUT=HERE/"evidence"
PIN=read(prepare.BASE/"benchmarks/swe_gym/source.json")["verifier_files"]
ARMS=("nop","oracle","model")
CFG=read(D/"t29-b11-mix/runtime.json")
PR=prepare.PRIVATE/"experiments"
WINDOW="2026-12-23T07:09:36"
LIMIT=16

def failure(tag,e):
    print(abra.now(),tag,type(e).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]],
          getattr(e,"http_status",None),flush=True)

@lru_cache(None)
def manifest(b):
    return ledger.manifest(b,prepare.BASE,archived=True)

def cohort():
    found={}
    for p in sorted(D.glob("t29-b*/t29-*/incidents/*.json")):
        issue=read(p)
        if issue["at"][:19]>WINDOW or not issue["target"].startswith("swe_gym/"):continue
        b=p.parents[1]
        loc=b/issue["target"]
        if not (loc/"verification.json").is_file():continue
        require(issue.get("verifier_failure") in ("test_collection_error","test_target_mismatch"))
        require(not (loc/"score.json").exists() and not (loc/"adjudication.json").exists())
        s=ledger.Sample(**read(loc/"answer.json")["sample"])
        require(b/s.path==loc and s.index==1)
        key=sha(s.case.encode())[:16]
        require(key not in found)
        found[key]=(b,s,issue)
    require(len(found)==21 and sum(b.name.startswith("t29-b11") for b,s,v in found.values())==17)
    return found

def source(b,s,issue):
    c=read(b/"config.json")
    require(all(c[k]==CFG[k] for k in ("owner","tenant","image","commit","revision")))
    require(build.verified(b.parent,c["commit"])==c["image"])
    meta=manifest(b)[s]
    require(meta["backend"]=="dind")
    loc=b/s.path
    original=read(loc/"verification.json")
    require(original["platform"]=="completed" and original["usage"]["calls"]==0)
    rec=read(b/"runs"/original["identity"]["run"]/"receipt.json")
    require(rec["kind"]=="verify" and all(rec[k]==CFG[k] for k in ("owner","tenant","image","commit")))
    hashes=read(loc/"verify-ready.json")
    require(any(v["files"]==hashes and v["sample"]==vars(s) for v in rec["inputs"].values()))
    data=declared(archive.inputs(b,s,"verify","dind"),hashes)
    require(all(hashes[k]==v for k,v in PIN.items()))
    spec=json.loads(data["task_spec.json"])
    require(spec["mode"]=="verify" and spec["tools"]==[] and spec["allow_internet"] is False
            and spec["execution_env"]=="dind" and spec["timeout_sec"]==3600)
    require(spec["image"].endswith("@"+meta["image"]["digest"]))
    require(spec["verification"]["command"]=="python3 /tests/runner.py")
    fix=json.loads(data["fixture.json"])
    require(fix["kind"]=="swe_gym" and "patch" not in fix and not fix.get("mounts"))
    a=read(loc/"answer.json")["artifacts"]
    require(hashes["model.patch"]==a["files"]["model.patch"] and data["model.patch"].strip())
    raw=(archive.material(b,s)/"reference.json").read_bytes()
    require(sha(raw)==meta["reference"])
    ref=json.loads(raw)
    require(all(ref[k]==v for k,v in fix.items()) and ref["patch"])
    ar,files=grade.original(b,s,original,"verify")
    require(ar["receipt"]["verification"]==spec["verification"] and not ar["receipt"]["verifier_issues"])
    old=json.loads(files["result.json"])["model"]
    require(old.get("error")=="test_patch" or old.get("p2p",{}).get("missing",0)>0)
    info=dict(shard=b.name,repo=fix["repo"],at=issue["at"],issue=issue["verifier_failure"],
              answer=a["identity"],source=original["identity"],model_patch=hashes["model.patch"],
              input_sha256=sha(encoded(hashes)),reference_sha256=sha(raw),
              image=meta["image"]["digest"],original=old,original_result=original["files"]["result.json"])
    return info,data,ref,c,read(b/"schedule.json")

def setup():
    for p in (prepare.PRIVATE,PR):
        require(p.resolve()==p and (p.stat().st_mode&0o777)==0o700)
    obs=(HERE/"observe.py").read_bytes()
    compile(obs,"observe.py","exec")
    scope={}
    jobs=[]
    for key,(b,s,issue) in cohort().items():
        info,data,ref,c,sch=source(b,s,issue)
        scope[key]=info
        for arm in ARMS:
            r=OUT/("t29-compare-"+key+"-"+arm)
            z=ledger.Sample("swe_gym",key,1)
            packet=dict(data)
            if arm!="model": del packet["model.patch"]
            if arm=="oracle":
                packet["fixture.json"]=encoded(dict(json.loads(packet["fixture.json"]),patch=ref["patch"]))
            packet["observe.py"]=obs
            spec=json.loads(packet["task_spec.json"])
            v=spec["verification"]
            v["command"]="python3 /tests/observe.py "+arm
            v["files"]={k:dict(path="/tests/"+k,sha256=sha(raw)) for k,raw in packet.items()
                        if k not in ("instruction.md","task_spec.json")}
            packet["task_spec.json"]=encoded(spec)
            hashes={k:sha(val) for k,val in packet.items()}
            require(len(hashes)<=10)
            folder=archive.inputs(r,z,"verify","dind")
            for k,val in packet.items():
                write(folder/k,val)
                require(((folder/k).stat().st_mode&0o777)==0o600)
            declared(folder,hashes)
            freeze(r/"config.json",c)
            freeze(r/"schedule.json",sch)
            freeze(r/z.path/"verify-ready.json",hashes)
            jobs.append((key,arm,r,z))
    freeze(OUT/"scope.json",scope)
    # Start long verifications early and keep all three arms close in time.
    jobs.sort(key=lambda j: -scope[j[0]]["original"].get("p2p",{}).get("total",0))
    return jobs

def inventory():
    page="runs"
    active={}
    pages=0
    while True:
        data=platform.get(page)
        pages+=1
        for v in data["runs"]:
            if v["status"] not in TERMINAL:active[v["runId"]]=v
        if not data.get("cursor") or data["runs"][-1]["startedAt"]<"2026-12-23T05:02:31":break
        page="runs?"+urllib.parse.urlencode({"cursor":data["cursor"]})
    counts=collections.Counter()
    known=set()
    for pattern in ("task-30*/*/*/runs","task-29*/t29-b11*/*/runs","task-29*/swe-gym-diagnosis/evidence/*/runs"):
        for d in D.parent.glob(pattern):
            for f in d.iterdir():
                if f.name not in active:continue
                u=read(f/"receipt.json")
                require(u["run_id"]==f.name and u["owner"]==CFG["owner"] and u["tenant"]==CFG["tenant"])
                counts[pattern[:7]+u["kind"]]+=len(u["ids"])
                known.add(f.name)
    # Service retries have their own nested receipts.
    for item in read(D/"checks/service-retry/scope.json")["items"]:
        b=next(D.glob("t29-b*/"+item["shard"]))
        for f in (b/"runs"/item["first"]["run"]/"attempts"/item["sample_sha256"]).glob("2/*/runs/*/receipt.json"):
            if f.parent.name in active:
                u=read(f)
                require(u["owner"]==CFG["owner"] and u["run_id"]==f.parent.name)
                known.add(f.parent.name)
                counts["service"]+=len(u["ids"])
    require(known==set(active))
    return dict(at=abra.now(),pages=pages,active=len(active),held=dict(counts),digest=sha(encoded(sorted(active))))

def space():
    booked=collections.Counter()
    for p in [*D.glob("t29-b*/allocation.json"),D/"checks/service-retry/verification/allocation.json"]:
        booked.update(allocation.totals(read(p)))
    others=max(136,sum(allocation.totals(read(p))["sandbox_slots"] for p in D.parent.glob("task-30*/*/allocation.json")))
    return dict(task29=dict(booked),other=others,room=min(LIMIT,32-booked["verification_slots"]-2,
                288-booked["sandbox_slots"]-others-8))

def work(job,clear):
    key,arm,r,z=job
    with ledger.locked(r):
        if (r/"settled.json").exists():return
        c=read(r/"config.json")
        meta,payload=controller.request(r,{z:{"backend":"dind"}},[z],"verify",c,read(r/"schedule.json"),clear)
        record=json.loads(payload)
        route=json.loads(record["env"]["ABRA_MODELS_JSON"])["providers"]
        require(list(route)==["offline"] and route["offline"]["baseUrl"]==abra.OFFLINE)
        require(record["concurrency"]==record["samplesPerCase"]==1 and record["episodeTimeoutS"]==4800
                and record["deadlineS"]==8400 and record["commit"]==CFG["commit"])
        prior=list(r.glob("runs/*/receipt.json"))
        if prior:
            p,=prior
            rec=read(p)
            require(rec["payload_sha256"]==sha(payload) and rec["kind"]=="verify")
        else:
            rec=abra.reserve(r,c,"verify",meta,payload)
            print(abra.now(),"reserved",key,arm,rec["run_id"],flush=True)
            abra.send(r,rec,payload,None)
        rid=rec["run_id"]
        for i in range(1000):
            try:
                q=abra.cli("status",rid,"--json")
                require(q["runId"]==rid)
            except Exception as e:
                if i>7:raise
                time.sleep(5)
                continue
            if q["status"] in TERMINAL and q.get("cleanup",{}).get("state")=="completed":break
            time.sleep(10)
        require(q["status"]=="COMPLETED" and q["cleanup"]["state"]=="completed")
        item,=q["result"]
        require(item["stats"]["model"]["calls"]==0 and item["id"]==rec["ids"][0])
        for i in range(4):
            try:
                proof=archive.capture(r,rec,item)
                archive.validate(r,rec,item,proof)
                break
            except Exception:
                if i==3:raise
                time.sleep(5)
        a,files=grade.original(r,z,proof,"verify")
        require(a["receipt"]["model_requests"]==0 and not a["receipt"]["verifier_issues"])
        data=json.loads(files["result.json"])
        require(data["arm"]==arm)
        compact=dict(data["diagnostics"])
        missing=compact.pop("missing",[])
        raw=data["result"]
        require(len(missing)==raw.get("p2p",{}).get("missing",0))
        compact.update(missing_set=sha(encoded([v[0] for v in missing])),matching_sets=sha(encoded([v[:2] for v in missing])))
        freeze(r/"settled.json",dict(case=key,arm=arm,identity=proof["identity"],result=raw,diagnostics=compact,
                                    digest=proof["files"]["result.json"],cleanup=q["cleanup"]["state"],
                                    model_calls=0,verified=sha(encoded(proof)),timing=proof["timing"]))
        print(abra.now(),"done",key,arm,raw.get("error","tests"),len(missing),flush=True)

def run(launch):
    os.umask(0o077)
    with ledger.locked(OUT):
        clear=abra.preflight(CFG)
        analysis_host.configure(CFG)
        jobs=setup()
        obs=inventory()
        s=space()
        print(abra.now(),len(jobs),obs,s,flush=True)
        require(sum(obs["held"].values())+LIMIT<=288)
        audit=dict(when=abra.now(),source=CFG["commit"],image=CFG["image"],env_cleared={k:len(v) for k,v in clear.items()},
                   locks=PIN,scope=sha((OUT/"scope.json").read_bytes()),observer=sha((HERE/"observe.py").read_bytes()),
                   controller=sha(Path(__file__).read_bytes()),identity_checked=True,inventory=obs,budget=s,
                   platform="eval-pre",cli="0.1.14",node="24.22.3",mode="offline verification",limit=LIMIT,
                   sessions=len(jobs),episode=4800,deadline=8400,submission=launch)
        freeze(OUT/"checks"/(sha(encoded(audit))[:16]+".json"),audit)
        if not launch:return
        todo=[j for j in jobs if not (j[2]/"settled.json").exists()]
        todo.sort(key=lambda j:not bool(list(j[2].glob("runs/*/receipt.json"))))
        futures={}
        failed=[]
        with ThreadPoolExecutor(LIMIT) as pool:
            while todo or futures:
                capacity=space()["room"]-len(failed)
                while todo and len(futures)<capacity:
                    j=todo.pop(0)
                    futures[pool.submit(work,j,clear)]=j
                if not futures:
                    if len(failed)>=LIMIT:break
                    time.sleep(10)
                    continue
                complete,_=wait(futures,timeout=15,return_when=FIRST_COMPLETED)
                for f in complete:
                    j=futures.pop(f)
                    try:f.result()
                    except Exception as e:
                        failure(j[:2],e)
                        failed.append(j)
        print(abra.now(),"settled",len(list(OUT.glob("*/settled.json"))),"failed",len(failed),flush=True)
        require(not failed and not todo)

if __name__=="__main__":
    try:run(sys.argv[1:]==["--run"])
    except Exception as e:
        failure("comparison",e)
        sys.exit(1)
