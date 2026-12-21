"""Small sequential campaigns. Immutable manifests and the rollout ledger are the resume point."""

import json
import os
import subprocess
import sys
from pathlib import Path

from core import assets, pool, ledger, grade
from core.files import encoded, freeze, read, sha, write
from backends import abra, platform
from core.dispatch import TERMINAL
from gateway import COMMIT, BUILD, TEACHER, JUDGE, HARNESS, CHECK, ROOT, HERE, require

LIMITS = dict(
    slots=1, service_slots=2, verification_slots=1, judge_workers=1, sandbox_slots=2
)
PRIVATE = ROOT / ".data/processed" / HERE.name / "pilots"


def sample(name):
    view = assets.binding(name)["pool_index"]
    tested = read(HERE / "checks" / (name + ".prepared.json"))
    by_stratum = {}
    for line in pool.records(name, view):
        row = json.loads(line)
        if sha(row["id"].encode()) == tested["reserve"] and view["count"] > 3:
            continue
        # Admission order is seeded using the source identity and 20261221.
        by_stratum.setdefault(row["stratum"], []).append(
            dict(item=name, dataset=name, id=row["id"], material_sha256=sha(line))
        )
    result = []
    while len(result) < 3 and any(by_stratum.values()):
        for items in by_stratum.values():
            if items and len(result) < 3:
                result.append(items.pop(0))
    require(len(result) == min(view["count"], 3))
    return result


def launch(action, root, *args):
    print(abra.now(), root.name, action, flush=True)
    work = PRIVATE / root.name
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (work / "controller.log").open("ab") as output:
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                HERE / "hotpot_summary.py"
                if root.name.startswith("t28-hotpot-")
                and action in ("run", "report", "retire")
                else ROOT / "general-rollout/rollout",
                action,
                root,
                *args,
            ],
            cwd=ROOT,
            stdout=output,
            stderr=output,
        )
    if proc.returncode:
        raise RuntimeError(f"{root.name} {action} failed, inspect sanitized diagnostic")


def prepare(name):
    require(read(CHECK / "controls.json")["across_roles"] == 12)
    require(not grade.quota(TEACHER).paused())
    cat = read(assets.CATALOG)
    root = HERE / "pilots" / ("t28-" + name.replace("_", "-"))
    if name == "openthoughts":
        root = root.with_name(root.name + "-recovery")
    rows = sample(name)
    index = dict(
        sources={
            "active": cat["audit_sha256"],
            "blacklist": cat["blacklist_sha256"],
            name: cat["sources"][name],
        },
        rows=rows,
    )
    if name == "openthoughts":
        require(
            sha(encoded(index))
            == read(HERE / "checks/openthoughts.startup.json")["index_sha256"]
        )
    path = PRIVATE / root.name / "frozen.json"
    freeze(path, index)
    batches = [
        dict(name=root.name + "-" + str(i + 1), units=[name], take=1)
        for i in range(len(rows))
    ]
    for batch in batches[1:]:
        batch.update(pilot=batches[0]["name"])
    cfg = dict(
        name=root.name,
        commit=COMMIT,
        index_sha256=sha(encoded(index)),
        order=[name],
        training=[name],
        teachers={"flash": dict(provider=TEACHER, batches=batches)},
        control="flash",
        judge=JUDGE,
        limits=LIMITS,
        scoring=dict(require_complete=True),
        solve_timeout_sec=10800,
    )
    freeze(root / "pilot.json", cfg)
    launch("init", root, "--index", path, "--config", root / "pilot.json")
    write(root / "build.json", (BUILD / "build.json").read_bytes())
    if not (root / "runtime.json").exists():
        active = [
            x["runId"]
            for x in platform.get("runs")["runs"]
            if x["status"] not in TERMINAL
        ]
        ours = [
            f for rid in active for f in HERE.glob("**/runs/" + rid + "/receipt.json")
        ]
        require(len(ours) <= 1 and all(read(f)["kind"] == "verify" for f in ours))
        cases = sum(
            max(
                1,
                len(
                    abra.cli("status", rid, "--json")
                    .get("progress", {})
                    .get("cases", [])
                ),
            )
            for rid in active
        )
        require(cases + 2 <= 60)
        freeze(
            root / ("account-" + sha(encoded(active))[:16] + ".json"),
            dict(active=len(active), cases=cases, task28=len(ours)),
        )
        launch(
            "build",
            root,
            "--harness",
            HARNESS,
            "--upstream",
            "origin/codex/task-28-next-data-integration",
        )
    return root, batches


def execute(name):
    root, batches = prepare(name)
    for i, spec in enumerate(batches):
        folder = root / spec["name"]
        if i:
            require((root / batches[0]["name"] / "accepted.json").exists())
        if not (folder / "evaluation.json").exists():
            launch("prepare", folder)
            if not (folder / "status.json").exists() or not (
                read(folder / "status.json")["scored"]
                or read(folder / "status.json")["quarantined"]
            ):
                require(not grade.quota(TEACHER).paused())
                launch("allocate", root, "--changes", json.dumps({folder.name: LIMITS}))
                launch("run", folder)
            status = read(folder / "status.json")
            require(status["scored"] + status["quarantined"] == 1)
            launch("certify", folder)
        if not (folder / "report.json").exists():
            launch("report", folder)
    if not (root / "training.json").exists():
        launch("deliver", root)
    launch("deliver", root, "--offline")
    for batch in batches:
        folder = root / batch["name"]
        if not (folder / "retirement.json").exists():
            launch("retire", folder)
    launch("settle", root)
    print(root.name, read(root / "training.json")["rows"], "kept", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    require(len(sys.argv) > 1)
    with ledger.locked(HERE / "pilots"):
        for name in sys.argv[1:]:
            execute(name)
