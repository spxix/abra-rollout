"""Offline controls with synthetic pilots and the real frozen campaign shape."""

import copy
import gzip
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from batches import (
    HERE,
    WORK,
    PREVIOUS,
    series,
    root_for,
    read,
    need,
    digest,
    encoded,
    freeze,
    sha,
)
from core import allocation, campaign, scheduler
from benchmarks import deepcoder
import offline


def sources():
    paths = [
        offline.G / "rollout",
        *offline.G.glob("core/*.py"),
        *offline.G.glob("backends/**/*.py"),
        *offline.G.glob("configs/*.*"),
        *offline.G.glob("training/*.py"),
        *offline.G.glob("benchmarks/**/*.py"),
        *offline.G.glob("tests/*.py"),
        *HERE.glob("*.py"),
        *PREVIOUS.glob("*.py"),
        *series.OLD.glob("*.py"),
    ]
    return {str(f.relative_to(WORK)): digest(f) for f in sorted(paths)}


def regression():
    result = {}
    for key, path in [
        ("task14", series.OLD),
        ("framework", "tests"),
        ("task15", PREVIOUS),
        ("continuation", HERE),
    ]:
        result[key] = offline.test(
            key, [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(path)]
        )
        need(result[key] > 0)
        print(key, result[key], flush=True)
    result["cloud"] = offline.test(
        "cloud",
        [offline.CLOUD, "-B", "-m", "unittest", "fc_contracts"],
        PYTHONPATH=".:tests",
    )
    with TemporaryDirectory() as d:
        tree = Path(d) / "framework"
        shutil.copytree(offline.G, tree, ignore=shutil.ignore_patterns("__pycache__"))
        result["standalone"] = offline.test(
            "standalone",
            [offline.CLOUD, "-B", "tests/standalone.py"],
            tree,
            PYTHONPATH=".:" + str(WORK / ".local/general-rollout/k3-check"),
            K3_WHEELS_DIR=str(WORK / ".local/omni/tokenizer-wheels"),
        )
    need(
        result["standalone"]["deleted"] == 0
        and result["standalone"]["readback"] == 4
        and result["standalone"]["restart"]
        and result["standalone"]["negative"] >= 26
    )
    limit = read(root_for(1) / "checks/config.json")["scoring"][
        "deepcoder_compress_above"
    ]
    raw = b"x" * (limit + 1)
    data = {"input.json": raw, "runner.py": b"pass"}
    spec = dict(
        command="python3 /tests/runner.py",
        files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
    )
    packet, verify, timeout = deepcoder.packed(data, spec, 1800)
    need(
        gzip.decompress(packet["input.json.gz"]) == raw
        and sha(raw) in verify["command"]
        and timeout == 1800
    )
    result["attachment"] = dict(bytes=len(raw), sha256=sha(raw))
    print(result, flush=True)
    result["sources"] = sources()
    freeze(
        HERE / "checks" / ("regression-" + sha(encoded(result))[:12] + ".json"), result
    )


def rename(cfg):
    cfg = copy.deepcopy(cfg)
    cfg["name"] = "orchard"
    policy = cfg["scheduler"]
    keys = {n: "row" + chr(97 + i) for i, n in enumerate(policy["grants"])}
    for model in cfg["teachers"].values():
        for b in model["batches"]:
            b["name"] = keys[b["name"]]
            if b.get("pilot"):
                b["pilot"] = [keys[n] for n in b["pilot"]]
    policy["grants"] = {keys[n]: g for n, g in policy["grants"].items()}
    policy["calibration"] = {
        k: [keys[n] for n in v] for k, v in policy["calibration"].items()
    }
    return cfg


def simulate(cfg, index, jobs):
    shards = campaign.plan(cfg, index)
    p = dict(config=cfg, shards=shards)
    policy = cfg["scheduler"]
    order = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        allocation.init(root, shards, cfg["limits"])

        def approval(batch):
            return dict(
                accepted=True,
                campaign=sha(encoded(p)),
                scope=[
                    n
                    for n, s in shards.items()
                    if batch.name in campaign.pilot_names(s)
                ],
            )

        def simulate_call(batch, action):
            if action == "run":
                state = read(root / "allocation.json")
                need(
                    allocation.totals(state)["slots"]
                    == state[batch.name]["target"]["slots"]
                    == 1
                )
                grant = allocation.acquire(batch)
                order.extend(shards[batch.name]["units"])
                snap = dict(
                    scored=1,
                    planned=1,
                    reserved={},
                    quarantined=0,
                    unknown=[],
                    holds=[],
                    shared_service=False,
                    applied_capacity=grant,
                    judge_reserved=0,
                    tool_reserved=0,
                )
                freeze(batch / "status.json", snap)
                allocation.acquire(batch, snap, done=True)
            elif action == "certify":
                freeze(batch / "accepted.json", approval(batch))
                freeze(batch / "evaluation.json", {})
            elif action == "report":
                freeze(batch / "report.json", {})
            else:
                need(action == "prepare")
                freeze(batch / "manifest.sha256", "synthetic")

        with (
            patch.object(scheduler, "load", return_value=p),
            patch.object(campaign, "job_list", return_value=jobs),
            patch.object(scheduler, "call", simulate_call),
            patch.object(campaign, "accepted", side_effect=approval),
        ):
            checks = scheduler.calibrate(root, lambda key, batch: {})
            need(checks == scheduler.calibrate(root, lambda *a: need(False)))
            for k in policy["steps"]:
                scheduler.scale(root, k)
            need([e["slots"] for e in read(root / "scale.json")] == policy["steps"])
        need(order == list(series.sample.PILOTS.values()))
        deps = scheduler.dependencies(p, jobs)
        main = {n: {} for n, s in shards.items() if s["pilot"]}
        available = {n: s for n, s in main.items() if not deps[n]}
        limit = policy["steps"][-1]
        stages = []
        for n in [None, *(name for name in main if deps[name])]:
            if n:
                available[n] = {}
            wish = scheduler.targets(p, available, limit)
            need(
                sum(r["slots"] for r in wish.values())
                == min(limit, sum(scheduler.size(shards[k]) for k in available))
            )
            stages.append([v["slots"] for v in wish.values()])
        before = scheduler.targets(p, main, limit)
        need(before == scheduler.targets(p, dict(reversed(list(main.items()))), limit))
        by_unit = {unit: before[n] for n in main for unit in shards[n]["units"]}
        need(
            by_unit["deepcoder"]["verification_slots"] > 0
            and all(
                by_unit[k]["judge_workers"] > 0
                for k in [
                    "science_open",
                    "science_python",
                    "dr_tulu2_web",
                    "dr_tulu2_finance",
                ]
            )
        )
        need(all(before[n]["slots"] for n in main))
        changed = copy.deepcopy(p)
        a, b = list(main)[:2]
        changed["config"]["scheduler"]["grants"][a].update(
            weight=1, verification_slots=7, judge_workers=2
        )
        changed["config"]["scheduler"]["grants"][b].update(weight=8, judge_workers=9)
        scheduler.validate(changed["config"], shards)
        after = scheduler.targets(changed, main, limit)
        need(
            after[a]["slots"] < before[a]["slots"]
            and after[b]["slots"] > before[b]["slots"]
        )
        need(
            after[a]["verification_slots"] == 7
            and after[a]["judge_workers"] == 2
            and after[b]["judge_workers"] == 9
        )
        return dict(
            pilots=order,
            restart=True,
            steps=policy["steps"],
            stages=stages,
            main=[list(shards[n]["units"]) for n in main],
            bindings=[sha(encoded(deps[n])) if deps[n] else None for n in main],
            counts=[len(deps[n]) for n in main],
            grants=list(before.values()),
            changed=list(after.values()),
        )


def check(root):
    cfg = read(root / "checks/config.json")
    proof = read(root / "checks/draw.json")
    index = read(series.index_path(root))
    need(sha(encoded(index)) == proof["index_sha256"] == cfg["index_sha256"])
    jobs = [
        j
        for k, ids in series.assets.check_index(index).items()
        for j in series.assets.jobs_for(k, ids, cfg["index_sha256"])
    ]
    actual = simulate(cfg, index, jobs)
    need(actual == simulate(rename(cfg), index, jobs))
    freeze(
        root / "checks/scheduler.json",
        dict(
            config=digest(root / "checks/config.json"),
            jobs=sha(encoded(jobs)),
            renamed_identical=True,
            **actual,
        ),
    )
    print("verified", actual["stages"], actual["counts"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["regression"]:
            regression()
        else:
            check(root_for(int(sys.argv[1])))
    except Exception as exc:
        series.fail(exc)
