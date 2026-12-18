"""Check Task-20's frozen inputs and run the existing Task-19 operational tools."""

import os
import runpy
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "task-19-deepseek-1214-kd"
PRIOR = PREVIOUS / "t19-deepseek-1214-kd"
ROOT = HERE / "t20-deepseek-1214-genv1"
MAIN = ROOT / "t20-main"
CHECKS = ROOT / "checks"
sys.path.insert(0, str(HERE.parents[1] / "general-rollout"))

from backends import abra
from backends.abra import require
from core import campaign, decisions, dispatch, judge_slots, ledger, units
from core.files import encoded, freeze, read, sha

CFG = campaign.experiment(ROOT)["config"]
JUDGE = CFG["judge"]


def align():
    rows = ledger.manifest(MAIN, campaign.BASE)
    previous = ledger.manifest(PRIOR / "t19-main", campaign.BASE, archived=True)
    schedule = read(MAIN / "schedule.json")
    cfg = read(MAIN / "config.json")
    campaign.verify_batch(MAIN, cfg, schedule)
    groups = units.partition(schedule)
    require(
        len(rows) == 2679
        and len(groups) == 11
        and list(rows) == [s for group in groups.values() for s in group]
        and list(rows.items()) == list(previous.items())
        and schedule == read(PRIOR / "t19-main/schedule.json")
        and cfg["direct_dispatch"]
        and cfg["independent_tool_runs"]
        and cfg["service"] == "ds41_1214_genv1_tmp_router"
        and cfg["model"] == "deepseek-v4.1-flash-1214-genv1"
        and cfg["thinking_level"] == "max"
    )
    baseline = read(PRIOR / "t19-main/config.json")
    changed = {k for k in set(cfg) | set(baseline) if cfg.get(k) != baseline.get(k)}
    require(changed <= {"campaign", "source_commit", "service", "model", "revision"})
    probe = HERE.parent / "service-checks" / cfg["service"] / "20261218"
    check = read(probe / "runs/b8c4f9b0-c6d1-451e-bd99-da2a3cc38921/verified.json")
    require(check["verified"] and check["model"] == cfg["model"])
    require(
        sha(abra.provider(cfg, sandbox=True)["baseUrl"].encode())
        == read(probe / "answer-endpoint.sha256")
    )
    require(
        sha(abra.provider(cfg)["baseUrl"].encode())
        == read(probe / "public.json")["endpoint_sha256"]
    )
    judge_slots.checked_provider(JUDGE, ROOT / "judge-slots")
    digest = sha((PREVIOUS / "comparison.json").read_bytes())
    require(
        digest == "a14c37f8b99e64403bc19599dabcee481274d9b69e21e2fcf362ce922b24ef89"
    )
    require(read(PREVIOUS / "comparison.json")["judge"] == JUDGE)
    ready, _ = units.candidates(
        MAIN, groups, SimpleNamespace(waiting=groups), set(), direct=True
    )
    wave = dispatch.allocate(ready, CFG["limits"]["slots"])
    result = dict(
        rows=len(rows),
        manifest=read(MAIN / "manifest.sha256"),
        order=sha(encoded([vars(s) for s in rows])),
        materials=sha(encoded(list(rows.values()))),
        backends=Counter(v["backend"] for v in rows.values()),
        first={k: len(v) for k, v in wave},
        baseline_sha256=digest,
    )
    old = read(PRIOR / "checks/alignment.json")
    require(all(v == result[k] for k, v in old.items() if k != "manifest"))
    freeze(CHECKS / "alignment.json", result)
    print(result, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    action = sys.argv.pop(1)
    if action == "align":
        align()
    else:
        require(action in ("monitor", "regulate"))
        # Task-19 monitor reads pulse.py from HERE. All live paths are Task-20's.
        HERE = PREVIOUS
        sys.modules["records"] = sys.modules[__name__]
        runpy.run_path(str(PREVIOUS / (action + ".py")), run_name="__main__")
