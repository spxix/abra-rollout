"""Freeze the exact first-pass timeouts, then run one independently accounted resample."""

import os
import sys
import time
import json
import subprocess
import runpy
from datetime import UTC, datetime
from collections import Counter
from pathlib import Path

from backends import abra
from backends.abra import require
from core import allocation, archive, build, campaign, grade, ledger, replay
from core.files import read, freeze, write, sha, encoded

LOCAL = Path(__file__).resolve().parent
WORK = LOCAL.parents[1]
SUP = LOCAL / "supplement"
PRIMARY = LOCAL / "t23-deepseek-1214-genv1-genbiov1"
BASE = PRIMARY / "t23-main"
HERE = LOCAL.parent / "task-19-deepseek-1214-kd"
CFG = campaign.experiment(PRIMARY)["config"]
OLD_INDEX = WORK / ".data/pools/task-17-deepseek-1214/index.json"
HARNESS = WORK.parent / ".codex/worktrees/task-13-omni/AbraNext"


def groups():
    return sorted(SUP.glob("t23-timeout*/t23-resample*/manifest.sha256"))


def targets(base, label):
    rows = ledger.manifest(base, campaign.BASE, archived=True)
    found = {}
    for s in rows:
        p = base / s.path / "score.json"
        if not p.exists():
            continue
        score = read(p)
        if score["result"]["label"] != label:
            continue
        a = p.parent / "answer.json"
        answer = read(a)
        require(
            score["sample"] == answer["sample"] == vars(s)
            and sha(a.read_bytes()) == score["answer_sha256"]
        )
        proof = answer["artifacts"]
        packet = (
            archive.packet(base, s, "answer")
            / answer["identity"]["run"]
            / "archive.json"
        )
        require(
            proof["source"]["verified"]
            and sha(packet.read_bytes()) == proof["archive_sha256"]
        )
        r = read(packet)
        require(r["receipt"]["timeout_sec"] == 10800 and score["result"]["score"] == 0)
        if label == "timeout":
            require(
                grade.incomplete_reason(r) == "timeout"
                and r["receipt"]["budget_exhausted"]
            )
        else:
            require(
                label == "tests_timeout"
                and s.dataset == "deepswe"
                and (p.parent / "verification.json").exists()
            )
        found[s] = dict(
            case_sha256=sha(s.case.encode()),
            dataset=s.dataset,
            index=s.index,
            answer=score["answer_sha256"],
            score=sha(p.read_bytes()),
            run=answer["identity"]["run"],
            archive=proof["archive_sha256"],
        )
    return found


def pick():
    require(sha(OLD_INDEX.read_bytes()) == CFG["index_sha256"])
    known = targets(BASE, "timeout")
    prior = set()
    for manifest in groups():
        if manifest.parent == MAIN:
            continue
        used = ledger.manifest(manifest.parent, campaign.BASE, archived=True)
        require(not (prior & used.keys()) and set(used) <= known.keys())
        prior.update(used)
    selected = {s: v for s, v in known.items() if s not in prior}
    require(selected)
    index = read(OLD_INDEX)
    index["rows"] = [
        r for r in index["rows"] if ledger.Sample(r["dataset"], r["id"], 1) in selected
    ]
    require(len(index["rows"]) == len(selected))
    sizes = Counter(s.dataset for s in selected)
    if not SUFFIX:
        require(sizes == dict(deepswe=37, office=1, browsecomp=21))
    require(INDEX.parent.stat().st_mode & 0o777 == 0o700)
    freeze(INDEX, index)
    require(INDEX.stat().st_mode & 0o777 == 0o600)
    cfg = campaign.experiment(PRIMARY)["config"]
    cfg.update(name=ROOT.name, index_sha256=sha(INDEX.read_bytes()), order=list(sizes))
    cfg["teachers"][cfg["control"]]["batches"] = [dict(name=MAIN.name)]
    freeze(SUP / (ROOT.name + ".json"), cfg)
    scope = dict(
        primary_manifest=read(BASE / "manifest.sha256"),
        label="timeout",
        n=len(selected),
        counts=sizes,
        index=cfg["index_sha256"],
        first_pass=sha(encoded(list(selected.values()))),
    )
    freeze(CHECKS / "scope.json", scope)
    print(scope, flush=True)
    return cfg


def inventory():
    rec = read(max(SUP.glob("inventory-*.json")))
    require(
        0
        <= (datetime.now(UTC) - datetime.fromisoformat(rec["at"])).total_seconds()
        < 600
    )
    require(rec["outside_cases"] <= 128 and not rec["quota_paused"])
    return rec


def prepare():
    with ledger.locked(ROOT):
        cfg = pick()
        inv = inventory()
        require(inv["source"] == campaign.source_version())
        write(ROOT / "build.json", (PRIMARY / "build.json").read_bytes())
        require(sha((ROOT / "build.json").read_bytes()) == cfg["reuse_build_sha256"])
        image = build.verified(ROOT, cfg["commit"])
        require(
            abra.cli("profile", "--run", read(ROOT / "build.json")["run"], "--json")[
                "image"
            ]
            == image
        )
        print(campaign.initialize(ROOT, INDEX, SUP / (ROOT.name + ".json")), flush=True)
        campaign.control(ROOT, HARNESS, "origin/wndai/task-13-omni")
    with ledger.locked(MAIN):
        print(campaign.prepare_batch(MAIN), flush=True)
    align()


def align():
    c = read(MAIN / "config.json")
    old = read(BASE / "config.json")
    require(
        {k for k in c.keys() | old.keys() if c.get(k) != old.get(k)}
        <= {"campaign", "source_commit", "revision"}
    )
    schedule = read(MAIN / "schedule.json")
    campaign.verify_batch(MAIN, c, schedule)
    require(schedule["judge"] == CFG["judge"] and c["solve_timeout_sec"] == 10800)
    require(
        sha(abra.provider(c, sandbox=True)["baseUrl"].encode())
        == read(BASE / "answer-endpoint.sha256")
    )
    rows = ledger.manifest(MAIN, campaign.BASE)
    first = ledger.manifest(BASE, campaign.BASE, archived=True)
    require(list(rows.items()) == [(s, m) for s, m in first.items() if s in rows])
    selected = targets(BASE, "timeout")
    scope = read(CHECKS / "scope.json")
    require(
        len(rows) == scope["n"]
        and sha(encoded([selected[s] for s in rows])) == scope["first_pass"]
    )
    freeze(
        CHECKS / "alignment.json",
        dict(
            rows=len(rows),
            order=sha(encoded([vars(s) for s in rows])),
            materials=sha(encoded(list(rows.values()))),
            manifest=read(MAIN / "manifest.sha256"),
            model=c["model"],
            endpoint=read(BASE / "answer-endpoint.sha256"),
            timeout_sec=10800,
        ),
    )
    return c


def spawn(args):
    return subprocess.Popen(
        [sys.executable, "-B", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )


def launch():
    with ledger.locked(CHECKS / "launch"):
        require(not list(MAIN.glob("runs/*/receipt.json")))
        require(allocation.totals(read(ROOT / "allocation.json")) == allocation.ZERO)
        c = align()
        proof = inventory()
        clear = abra.preflight(c)
        require(
            proof["cleared"] == {k: len(v) for k, v in clear.items()}
            and not grade.quota(c).paused()
        )
        outer = allocation.totals(read(PRIMARY / "allocation.json"))
        require(
            outer["judge_workers"] <= 4
            and outer["verification_slots"] == 0
            and (PRIMARY / "checks/manual").exists()
        )
        n = min(44, 80 - outer["slots"], len(ledger.manifest(MAIN, campaign.BASE)))
        require(n > 0)
        grant = dict(
            slots=n,
            verification_slots=7,
            judge_workers=4,
            sandbox_slots=51,
            service_slots=48,
        )
        require(all(outer[k] + v <= CFG["limits"][k] for k, v in grant.items()))
        allocation.grant(ROOT, {MAIN.name: grant})
        controller = spawn([campaign.BASE / "rollout", "run", MAIN])
        for _ in range(600):
            require(controller.poll() is None)
            paths = list(MAIN.glob("runs/*/receipt.json"))
            if paths and (MAIN / "status.json").exists():
                break
            time.sleep(0.2)
        first = min(map(read, paths), key=lambda r: r["prepared"])
        require(first["endpoint_sha256"] == read(BASE / "answer-endpoint.sha256"))
        watcher = spawn([__file__, "monitor", SUFFIX])
        job = dict(
            at=abra.now(),
            inventory=proof["at"],
            first=first["run_id"],
            controller=controller.pid,
            monitor=watcher.pid,
            grant=grant,
            main_charge=outer,
        )
        freeze(CHECKS / "launch.json", job)
        print(job, flush=True)


def bind(suffix):
    global ROOT, MAIN, CHECKS, INDEX, SUFFIX
    require(not suffix or (suffix.startswith("-") and suffix[1:].isdigit()))
    SUFFIX = suffix
    ROOT = SUP / ("t23-timeout" + suffix)
    MAIN = ROOT / ("t23-resample" + suffix)
    CHECKS = ROOT / "checks"
    INDEX = OLD_INDEX.parents[1] / (ROOT.name + ".json")


bind("")
if __name__ == "__main__":
    os.umask(0o077)
    action = sys.argv[1]
    bind(sys.argv[2] if len(sys.argv) > 2 else "")
    if action == "monitor":
        CFG = campaign.experiment(ROOT)["config"]
        sys.modules["records"] = sys.modules[__name__]
        runpy.run_path(str(HERE / "monitor.py"), run_name="__main__")
    else:
        {"prepare": prepare, "align": align, "launch": launch}[action]()
