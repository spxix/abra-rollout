"""Release a failed gateway-only attempt with an empty but present archive.

release-infra normally requires archive absence. Here the original archive itself
contains every 503 and the empty-answer digest. Preserve it and the original incident.
"""

import json
import os
import sys

from core import allocation, controller
from core.dispatch import TERMINAL
from gateway import (
    HERE,
    TEACHER,
    abra,
    archive,
    grade,
    prepare,
    ledger,
    require,
    freeze,
    sha,
    read,
    encoded,
)
from pilot import launch, LIMITS


def release(batch, rid):
    rows = ledger.manifest(batch, prepare.BASE)
    records = controller.receipts(batch)
    rec = records[rid]
    require(
        rec["kind"] == "answer"
        and rec["endpoint_sha256"]
        == read(batch.parent / "pilot.json")["judge"]["endpoint_sha256"]
    )
    (cid,) = rec["ids"]
    s = ledger.Sample(**rec["inputs"][cid]["sample"])
    require(
        s in rows
        and len(rows) == 1
        and controller.owners(batch, records, rows)[("answer", s)] == rid
    )
    require(len([x for x in records.values() if x["kind"] == "answer"]) <= 2)
    folder = batch / "runs" / rid
    require(
        (folder / "settled.json").is_file()
        and allocation.totals(read(batch.parent / "allocation.json")) == allocation.ZERO
    )
    require(
        not any(
            (batch / f).exists()
            for f in (
                "decisions.json",
                "retirement.json",
                s.path / "answer.json",
                s.path / "score.json",
                "answer-holds/" + s.dataset,
            )
        )
    )
    inc = batch / "quarantine" / s.path / "incident.json"
    incident = read(inc)
    require(
        incident["sample"] == vars(s)
        and incident["incident"]["key"] == ["audit", rid + "/" + cid, s.dataset]
    )
    x = abra.cli("status", rid, "--json")
    require(
        x["runId"] == rid
        and x["status"] in TERMINAL
        and x["cleanup"]["state"] == "completed"
    )
    (item,) = x["result"]
    require(
        item["id"] == cid
        and item["state"] == "failed"
        and item["error"] == "harness_error: 503 no healthy upstream"
    )
    meta = read(folder / (cid + ".archive.json"))
    at = archive.packet(batch, s, "answer") / rid
    data = read(at / "archive.json")
    require(
        meta["archive_sha256"] == sha((at / "archive.json").read_bytes())
        and data["source"]["verified"]
    )
    require(
        data["source"]["session"] == item["sessionId"]
        and data["source"]["task"] == item["taskId"]
    )
    count = len(data["http_attempts"])
    require(
        count > 0
        and item["stats"]["model"]["calls"] == item["stats"]["model"]["errors"] == count
    )
    require(
        all(t["status"] == 503 for t in data["http_attempts"])
        and not data.get("quota_exhausted")
    )
    require(
        data["receipt"]["kill_ok"]
        and data["receipt"]["stop_reason"] == "error"
        and not data["ready_matches"]
    )
    require(
        not data["calls"] and not data["tools"] and not item["stats"]["tools"]["calls"]
    )
    require(
        data["answer_sha256"] == sha(b"")
        and data["assistants"]
        and all(t["stopReason"] == "error" for t in data["assistants"])
    )
    health = read(HERE / "checks/gateway-recovery.json")
    require(
        health["at"] > read(folder / "settled.json")["at"]
        and health["http"] == 200
        and health["model"] == TEACHER["model"]
        and not grade.quota(TEACHER).paused()
    )
    proof = dict(
        run=rid,
        session=item["sessionId"],
        task=item["taskId"],
        failure="no_healthy_upstream",
        http_503=count,
        valid_responses=0,
        tools=0,
        answer_bytes=0,
        stats=item["stats"],
        recovery=health,
        archive=meta["archive_sha256"],
        sample_sha256=sha(encoded(vars(s))),
    )
    freeze(HERE / "checks" / (rid + ".incident.json"), proof)
    freeze(folder / "gateway-unavailable.json", proof)
    freeze(folder / (cid + ".quarantine.json"), incident)
    freeze(
        folder / (cid + ".released.json"),
        dict(
            run=rid,
            id=cid,
            failure="gateway_unavailable",
            infra_confirmed=True,
            no_valid_answer=True,
            proof=str((folder / "gateway-unavailable.json").relative_to(batch)),
            sha256=sha(encoded(proof)),
        ),
    )
    inc.unlink()
    print(rid, "released", count, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    root = HERE / "pilots/t28-appworld"
    batch = root / "t28-appworld-1"
    with ledger.locked(root.parent):
        with ledger.locked(batch):
            release(batch, sys.argv[1])
        launch("allocate", root, "--changes", json.dumps({batch.name: LIMITS}))
        launch("run", batch)
