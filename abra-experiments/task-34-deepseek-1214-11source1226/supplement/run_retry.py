"""Run Task-34 256K retry sub-batch (151 samples, 96 slots) and auto certify/report/retire/settle."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2]
ROOT = HERE / "t34-retry-256k"
BATCH = ROOT / "t34-retry"
GRANT = {
    "slots": 96,
    "service_slots": 112,
    "verification_slots": 16,
    "judge_workers": 16,
    "sandbox_slots": 112,
}
os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
from backends.abra import now, require
from core import allocation
from core.files import read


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


if __name__ == "__main__":
    if not (BATCH / "runs").exists():
        allocation.grant(ROOT, {BATCH.name: GRANT})
    rollout("run", BATCH)
    state = read(BATCH / "status.json")
    require(
        state["planned"] == state["scored"] == 151
        and not any(state[k] for k in ("reserved_runs", "unknown", "quarantined", "holds"))
        and allocation.totals(read(ROOT / "allocation.json")) == allocation.ZERO
    )
    for action in ("certify", "report", "retire"):
        rollout(action, BATCH)
    rollout("settle", ROOT)
    print(now(), "complete", flush=True)
