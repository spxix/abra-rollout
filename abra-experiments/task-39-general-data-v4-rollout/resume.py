"""Apply the approved capacity increase and reopen wire audits without changing any receipt."""
from operate import *
from core import archive
from core.files import sha as digest
from backends.audit import audit_wire

root = HERE / "t39-musique"
b = root / (root.name + "-carbon")
with ledger.locked(HERE / "operations"), ledger.locked(b):
    version = campaign.source_version()
    check = read(root / "offline.json")
    require(check["manifest"] == read(b / "manifest.sha256"))
    original = read(root / "limits.json")
    limits = read(CFG)["limits"]
    require(limits == dict(slots=256, verification_slots=32, judge_workers=32,
                          service_slots=0, sandbox_slots=288))
    freeze(root/"capacity-change.json",dict(campaign=read(root/"experiment.sha256"),
            before=original,limits=limits,baseline=sha(CFG)))
    versions = read(b / "manifest.json")["versions"]
    changes = {p:sha(prepare.BASE/p) for p,h in versions.items() if sha(prepare.BASE/p)!=h}
    require(set(changes)=={"core/allocation.py","core/ledger.py","backends/audit.py"})
    receipts = controller.receipts(b)
    freeze(b/"operational-update.json",dict(manifest=check["manifest"], source_commit=version,
        versions=changes,capacity=allocation.bound_for(root),
        receipts={r:sha(b/"runs"/r/"receipt.json") for r in receipts}))
    rows = ledger.manifest(b, prepare.BASE)
    model=abra.entry(read(b/"config.json"),read(b/"schedule.json"),"v4_musique",tools=True)
    model.update(contextWindow=360000,maxTokens=65536)
    todo=[]
    for path in b.glob("quarantine/*/*/*/incident.json"):
        row=read(path)
        incident=row["incident"]
        require(incident["stage"]=="audit" and ["audit.py",96] in incident["locations"])
        rid,cid=incident["target"].split("/")
        s=ledger.Sample(**row["sample"])
        require(s in rows and receipts[rid]["inputs"][cid]["sample"]==row["sample"])
        p=archive.packet(b,s,"answer")/rid/"archive.json"
        folder=b/"runs"/rid
        require(sha(p)==read(folder/(cid+".archive.json"))["archive_sha256"])
        a=read(p)
        audit_wire(a["wire"],model,True,estimates=a.get("context_estimates"))
        todo.append((path,folder/(cid+".audit-incident.json")))
    hold=b/"answer-holds/v4_musique"
    if hold.exists():
        require(read(hold) in [read(path) for path,_ in todo])
        hold.rename(b/"original-wire-hold.json")
    for path,moved in todo:
        require(not moved.exists())
        path.rename(moved)
    print("retained",len(receipts),sum(len(r["ids"]) for r in receipts.values()),"reaudit",len(todo))
    (b/"pause-controller").unlink(missing_ok=True)
run(root)
