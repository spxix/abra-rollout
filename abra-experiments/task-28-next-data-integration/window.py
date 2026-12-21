"""Re-audit the archived OfficeRL file with Pi's context-dependent output budget."""

from gateway import *
from core import campaign
from pilot import launch, LIMITS
import json


def check():
    root = HERE / "pilots/t28-office-rl"
    batch = root / (root.name + "-1")
    config = read(batch / "config.json")
    analysis_host.configure(config)
    abra.preflight(config)
    folder = next(batch.glob("runs/3de9c447-236f-43c5-b37e-b77742bff210"))
    rec = read(folder / "receipt.json")
    (cid,) = rec["ids"]
    (item,) = abra.cli("status", rec["run_id"], "--json")["result"]
    require(item["id"] == cid and item["state"] == "completed")
    meta = rec["inputs"][cid]
    sample = ledger.Sample(**meta["sample"])
    path = archive.packet(batch, sample, "answer") / rec["run_id"] / "archive.json"
    a = read(path)
    proof = read(folder / (cid + ".archive.json"))
    require(sha(path.read_bytes()) == proof["archive_sha256"])
    spec = read(archive.inputs(batch, sample, "answer", "dind") / "task_spec.json")
    request = dict(
        root=analysis_host.sessions(config),
        index_only=True,
        spec=spec,
        files=meta["files"],
        **{k: item.get(k) for k in ("sessionId", "taskId", "executionId")},
    )
    (live,) = archive.fetch([request])
    for key in (
        "wire",
        "source",
        "assistants",
        "tools",
        "receipt",
        "users",
        "answer_sha256",
    ):
        require(live[key] == a[key])
    estimates = live["context_estimates"]
    actual = [v["output_limit"] for k, v in live["wire"] if k == "abra.request"]
    expected = [min(262144, max(1, 320000 - (n or 0) - 4096)) for n in estimates]
    print(
        "requests",
        len(actual),
        "clamped",
        sum(x < 262144 for x in actual),
        "differences",
        [(i, x, y) for i, (x, y) in enumerate(zip(actual, expected)) if x != y][:5],
        flush=True,
    )
    require(actual == expected)
    freeze(
        batch / sample.path / "window.json",
        dict(
            archive=proof["archive_sha256"],
            source=sha(encoded(a["source"])),
            wire=sha(encoded(a["wire"])),
            estimates=estimates,
        ),
    )
    archive.validate(batch, rec, item, proof)
    grade.original(batch, sample, proof, "answer")
    if sys.argv[1] == "check":
        return
    incident = batch / "quarantine" / sample.path / "incident.json"
    moved = folder / (cid + ".audit-incident.json")
    if incident.is_file():
        require(read(incident)["incident"]["stage"] == "audit")
        require(not moved.exists())
        incident.rename(moved)
    freeze(
        batch / "audit-replay.json",
        dict(
            manifest=read(batch / "manifest.sha256"),
            source_commit=campaign.source_version(),
            answers={
                str(sample.path): sha(
                    (batch / sample.path / "answer.json").read_bytes()
                )
            },
            incident=sha(moved.read_bytes()),
        ),
    )
    require(ledger.manifest(batch, prepare.BASE).keys() == {sample})
    launch("allocate", root, "--changes", json.dumps({batch.name: LIMITS}))
    launch("run", batch)
    for action in ("certify", "report"):
        launch(action, batch)
    launch("deliver", root)
    launch("deliver", root, "--offline")
    launch("retire", batch)
    launch("settle", root)


if __name__ == "__main__":
    with ledger.locked(PRIVATE.parent / "pilots/locks/t28-office-rl"):
        check()
