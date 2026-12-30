"""Follow the frozen Task-40 controller through local training asset verification."""

import os
import subprocess
import sys
import traceback
from collections import Counter
from pathlib import Path

from backends import abra, analysis_host, platform
from benchmarks.traj2task.replay import interrupted, missing_export
from collect import BATCH, DATA, EXP, HERE, NAME, ROOT
from core import allocation, archive, campaign, decisions, ledger, prepare
from core.files import encoded, freeze, read, sha
from training import flash, post_rollout
from training.occ import private, upstream
from training.occ.naming import SOURCES, asset_name

sys.path.insert(0, str(HERE.parent / "task-39-general-data-v4-rollout"))
from complete import execute

WORK = DATA / "processed" / HERE.name / "occ"
VERSION = "2026-12-30-v1"


def config():
    # The archived capture label is part of each input signature. Public data
    # IDs and README titles follow the current source name independently.
    capture = EXP / "occ.json"
    label = read(capture)["items"][NAME] if capture.is_file() else SOURCES[NAME]
    return dict(
        version=VERSION,
        root=str(ROOT.parent / "general-rollout-traj"),
        campaigns=[str(EXP)],
        items={NAME: dict(name=label["name"], category="SWE 软件工程")},
        raw="eval-pre AgenticFS，按 Task-40 的 Run、Session、Task 回执定位原件。",
    )


def check():
    offline = read(EXP / "offline.json")
    abra.require(offline["source"] == read(BATCH / "config.json")["source_commit"])
    abra.require(offline["manifest"] == read(BATCH / "manifest.sha256"))
    abra.require(
        post_rollout.policy(read(EXP / "collection.json")["judge"], flash.MODEL)
        == campaign.experiment(EXP)["post_rollout"]
    )
    print("audit revision", campaign.source_version(), flush=True)
    abra.require(prepare.PRIVATE == DATA / "processed/general-rollout")
    upstream()
    subprocess.run(["git", "check-ignore", "-q", str(WORK)], cwd=ROOT, check=True)
    print(abra.now(), "local target", asset_name(VERSION, NAME), flush=True)


def recover():
    """Keep original scores and incidents. Restore one verified answer and preflight both replays."""
    cfg = read(BATCH / "config.json")
    schedule = read(BATCH / "schedule.json")
    analysis_host.configure(cfg)
    abra.preflight(cfg)
    rows = ledger.manifest(BATCH, prepare.BASE, archived=True)
    incidents = [read(f) for f in (BATCH / "quarantine").rglob("incident.json")]
    abra.require(
        Counter(q["incident"]["stage"] for q in incidents)
        == dict(archive=11, audit=1, grade=1)
    )
    for q in incidents:
        s = ledger.Sample(**q["sample"])
        info = q["incident"]
        if info["stage"] == "archive":
            missing_export(BATCH, s, info)
            continue
        if info["stage"] == "audit":
            rid, cid = info["target"].split("/")
            folder = BATCH / "runs" / rid
            receipt = read(folder / "receipt.json")
            proof = read(folder / (cid + ".archive.json"))
            status = platform.get(platform.run_path(rid))
            abra.require(status["runId"] == rid and status["status"] == "COMPLETED")
            (item,) = [i for i in status["result"] if i["id"] == cid]
            abra.require(
                receipt["inputs"][cid]["sample"] == vars(s)
                and receipt["run_id"] == proof["identity"]["run"] == rid
                and item["state"] == proof["platform"]
                and all(
                    item[k + "Id"] == proof["identity"][k] for k in ("task", "session")
                )
            )
            archive.validate(BATCH, receipt, item, proof)
        source = read(BATCH / s.path / "answer.json")["artifacts"]["source"]
        stamp = dict(interrupted(BATCH, {s: source})).get(s)
        if stamp is None:
            stamp = dict(flash.counts({s: source}, BATCH / "checks/counts"))[s]
        row = decisions.resolve(BATCH, s, rows[s], stamp, NAME, cfg, schedule)
        abra.require(
            row["replay_verified"] and row["score"] == int(info["stage"] == "audit")
        )
        abra.require(all(decisions.select(row).values()) == bool(row["score"]))
        print(abra.now(), info["stage"], row["score"], flush=True)


def verified_decisions():
    rows = ledger.manifest(BATCH, prepare.BASE, archived=True)
    result = decisions.effective(BATCH, rows)
    abra.require(len(result) == 1178)
    labels = Counter(row["score"] for row in result.values())
    abra.require(labels == {None: 11, 0: 323, 1: 844})
    ungraded = [r for r in result.values() if r["score"] is None]
    abra.require(
        all(
            r["review"]["issue"] == "patch_export_invalid_size" and not r["selected"]
            for r in ungraded
        )
    )
    errors = [r for r in result.values() if r["trace"].get("error_turns")]
    abra.require(all(not r["selected"] and not r["flash1214"] for r in errors))
    selected = sum(r["selected"] for r in result.values())
    abra.require(selected == 771 and sum(r["score"] == 1 for r in errors) == 73)
    proof = dict(
        manifest=read(BATCH / "manifest.sha256"),
        decisions=read(BATCH / "decisions.sha256"),
        planned=len(result),
        scored=labels[0] + labels[1],
        passed=labels[1],
        pending=len(ungraded),
        error_tracks=len(errors),
        adjacent=sum(bool(r["adjacent"]) for r in errors),
        excluded_passes=sum(r["score"] for r in errors),
        eligible=selected,
        restored=[
            dict(
                sample_sha256=r["sample_sha256"],
                identity=r["identity"],
                score=r["score"],
                review=r["review"],
                archive_sha256=r["archive_sha256"],
            )
            for r in result.values()
            if r["score"] is not None and "incident.json" in r["evidence"]
        ],
        pending_sha256=sha(encoded(ungraded)),
    )
    abra.require(len(proof["restored"]) == 2)
    freeze(EXP / "reconciliation.json", proof)
    print(abra.now(), "eligible", selected, flush=True)


def finish():
    with ledger.locked(EXP / "completion"):
        check()
        status = read(BATCH / "status.json")
        abra.require(
            allocation.totals(read(EXP / "allocation.json")) == allocation.ZERO
        )
        abra.require(
            status["scored"] + status["quarantined"] == status["planned"] == 1178
            and not status["workers"]
            and not status["reserved_runs"]
        )
        abra.require(not status["holds"] and not (BATCH / "pause-controller").exists())
        with ledger.locked(BATCH):
            if not (BATCH / "decisions.json").exists():
                recover()
            if not (BATCH / "evaluation.json").exists():
                campaign.certify(BATCH)
            verified_decisions()
        # OCC's staged projections include raw messages and must stay in the private store.
        private(DATA)
        private(DATA / "processed")
        private(WORK.parent)
        private(WORK)
        link = EXP / "occ-gate/staged"
        link.parent.mkdir(mode=0o700, exist_ok=True)
        destination = private(WORK.parent / "staged")
        if not link.is_symlink():
            link.symlink_to(destination, target_is_directory=True)
        abra.require(link.resolve() == destination)
        if not (EXP / "training.json").exists():
            execute(BATCH, ["report", "review"])
            with ledger.locked(EXP):
                print(abra.now(), "deliver", EXP.name, flush=True)
                campaign.deliver(EXP, pass_policy="post_rollout")
        freeze(EXP / "occ.json", config())
        for action, options in [
            ("deliver", ["--config", str(EXP / "occ.json"), "--judge-workers", "32"]),
            ("verify", ["--offline"]),
        ]:
            print(abra.now(), "OCC", action, flush=True)
            result = subprocess.run(
                [
                    sys.executable,
                    prepare.BASE / "occ",
                    action,
                    WORK,
                    "--workers",
                    "2",
                    *options,
                ],
                capture_output=True,
            )
            if result.returncode:
                import re

                print(
                    "OCC failed",
                    action,
                    result.returncode,
                    re.findall(
                        r"\('[\w.]+\.py', \d+\)", result.stdout.decode(errors="ignore")
                    )[-8:],
                )
                raise ValueError("OCC failure")
        print(abra.now(), "OCC verified", flush=True)
        execute(BATCH, ["retire", "settle", "report"])
        print(abra.now(), "settled", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        {"check": check, "finish": finish}[sys.argv[1]]()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
            flush=True,
        )
        sys.exit(1)
