"""Reconcile this task's UUIDs with live account inventory. Never persist raw CLI responses."""

import datetime, json, sys
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
sys.path.insert(0, str(ROOT / "general-rollout"))
from backends import abra
from backends.fc import api
from core.files import read, write, encoded, sha
from core.dispatch import TERMINAL
from benchmarks import adapter


def snapshot():
    config = read(ROOT / "general-rollout/configs/config.json")
    clear = abra.preflight(config)
    own = {p.parent.name for p in D.glob("**/runs/*/receipt.json")}
    runs = abra.cli("list", "--all")
    states = {r["runId"]: r["status"] for r in runs}
    active = sorted(r for r, v in states.items() if v not in TERMINAL)
    pending = sorted(r for r in own if states.get(r) not in TERMINAL)
    result = dict(
        abra=dict(
            observed_at=abra.now(),
            owner_verified=True,
            retained=len(runs),
            active_run_ids=active,
            pending=pending,
            unconfirmed=sorted(own - states.keys()),
            cleared={k: len(v) for k, v in clear.items()},
        )
    )
    templates = api.inventory()
    boxes = api.live_sandboxes()
    result["fc"] = dict(
        template_ids=sorted(templates),
        active_sandbox_ids=sorted(boxes),
        observed_at=abra.now(),
    )
    acr = api.ACR()
    old = read(D.parent / "task-10-dind/retirement.json")["sources"]
    match = {}
    all_tags = []
    for b in old:
        lock = adapter(b)[1]
        repo = "spx-sandbox/deep-swe-v1.1" if b == "deepswe" else lock["image"]["repo"]
        tags = api.tags(acr, acr.repository(repo))
        all_tags.extend(tags.values())
        match[b] = sha(json.dumps(tags, sort_keys=True).encode()) == old[b]["snapshot"]
    result["acr"] = dict(
        observed_at=abra.now(),
        matches_task10_by_repo=match,
        tags=len(all_tags),
        distinct_digests=len(set(all_tags)),
    )
    ledgers = []
    for path in D.glob("**/resources/*/templates.json"):
        m = read(path)
        if m["state"] != "retired":
            ledgers.append(str(path.relative_to(ROOT)))
    result["outstanding_ledgers"] = ledgers
    return result


def update(stage, next_step):
    result = snapshot()
    at = abra.now()
    evidence = D / "inventory" / (at.replace(":", "-") + ".json")
    write(evidence, encoded(result))
    p = ROOT / "abra-ops/state.json"
    d = read(p)
    abra.require(d["active_task"] == D.name)
    t = d["tasks"][D.name]
    a = result["abra"]
    source = str(evidence.relative_to(ROOT))
    d.update(
        updated_at=at,
        active_runs=a["active_run_ids"],
        active_runs_snapshot=dict(
            observed_at=a["observed_at"],
            is_historical_snapshot=True,
            active_run_ids=a["active_run_ids"],
            evidence=source,
        ),
    )
    formal = D / "task11-formal"
    submitted = {
        json.dumps(m["sample"], sort_keys=True)
        for f in formal.glob("runs/*/receipt.json")
        if (r := read(f))["kind"] == "answer"
        for m in r["inputs"].values()
    }
    t.update(
        status=stage,
        observed_at=at,
        in_flight_run_ids=a["pending"],
        pending_cloud_resources=result["outstanding_ledgers"],
        formal_submitted=len(submitted),
        formal_scored=sum(1 for _ in formal.glob("*/*/sample_*/score.json")),
        handoff_snapshot=dict(is_historical_snapshot=True, evidence=source, **result),
        next_step=next_step,
    )
    if (D / "calibration/fbf51ea4/build.json").exists():
        t["image"] = read(D / "calibration/fbf51ea4/build.json")["image"]
    write(p, encoded(d), replace=True)
    print(json.dumps(result))


if __name__ == "__main__":
    update(*sys.argv[1:])
