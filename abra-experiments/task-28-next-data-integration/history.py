"""Freeze the corrected dialogue runtime and audit incomplete first-turn sessions."""

from gateway import *
from backends import mirror, platform
from core import campaign, allocation
from core.dispatch import TERMINAL


def rebuild():
    pin = CHECK / "history.json"
    commit = read(pin)["commit"]
    require(not grade.quota(ROUTE).paused())
    folder = CHECK / "history"
    with ledger.locked(folder):
        build.version(HARNESS, "github-tree:" + str(pin), commit)
        config = dict(read(CHECK / "default/config.json"), commit=commit)
        clear = abra.preflight(config)
        if not controller.receipts(folder / "default"):
            active = [
                r for r in platform.get("runs")["runs"] if r["status"] not in TERMINAL
            ]
            require(not active)
            before = mirror.snapshot([])
            require(not before["sandboxes"])
            freeze(PRIVATE / "history/before.json", before)
            freeze(
                folder / "inventory.json",
                dict(
                    source=sha(pin.read_bytes()),
                    before=sha(encoded(before)),
                    at=before["at"],
                    live=0,
                    active=0,
                    cleared={
                        k: len(v) for k, v in clear.items() if k in ("env", "secretEnv")
                    },
                ),
            )
        freeze(folder / "default/config.json", config)
        build.default(folder, config)
        print(build.verified(folder, commit), flush=True)


def confirm(name):
    root = HERE / "pilots" / ("t28-" + name.replace("_", "-"))
    batch = root / (root.name + "-1")
    rec = read(next(batch.glob("runs/*/receipt.json")))
    rid = rec["run_id"]
    (cid,) = rec["ids"]
    s = ledger.Sample(**rec["inputs"][cid]["sample"])
    state = abra.cli("status", rid, "--json")
    (r,) = state["result"]
    path = archive.packet(batch, s, "answer") / rid / "archive.json"
    a = read(path)
    require(
        state["status"] in TERMINAL
        and state["cleanup"]["state"] == "completed"
        and r["id"] == cid
        and r["state"] == "failed"
        and r["error"] == "harness_error: This operation was aborted"
        and len(a["users"]) == len(a["assistants"]) == 1
        and a["receipt"]["stop_reason"] == "stop"
        and (batch / "runs" / rid / "settled.json").exists()
        and (batch / "quarantine" / s.path / "incident.json").exists()
        and allocation.totals(read(root / "allocation.json")) == allocation.ZERO
    )
    idx = read(campaign.private(root) / "index.json")
    require(
        sha(encoded(idx)) == read(root / "pilot.json")["index_sha256"]
        and idx["rows"][0]["id"] == s.case
    )
    freeze(
        HERE / f"checks/{name}.startup.json",
        dict(
            run=rid,
            session=r["sessionId"],
            task=r["taskId"],
            reason="agent_settled_closed_between_prompts",
            archive=sha(path.read_bytes()),
            index_sha256=sha(encoded(idx)),
            users=1,
            assistants=1,
            cleanup=state["cleanup"]["state"],
            observed=abra.now(),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "build":
        rebuild()
    else:
        for name in ["multi_if", "sequor"]:
            confirm(name)
