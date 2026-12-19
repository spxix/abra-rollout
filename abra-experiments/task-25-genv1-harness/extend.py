"""Authorize only validated pilots. Switch the idle controller to single-case verification."""

import os
import subprocess
import sys
import time

from coordinator import END, HERE, abra, allocation, freeze, ledger, read, require, sha
from fleet import cohort


def activate(label):
    require(label.split("-")[0] in ("terminal", "mini", "agy"))
    b, c = cohort(label)
    with ledger.locked(c / "activate"):
        approval = c / "expanded.json"
        meta = read(approval)
        require(meta["proof"] == sha((c / "pilot.json").read_bytes()))
        require(meta["journal"] == sha((c / "journal.json").read_bytes()))
        require((c / "manual").exists() and not (c / "active.json").exists())
        state = read(b / "status.json")
        require(
            1 <= state["scored"] <= 3
            and not any(
                state[k]
                for k in (
                    "holds",
                    "quarantined",
                    "reserved_runs",
                    "unknown",
                    "quota_paused",
                )
            )
        )
        require(
            allocation.charge(read(b.parent / "allocation.json")[b.name])["slots"] == 0
        )
        launch = read(c / "launch.json")
        os.kill(launch["monitor"], 0)
        pid = launch["controller"]
        flag = b / "pause-controller"
        flag.touch()
        for i in range(48):
            try:
                with ledger.locked(b):
                    break
            except BlockingIOError:
                time.sleep(1)
        else:
            raise TimeoutError()
        require(time.time() < END)
        worker = subprocess.Popen(
            [sys.executable, "isolated.py", label],
            cwd=HERE,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for i in range(80):
            require(worker.poll() is None)
            if not flag.exists() and read(b / "status.json")["at"] > state["at"]:
                time.sleep(2)
                require(worker.poll() is None)
                break
            time.sleep(1)
        else:
            raise TimeoutError()
        freeze(
            c / "active.json",
            {
                "at": abra.now(),
                "approval": sha(approval.read_bytes()),
                "previous": pid,
                "controller": worker.pid,
                "single": sha((HERE / "isolated.py").read_bytes()),
                "fleet": sha((HERE / "fleet.py").read_bytes()),
            },
        )
        (c / "manual").unlink()
        print(label, worker.pid, abra.now(), "ready")


if __name__ == "__main__":
    os.umask(0o077)
    activate(sys.argv[1])
