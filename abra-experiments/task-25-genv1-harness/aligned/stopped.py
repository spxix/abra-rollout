"""Reconcile the user-terminated study without solving, retrying, or deleting anything."""

import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from core.dispatch import TERMINAL

import compact_impact as cp
import effects
import patterns
import study
from study import LABELS, OUT, abra, allocation, encoded, freeze, read, require, sha

D = OUT / "checks/owner-stop"
R = OUT / "results"


def ledger():
    authorized = read(D / "request.json")["runs"]
    cancel = read(D / "readback.json")
    require(
        cancel["request"] == sha((D / "request.json").read_bytes())
        and set(cancel["runs"]) == set(authorized)
    )
    paths = {}
    for p in OUT.glob("t25-*/*/runs/*/receipt.json"):
        require(p.parent.name not in paths)
        paths[p.parent.name] = p
    require(len(paths) == 425)

    def verify(rid):
        p = paths[rid]
        b = p.parents[2]
        rc = read(p)
        cfg = read(b / "config.json")
        require(
            all(
                rc[k] == cfg[k]
                for k in ["owner", "tenant", "commit", "image", "revision"]
            )
        )
        require(rc["experiment"] == b.name and rc["run_id"] == rid)
        (cid,) = rc["ids"]
        s = study.ledger.Sample(**rc["inputs"][cid]["sample"])
        v = abra.cli("status", rid, "--json")
        require(
            v["runId"] == rid
            and v["status"] in TERMINAL
            and v["cleanup"]["state"] == "completed"
        )
        if rid in authorized:
            require(
                authorized[rid]["receipt"] == sha(p.read_bytes())
                and cancel["runs"][rid]["status"] == v["status"]
            )
            require(
                authorized[rid]["case"] == sha(s.case.encode())
                and rc["kind"] == "answer"
            )
            require(not (b / s.path / "score.json").exists())
        else:
            require((p.parent / "settled.json").exists())
        return rid, {
            "case": sha(s.case.encode()),
            "sample": s.index,
            "kind": rc["kind"],
            "batch": b.name,
            "prepared": rc["prepared"],
            "receipt": sha(p.read_bytes()),
            "status": v["status"],
            "cleanup": v["cleanup"]["state"],
        }

    abra.preflight(read(study.cohort("mini-kd")[0] / "config.json"))
    with ThreadPoolExecutor(4) as pool:
        runs = dict(pool.map(verify, sorted(paths)))
    freeze(D / "all-runs.json", runs)
    print(
        "verified", len(runs), Counter(x["status"] for x in runs.values()), flush=True
    )


def final():
    account = read(D / "account.json")
    inv = read(D / "inventory.json")
    owned = read(D / "all-runs.json")
    cancel = read(D / "request.json")["runs"]
    t = set(owned) | set(account["builds"])
    require(len(t) == account["terminal"] and sha(encoded(sorted(t))) == account["ids"])
    require(inv["cloud_delete_calls"] == 0)
    roots = sorted(p for p in OUT.glob("t25-*") if p.is_dir())
    require(len(roots) == inv["roots"])
    for p in roots:
        require(not study.campaign.job_list(p))
        require(allocation.totals(read(p / "allocation.json")) == allocation.ZERO)
        proof = read(D / (p.name + ".json"))
        require(proof["cloud_delete_calls"] == 0 and proof["after"] == inv["snapshot"])
    data = patterns.snapshot()
    mapped, events = patterns.projections(data, True)
    positions = {}
    proof = {}

    def claim(rid, label, reason, case, kind):
        require(rid not in positions and rid in owned and owned[rid]["kind"] == kind)
        require(owned[rid]["case"] == case and owned[rid]["sample"] == 1)
        positions[rid] = [label, reason]

    for k in LABELS:
        _, c = study.cohort(k)
        for v in data[k]:
            claim(v["identity"]["run"], k, "kept", v["case"], "answer")
            if v["patch"].get("verify"):
                claim(v["patch"]["verify"]["run"], k, "kept", v["case"], "verify")
        failed = read(c / "repairs.json") if (c / "repairs.json").exists() else []
        for v in failed:
            require(
                v["decision"] in ("repair_service", "repair_adapter")
                and not v["patch_bytes"]
            )
            claim(v["identity"]["run"], k, v["decision"], v["case"], "answer")
            if v.get("prior_verification"):
                claim(
                    v["prior_verification"]["run"], k, "superseded", v["case"], "verify"
                )
        stopped = [rid for rid, v in cancel.items() if v["label"] == k]
        for rid in stopped:
            claim(rid, k, "owner_stop", cancel[rid]["case"], "answer")
        ids = [v["case"] for v in data[k] + failed] + [
            cancel[t]["case"] for t in stopped
        ]
        require(
            len(ids) == len(set(ids)) and set(ids) <= {v["case"] for v in data["pi-kd"]}
        )
        proof[k] = {
            "denominator": 113,
            "submitted": len(ids),
            "never_submitted": 113 - len(ids),
            "cancelled": len(stopped),
            "service": sum(t["decision"] == "repair_service" for t in failed),
            "adapter": sum(t["decision"] == "repair_adapter" for t in failed),
            "kept": effects.describe(data[k]),
            "missing": 113 - len(data[k]),
        }
    require(set(positions) == set(owned))
    freeze(D / "classification.json", positions)
    freeze(R / "pi-transitions.json", patterns.compare(mapped, events))
    judge = cp.blind(True)
    freeze(
        R / "compact-impact.json",
        {
            "same_history": cp.pairs(),
            "natural": {k: cp.natural(list(v.values())) for k, v in events.items()},
            "judge": judge,
        },
    )
    calls = OUT / "calls/judge-kd"
    used = [
        d
        for d in calls.iterdir()
        if (d / "receipt.json").exists() and not d.name.startswith("fixture")
    ]
    results = [read(d / "result.json") for d in used if (d / "result.json").exists()]
    require(all(x["valid"] and x["match"] for x in results))
    exam = {
        "planned": 100,
        "started": len(used),
        "records": len(results),
        "complete_pairs": judge["tasks"],
        "unpaired": len(results) - 2 * judge["tasks"],
        "interrupted": len(used) - len(results),
        "not_started": 100 - len(used),
    }
    answers = sum(len(data[t]) for t in LABELS)
    require(answers == 149 and sum(p["submitted"] for p in proof.values()) == 286)
    freeze(
        R / "stopped.json",
        {
            "status": "stopped_by_user",
            "at": abra.now(),
            "valid": answers,
            "planned": 791,
            "missing": 791 - answers,
            "columns": proof,
            "roles": Counter(v["kind"] for v in owned.values()),
            "review": exam,
            "cloud": inv,
            "account": account,
            "ids": sha(encoded(positions)),
            "readback": sha(encoded(owned)),
            "remaining": 0,
        },
    )
    print(answers, exam)


if __name__ == "__main__":
    {"ledger": ledger, "final": final}[sys.argv[1]]()
