#!/usr/bin/env python3
"""Safe round-advancer companion for Task-33 overlap coordinator.

Watches all 7 batches; whenever a batch's latest round is settled (certified + post-rollout),
prepares the next round with resolved absolute paths and reuses already-bound ACR images.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
CHECKS = HERE / "checks"
BATCHES = [f"t33-b{i:02d}" for i in range(1, 8)]

os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
from backends.abra import now  # noqa: E402
from core import ledger, native  # noqa: E402
from core.files import freeze, read  # noqa: E402

import run as runner  # noqa: E402


def is_settled(batch: str, r: int) -> bool:
    root = HERE / batch
    rdir = native.round_dir(root, r)
    if not (rdir / "experiment.json").exists():
        return False
    main = rdir / f"{rdir.name}-main"
    if not (main / "decisions.json").exists():
        return False
    policy = read(rdir / "pass-policy.json")["pass_policy"]
    if policy == "post_rollout" and not (rdir / "training.json").exists():
        return False
    return True


def main():
    os.makedirs(CHECKS, mode=0o700, exist_ok=True)
    with ledger.locked(CHECKS / "advance-loop"):
        print(now(), "advance_loop started", flush=True)
        while True:
            all_done = True
            for b in BATCHES:
                root = (HERE / b).resolve()
                if (root / "native-complete.json").exists():
                    continue
                spec = native.load(root)
                max_r = spec["config"]["max_attempts"]
                rounds = native._initialized_rounds(root, max_r)
                if not rounds:
                    all_done = False
                    continue
                r = rounds[-1]
                if not is_settled(b, r):
                    all_done = False
                    continue
                if r >= max_r:
                    continue
                all_done = False
                nxt = r + 1
                print(now(), f"advancing {b} r{r:02d} -> r{nxt:02d}", flush=True)
                try:
                    res = native.prepare_round(root, nxt)
                    print(now(), f"{b} r{nxt:02d} prepared:", json.dumps(res), flush=True)
                    if res.get("done"):
                        freeze(root / "native-complete.json", res)
                    else:
                        args = [sys.executable, "-B", str(HERE / "run.py"), "prep", b, str(nxt)]
                        if res.get("images", 0) > 0:
                            args.append("--sync-images")
                        subprocess.run(
                            args,
                            env=runner._env(),
                            check=True,
                            close_fds=True,
                        )
                        print(now(), f"{b} r{nxt:02d} READY for overlap launch", flush=True)
                except Exception as exc:
                    print(now(), f"ERROR advancing {b} r{nxt:02d}: {type(exc).__name__}: {exc}", flush=True)
            if all_done:
                print(now(), "ALL 7 BATCHES COMPLETE!", flush=True)
                break
            time.sleep(15)


if __name__ == "__main__":
    main()
