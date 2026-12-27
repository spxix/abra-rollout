"""Run Task-34 from its frozen allocation (initial 512 slots, ceiling 700) and reuse the Task-19 minute sampler."""

import os
import runpy
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
ROOT = HERE / "t34-deepseek-1214-11source1226"
MAIN = ROOT / "t34-main"
CHECKS = ROOT / "checks"
PRIOR = HERE.parent / "task-19-deepseek-1214-kd"
INITIAL_GRANT = {
    "slots": 512,
    "service_slots": 528,
    "verification_slots": 16,
    "judge_workers": 16,
    "sandbox_slots": 528,
}
os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
from backends.abra import now, require
from core import allocation, campaign, ledger
from core.files import encoded, read

CFG = campaign.experiment(ROOT)["config"]


def rollout(action, folder):
    print(now(), action, flush=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    paths = [BASE / "general-rollout", BASE / ".local/omni/main-extra"]
    if action == "settle":
        paths.append(
            Path.home() / ".cache/abra-coding-eval/venv/lib/python3.12/site-packages"
        )
    env["PYTHONPATH"] = os.pathsep.join(map(str, paths))
    subprocess.run(
        [sys.executable, "general-rollout/rollout", action, folder],
        check=True,
        env=env,
        stdout=subprocess.DEVNULL,
        close_fds=True,
    )


def supervise():
    with ledger.locked(CHECKS / "supervisor"):
        require(
            read(CHECKS / "alignment.json")["manifest"]
            == read(MAIN / "manifest.sha256")
        )
        require(not (MAIN / "retirement.json").exists())
        if not (MAIN / "runs").exists():
            allocation.grant(ROOT, {MAIN.name: INITIAL_GRANT})
        monitor = subprocess.Popen([sys.executable, __file__, "monitor"])
        try:
            rollout("run", MAIN)
        finally:
            monitor.terminate()
            monitor.wait()
        state = read(MAIN / "status.json")
        require(
            state["planned"] == state["scored"] == 2679
            and not any(
                state[k] for k in ("reserved_runs", "unknown", "quarantined", "holds")
            )
            and allocation.totals(read(ROOT / "allocation.json")) == allocation.ZERO
        )
        for action in ("certify", "report", "retire"):
            rollout(action, MAIN)
        rollout("settle", ROOT)
        print(now(), "complete", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["monitor"]:
        while not (MAIN / "status.json").exists():
            time.sleep(2)
        HERE = PRIOR
        sys.modules["records"] = sys.modules[__name__]
        runpy.run_path(str(PRIOR / "monitor.py"), run_name="__main__")
    else:
        require(len(sys.argv) == 1)
        supervise()
