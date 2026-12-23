"""Complete each drained shard independently, charging any replays to global grants."""
import os,sys,time,json
from contextlib import ExitStack,contextmanager
from batch import HERE,PRIVATE,ledger,campaign,read,require,freeze,encoded,sha
from core import grade,replay,allocation,controller,scheduler,archive,units
from backends import abra,analysis_host
import recover,disk_queue,office_replay,lane
from subscription import failure
from prefix import LIMIT
from account import current


def scan(r):
    disk_queue.root_for=lambda _: r
    with ledger.locked(PRIVATE/"disk-monitor"):
        return disk_queue.scan(None)


def office(b):
    # Use the same root order and locks as flow. No extra reserved slot
    # disappears between checking all other roots and committing our charge.
    r=b.parent
    slot=dict(allocation.ZERO,verification_slots=1,sandbox_slots=1)
    class Global:
        ZERO=allocation.ZERO
        charge=staticmethod(allocation.charge)
        totals=staticmethod(allocation.totals)
        @staticmethod
        @contextmanager
        def transaction(root):
            require(root==r)
            while True:
                with ExitStack() as stack:
                    states={p.parent:stack.enter_context(allocation.transaction(p.parent)) for p in sorted(HERE.glob("t29-b*/runtime.json"))}
                    state,limits=states[r]
                    extra=allocation.charge(state[b.name])
                    occupied={k:sum(allocation.totals(st)[k] for st,_ in states.values()) for k in LIMIT}
                    if extra==slot or all(occupied[k]+slot[k]<=LIMIT[k] for k in ("verification_slots","sandbox_slots")):
                        yield state,limits
                        return
                time.sleep(4)
    office_replay.root_for=lambda _: r
    office_replay.allocation=Global
    office_replay.office(None)


def retry_init(b):
    with ledger.locked(b):
        cfg=read(b/"config.json")
        analysis_host.configure(cfg)
        abra.preflight(cfg)
        require(scheduler.finished(scheduler.snapshot(b)) and not (b/"decisions.json").exists())
        require(allocation.charge(read(b.parent/"allocation.json")[b.name])==allocation.ZERO)
        recs=controller.receipts(b)
        rows=ledger.manifest(b,campaign.BASE)
        missing=[s for s in rows if not (b/s.path/"answer.json").exists()]
        if not missing:
            return False
        todo=[]
        for s in missing:
            require(s.dataset=="scienceworld")
            attempts=sum(v["kind"]=="answer" and any(x["sample"]==vars(s) for x in v["inputs"].values()) for v in recs.values())
            proof=recover.evidence(b,s,rows,recs,exhausted=attempts==3)
            if attempts<3:
                todo.append(proof)
        if not todo:
            return False
        require(not grade.quota(cfg).paused())
        current(cfg)
        rec=lane.verify_live(b)
        require(rec==read(b/"checks/dispatch.json") and "scienceworld" in rec["approved"])
        require(not grade.quota(cfg).paused() and not (b/"pause-controller").exists())
        for proof in todo:
            recover.release(b,*proof)
        prior=units.candidates
        def candidates(root,groups,progress,blocked,validated=(),denied=(),*,direct=False):
            require(root==b and set(groups)==set(rec["approved"]) and not validated and not direct and not denied)
            return prior(root,groups,progress,blocked,rec["approved"],denied,direct=False)
        units.candidates=candidates
        try:
            controller.run(b)
        finally:
            units.candidates=prior
        return True


def science(b):
    for _ in range(2):
        if not retry_init(b):
            break
    # An act rejected after the recorded terminal state did not enter the
    # simulator. Recheck transitions with the publisher's own grader. Retain
    # the original failed call in the trace and admit no positive grade here.
    original=replay.recorded_score
    def recorded(root,s,meta):
        try:
            return original(root,s,meta)
        except ValueError as exc:
            if s.dataset!="scienceworld" or str(exc)!="simulation identity or action mismatch":
                raise
        from benchmarks import scienceworld
        a,files=grade.original(root,s,read(root/s.path/"answer.json")["artifacts"],"answer")
        state=json.loads(files["actions.json"])
        calls=a["calls"]
        results=a["tools"]
        count=len(state["history"])
        require(len(calls)>count and count and state["done"] is True and state["score"]!=100)
        require([x["id"] for x in calls]==[x["id"] for x in results] and len({x["id"] for x in calls})==len(calls))
        require(all(t["name"]=="act" for t in calls+results) and all(x["error"] is (i>=count) for i,x in enumerate(results)))
        ref=read(archive.material(root,s)/"reference.json")
        result=scienceworld.grade(ref,dict(a,calls=calls[:count]),files,src=None,lock=None)
        require(result["score"]==0 and result["label"]=="goal_incomplete")
        freeze(b/"checks"/"terminal"/(sha(encoded(vars(s)))+".json"),dict(
            calls=len(calls),history=count,failed_after_terminal=len(calls)-count,done=True,
            evidence=sha(files["actions.json"]),result=result,additional_generation=0))
        return result
    replay.recorded_score=recorded
    try:
        rows=ledger.manifest(b,campaign.BASE,archived=True)
        if any(not (b/s.path/"answer.json").exists() for s in rows):
            recover.audit_missing(b)
        else:
            with ledger.locked(b):
                campaign.certify(b)
    finally:
        replay.recorded_score=original


def terminal(b):
    """A filtered last turn cannot erase an already verified terminal test failure."""
    from core import decisions
    original=decisions.independent

    def resolve(root,s,meta,proof,measurement):
        try:
            return original(root,s,meta,proof,measurement)
        except ValueError as exc:
            if str(exc)!="requires audit" or s.dataset not in {"lego","nemotron"}:
                raise
        record,files=grade.original(root,s,proof,"answer")
        r=record["receipt"]
        reasons=[v.get("finish_reason") for k,v in record["wire"] if k=="abra.response"]
        require(proof["stop"]==r["stop_reason"]=="error" and proof["platform"]=="failed")
        require(reasons[-1:]==["content_filter"] and all(x=="tool_calls" for x in reasons[:-1]))
        require(record["assistants"][-1]["stopReason"]=="error" and not record["ready_conflict"])
        require(r["kill_ok"] and r["archive_verified"] and r["post_verify_status"]=="passed_transport")
        require(r["post_verify_sha256"] and r["command_exit"]==0 and not r["verifier_issues"])
        require(not grade.incomplete_reason(record) and "result.json" in files)
        raw=(archive.material(root,s)/"reference.json").read_bytes()
        require(sha(raw)==meta["reference"])
        mod,lock,_=grade.adapter(s.dataset)
        result=mod.grade(json.loads(raw),record,files,src=grade.SOURCES,lock=lock)
        require(result["score"]==0 and result["exit"]==1 and result["label"]=="tests_failed" and result["failed"]>0)
        evidence=dict(finish="content_filter",post_verify=r["post_verify_sha256"],result=sha(files["result.json"]),
                      archive=proof["archive_sha256"],score=0,additional_generation=0)
        freeze(b/"checks/terminal"/(sha(encoded(vars(s)))+".json"),evidence)
        return result,evidence
    with ledger.locked(b):
        decisions.independent=resolve
        try:campaign.certify(b)
        finally:decisions.independent=original


def finish(b):
    r=b.parent
    require(b.name in campaign.experiment(r)["shards"])
    status=scheduler.snapshot(b)
    require(scheduler.finished(status))
    with ledger.locked(b):
        require(not (b/"report.json").exists())
        require(not status["quota_paused"] and not status["judge_paused"])
        require(allocation.charge(read(r/"allocation.json")[b.name])==allocation.ZERO or b.name.endswith("-office"))
    if not (b/"evaluation.json").exists():
        if status["quarantined"] and b.name.endswith("-science"):
            science(b)
        elif status["quarantined"] and b.name.endswith("-office"):
            current(read(b/"config.json")) if abra.preflight(read(b/"config.json")) else None
            office(b)
        else:
            if status["quarantined"]:
                scan(r)
                if any(b.glob("checks/deferred/*.json")):
                    import settlement
                    with ledger.locked(b):
                        pending=settlement.outstanding(b)
                        settlement.partial_decisions(b,ledger.manifest(b,campaign.BASE,archived=True),pending)
                    return
                for f in b.glob("quarantine/*/*/*/incident.json"):
                    sample=ledger.Sample(**read(f)["sample"])
                    if not (b/sample.path/"answer.json").exists() or any(b.glob("checks/disk/*-"+sha(encoded(vars(sample)))+".json")):
                        import settlement
                        with ledger.locked(b):
                            pending=settlement.outstanding(b)
                            settlement.partial_decisions(b,ledger.manifest(b,campaign.BASE,archived=True),pending)
                        return
            if status["quarantined"] and b.name.endswith("-terminal"):
                terminal(b)
            else:
                scheduler.call(b,"certify")
    if not (b/"report.json").exists():
        scheduler.call(b,"report")
    require((b/"evaluation.json").is_file() and (b/"report.json").is_file())


if __name__=="__main__":
    os.umask(0o077)
    try:
        b=HERE/sys.argv[1]/sys.argv[2]
        with ledger.locked(PRIVATE/b.parent.name/"finish"/b.name):
            finish(b)
        print(abra.now(),b.name,"complete",flush=True)
    except Exception as e:
        failure(e)
        sys.exit(1)
