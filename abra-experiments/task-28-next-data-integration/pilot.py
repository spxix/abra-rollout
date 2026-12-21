"""Independent validation campaigns. Immutable manifests and the rollout ledger are the resume point."""

import json
import os
import subprocess
import sys
from pathlib import Path

from core import assets, pool, ledger, grade, campaign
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
    # Exercise an actual compilation or debugging task and a workbook edit.
    targets = {"lego": "compile", "nemotron": "debugging", "sheetcopilot": "cells"}
    by_stratum = {}
    for line in pool.records(name, view):
        row = json.loads(line)
        if (
            name not in ("smith", "swe_gym", "feature")
            and sha(row["id"].encode()) == tested["reserve"]
            and view["count"] > 3
        ):
            continue
        if name in targets:
            if row["stratum"] != targets[name]:
                continue
            if name == "lego" and not row["source_id"].startswith("0cd9dfc0f985"):
                continue
            return [
                dict(item=name, dataset=name, id=row["id"], material_sha256=sha(line))
            ]
        # Admission order is seeded using the source identity and 20261221.
        by_stratum.setdefault(row["stratum"], []).append(
            dict(item=name, dataset=name, id=row["id"], material_sha256=sha(line))
        )
    from expand import ORDER

    count = 3 if name in ORDER else 1
    if name in ("smith", "feature", "swe_gym"):
        proof = read(HERE / f"checks/images/{name}.bound.json")
        return [
            next(
                r
                for rows in by_stratum.values()
                for r in rows
                if sha(r["id"].encode()) == proof["job"]["case_sha256"]
            )
        ]
    result = []
    while len(result) < count and any(by_stratum.values()):
        for items in by_stratum.values():
            if items and len(result) < count:
                result.append(items.pop(0))
    require(len(result) == min(view["count"], count))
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
    if name in ("openthoughts", "multi_if", "sequor"):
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
    if name in ("openthoughts", "multi_if", "sequor"):
        require(
            sha(encoded(index))
            == read(HERE / f"checks/{name}.startup.json")["index_sha256"]
        )
    path = PRIVATE / root.name / "frozen.json"
    freeze(path, index)
    batches = [
        dict(name=root.name + "-" + str(i + 1), units=[name], take=1)
        for i in range(len(rows))
    ]
    for batch in batches[1:]:
        batch.update(pilot=batches[0]["name"])
    from expand import ORDER

    pin = BUILD / "history.json"
    updated = name not in ORDER and name != "tatqa"
    commit = read(pin)["commit"] if updated else COMMIT
    source = BUILD / "history" if updated else BUILD
    cfg = dict(
        purpose="validation",
        name=root.name,
        commit=commit,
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
    write(root / "build.json", (source / "build.json").read_bytes())
    if not (root / "runtime.json").exists():
        active = [
            x["runId"]
            for x in platform.get("runs")["runs"]
            if x["status"] not in TERMINAL
        ]
        ours = [
            f for rid in active for f in HERE.glob("**/runs/" + rid + "/receipt.json")
        ]
        require(all(read(f)["kind"] in ("answer", "verify") for f in ours))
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
            "github-tree:" + str(pin)
            if updated
            else "origin/codex/task-28-next-data-integration",
        )
    return root, batches


def execute(name):
    root, batches = prepare(name)
    if name in assets.REPOS:
        launch("sync-images", root)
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


def label_validation():
    """Classify only the pinned Task-28 runs, including both OpenThoughts starts."""
    from expand import ORDER
    from publish import private as check_private

    pilots = HERE / "pilots"
    roots = {pilots / ("t28-" + n.replace("_", "-")): n for n in ORDER}
    roots[pilots / "t28-openthoughts-recovery"] = "openthoughts"
    keys = set()
    counts = {}
    markers = {}
    with campaign.reservation_lock():
        for root, name in roots.items():
            dest = campaign.private(root)
            pilot = read(root / "pilot.json")
            protocol = read(root / "experiment.json")
            idx = dest / "index.json"
            marker = dest / "purpose.json"
            for path in (idx, dest / "owner.json", marker):
                check_private(path)
            require(
                read(dest / "owner.json") == dict(path=str(root))
                and protocol["config"] == pilot
                and sha(encoded(protocol)) == read(root / "experiment.sha256")
                and pilot["name"] == root.name
                and pilot["order"] == pilot["training"] == [name]
                and pilot["index_sha256"] == sha(idx.read_bytes())
            )
            if name in ("openthoughts", "multi_if", "sequor"):
                require(
                    pilot["index_sha256"]
                    == read(HERE / f"checks/{name}.startup.json")["index_sha256"]
                )
            run = read(HERE / "checks" / (name + ".outcomes.json"))
            rows = read(idx)["rows"]
            require(
                len(rows) == run["planned"] and all(r["dataset"] == name for r in rows)
            )
            keys.update((name, r["id"]) for r in rows)
            data = campaign.purpose_record(dest, "validation", pilot["index_sha256"])
            require(not marker.exists() or read(marker) == data)
            markers[marker] = data
            counts[root.name] = dict(
                rows=len(rows),
                index_sha256=pilot["index_sha256"],
                purpose_sha256=sha(encoded(data)),
            )
        require(
            len(keys)
            == sum(
                read(HERE / "checks" / (name + ".outcomes.json"))["planned"]
                for name in ORDER
            )
        )
        for marker, data in markers.items():
            freeze(marker, data)
    record = dict(
        campaigns=counts, rows=sum(x["rows"] for x in counts.values()), unique=len(keys)
    )
    freeze(HERE / "checks/full/validation.json", record)
    print("validation", len(counts), record["rows"], len(keys))


if __name__ == "__main__":
    os.umask(0o077)
    require(len(sys.argv) > 1)
    if sys.argv[1:] == ["--label-validation"]:
        label_validation()
    else:
        from concurrent.futures import ThreadPoolExecutor

        def run(name):
            require(name.isidentifier())
            with ledger.locked(PRIVATE / "locks" / ("t28-" + name.replace("_", "-"))):
                execute(name)

        with ThreadPoolExecutor(max_workers=len(sys.argv) - 1) as workers:
            list(workers.map(run, sys.argv[1:]))
