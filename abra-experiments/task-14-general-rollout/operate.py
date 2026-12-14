"""Drive the frozen Task-14 shards through the existing campaign CLI."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

from backends.abra import now, require
from core import allocation, campaign, ledger
from core.files import read

ROOT = Path(__file__).resolve().parent / "t14-b01"
CLI = campaign.BASE / "rollout"
WEIGHT = {"t14-text": 5, "t14-tools": 3, "t14-vision": 1, "t14-swe": 5, "t14-tmax": 5}
MIRRORS = {"t14-swe": "swe_rebench", "t14-tmax": "tmax"}


def snapshot(batch):
    path = batch / "status.json"
    return read(path) if path.exists() else {}


def finished(s):
    return (
        s
        and s["scored"] + s["quarantined"] == s["planned"]
        and not any(s["reserved"].values())
        and not s["holds"]
        and not s["unknown"]
    )


def family(n):
    return "t14-" + n.rsplit("-", 1)[-1] if n.startswith("t15-") else n


def targets(demand, cap):
    # Singletons occupy one slot until accepted by the platform. Give each
    # other ready shard a share, passing any surplus to those with work.
    result = dict.fromkeys(demand, 0)
    for _ in range(cap):
        eligible = [n for n in demand if result[n] < demand[n]]
        if not eligible:
            break
        n = min(
            eligible,
            key=lambda n: (family(n) in WEIGHT, result[n] / WEIGHT.get(family(n), 1)),
        )
        result[n] += 1
    return result


def rebalance(root, running, cap):
    # Targets and acknowledged holds share the framework transaction lock.
    with allocation.transaction(root) as (state, limits):
        require(type(cap) is int and 0 <= cap <= limits["slots"])
        demand = {}
        for name in running:
            s = snapshot(root / name)
            if finished(s):
                continue  # Only the controller may release its last grant.
            if s:
                ready = sum(
                    u["waiting"]
                    for u in s["unit_status"].values()
                    if not u["blocked"] and u["state"] in ("approved", "ready")
                )
                demand[name] = s["reserved"].get("answer", 0) + ready
            else:
                demand[name] = cap if family(name) in WEIGHT else 1
        wish = targets(demand, cap)
        for n, a in wish.items():
            t = state[n]["target"]
            a = min(t["slots"], a)
            t.update(
                slots=a,
                sandbox_slots=a + t["verification_slots"],
                tool_slots=a + t["verification_slots"],
            )
        used = allocation.totals(state)
        free = max(0, cap - used["slots"])
        for n, a in wish.items():
            rec = state[n]
            t = rec["target"]
            old = allocation.charge(rec)
            a = min(a, old["slots"] + free)
            v = min(16, cap) if family(n) == "t14-text" else 0
            j = {"t14-text": 4, "t14-tools": 10}.get(family(n), int("-tool-" in n))
            t.update(
                slots=a,
                judge_workers=j,
                verification_slots=v,
                sandbox_slots=a + v,
                tool_slots=a + v,
            )
            free -= allocation.charge(rec)["slots"] - old["slots"]
        return allocation.totals(state)


def main(root):
    shards = campaign.experiment(root)["shards"]
    runtime = read(root / "runtime.json")
    require(runtime["source_commit"] == campaign.source_version())
    require(not runtime["monitor_inventory"])
    bindings = campaign.private(root) / "images/bindings"
    mirrors = {n: MIRRORS[family(n)] for n in shards if family(n) in MIRRORS}
    expected = {
        n: {
            job["case_sha256"]
            for job in campaign.job_list(root)
            if job["group"] == dataset
        }
        for n, dataset in mirrors.items()
    }
    for n, dataset in mirrors.items():
        require(
            expected[n] and len(expected[n]) == len(shards[n]["units"][dataset]["ids"])
        )
    jobs, ready, closed, failed = {}, set(), set(), set()

    def start(n, stage):
        print(now(), n, stage, flush=True)
        jobs[n] = (
            stage,
            subprocess.Popen(
                [sys.executable, CLI, stage, root / n],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            ),
        )

    while True:
        for n, (stage, p) in list(jobs.items()):
            if p.poll() is None:
                continue
            del jobs[n]
            s = snapshot(root / n)
            if p.returncode or (stage == "run" and not finished(s)):
                print(
                    now(),
                    n,
                    stage,
                    "stopped",
                    p.returncode,
                    re.findall(
                        rb"[A-Za-z_]+(?:Error|Exception)|[A-Za-z_]+\.py:\d+",
                        p.communicate()[1],
                    )[-5:],
                    flush=True,
                )
                failed.add(n)
            elif stage == "prepare":
                ready.add(n)
            elif stage == "run":
                if s["quarantined"]:
                    print(now(), n, "needs audit", s["quarantined"], flush=True)
                    failed.add(n)
                else:
                    start(n, "certify")
            elif stage == "certify":
                start(n, "report")
            else:
                closed.add(n)
        # Start preparation independently as soon as a family's pilot passes.
        approved = {
            name: next(
                (
                    p
                    for p in shard["pilot"]
                    if (root / p / "accepted.json").exists()
                    and (root / p / "report.json").exists()
                ),
                None,
            )
            for name, shard in shards.items()
            if shard["pilot"]
        }
        for n, shard in shards.items():
            if n in jobs or n in closed or n in failed:
                continue
            batch = root / n
            if (batch / "report.json").exists() and (
                batch / "evaluation.json"
            ).exists():
                closed.add(n)
                continue
            if (batch / "pause-controller").exists():
                continue
            if shard["pilot"]:
                parent = n
                before = shard["pilot"] if n not in mirrors else []
            else:
                parent = next(k for k in approved if n in shards[k]["pilot"])
                sequence = shards[parent]["pilot"]
                before = sequence[: sequence.index(n)]
            if not approved[parent]:
                continue
            if n not in ready:
                if sum(stage == "prepare" for stage, _ in jobs.values()) >= 3:
                    continue
                if (
                    n in mirrors
                    and {
                        f.parent.name
                        for f in (bindings / mirrors[n]).glob("*/bound.json")
                    }
                    != expected[n]
                ):
                    continue
                start(n, "prepare")
                continue
            if not all(approved.values()) or not (root / "scale.json").exists():
                continue
            if any(
                not any(
                    read(f)["accepted"] or (f.parent / "observed.json").exists()
                    for f in (root / b).glob("runs/*/submit-*.json")
                )
                for b in before
            ):
                continue
            start(n, "run")
        if len(closed) + len(failed) == len(shards):
            print(now(), "reported", len(closed), "review", sorted(failed), flush=True)
            return int(bool(failed))
        running = [n for n in shards if n in jobs and jobs[n][0] == "run"]
        if running:
            rebalance(root, running, read(root / "scale.json"))
        time.sleep(5)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(ROOT / "operator"):
        sys.exit(main(ROOT))
