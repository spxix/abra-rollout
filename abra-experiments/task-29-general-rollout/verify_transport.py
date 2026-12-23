"""Apply the established transport recovery to an isolated failed verifier in global flow."""
from wave import *
from datetime import datetime
from types import SimpleNamespace
from threading import Lock
from core.files import write
import lane, sequence, contest_transport as transfer, time
from resume_run import absent


def run(b,*runs):
    require(runs and len(runs)==len(set(runs)))
    require(b.name.endswith("-contests") and sequence.busy(PRIVATE/"flow"))
    cfg=read(b/"config.json")
    approval=lane.verify_live(b)
    require(approval==read(b/"checks/dispatch.json") and approval["approved"]==["contests"])
    require(not grade.quota(cfg).paused())
    rows=ledger.manifest(b,campaign.BASE)
    require(all((b/s.path/"answer.json").is_file() for s in rows))
    # The frozen verifier accepts ten files. Four carry the task specification,
    # instruction, testlib and runner. Use at most six for the byte stream.
    original_split=transfer.split
    mutex=Lock()
    def bounded_split(data,spec,timeout):
        with mutex:
            return pack(data,spec,timeout)
    def pack(data,spec,timeout):
        raw=data["input.gz"]
        initial=transfer.PART
        step=max(initial,(len(raw)+5)//6)
        part_count=(len(raw)+step-1)//step
        if step!=initial:
            freeze(b/"checks/transport"/(sha(raw)+".json"),dict(
                raw_bytes=len(raw),sha256=sha(raw),part_bytes=step,parts=part_count,
                files=part_count+4,timeout=timeout,adapter=sha(Path(__file__).read_bytes())))
        transfer.PART=step
        try:return original_split(data,spec,timeout)
        finally:transfer.PART=initial
    transfer.split=bounded_split
    for rid in runs:
        prepare(b,rid,cfg)
    with ledger.locked(b):
        require(all((b/"verify-transport"/rid/"staged.json").exists() for rid in runs))
        resume(b,approval)


def prepare(b,rid,cfg):
    dest=b/"verify-transport"/rid
    failed=b/"checks/resume"/rid
    folder=b/"runs"/rid
    marker=b/"pause-controller"
    proof=dest/"failure.json"
    if not (dest/"staged.json").exists():
        if not proof.exists():
            rec=read(folder/"receipt.json")
            payload=sha(encoded(rec))
            require(rec["kind"]=="verify" and len(rec["ids"])==1)
            (event,)=failed.glob("failure-*.json")
            observed=read(event)
            require(observed["checked_absence"] and not observed["accepted"] and observed["statuses"]==["413"])
            previous=read(event.with_name(event.name.replace("failure-","attempt-")))
            require(previous["receipt"]==payload and previous["absent"]==404 and previous["kind"]=="verify")
            (response,)=[p for p in folder.glob("submit-*.json") if not read(p)["accepted"] and
              0<=(datetime.fromisoformat(read(p)["at"])-datetime.fromisoformat(observed["at"])).total_seconds()<2]
            freeze(proof,dict(seen=absent(b,rid,cfg),response=response.name,submit=sha(response.read_bytes()),
                              event=event.name,diagnostic=sha(event.read_bytes())))
        evidence=read(proof)
        require(sha((failed/evidence["event"]).read_bytes())==evidence["diagnostic"])
        response=folder/evidence["response"]
        if folder.exists():
            require(sha(response.read_bytes())==evidence["submit"])
        s=scheduler.snapshot(b)
        require(not any(s["waiting"].values()) and not s["unknown"] and not s["holds"])
        require(not s["reserved"].get("answer",0))
        if marker.exists() and read(marker)["run"]!=rid:
            with ledger.locked(b):
                previous=read(marker)
                old=b/"verify-transport"/previous["run"]
                require(previous["proof"]==sha((old/"failure.json").read_bytes()))
                require(read(old/"staged.json")["proof"]==sha((old/"transport.json").read_bytes()))
                write(marker,encoded(dict(run=rid,proof=sha(proof.read_bytes()))),replace=True)
        else:
            freeze(marker,dict(run=rid,proof=sha(proof.read_bytes())))
        while sequence.busy(b):time.sleep(2)
    with ledger.locked(b):
        if not (dest/"staged.json").exists():
            # Join the redacted HTTP status to the exact failed CLI exit.
            # Both original documents remain byte-for-byte immutable.
            def joined(path):
                value=read(path)
                if path.name==evidence["response"] and path.parent.name==rid:
                    require(sha(path.read_bytes())==evidence["submit"] and value["accepted"] is False)
                    value.update({k:read(failed/evidence["event"])[k] for k in ("checked_absence","statuses")})
                return value
            transfer.read=joined
            try:transfer.stage(b,rid)
            finally:transfer.read=read


def resume(b,approval):
    # Continue to use flow's global grants in place of the legacy first
    # batch grant. There is no remaining answer or new question.
    require(sequence.busy(PRIVATE/"flow"))
    transfer.allocation=SimpleNamespace(acquire=allocation.acquire)
    require(read(b/"checks/dispatch.json")==lane.verify_live(b))
    prior=units.candidates
    def candidates(root,groups,progress,blocked,validated=(),denied=(),*,direct=False):
        require(root==b and set(groups)==set(approval["approved"]) and not validated and not direct and not denied)
        return prior(root,groups,progress,blocked,approval["approved"],denied,direct=False)
    units.candidates=candidates
    before={p for p in b.glob("runs/*/receipt.json") if read(p)["kind"]=="answer"}
    transfer.run(b)
    require(before=={p for p in b.glob("runs/*/receipt.json") if read(p)["kind"]=="answer"})
    print(abra.now(),b.name,"verified",scheduler.snapshot(b)["scored"],flush=True)


if __name__=="__main__":
    os.umask(0o077)
    try:
        b=HERE/sys.argv[1]/sys.argv[2]
        with ledger.locked(PRIVATE/b.parent.name/"transport"/b.name):
            run(b,*sys.argv[3:])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
