"""Task-20. Select the original single-turn truncations, then gate the 256K rollout."""

import json
import os
import runpy
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "general-rollout"))
from backends import abra, audit
from backends.abra import require
from core import archive, campaign, decisions, grade, judge_slots, ledger
from core.files import encoded, freeze, read, sha, write

WORK = HERE / "budget-256k"
ROOT = WORK / "t20-budget-256k"
MAIN = ROOT / "t20-256k"
CHECKS = ROOT / "checks"
ORIGIN = HERE / "t20-deepseek-1214-genv1"
BASE = ORIGIN / "t20-main"
INDEX = campaign.BASE.parent / ".data/pools/t20-budget-256k.json"
BEFORE, AFTER = 131072, 262144
SIZES = dict(apex=10, arxivmath=132, hle_diamond=384, mmmu_pro=5, ifbench=8, aa=4)
ORIGINAL = campaign.experiment(ORIGIN)["config"]


def original():
    require(
        sha((HERE / "comparison.json").read_bytes())
        == "bda1e1554dc09f6ccf9d1c72d1948d928b39d89e01f5c0c87c96544f72cdc6e7"
    )
    require(
        read(BASE / "decisions.sha256")
        == "f63764b5b62a6e0de785a25e05f74af0048af1b9c1600e51377cca19f09a272f"
    )
    rows = ledger.manifest(BASE, campaign.BASE, archived=True)
    eff = decisions.effective(BASE, rows)
    require(len(eff) == 2679 and all(r["state"] == "scored" for r in eff.values()))
    return rows, eff


def wire(batch, s, rid, digest, cap):
    raw = (archive.packet(batch, s, "answer") / rid / "archive.json").read_bytes()
    require(sha(raw) == digest)
    a = json.loads(raw)
    (req,) = [d for k, d in a["wire"] if k == "abra.request"]
    (resp,) = [d for k, d in a["wire"] if k == "abra.response"]
    (assistant,) = a["assistants"]
    require(
        req["output_limit"] == cap
        and req["params"]["max_completion_tokens"] == audit.fingerprint(cap)
    )
    require(req["params"]["reasoning_effort"] == audit.fingerprint("max"))
    require(
        not req["tools"]
        and not a["calls"]
        and not a["tools"]
        and len(req["context"]) == 64
    )
    require(assistant["model"] == ORIGINAL["teachers"]["genv1"]["provider"]["model"])
    require(
        assistant["thinkingLevel"] == "max" and a["http_attempts"][-1]["status"] == 200
    )
    require(resp["completion_tokens"] == assistant["usage"]["output"] <= cap)
    require(resp["prompt_tokens"] + cap <= 400000)
    return a, req, resp


def select():
    rows, eff = original()
    truncated = {s: r for s, r in eff.items() if r["result"]["label"] == "length"}
    picked = {s: r for s, r in truncated.items() if r["trace"]["turns"] == 1}
    require(
        len(truncated) == 562
        and len(picked) == 543
        and Counter(s.dataset for s in picked) == SIZES
    )
    require(all((s in picked) == (rows[s]["backend"] == "local") for s in truncated))
    require(
        all(
            truncated[s]["trace"]["turns"] > 1 for s in truncated.keys() - picked.keys()
        )
    )
    prompts = []
    for s, r in picked.items():
        require(
            s.index == 1
            and r["score"] == 0
            and r["usage"]["calls"] == 1
            and r["usage"]["outputTokens"] == BEFORE
        )
        a, req, res = wire(BASE, s, r["identity"]["run"], r["archive_sha256"], BEFORE)
        require(
            a["receipt"]["stop_reason"] == res["finish_reason"] == "length"
            and res["completion_tokens"] == BEFORE
        )
        prompts.append(res["prompt_tokens"])
    source = campaign.private(ORIGIN) / "index.json"
    require(sha(source.read_bytes()) == ORIGINAL["index_sha256"])
    index = read(source)
    require(set(index) == {"sources", "rows"})
    require(
        [ledger.Sample(r["dataset"], r["id"], 1) for r in index["rows"]] == list(rows)
    )
    index["rows"] = [r for s, r in zip(rows, index["rows"], strict=True) if s in picked]
    require(INDEX.parent.stat().st_mode & 0o777 == 0o700)
    freeze(INDEX, index)
    require(INDEX.stat().st_mode & 0o777 == 0o600)
    cfg = json.loads(json.dumps(ORIGINAL))
    cfg.update(name=ROOT.name, order=list(SIZES), index_sha256=sha(INDEX.read_bytes()))
    teacher = cfg["teachers"]["genv1"]
    teacher["provider"]["single_turn_max_tokens"] = AFTER
    teacher["batches"] = [dict(name=MAIN.name)]
    freeze(WORK / "config.json", cfg)
    scope = dict(
        decisions=read(BASE / "decisions.sha256"),
        manifest=read(BASE / "manifest.sha256"),
        source_index=ORIGINAL["index_sha256"],
        index_sha256=cfg["index_sha256"],
        planned=len(picked),
        counts=SIZES,
        excluded=Counter(s.dataset for s in truncated if s not in picked),
        ordered=sha(encoded([vars(s) for s in picked])),
        materials=sha(encoded([rows[s] for s in picked])),
        prompt_range=[min(prompts), max(prompts)],
        original_output=sum(r["usage"]["outputTokens"] for r in picked.values()),
    )
    freeze(WORK / "scope.json", scope)
    print(scope, flush=True)
    with ledger.locked(ROOT):
        print(campaign.initialize(ROOT, INDEX, WORK / "config.json"))
        build = (ORIGIN / "build.json").read_bytes()
        require(sha(build) == cfg["reuse_build_sha256"])
        write(ROOT / "build.json", build)


def align():
    scope = read(WORK / "scope.json")
    cfg = read(MAIN / "config.json")
    base = read(BASE / "config.json")
    current = ledger.manifest(MAIN, campaign.BASE)
    original_rows = ledger.manifest(BASE, campaign.BASE, archived=True)
    require(
        len(current) == 543 and all(original_rows[s] == v for s, v in current.items())
    )
    require(sha(encoded([vars(s) for s in current])) == scope["ordered"])
    require(sha(encoded(list(current.values()))) == scope["materials"])
    require(
        {k for k in cfg.keys() | base.keys() if cfg.get(k) != base.get(k)}
        <= {"source_commit", "campaign", "single_turn_max_tokens", "revision"}
    )
    schedule = read(MAIN / "schedule.json")
    campaign.verify_batch(MAIN, cfg, schedule)
    require(
        schedule["judge"] == ORIGINAL["judge"] == read(BASE / "schedule.json")["judge"]
    )
    judge_slots.checked_provider(schedule["judge"], ROOT / "judge-slots")
    require(
        not grade.quota(cfg).paused() and not grade.quota(schedule["judge"]).paused()
    )
    endpoint = sha(abra.provider(cfg, sandbox=True)["baseUrl"].rstrip("/").encode())
    require(endpoint == read(BASE / "answer-endpoint.sha256"))
    for unit in SIZES:
        entry = abra.entry(cfg, schedule, unit)
        require(
            entry
            == dict(
                abra.entry(base, read(BASE / "schedule.json"), unit), maxTokens=AFTER
            )
        )
    proof = dict(
        rows=len(current),
        manifest=read(MAIN / "manifest.sha256"),
        materials=scope["materials"],
        context=entry["contextWindow"],
        cap=entry["maxTokens"],
        judge=schedule["judge"],
        endpoint_sha256=endpoint,
        source=cfg["source_commit"],
        commit=cfg["commit"],
    )
    freeze(CHECKS / "alignment.json", proof)
    print(proof)


if __name__ == "__main__":
    os.umask(0o077)
    action = sys.argv.pop(1)
    if action == "select":
        select()
    elif action == "align":
        align()
    else:
        require(action in ("monitor", "regulate"))
        CFG = campaign.experiment(ROOT)["config"]
        HERE = HERE.parent / "task-19-deepseek-1214-kd"
        sys.modules["records"] = sys.modules[__name__]
        runpy.run_path(str(HERE / (action + ".py")), run_name="__main__")
