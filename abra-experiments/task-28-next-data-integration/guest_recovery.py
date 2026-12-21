"""Verify the failed guest bootstrap, pin exactly the same three reservations on recovery."""

from core import archive, ledger, campaign, allocation, assets, prepare
from core.dispatch import TERMINAL
from core.files import read, encoded, sha, freeze
from backends import abra, mirror
from backends.abra import require
from pathlib import Path
import os, sys, json
from benchmarks import adapter

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE / "pilots/t28-openthoughts"
RUN = "57bbcbc6-e528-42aa-83c5-2b5657d6a114"
CHECK = HERE / "checks/openthoughts.startup.json"


def confirm():
    root = ORIGINAL
    batch = root / (root.name + "-1")
    require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    require(len(list(root.glob("*/runs/*/receipt.json"))) == 1)
    rec = read(batch / "runs" / RUN / "receipt.json")
    (cid,) = rec["ids"]
    s = ledger.Sample(**rec["inputs"][cid]["sample"])
    item = abra.cli("status", RUN, "--json")
    require(
        item["runId"] == RUN
        and item["status"] in TERMINAL
        and item["cleanup"]["state"] == "completed"
    )
    (r,) = item["result"]
    require(
        r["id"] == cid
        and r["state"] == "failed"
        and "PermissionError" in r["error"]
        and "/workspace" in r["error"]
    )
    require(r["stats"]["model"]["calls"] == r["stats"]["tools"]["calls"] == 0)
    path = archive.packet(batch, s, "answer") / RUN / "archive.json"
    data = read(path)
    require(
        not data["assistants"]
        and not data["http_attempts"]
        and not data["tools"]
        and not data["calls"]
    )
    require(
        not (batch / s.path / "answer.json").exists()
        and not (batch / s.path / "score.json").exists()
    )
    require(
        data["receipt"]["kill_ok"]
        and data["receipt"]["solve_user"] == "1001:1001"
        and data["answer_sha256"] == sha(b"")
    )
    require(
        data["source"]["session"] == r["sessionId"]
        and data["source"]["task"] == r["taskId"]
    )
    require(
        (batch / "runs" / RUN / "settled.json").is_file()
        and (batch / "quarantine" / s.path / "incident.json").is_file()
    )
    orig = campaign.private(root)
    control = read(root / "pilot.json")
    idx = read(orig / "index.json")
    require(
        sha(encoded(idx)) == control["index_sha256"]
        and len(idx["rows"]) == 3
        and idx["rows"][0]["id"] == s.case
    )
    require(read(orig / "images.json") == [])
    old = read(orig / "images/before.json")
    require(sha(encoded(old)) == read(root / "preflight.json")["before"])
    current = mirror.snapshot([])
    resources = mirror.reconcile(orig / "images", [], current)
    freeze(orig / "images" / ("after-" + sha(encoded(current)) + ".json"), current)
    freeze(
        CHECK,
        dict(
            run=RUN,
            session=r["sessionId"],
            task=r["taskId"],
            reason="workspace_permission_denied",
            model_calls=0,
            tools=0,
            archive=sha(path.read_bytes()),
            index_sha256=control["index_sha256"],
            stats=r["stats"],
            cleanup=item["cleanup"]["state"],
            observed=abra.now(),
            after=sha(encoded(current)),
            before=sha(encoded(old)),
            resources=resources,
        ),
    )
    print("init failure confirmed, terminal and guest released")


def check_spec():
    expected = read(HERE / "checks/openthoughts.prepared.json")
    name = "openthoughts"
    from core import pool

    binding = assets.binding(name)
    reserve = json.loads(next(pool.records(name, binding["pool_index"])))["id"]
    require(sha(reserve.encode()) == expected["reserve"])
    current = prepare.prepare_one(
        name, None, [reserve], "dind", solve_timeout_sec=10800, binding=binding
    )[reserve]
    require(
        current["files"]["task_spec.json"]
        != expected["case"]["files"]["task_spec.json"]
    )
    expected["case"]["files"]["task_spec.json"] = current["files"]["task_spec.json"]
    require(current == expected["case"])
    batch = ORIGINAL / (ORIGINAL.name + "-1")
    rec = read(batch / "runs" / RUN / "receipt.json")
    desc = next(iter(rec["inputs"].values()))
    s = ledger.Sample(**desc["sample"])
    before = read(archive.inputs(batch, s, "answer", "dind") / "task_spec.json")
    require("solve_user" not in before)
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(dir=prepare.PRIVATE) as work:
        actual = prepare.prepare_one(
            name, Path(work), [s.case], "dind", solve_timeout_sec=10800, binding=binding
        )[s.case]
        after = read(Path(work) / name / s.case / "inputs/task_spec.json")
    require(after == dict(before, solve_user="root"))
    require(
        actual["files"]
        == dict(desc["files"], **{"task_spec.json": sha(encoded(after))})
    )
    require(
        sha(encoded(read(campaign.private(ORIGINAL) / "index.json")))
        == read(CHECK)["index_sha256"]
    )
    freeze(HERE / "checks/recovered/openthoughts.prepared.json", expected)
    print("only bootstrap identity changed")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "confirm":
        confirm()
    elif sys.argv[1] == "check":
        check_spec()
