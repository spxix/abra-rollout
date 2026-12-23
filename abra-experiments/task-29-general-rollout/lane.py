"""A single controller for a frozen phase. Batch 2 onward has no pilots."""
from wave import *
from image_dispatch import Admission
from image_queue import CACHE
from backends import mirror as m
from concurrent.futures import ThreadPoolExecutor
import time

def verify_live(b):
    configure()
    r=b.parent
    old=root_for(1)
    c=read(r/"runtime.json")
    cfg=campaign.experiment(r)["config"]
    require(cfg["assignment"]==sha((HERE/"wave.py").read_bytes()))
    require(all(c[k]==v for k,v in read(old/"runtime.json").items() if k!="campaign"))
    require(c["source_commit"]==campaign.source_version())
    require(c["image"]==build.verified(r,c["commit"]))
    info=read(r/"preflight.json")
    require(info["before"]==sha((campaign.private(r)/"images/before.json").read_bytes()))
    require(all(info[k]==c[k] for k in ("tenant","owner","revision","commit")))
    # The shared profile can gain/lose keys. The actual payload must null ALL of
    # the current entries in both maps, irrespective of the old counts.
    clear=abra.preflight(c)
    require(set(clear)=={"env","secretEnv"} and all(v is None for group in clear.values() for v in group.values()))
    return dict(source=c["source_commit"],campaign=c["campaign"],worker=sha(Path(__file__).read_bytes()),
                clear="null-all",approved=list(campaign.experiment(r)["shards"][b.name]["units"]))

def images(b,p):
    r=b.parent
    g=Admission.__new__(Admission)
    g.root=r
    g.batch=b
    g.protocol=p
    ((g.unit,u),)=p["shards"][b.name]["units"].items()
    g.name=u["dataset"]
    require(g.name in REPOS)
    g.samples=[ledger.Sample(g.name,cid,1) for cid in u["ids"]]
    m.D=campaign.private(r)/"images"
    g.folder=m.DEST=m.D/"bindings"
    g.jobs=dict(zip(g.samples,scheduler.dependencies(p,campaign.job_list(r))[b.name],strict=True))
    g.index=CACHE/r.name/"sync/requests"
    g.checks=b/"checks/image-admission"
    g.ready={}
    g.original=campaign.binding
    g.candidates=units.candidates
    g.request=controller.request
    for j in g.jobs.values():
        ident=assets.identity(j)
        require(j["repo"]==REPOS[g.name] and not j.get("recipe"))
        path=g.path(j)/"source.json"
        if not path.exists():
            source=next((x for x in (CACHE/"t29-b01").glob("*/requests/"+ident["source_sha256"]+"/source.json")),None)
            if source:
                rec=read(source)
                require(rec["source_sha256"]==ident["source_sha256"] and rec["group"]==g.name)
                freeze(path,dict(ident,dev=rec["dev"]))
            else:
                raise FileNotFoundError()
    g.pin()
    freeze(g.checks/"plan.json",dict(dispatch=sha((HERE/"image_dispatch.py").read_bytes()),images=sha(encoded(g.by_key)),count=len(g.pins)))
    campaign.binding=g.planned
    units.candidates=g.eligible
    controller.request=g.checked_request
    return g

def run(b):
    with ledger.locked(b):
        require(not (b/"report.json").exists())
        rec=verify_live(b)
        freeze(b/"checks/dispatch.json",rec)
        prior=units.candidates
        def candidates(root,groups,progress,blocked,validated=(),denied=(),*,direct=False):
            require(root==b and set(groups)==set(rec["approved"]) and not validated and not direct and not denied)
            return prior(root,groups,progress,blocked,rec["approved"],denied,direct=False)
        units.candidates=candidates
        p=campaign.experiment(b.parent)
        g=images(b,p) if set(rec["approved"])&REPOS.keys() else None
        if not (b/"manifest.sha256").exists():
            campaign.prepare_batch(b)
        if g:
            rows=ledger.manifest(b,campaign.BASE)
            require(list(rows)==g.samples and all(rows[s]["image"]==g.pins[s]["image"] for s in rows))
            g.refresh()
        print(abra.now(),b.name,"running",flush=True)
        controller.run(b)
        if g:
            g.refresh()
            require(len(g.ready)==len(g.samples))
        print(abra.now(),b.name,"finished",flush=True)

if __name__=="__main__":
    os.umask(0o077)
    try:
        run(HERE/sys.argv[1]/sys.argv[2])
    except Exception as exc:
        failure(exc)
        sys.exit(1)
