"""Bind Task-19 to Task-17 by frozen sample, input, reference and original decision."""

from collections import Counter
from pathlib import Path
import sys
import os

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "general-rollout"))
from backends.abra import require
from core import campaign, ledger, decisions
from core.files import read, sha, encoded, freeze

ROOT = HERE / "t19-deepseek-1214-kd"
MAIN = ROOT / "t19-main"
OLD = HERE.parent / "task-17-deepseek-1214"
CFG = campaign.experiment(ROOT)["config"]
JUDGE = CFG["judge"]
EXPECTED = dict(
    kd=dict(browsecomp=115, hle_diamond=977, aa_lcr=100, aa=300),
    suwen=dict(browsecomp=117, hle_diamond=974, aa_lcr=100, aa=300),
)
CHECKS = ROOT / "checks"


def material(lane):
    base = OLD / ("t17-" + lane)
    result = {}
    for suffix in ("pilot", "main"):
        folder = base / (base.name + "-" + suffix)
        rows = ledger.manifest(folder, campaign.BASE, archived=True)
        require(not result.keys() & rows.keys())
        result.update(rows)
    return result


def check():
    from core import dispatch, units, judge_slots
    from types import SimpleNamespace

    rows = ledger.manifest(MAIN, campaign.BASE)
    schedule = read(MAIN / "schedule.json")
    cfg = read(MAIN / "config.json")
    campaign.verify_batch(MAIN, cfg, schedule)
    groups = units.partition(schedule)
    ordered = [s for group in groups.values() for s in group]
    require(
        len(rows) == 2679
        and list(rows) == ordered
        and len(groups) == 11
        and cfg["direct_dispatch"]
        and not schedule.get("validated_units")
    )
    for lane in EXPECTED:
        historic = material(lane)
        require(
            rows == historic
            and all(
                [s for s in historic if s.dataset == name] == group
                for name, group in groups.items()
            )
        )
    require(
        JUDGE
        == dict(
            service="ds_flash_1214_kd",
            model="deepseek-v4.1-flash-1214",
            quota="suwen-metagross",
            endpoint_sha256="8d28f417c8bf6da276cffe2f7e2e6b056a1cd2526e10bc2356705133cc7e26c3",
            shared_workers=8,
        )
    )
    judge_slots.checked_provider(JUDGE, ROOT / "judge-slots")
    require(
        cfg["model"] == "deepseek-v4.1-flash-1214-genbio-kdv1"
        and cfg["service"] == "ds41_1214_genbio_kdv1_tmp_router"
        and cfg["thinking_level"] == "max"
    )
    ready, _ = units.candidates(
        MAIN, groups, SimpleNamespace(waiting=groups), set(), direct=True
    )
    wave = dispatch.allocate(ready, 128)
    require([len(v) for k, v in wave] == [113, 15])
    result = dict(
        rows=len(rows),
        manifest=read(MAIN / "manifest.sha256"),
        order=sha(encoded([vars(s) for s in rows])),
        materials=sha(encoded(list(rows.values()))),
        backends=Counter(v["backend"] for v in rows.values()),
        first={k: len(v) for k, v in wave},
    )
    freeze(CHECKS / "alignment.json", result)
    print(result, flush=True)


def history(lane, rows):
    base = OLD / ("t17-" + lane)
    folders = [base / (base.name + "-" + suffix) for suffix in ("pilot", "main")]
    if lane == "suwen":
        folders.append(OLD / "t17-suwen-retry/t17-suwen-45")
    found = {}
    for folder in folders:
        sub = ledger.manifest(folder, campaign.BASE, archived=True)
        effective = decisions.effective(folder, sub)
        if folder.name == "t17-suwen-45":
            require(
                set(sub) == {s for s, (_, r) in found.items() if r["score"] is None}
                and len(sub) == 45
            )
        for s, r in effective.items():
            require(
                sub[s] == rows[s]
                and r["teacher"]
                == dict(
                    service="ds_flash_1214_" + lane, model="deepseek-v4.1-flash-1214"
                )
                and r["archive_verified"]
                and r["item"] == s.dataset
            )
            if s in found:
                require(found[s][1]["score"] is None)
                if r["score"] is None:
                    continue
            found[s] = (folder, r)
    require(found.keys() == rows.keys())
    counts = Counter(s.dataset for s, (_, r) in found.items() if r["http"]["judge"])
    require(
        counts == EXPECTED[lane]
        and sum(r["score"] is None for _, r in found.values()) == int(lane == "suwen")
    )
    freeze(
        CHECKS / (lane + "-source.json"),
        dict(counts=counts, original=sha(encoded([found[s][1] for s in rows]))),
    )
    return found


if __name__ == "__main__":
    os.umask(0o077)
    check()
