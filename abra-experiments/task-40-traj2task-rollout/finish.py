"""Follow the frozen Task-40 controller through local training asset verification."""

import os
import subprocess
import sys
import traceback
from pathlib import Path

from collect import BATCH, EXP, HERE, ROOT, DATA, NAME
from backends import abra
from core import allocation, campaign, ledger, prepare
from core.files import read, freeze
from training.occ import upstream
from training.occ.naming import SOURCES, asset_name

sys.path.insert(0, str(HERE.parent / "task-39-general-data-v4-rollout"))
from complete import execute

WORK = DATA / "processed" / HERE.name / "occ"
VERSION = "2026-12-30-v1"


def config():
    return dict(
        version=VERSION,
        root=str(ROOT.parent / "general-rollout-traj"),
        campaigns=[str(EXP)],
        items={NAME: dict(name=SOURCES[NAME]["name"], category="SWE 软件工程")},
        raw="eval-pre AgenticFS，按 Task-40 的 Run、Session、Task 回执定位原件。",
    )


def check():
    abra.require(read(EXP / "offline.json")["source"] == campaign.source_version())
    abra.require(prepare.PRIVATE == DATA / "processed/general-rollout")
    upstream()
    subprocess.run(["git", "check-ignore", "-q", str(WORK)], cwd=ROOT, check=True)
    print(abra.now(), "local target", asset_name(VERSION, NAME), flush=True)


def finish():
    with ledger.locked(EXP / "completion"):
        check()
        execute(BATCH, ["wait"])
        status = read(BATCH / "status.json")
        abra.require(
            allocation.totals(read(EXP / "allocation.json")) == allocation.ZERO
        )
        abra.require(
            status["scored"] == status["planned"] == 1178 and not status["quarantined"]
        )
        abra.require(not status["holds"] and not (BATCH / "pause-controller").exists())
        # The controller records the last capacity release before closing its batch lock.
        import fcntl

        with (BATCH / "lock").open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
        execute(BATCH, ["certify", "report", "review", "deliver"])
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
            abra.require(result.returncode == 0)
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
