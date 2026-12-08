"""Observe the controller immediately before its normal poll sleep, without changing policy."""

import json, os, runpy, sys, time, threading
from pathlib import Path
from execute import D, G
from core import controller as ctl


class Clock:
    def __init__(self, root):
        self.root = root
        self.begin = None

    def __getattr__(self, name):
        return getattr(time, name)

    def sleep(self, delay):
        caller = sys._getframe(1)
        if (
            caller.f_code is ctl.run.__code__
            and threading.current_thread() is threading.main_thread()
        ):
            data = caller.f_locals
            now = time.monotonic()
            judge = sum(
                k[0] == "grade"
                and hasattr(
                    data["modules"][data["by_path"][k[1]].dataset], "judge_payload"
                )
                for k in data["jobs"]
            )
            snap = data["snapshot"]
            row = dict(
                at=snap["at"],
                cycle_seconds=None if self.begin is None else now - self.begin,
                sleep=delay,
                judge=judge,
                fast_backlog=len(data["queues"]["fast_grade"]),
                snapshot=snap,
            )
            try:
                with (self.root / "cycles.jsonl").open("a") as f:
                    f.write(json.dumps(row, separators=(",", ":")) + "\n")
            except OSError:
                print("cycle observation unavailable", file=sys.stderr)
            time.sleep(delay)
            self.begin = time.monotonic()
        else:
            time.sleep(delay)


if __name__ == "__main__":
    os.umask(0o077)
    root = D / ("task12-" + sys.argv[1])
    from core import archive

    original = archive.ssh

    def observed(command, payload=b"", timeout=2400):
        start = time.monotonic()
        success = False
        try:
            data = original(command, payload, timeout)
            success = True
            return data
        finally:
            try:
                with (root / "archive-transport.jsonl").open("a") as f:
                    f.write(
                        json.dumps(
                            dict(
                                at=time.time(),
                                seconds=time.monotonic() - start,
                                ok=success,
                                samples=len(json.loads(payload)),
                            )
                        )
                        + "\n"
                    )
            except (OSError, TypeError, ValueError):
                print("archive observation unavailable", file=sys.stderr)

    archive.ssh = observed
    ctl.time = Clock(root)
    sys.argv = [str(G / "rollout"), "run", str(root), *sys.argv[2:]]
    runpy.run_path(sys.argv[0], run_name="__main__")
