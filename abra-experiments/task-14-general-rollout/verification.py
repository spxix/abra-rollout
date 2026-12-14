"""Replay the two offline audits and continue their frozen Task-14 shard."""

import os
import sys
from pathlib import Path

from backends import abra, analysis_host
from backends.abra import require
from backends.audit import audit
from core import archive, campaign, controller, ledger
from core.errors import public
from core.files import encoded, freeze, read, sha

BATCH = Path(__file__).resolve().parent / "t14-b01/t14-text"
CONFIG = {
    "enabled": False,
    "maxRetries": 0,
    "providerRetries": 0,
    "timeoutMs": 7200000,
    "httpIdleTimeoutMs": 7200000,
}


def offline_config(a):
    # One static event is emitted on startup even when the provider is disabled.
    # Reject any request, response, extra event or tool activity.
    require(a["wire"] == [["abra.transport", CONFIG]])
    settings = a["wire"][0][1]
    require(all(type(settings[k]) is type(v) for k, v in CONFIG.items()))
    require(
        not a["http_attempts"]
        and not a["calls"]
        and not a["tools"]
        and a["receipt"]["model_requests"] == 0
    )
    return dict(a, wire=[])


def validate(a, spec, *args):
    if spec["mode"] == "verify" and a["wire"]:
        a = offline_config(a)
    return audit(a, spec, *args)


def recover(b):
    rows = ledger.manifest(b, campaign.BASE)
    c = read(b / "config.json")
    require(
        c["source_commit"]
        == campaign.source_version()
        == "d2924dac5a14e9184e077b4a765e352b4ba20f8c"
    )
    analysis_host.configure(c)
    receipts = controller.receipts(b)
    owned = controller.owners(b, receipts, rows)
    freeze(
        b / "checks/verification.json",
        {
            "manifest": read(b / "manifest.sha256"),
            "validator": sha(Path(__file__).read_bytes()),
            "settings": CONFIG,
        },
    )
    for path in (b / "quarantine/deepcoder").glob("*/*/incident.json"):
        incident = read(path)
        problem = incident["incident"]
        if (
            problem.get("stage") != "audit"
            or ["audit.py", 144] not in problem["locations"]
        ):
            continue
        s = ledger.Sample(**incident["sample"])
        rid, cid = problem["key"][1].split("/")
        rec = receipts[rid]
        run = b / "runs" / rid
        require(
            rec["kind"] == "verify"
            and owned["verify", s] == rid
            and rec["inputs"][cid]["sample"] == vars(s)
        )
        require(
            "trigger" not in incident and not (run / (cid + ".released.json")).exists()
        )
        proof = read(run / (cid + ".archive.json"))
        status = abra.cli("status", rid, "--json")
        require(status["runId"] == rid)
        (item,) = [
            i
            for i in (status.get("result") or status["progress"]["cases"])
            if i["id"] == cid
        ]
        require(
            item["taskId"] == proof["identity"]["task"]
            and item["sessionId"] == proof["identity"]["session"]
        )
        archive.validate(b, rec, item, proof)
        require(
            read(b / s.path / "verification.json")
            == read(run / (cid + ".validated.json"))
            == proof
        )
        freeze(
            run / (cid + ".transport-audit.json"),
            {
                "incident": incident,
                "archive": proof["archive_sha256"],
                "source": sha(Path(__file__).read_bytes()),
                "resubmissions": 0,
            },
        )
        path.unlink()
        print("replayed", rid, flush=True)


def main():
    os.umask(0o077)
    with ledger.locked(BATCH):
        # Only the local evidence check changes. Use the original dispatch,
        # manifest, scoring code, actual archive digests and submission UUIDs.
        archive.audit = validate
        recover(BATCH)
        (BATCH / "pause-controller").unlink(missing_ok=True)
        print(abra.now(), "resume", flush=True)
        controller.run(BATCH)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001 - emit only the reviewed public identifier
        print(public(e))
        sys.exit(1)
