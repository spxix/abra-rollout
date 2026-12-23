"""Audit only the issued supplemental lanes. Leave the original 10,000 untouched."""
from swe_mix import *
from core import trajectories,controller
from training import post_rollout
import settlement, sequence, finish_shard, resource_check, screening, disk_queue, account

LANES=(G,T/(T.name+"-smith"),T/(T.name+"-gym"))
ACTIVE=T/"post-rollout"/post_rollout.VERSION
CHECKS=T/"checks"
AUDIT=TMP/"run-audit"


def protocol():
    cfg=read(T/"runtime.json")
    abra.preflight(cfg)
    analysis_host.configure(cfg)
    p=campaign.experiment(T)
    require(p["post_rollout"]==campaign.experiment(R)["post_rollout"]==post_rollout.policy(p["config"]["judge"]))
    require(sha((TMP/"combined.json").read_bytes())==read(CHECKS/"draw.json")["combined"])
    require(not list(B.glob("runs/*")) and (B/"pause-controller").is_file())
    require(sha((HERE/"checks/collection.json").read_bytes())==read(R/"checks/draw.json")["original"])
    return p["post_rollout"]


def results(b):
    rows=ledger.manifest(b,campaign.BASE,archived=True)
    if (b/"report.json").exists():
        final=decisions.effective(b,rows)
        require(trajectories.verify_index(b,rows,read(b/"evaluation.json"))==sum(row["score"] is not None for row in final.values()))
    else:
        with ledger.locked(b):
            final=settlement.partial_decisions(b,rows,settlement.outstanding(b))
    return [(b,s,final[s]) for s in rows]


def close(b):
    require(b in LANES)
    with ledger.locked(TMP/("close-"+b.name)):
        while True:
            s=scheduler.snapshot(b)
            if (scheduler.finished(s) and not sequence.busy(b)
                    and allocation.charge(read(b.parent/"allocation.json")[b.name])==allocation.ZERO):
                break
            time.sleep(12)
        version=protocol()
        if not sequence.complete(b):
            # Keep historical startup evidence and the supplemental queue separate.
            disk_queue.summary=lambda:None
            with ledger.locked(PRIVATE/b.parent.name/"finish"/b.name):
                finish_shard.finish(b)
        require(sequence.complete(b))
        order=results(b)
        eligible=[entry for entry in order if entry[2]["selected"]]
        if eligible:
            key=sha(encoded([row["sample_sha256"] for _,_,row in eligible]))
            folder=ACTIVE/"sealed"/key
            with ledger.locked(TMP/"review"):
                freeze(folder/"review-workers.json",read(ACTIVE/"review-workers.json"))
                require(not grade.quota(campaign.experiment(T)["config"]["judge"]).paused())
                try:
                    _,report=screening.screen(folder,version,eligible,offline=(folder/"report.json").exists())
                finally:
                    for f in (folder/"cache").glob("*.json"):
                        write(ACTIVE/"interim/cache"/f.name,f.read_bytes())
                require(report["eligible"]==len(eligible))
        freeze(b/"checks/supplement-screen.json",dict(rows=len(order),eligible=len(eligible),
                sealed=key if eligible else None,report=sha(encoded(report)) if eligible else None))
        print(abra.now(),b.name,"resolved",len(order),len(eligible),flush=True)


def terminal():
    cfg=read(T/"runtime.json")
    protocol()
    with ledger.locked(AUDIT):
        while True:
            done=all(scheduler.finished(scheduler.snapshot(b)) and not sequence.busy(b) for b in LANES)
            runs={}
            counts=Counter()
            for b in LANES:
                for f in sorted(b.glob("runs/*/receipt.json")):
                    rid=f.parent.name
                    rec=read(f)
                    require(rid not in runs and rid==rec["run_id"] and rec["experiment"]==b.name)
                    require(set(rec["ids"])==set(rec["inputs"]) and rec["kind"] in ("answer","verify"))
                    require(all(rec[k]==cfg[k] for k in ("commit","image","owner","tenant")))
                    if not (f.parent/"settled.json").is_file():
                        require(not done)
                        continue
                    path=AUDIT/(rid+".json")
                    if not path.exists():
                        freeze(path,resource_check.check(f,False))
                    v=read(path)
                    require(sha(f.read_bytes())==v["receipt"] and v["cleanup"]=="completed" and v["state"] in resource_check.TERMINAL)
                    runs[rid]=v
                    counts.update(v["stats"])
                    counts[v["kind"]+"_runs"]+=1
                    counts[v["kind"]+"_cases"]+=v["cases"]
            if done:
                require(counts["answer_cases"]==140 and len(runs)==len(list(AUDIT.glob("*.json"))))
                freeze(CHECKS/"terminal-runs.json",dict(runs=runs,counts=counts))
                print(abra.now(),counts,flush=True)
                return
            time.sleep(15)


if __name__=="__main__":
    os.umask(0o077)
    try:
        configure()
        if sys.argv[1]=="terminal":terminal()
        else:close(LANES[int(sys.argv[1])])
    except Exception as e:
        failure(e)
        sys.exit(1)
