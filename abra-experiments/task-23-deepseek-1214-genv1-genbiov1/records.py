"""Check Task-23's frozen inputs and run the existing Task-19 operational tools."""

import os
import runpy
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "task-19-deepseek-1214-kd"
BASELINE = HERE.parent / "task-20-deepseek-1214-genv1"
PRIOR = BASELINE / "t20-deepseek-1214-genv1"
ROOT = HERE / "t23-deepseek-1214-genv1-genbiov1"
MAIN = ROOT / "t23-main"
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
    previous = ledger.manifest(PRIOR / "t20-main", campaign.BASE, archived=True)
    schedule = read(MAIN / "schedule.json")
    cfg = read(MAIN / "config.json")
    campaign.verify_batch(MAIN, cfg, schedule)
    groups = units.partition(schedule)
    require(
        len(rows) == 2679
        and len(groups) == 11
        and list(rows) == [s for group in groups.values() for s in group]
        and list(rows.items()) == list(previous.items())
        and schedule == read(PRIOR / "t20-main/schedule.json")
        and cfg["direct_dispatch"]
        and cfg["independent_tool_runs"]
        and cfg["service"] == "ds41_1214_genv1_genbiov1_tmp_router"
        and cfg["model"] == "deepseek-v4.1-flash-1214-genv1-genbiov1"
        and cfg["thinking_level"] == "max"
    )
    baseline = read(PRIOR / "t20-main/config.json")
    changed = {k for k in set(cfg) | set(baseline) if cfg.get(k) != baseline.get(k)}
    require(changed <= {"campaign", "source_commit", "service", "model", "revision"})
    probe = HERE / "probes"
    (path,) = probe.glob("runs/*/verified.json")
    check = read(path)
    public = read(probe / "public.json")
    require(check["verified"] and check["model"] == public["model"] == cfg["model"])
    require(check["run"] == path.parent.name and check["http"] == [200])
    require(public["endpoints_match"] and public["models"]["includes_model"])
    for mode in ["stream", "nonstream"]:
        gate = public[mode]
        require(
            gate["http"] == 200
            and gate["normal_stop"]
            and gate["answer_ok"]
            and gate["response_model_ok"]
            and gate["reasoning"]
            and gate["output_tokens"] > 0
        )
    require(
        sha(abra.provider(cfg, sandbox=True)["baseUrl"].encode())
        == read(probe / "answer-endpoint.sha256")
    )
    require(
        sha(abra.provider(cfg)["baseUrl"].encode())
        == read(probe / "public.json")["endpoint_sha256"]
    )
    judge_slots.checked_provider(JUDGE, ROOT / "judge-slots")
    digest = sha((BASELINE / "comparison.json").read_bytes())
    require(
        digest == "bda1e1554dc09f6ccf9d1c72d1948d928b39d89e01f5c0c87c96544f72cdc6e7"
    )
    require(read(BASELINE / "comparison.json")["judge"] == JUDGE)
    original = campaign.experiment(PRIOR)["config"]
    require(
        all(
            CFG[k] == original[k]
            for k in original
            if k not in {"teachers", "name", "control"}
        )
    )
    require(sha((ROOT / "build.json").read_bytes()) == CFG["reuse_build_sha256"])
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
    require(
        all(
            v == result[k]
            for k, v in old.items()
            if k not in {"manifest", "baseline_sha256"}
        )
    )
    freeze(CHECKS / "alignment.json", result)
    print(result, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    action = sys.argv.pop(1)
    if action == "align":
        align()
    else:
        require(action in ("monitor", "regulate"))
        # Task-19 monitor reads pulse.py from HERE. All live paths are Task-23's.
        HERE = PREVIOUS
        sys.modules["records"] = sys.modules[__name__]
        runpy.run_path(str(PREVIOUS / (action + ".py")), run_name="__main__")
