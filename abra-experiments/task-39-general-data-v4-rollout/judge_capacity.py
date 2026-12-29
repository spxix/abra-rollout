"""Retain existing judge attempts and pay for each new attempt under the same campaign grant."""

from core.files import sha as sha_bytes
from operate import *
from share import start

root = HERE / "t39-tools"
batch = root / (root.name + "-carbon")
with ledger.locked(batch):
    old = read(root / "offline.json")
    require(read(batch / "manifest.sha256") == old["manifest"])
    cfg = read(batch / "schedule.json")["judge"]
    limits = allocation.bound_for(root)
    require(limits["limits"] == read(CFG)["limits"])
    folder = root / "judge-slots"
    require(read(folder / "identity.json") == cfg)
    freeze(
        folder / "capacity-change.json",
        dict(
            identity=sha_bytes(encoded(cfg)),
            experiment=read(root / "experiment.sha256"),
            workers=limits["limits"]["judge_workers"],
        ),
    )
    versions = read(batch / "manifest.json")["versions"]
    changes = {
        p: sha(prepare.BASE / p)
        for p, h in versions.items()
        if sha(prepare.BASE / p) != h
    }
    require(set(changes) == {"core/ledger.py", "core/judge_slots.py"})
    receipts = controller.receipts(batch)
    freeze(
        batch / "operational-update.json",
        dict(
            manifest=old["manifest"],
            source_commit=campaign.source_version(),
            versions=changes,
            capacity=limits,
            receipts={r: sha(batch / "runs" / r / "receipt.json") for r in receipts},
        ),
    )
    ledger.manifest(batch, prepare.BASE)
    print(
        "resuming",
        len(receipts),
        sum(len(r["ids"]) for r in receipts.values()),
        flush=True,
    )
    (batch / "pause-controller").unlink(missing_ok=True)
start(root)
