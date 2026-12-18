"""Bind the original Task-20 materials and gate each Task-22 arm on its predecessor."""

import os
import runpy
import sys
from pathlib import Path

LOCAL = Path(__file__).resolve().parent
sys.path.insert(0, str(LOCAL.parents[1] / "general-rollout"))

from backends import abra, analysis_host, audit
from backends.abra import require
from core import allocation, archive, build, campaign, grade, ledger, replay
from core.files import encoded, freeze, read, sha, write

ORIGIN = LOCAL.parent / "task-20-deepseek-1214-genv1/t20-deepseek-1214-genv1"
BASE = ORIGIN / "t20-main"
ORIGINAL = campaign.experiment(ORIGIN)["config"]
WORKTREES = LOCAL.parents[2] / ".codex/worktrees"
INDEX = LOCAL.parents[1] / ".data/pools/t22-deepswe.json"
COMMIT = "f6f2fa9a0a43a54953c43b659b98803875344d85"
SOURCE = "4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde"
EARLY = LOCAL / "t22-200k"
LATE = LOCAL / "t22-380k"
HERE = LOCAL.parent / "task-19-deepseek-1214-kd"


def finished(root):
    batch = root / (root.name + "-main")
    state = read(batch / "status.json")
    require(state["scored"] == state["planned"] == 113 and not state["reserved_runs"])
    require(not state["quarantined"] and not state["unknown"] and not state["holds"])
    require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    require(
        (root / "resources.json").is_file() and (batch / "decisions.sha256").is_file()
    )


def select():
    source = campaign.private(ORIGIN) / "index.json"
    require(sha(source.read_bytes()) == ORIGINAL["index_sha256"] == SOURCE)
    require(
        read(BASE / "decisions.sha256")
        == "f63764b5b62a6e0de785a25e05f74af0048af1b9c1600e51377cca19f09a272f"
    )
    if ROOT != EARLY:
        finished(EARLY)
    if HIGH:
        if (LATE / "blocked.json").exists():
            blocked = read(LATE / "blocked.json")
            require(
                blocked["service_limit"]
                and not list(LATE.glob("*/runs/*/receipt.json"))
            )
            require(blocked["probe"] == sha((LATE / "length.json").read_bytes()))
        else:
            finished(LATE)
    elif ROOT == LATE:
        require(read(LATE / "length.json")["compatible"] is True)
    cfg = campaign.experiment(ORIGIN)["config"]
    teacher = cfg["teachers"]["genv1"]
    teacher["batches"] = [{"name": MAIN.name}]
    cfg["name"] = ROOT.name
    if HIGH:
        teacher["provider"].update(thinking_level="high", thinking_map={"high": "high"})
        require(cfg == read(LOCAL / "t22-high.json"))
        write(ROOT / "build.json", (ORIGIN / "build.json").read_bytes())
        require(sha((ROOT / "build.json").read_bytes()) == cfg["reuse_build_sha256"])
    else:
        index = read(source)
        index["rows"] = [r for r in index["rows"] if r["dataset"] == "deepswe"]
        require(
            len(index["rows"]) == 113 and INDEX.parent.stat().st_mode & 0o777 == 0o700
        )
        freeze(INDEX, index)
        require(INDEX.stat().st_mode & 0o777 == 0o600)
        source = INDEX
        cfg.update(
            order=["deepswe"],
            index_sha256=sha(source.read_bytes()),
            commit=COMMIT,
            reuse_build_sha256=sha((ROOT / "build.json").read_bytes()),
        )
        teacher["provider"]["compact_threshold"] = THRESHOLD
    path = LOCAL / (ROOT.name + ".json")
    if not HIGH:
        freeze(path, cfg)
    image = build.verified(ROOT, cfg["commit"])
    record = read(ROOT / "build.json")
    require(abra.cli("profile", "--run", record["run"], "--json")["image"] == image)
    with ledger.locked(ROOT):
        print(campaign.initialize(ROOT, source, path), flush=True)
        old = ROOT / "default/config.json"
        if old.exists() and "source_commit" not in read(old):
            require(read(old)["commit"] == cfg["commit"] and record["answer_verified"])
            old.rename(CHECKS / "build-config.json")
        name, branch = (
            ("task-13-omni", "wndai/task-13-omni")
            if HIGH
            else ("task-22-genv1-compact", "codex/task-22-genv1-compact")
        )
        campaign.control(ROOT, WORKTREES / name / "AbraNext", "origin/" + branch)
    with ledger.locked(MAIN):
        print(campaign.prepare_batch(MAIN), flush=True)
    align()


def align():
    cfg = read(MAIN / "config.json")
    schedule = read(MAIN / "schedule.json")
    campaign.verify_batch(MAIN, cfg, schedule)
    base = read(BASE / "config.json")
    old = read(BASE / "schedule.json")
    rows = ledger.manifest(MAIN, campaign.BASE)
    previous = ledger.manifest(BASE, campaign.BASE, archived=True)
    expected = {s: v for s, v in previous.items() if HIGH or s.dataset == "deepswe"}
    require(
        list(rows.items()) == list(expected.items())
        and len(rows) == (2679 if HIGH else 113)
    )
    allowed = {"source_commit", "campaign", "revision"}
    if HIGH:
        require(
            schedule == old
            and cfg["thinking_level"] == "high"
            and cfg["thinking_map"] == {"high": "high"}
        )
        allowed.update(("thinking_level", "thinking_map"))
    else:
        require(cfg["compact_threshold"] == THRESHOLD and cfg["commit"] == COMMIT)
        require(schedule["order"] == schedule["unit_order"] == ["deepswe"])
        for key in ("ids", "units", "bindings"):
            require(
                schedule[key] == {k: v for k, v in old[key].items() if k == "deepswe"}
            )
        allowed.update(("compact_threshold", "commit", "image", "build_sha256"))
    delta = {k for k in cfg.keys() | base.keys() if cfg.get(k) != base.get(k)}
    require(delta <= allowed and schedule["judge"] == old["judge"])
    for tools in (False, True):
        target = abra.entry(base, old, "deepswe", tools=tools)
        if HIGH:
            target["thinkingLevelMap"] = {"high": "high"}
        require(abra.entry(cfg, schedule, "deepswe", tools=tools) == target)
        require(target["maxTokens"] == (65536 if tools else 131072))
        require(target["contextWindow"] == (320000 if tools else 400000))
    endpoint = sha(abra.provider(cfg, sandbox=True)["baseUrl"].rstrip("/").encode())
    require(endpoint == read(BASE / "answer-endpoint.sha256"))
    require(
        not grade.quota(cfg).paused() and not grade.quota(schedule["judge"]).paused()
    )
    require(
        {k: len(v) for k, v in abra.preflight(cfg).items()}
        == read(ROOT / "preflight.json")["cleared"]
    )
    proof = {
        "rows": len(rows),
        "source_index": SOURCE,
        "order": sha(encoded([vars(s) for s in rows])),
        "materials": sha(encoded(list(rows.values()))),
        "manifest": read(MAIN / "manifest.sha256"),
        "changed": sorted(delta),
        "endpoint": endpoint,
        "source": cfg["source_commit"],
        "commit": cfg["commit"],
        "image": cfg["image"],
        "effort": cfg["thinking_level"],
        "threshold": cfg.get("compact_threshold", 303616),
    }
    freeze(CHECKS / "alignment.json", proof)
    print(proof, flush=True)


def pilot():
    """Grant a single answer, then retain only verifier capacity before the next tick."""
    import time
    from datetime import UTC, datetime
    from subprocess import DEVNULL, Popen

    with ledger.locked(CHECKS / "launch"):
        align()
        report = read(max(CHECKS.glob("inventory-*.json")))
        age = datetime.now(UTC) - datetime.fromisoformat(report["at"])
        require(age.total_seconds() < 300 and report["sandboxes"] == 0)
        remaining = report["other_planned"] - report["other_scored"]
        require(remaining + report["outside_cases"] < 128)
        require(not list(MAIN.glob("runs/*/receipt.json")))
        require(allocation.totals(read(ROOT / "allocation.json")) == allocation.ZERO)
        grant = {
            "slots": 1,
            "service_slots": 2,
            "verification_slots": 1,
            "judge_workers": 1,
            "sandbox_slots": 1,
        }
        allocation.grant(ROOT, {MAIN.name: grant})
        try:
            worker = Popen(
                [sys.executable, str(campaign.BASE / "rollout"), "run", str(MAIN)],
                stdin=DEVNULL,
                stdout=DEVNULL,
                stderr=DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
            while not list(MAIN.glob("runs/*/receipt.json")):
                require(worker.poll() is None)
                time.sleep(0.2)
        finally:
            allocation.grant(ROOT, {MAIN.name: {"slots": 0}})
        (receipt,) = MAIN.glob("runs/*/receipt.json")
        rec = read(receipt)
        require(rec["kind"] == "answer" and len(rec["ids"]) == 1)
        watcher = Popen(
            [sys.executable, __file__, arm, "monitor"],
            stdin=DEVNULL,
            stdout=DEVNULL,
            stderr=DEVNULL,
            start_new_session=True,
        )
        freeze(
            CHECKS / "launch.json",
            {
                "at": abra.now(),
                "run": rec["run_id"],
                "controller": worker.pid,
                "monitor": watcher.pid,
                "inventory": report["at"],
            },
        )
        print(abra.now(), "reserved", rec["run_id"], flush=True)


def read_packet(folder, s):
    answer = read(folder / s.path / "answer.json")
    art = answer["artifacts"]
    run = answer["identity"]["run"]
    rec = read(folder / "runs" / run / "receipt.json")
    require(answer["sample"] == vars(s) and art["source"]["verified"])
    require(rec["endpoint_sha256"] == read(BASE / "answer-endpoint.sha256"))
    path = archive.packet(folder, s, "answer") / run / "archive.json"
    require(sha(path.read_bytes()) == art["archive_sha256"])
    data = read(path)
    return answer, data, [v for k, v in data["wire"] if k == "abra.request"]


def accept():
    from context_metrics import responses

    align()
    cfg = read(MAIN / "config.json")
    analysis_host.configure(cfg)
    rows = ledger.manifest(MAIN, campaign.BASE)
    st = read(MAIN / "status.json")
    require(1 <= st["scored"] <= 3 and not st["reserved_runs"] and not st["unknown"])
    require(
        not any(st[k] for k in ("holds", "quarantined", "quota_paused", "judge_paused"))
    )
    require(read(ROOT / "allocation.json")[MAIN.name]["target"]["slots"] == 0)
    checks = []
    for s in list(rows)[: st["scored"]]:
        old, a, qs = read_packet(BASE, s)
        new, b, req = read_packet(MAIN, s)
        identity = new["identity"]
        require(
            all(identity[k] != old["identity"][k] for k in ("session", "task", "run"))
        )
        require(
            qs[0]["tools"] == req[0]["tools"] and qs[0]["context"] == req[0]["context"]
        )
        expected = audit.fingerprint(cfg["thinking_level"])
        require(req[0]["params"] == dict(qs[0]["params"], reasoning_effort=expected))
        require(all(q["params"]["reasoning_effort"] == expected for q in req))
        require(req[0]["output_limit"] == qs[0]["output_limit"] == 65536)
        response = [v for k, v in b["wire"] if k == "abra.response"]
        require(
            response[0]["prompt_tokens"]
            == next(v["prompt_tokens"] for k, v in a["wire"] if k == "abra.response")
        )
        require(
            any(
                v.get("reasoning", {}).get("reasoning_content") not in (None, sha(b""))
                for v in response
            )
        )
        r = b["receipt"]
        require(
            r["compaction"] == a["receipt"]["compaction"]
            and r.get("compact_threshold") == THRESHOLD
        )
        require(
            r["archive_verified"] and r["kill_ok"] and r["export_ok"] and b["calls"]
        )
        require(
            all(
                r[k] == a["receipt"][k]
                for k in (
                    "image",
                    "image_id",
                    "base_sha",
                    "active_tools",
                    "timeout_sec",
                )
            )
        )
        path = archive.packet(MAIN, s, "answer") / identity["run"] / "archive.json"
        turns, cuts = responses(path, new["artifacts"]["archive_sha256"])
        score = read(MAIN / s.path / "score.json")
        require(
            score["answer_sha256"] == sha((MAIN / s.path / "answer.json").read_bytes())
        )
        require(score["result"] == replay.recorded_score(MAIN, s, rows[s]))
        vpath = MAIN / s.path / "verification.json"
        checks.append(
            {
                "case": sha(s.case.encode()),
                "sample": s.index,
                "identity": identity,
                "verify": read(vpath)["identity"] if vpath.exists() else None,
                "requests": len(req),
                "effort": cfg["thinking_level"],
                "cap": req[0]["output_limit"],
                "min_limit": min(q["output_limit"] for q in req),
                "cuts": [
                    [sum(turns[i - 1]), turns[i][0] if i < len(turns) else None]
                    for i in cuts
                ],
                "output": sum(d for _, d in turns),
                "patch_bytes": r["patch_bytes"],
                "termination": new["termination"],
                "score": score["result"]["score"],
                "label": score["result"].get("label"),
                "replayed": True,
            }
        )
    require(any(row["verify"] for row in checks))
    freeze(CHECKS / "pilot.json", checks)
    print(checks, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    arm, action = sys.argv[1:]
    THRESHOLD = {"200k": 200000, "380k": 380000, "high": None}[arm]
    HIGH = arm == "high"
    ROOT = LOCAL / ("t22-" + arm)
    MAIN = ROOT / (ROOT.name + "-main")
    CHECKS = ROOT / "checks"
    if action in ("monitor", "regulate"):
        CFG = campaign.experiment(ROOT)["config"]
        sys.modules["records"] = sys.modules[__name__]
        runpy.run_path(str(HERE / (action + ".py")), run_name="__main__")
    else:
        {"prepare": select, "align": align, "pilot": pilot, "accept": accept}[action]()
