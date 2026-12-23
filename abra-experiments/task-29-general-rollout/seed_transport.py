"""Recover a rejected OpenThoughts input upload under its existing UUID."""
from wave import *
from core import archive, grade
from core.files import declared, write
from core.prepare import validate_material
from sequence import busy
from resume_run import absent
from datetime import datetime
import lane, relay, rolling, json, os, sys, time, shlex


def split(data):
    raw=data["seeds.json"]
    spec=json.loads(data["task_spec.json"])
    guest=spec["guest"]
    mount=guest["mounts"]["seeds.json"]
    custom=guest["custom_tools"]
    require(mount==dict(name="seeds.json",mode="400",sha256=sha(raw)))
    require(custom["init"]=="python3 /tmp/abra-guest/bridge.py init" and spec["solve_user"]=="root")
    require(spec["mode"]=="solve" and spec["execution_env"]=="dind" and not spec["allow_internet"])
    require(set(guest["mounts"])=={"bridge.py","seeds.json"})
    step=24*1024**2
    blocks={f"seed-{i//step}.bin":raw[i:i+step] for i in range(0,len(raw),step)}
    require(1<len(blocks)<=5 and b"".join(blocks.values())==raw)
    root="/tmp/abra-guest/"
    names=" ".join(root+k for k in blocks)
    path=root+"seeds.json"
    prefix=(f"cat {names} > {path} && chmod 400 {path} && "
            f"echo '{sha(raw)}  {path}' | sha256sum -c - >/dev/null && rm {names} && ")
    mounts={k:dict(name=k,mode="400",sha256=sha(v)) for k,v in blocks.items()}
    wire=dict(spec,guest=dict(guest,mounts={"bridge.py":guest["mounts"]["bridge.py"],**mounts},
                                custom_tools=dict(custom,init=prefix+custom["init"])))
    sent={k:v for k,v in data.items() if k!="seeds.json"}|blocks
    sent["task_spec.json"]=encoded(wire)
    require(len(sent)<=10 and all(len(v)<=step for v in sent.values()))
    validate_material(sent,wire,"dind")
    return sent


def recover(b,rid):
    marker=b/"pause-controller"
    out=b/"checks/seed-transport"/rid
    first=out/"original"
    folder=b/"runs"/rid
    proof=out/"absence.json"
    cfg=read(b/"config.json")
    approval=lane.verify_live(b)
    require(approval==read(b/"checks/dispatch.json") and "openthoughts" in approval["approved"])
    rec=read((first if first.exists() else folder)/"receipt.json")
    require(rec["run_id"]==rid and rec["kind"]=="answer" and rec["experiment"]==b.name)
    failed=b/"checks/resume"/rid
    attempt=read(failed/"attempt-1.json")
    diagnostic=read(failed/"failure-1.json")
    require(attempt["receipt"]==sha(encoded(rec)) and attempt["absent"]==404)
    require(diagnostic["checked_absence"] and not diagnostic["accepted"] and diagnostic["statuses"]==["413"])
    submissions=[read(p) for p in (first if first.exists() else folder).glob("submit-*.json")]
    require(len(submissions)==2 and all(not x["accepted"] for x in submissions))
    require(any(0<=(datetime.fromisoformat(x["at"])-datetime.fromisoformat(diagnostic["at"])).total_seconds()<2 for x in submissions))
    rows=ledger.manifest(b,campaign.BASE)
    samples=[ledger.Sample(**rec["inputs"][cid]["sample"]) for cid in rec["ids"]]
    require(all(s in rows and s.dataset=="openthoughts" and s.index==1 for s in samples))
    before=archive.inputs
    (target,)=[s for s in samples if (before(b,s,"answer","dind")/"seeds.json").stat().st_size>50*1024**2]
    data=declared(before(b,target,"answer","dind"),rows[target]["files"])
    sent=split(data)
    hashes={k:sha(v) for k,v in sent.items()}
    dest=archive.material(b,target)/("transport-"+rid)
    require(dest.parent.stat().st_mode&0o777==0o700)
    require(subprocess.run(["git","check-ignore","-q",str(dest)],cwd=WORK).returncode==0)
    for name,v in sent.items():write(dest/name,v)
    require(dest.stat().st_mode&0o777==0o700 and all(p.stat().st_mode&0o777==0o600 for p in dest.iterdir()))
    require(declared(dest,hashes)==sent)
    schedule=read(b/"schedule.json")
    campaign.verify_batch(b,cfg,schedule)
    clear=abra.preflight(cfg)
    old_meta,old_payload=controller.request(b,rows,samples,"answer",cfg,schedule,clear)
    require(old_meta==rec["inputs"] and sha(old_payload)==rec["payload_sha256"])
    def bind(root,s,kind,backend):
        if root==b and s==target and kind=="answer":
            require(backend=="dind")
            return dest
        return before(root,s,kind,backend)
    archive.inputs=controller.input_folder=grade.input_folder=bind
    bound=dict(rows)
    bound[target]=dict(rows[target],files=hashes)
    meta,payload=controller.request(b,bound,samples,"answer",cfg,schedule,clear)
    changed=[k for k in meta if meta[k]!=old_meta[k]]
    require(len(changed)==1 and meta[changed[0]]==dict(old_meta[changed[0]],files=hashes))
    expected=json.loads(old_payload)
    (case,)=[c for c in expected["cases"] if c["id"]==changed[0]]
    case["files"]=[dict(src=str(dest/k),dest=k) for k in hashes]
    require(expected==json.loads(payload))
    stamp=dict(sample=sha(encoded(vars(target))),input_bytes=len(data["seeds.json"]),parts=len(sent)-len(data)+1,
               manifest=read(b/"manifest.sha256"),original=sha(encoded(rec)),before=rows[target]["files"],
               files=hashes,after=sha(payload),run=rid,adapter=sha(Path(__file__).read_bytes()))
    freeze(out/"transport.json",stamp)
    def capacity():
        s=scheduler.snapshot(b)
        require(busy(PRIVATE/"flow") and not any(s["waiting"].values()) and not s["unknown"])
        require(rid in s["reserved_runs"] and s["unobserved"]>=len(samples))
        charge=allocation.charge(read(b.parent/"allocation.json")[b.name])
        require(charge["slots"]>=s["reserved"]["answer"]>=len(samples))
        require(all(not (b/s.path/"answer.json").exists() for s in samples))
        require(not grade.quota(cfg).paused())
    if not first.exists():
        capacity()
        if not proof.exists():freeze(proof,absent(b,rid,cfg))
        require(read(proof)["receipt"]==stamp["original"])
        freeze(marker,dict(run=rid,proof=sha(proof.read_bytes())))
        while busy(b):time.sleep(2)
    with ledger.locked(b):
        revised=dict(rec,inputs=meta,payload_sha256=sha(payload),transport=sha(encoded(stamp)))
        if not first.exists():
            capacity()
            require(abra.reconcile_absent(b,cfg,rid)==rec)
            owners=controller.owners(b,controller.receipts(b),rows)
            require(all(owners["answer",s]==rid for s in samples))
            folder.rename(first)
        freeze(folder/"receipt.json",revised)
        if not list(folder.glob("submit-*.json")):
            require(not (folder/"observed.json").exists() and marker.exists())
            capacity()
            require(abra.preflight(cfg)==clear and abra.reconcile_absent(b,cfg,rid)==revised)
            require(abra.send(b,revised,payload,grade.quota(cfg)))
        status=abra.cli("status",rid,"--json")
        require(status["runId"]==rid)
        print(abra.now(),rid,status["status"],stamp["input_bytes"],stamp["parts"],flush=True)
        if marker.exists():
            require(read(marker)==dict(run=rid,proof=sha(proof.read_bytes())))
            marker.unlink()
    # Bind only the transport manifest in this worker. All original hashes
    # remain frozen. The regular controller and certifier audit the wire bytes.
    original=ledger.manifest
    def manifest(root,*args,**kwargs):
        current=original(root,*args,**kwargs)
        if root==b:
            require(current==rows and declared(dest,hashes)==sent)
            return dict(bound)
        return current
    ledger.manifest=manifest
    if not scheduler.finished(scheduler.snapshot(b)):
        relay.predecessors=rolling.predecessors
        relay.worker(b)
    require(scheduler.finished(scheduler.snapshot(b)))
    if not (b/"evaluation.json").exists():
        with ledger.locked(b):campaign.certify(b)
    answer=read(b/target.path/"answer.json")
    require(answer["identity"]["run"]==rid)
    freeze(out/"verified.json",dict(transport=sha(encoded(stamp)),identity=answer["identity"],
           archive=answer["artifacts"]["archive_sha256"],evaluation=sha((b/"evaluation.json").read_bytes())))
    print(abra.now(),b.name,"verified",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        b=HERE/sys.argv[1]/sys.argv[2]
        with ledger.locked(PRIVATE/b.parent.name/"transport"/b.name),ledger.locked(PRIVATE/b.parent.name/"finish"/b.name):
            recover(b,sys.argv[3])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
