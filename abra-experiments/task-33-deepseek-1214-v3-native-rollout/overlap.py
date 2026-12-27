"""Global 500-slot cross-batch overlap coordinator for Task-33 (t33-b01..b07, rounds 1..4)."""

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
CHECKS = HERE / "checks"
BUDGET_FILE = CHECKS / "global-budget.json"
BATCHES = [f"t33-b{i:02d}" for i in range(1, 8)]

os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
from backends.abra import now
from core import allocation, ledger, native
from core.files import encoded, read, write

import run as runner


def is_locked(path):
    if not path.exists():
        return False
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True


def round_state(batch, r):
    root = HERE / batch
    rdir = native.round_dir(root, r)
    if not (rdir / "experiment.json").exists():
        return "uninitialized", {}
    main = rdir / f"{rdir.name}-main"
    if not (main / "manifest.sha256").exists():
        return "unprepared", {}
    policy = read(rdir / "pass-policy.json")["pass_policy"]
    certified = (main / "decisions.json").exists()
    screened = (rdir / "training.json").exists()
    if certified and (policy == "hard_gates" or screened):
        return "settled", {"policy": policy}
    running = is_locked(main / "lock")
    st_path = main / "status.json"
    st = read(st_path) if st_path.exists() else None
    planned = len(read(main / "manifest.json")["cases"])
    if st is not None:
        done = (
            st["scored"] + st["quarantined"] == st["planned"]
            and not sum(st["reserved"].values())
            and not st.get("holds")
            and not running
        )
        if done:
            return "needs_finish", {
                "planned": st["planned"],
                "scored": st["scored"],
                "quarantined": st["quarantined"],
                "policy": policy,
            }
        active_a = st["reserved"].get("answer", 0)
        waiting_a = sum(st["waiting"].values())
        return ("running" if running else "paused_or_ready"), {
            "planned": st["planned"],
            "scored": st["scored"],
            "quarantined": st["quarantined"],
            "active": active_a,
            "waiting": waiting_a,
            "demand": active_a + waiting_a,
            "verify_active": st["reserved"].get("verify", 0),
            "judge_active": st.get("judge_reserved", 0),
            "holds": st.get("holds", []),
            "quota_paused": st.get("quota_paused", False),
            "trace": st.get("trace") or {},
            "policy": policy,
        }
    return ("running" if running else "ready"), {
        "planned": planned,
        "scored": 0,
        "quarantined": 0,
        "active": 0,
        "waiting": planned,
        "demand": planned,
        "verify_active": 0,
        "judge_active": 0,
        "holds": [],
        "quota_paused": False,
        "trace": {},
        "policy": policy,
    }


def latest_round(batch):
    root = HERE / batch
    spec = native.load(root)
    max_attempts = spec["config"]["max_attempts"]
    rounds = native._initialized_rounds(root, max_attempts)
    return rounds[-1] if rounds else 0, max_attempts


def main():
    os.makedirs(CHECKS, mode=0o700, exist_ok=True)
    with ledger.locked(CHECKS / "overlap-coordinator"):
        children = {}  # (kind, batch, round) -> Popen
        failed_ops = set()
        print(now(), "overlap coordinator started", flush=True)
        while True:
            # Reap finished child processes
            for key in list(children):
                rc = children[key].poll()
                if rc is not None:
                    print(now(), "child exited", key, "rc=", rc, flush=True)
                    if rc != 0:
                        failed_ops.add(key)
                    del children[key]

            budget = read(BUDGET_FILE) if BUDGET_FILE.exists() else {"slots": 500, "verify": 32, "judge": 32}
            total_slots = int(budget["slots"])
            total_verify = int(budget.get("verify", 32))
            total_judge = int(budget.get("judge", 32))

            # Inspect all 7 batches at their current latest round
            info = {}
            all_done = True
            for b in BATCHES:
                r, max_r = latest_round(b)
                if r == 0:
                    all_done = False
                    info[b] = {"round": 0, "state": "uninitialized"}
                    continue
                st_name, meta = round_state(b, r)
                info[b] = {"round": r, "max_attempts": max_r, "state": st_name, **meta}
                if st_name == "settled":
                    # Check if batch needs next round prepared
                    done_marker = HERE / b / "native-complete.json"
                    if done_marker.exists():
                        info[b]["state"] = "batch_done"
                        continue
                    if r < max_r:
                        all_done = False
                        adv_key = ("advance", b, r + 1)
                        if adv_key not in children and adv_key not in failed_ops:
                            has_imgs = b in ("t33-b06", "t33-b07")
                            cmd = [
                                sys.executable, "-B", "-c",
                                f"""
import sys
from pathlib import Path
sys.path.insert(0, 'general-rollout')
from core import native
from core.files import freeze
root = Path('abra-experiments/task-33-deepseek-1214-v3-native-rollout/{b}').resolve()
res = native.prepare_round(root, {r + 1})
if res.get('done'):
    freeze(root / 'native-complete.json', res)
else:
    import subprocess
    args = [sys.executable, '-B', 'abra-experiments/task-33-deepseek-1214-v3-native-rollout/run.py', 'prep', '{b}', '{r + 1}']
    if res.get('images', 0) > 0:
        args.append('--sync-images')
    subprocess.run(args, check=True)
""",
                            ]
                            log = (CHECKS / f"{b}-r{r+1:02d}-advance.log").open("a")
                            children[adv_key] = subprocess.Popen(
                                cmd, env=runner._env(), stdout=log, stderr=subprocess.STDOUT, close_fds=True
                            )
                            print(now(), "spawned advance", b, f"r{r+1:02d}", flush=True)
                    else:
                        info[b]["state"] = "batch_done"
                else:
                    all_done = False
                    if st_name == "needs_finish":
                        fin_key = ("finish", b, r)
                        active_finishes = sum(1 for k in children if k[0] == "finish")
                        if fin_key not in children and fin_key not in failed_ops and active_finishes < 2:
                            log = (CHECKS / f"{b}-r{r:02d}-finish.log").open("a")
                            children[fin_key] = subprocess.Popen(
                                [sys.executable, "-B", str(HERE / "run.py"), "finish", b, str(r)],
                                env=runner._env(),
                                stdout=log,
                                stderr=subprocess.STDOUT,
                                close_fds=True,
                            )
                            print(now(), "spawned finish", b, f"r{r:02d}", flush=True)

            # Collect runnable/running candidates in priority order:
            # 1) Already running (to drain smoothly)
            # 2) Ready/paused_or_ready ordered by (round_num, batch_idx)
            running_list = [
                (info[b]["round"], idx, b)
                for idx, b in enumerate(BATCHES)
                if info[b]["state"] == "running" and not info[b].get("quota_paused")
            ]
            ready_list = [
                (info[b]["round"], idx, b)
                for idx, b in enumerate(BATCHES)
                if info[b]["state"] in ("ready", "paused_or_ready")
                and not info[b].get("quota_paused")
                and ("launch", b, info[b]["round"]) not in failed_ops
            ]
            running_list.sort()
            ready_list.sort()

            # Compute slot allocations strictly respecting global total_slots
            remaining = total_slots
            targets = {}
            for _, _, b in running_list:
                m = info[b]
                # Never assign more than demand; always reserve at least actual active so other batches don't oversubscribe!
                want = min(m["demand"], remaining)
                targets[b] = want
                remaining = max(0, remaining - max(m["active"], want))

            # Only launch a new ready batch if at least 20 free slots exist (avoid micro-thrashing)
            for _, _, b in ready_list:
                if remaining < 20:
                    break
                m = info[b]
                want = min(m["demand"], remaining)
                if want <= 0:
                    continue
                targets[b] = want
                remaining = max(0, remaining - want)

            # Split verify & judge budgets across active targeted batches
            active_batches = [b for b in targets if targets[b] > 0 or info[b].get("active", 0) > 0]
            n_act = max(1, len(active_batches))
            per_v = max(4, total_verify // n_act)
            per_j = max(4, total_judge // n_act)

            for idx, b in enumerate(active_batches):
                r = info[b]["round"]
                root = HERE / b
                rdir = native.round_dir(root, r)
                main_name = f"{rdir.name}-main"
                want = targets.get(b, 0)
                v_cap = total_verify - per_v * (n_act - 1) if idx == 0 else per_v
                j_cap = total_judge - per_j * (n_act - 1) if idx == 0 else per_j
                v_cap = max(v_cap, info[b].get("verify_active", 0))
                j_cap = max(j_cap, info[b].get("judge_active", 0))
                # Clamp to per-campaign limits (32)
                v_cap = min(32, v_cap)
                j_cap = min(32, j_cap)
                cur = read(rdir / "allocation.json")[main_name]["target"]
                desired = runner.grant_for(want, v_cap, j_cap)
                if cur != desired:
                    allocation.grant(rdir, {main_name: desired})
                    print(now(), "grant", b, f"r{r:02d}", desired, flush=True)
                if info[b]["state"] in ("ready", "paused_or_ready") and want > 0:
                    lkey = ("launch", b, r)
                    if lkey not in children:
                        log = (CHECKS / f"{b}-r{r:02d}-launch.log").open("a")
                        children[lkey] = subprocess.Popen(
                            [
                                sys.executable, "-B", str(HERE / "run.py"),
                                "launch", b, str(r),
                                "--slots", str(want),
                                "--verify", str(v_cap),
                                "--judge", str(j_cap),
                            ],
                            env=runner._env(),
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            close_fds=True,
                        )
                        print(now(), "spawned launch", b, f"r{r:02d}", "slots=", want, flush=True)

            snapshot = {
                "at": now(),
                "budget": budget,
                "total_active_answer": sum(info[b].get("active", 0) for b in BATCHES),
                "total_scored_current_rounds": sum(info[b].get("scored", 0) for b in BATCHES),
                "children": [list(k) for k in children],
                "failed_ops": [list(k) for k in failed_ops],
                "targets": targets,
                "batches": info,
            }
            write(CHECKS / "overlap-status.json", encoded(snapshot), replace=True)

            if all_done and not children:
                print(now(), "all batches completed all rounds", flush=True)
                return
            time.sleep(20)


if __name__ == "__main__":
    main()
