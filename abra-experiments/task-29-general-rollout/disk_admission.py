"""Digest-scoped guard for new submissions. Keep current owners and verified artifacts."""
from batch import sha,encoded,freeze,read,require
from core import controller
from disk_queue import HOLD
import re


def disk_hold(b,rows,s,kind,holds=HOLD):
    require(kind in ("answer","verify") and s in rows)
    if rows[s]["backend"]!="dind":return False
    folder=b/s.path
    key=sha(encoded(vars(s)))
    deferred=b/"checks/deferred"/(key+".json")
    if kind=="answer":
        pin=(rows[s].get("image") or {}).get("digest")
        if not pin:
            require(not deferred.exists())
            return False
    else:
        inputs=controller.input_folder(b,s,kind,"dind")
        task=inputs/"task_spec.json"
        require(sha(task.read_bytes())==read(folder/"verify-ready.json")[task.name])
        pin=read(task)["image"].rsplit("@",1)[-1]
    require(re.fullmatch("sha256:[0-9a-f]{64}",pin))
    marker=holds/(pin[7:]+".json")
    if not marker.exists():
        require(not deferred.exists())
        return False
    record=read(marker)
    source=holds.parents[1]/record["evidence"]
    require(source.resolve().is_relative_to(holds.parents[1].resolve()) and not source.is_symlink())
    require(record["digest"]==pin and sha(source.read_bytes())==record["sha256"])
    proof=read(source)
    require(proof["digest"]==pin and proof["status"]=="await_capacity" and
            proof["signal"] in ("guest_zero_free","platform_enospc"))
    answer=folder/"answer.json"
    require(answer.is_file()==(kind=="verify"))
    require(not (folder/"score.json").exists() and not (folder/"verification.json").exists())
    freeze(deferred,dict(batch=b.parent.name,shard=b.name,dataset=s.dataset,sample=s.index,
        sample_sha256=key,case_sha256=sha(s.case.encode()),kind=kind,digest=pin,stage="before_dispatch",
        action="verify_only" if kind=="verify" else "answer",status="await_capacity",evidence=record,
        answer_sha256=sha(answer.read_bytes()) if kind=="verify" else None))
    return True


def filter_ready(b,rows,progress,groups,pending,holds=HOLD):
    # The framework's journal requires an existing UUID for every incident.
    # Before dispatch the task's deferred record is the sole persistent owner.
    def eligible(s,kind):
        if not disk_hold(b,rows,s,kind,holds):return True
        if kind=="answer":
            progress.waiting[s.dataset].pop(s,None)
        else:
            progress.unfinished.pop(s,None)
        progress.quarantine.add(s)
        return False
    return ([(k,[s for s in todo if eligible(s,"answer")],*rest) for k,todo,*rest in groups],
            [s for s in pending if eligible(s,"verify")])


def install(b):
    dispatch=controller.dispatch
    original=controller.Progress
    current=[]
    class Guarded(original):
        def __init__(self,root,rows,*args,**kwargs):
            require(root==b and not current)
            super().__init__(root,rows,*args,**kwargs)
            current.append((rows,self))
    def scoped(groups,pending,*args):
        if HOLD.is_dir() or (b/"checks/deferred").is_dir():
            rows,state=current[0]
            groups,pending=filter_ready(b,rows,state,groups,pending)
        return dispatch(groups,pending,*args)
    controller.Progress=Guarded
    controller.dispatch=scoped
