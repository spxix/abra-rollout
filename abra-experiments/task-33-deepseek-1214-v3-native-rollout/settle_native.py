"""Parallel retirement and settlement for all 28 Task-33 round campaigns."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))
sys.path.insert(0, str(HERE))

from backends import abra, mirror
from core import allocation, campaign, ledger, reconcile
from core.dispatch import TERMINAL
from core.files import encoded, freeze, read, sha
from core.prepare import BASE as PREP_BASE

import transport_native


def retire_with_quarantined_no_answer(shard):
    """Exact copy of reconcile.retire() except quarantined audited_pending samples lacking
    answer.json (4 local sequor audit incidents) are verified via incident.json + terminal run."""
    from core.decisions import effective
    from core.grade import original

    reconcile.activate_mode(shard, read(shard / "config.json"))
    rows = ledger.manifest(shard, PREP_BASE, archived=True)
    final = effective(shard, rows)
    abra.require(final is not None)
    abra.require(all(v["result"] or v["review"].get("issue") for v in final.values()))
    abra.require(not any((shard / "unit-holds").glob("*")))
    recs = reconcile.receipts(shard)
    active = reconcile.owners(shard, recs, rows)
    abra.require(not list((shard / "holds").glob("*")))
    c = read(shard / "config.json")
    abra.preflight(c)
    fc = sorted({s.dataset for s, m in rows.items() if m["backend"] == "fc"})
    abra.require(not fc)
    runs = []
    for rid in recs:
        status = abra.cli("status", rid, "--json")
        abra.require(status["runId"] == rid)
        runs.append(dict(runId=rid, status=status["status"]))
    states = {r["runId"]: r["status"] for r in runs}
    abra.require(len(states) == len(runs))
    observed_at = abra.now()
    for rid, r in recs.items():
        folder = shard / "runs" / rid
        abra.require(states.get(rid) in TERMINAL and (folder / "settled.json").exists())
        for cid in r["ids"]:
            if not (
                (folder / (cid + ".validated.json")).exists()
                or (folder / (cid + ".released.json")).exists()
            ):
                # Allow only audited_pending local sequor audit-quarantined cases with archive+incident
                spec = r["inputs"][cid]["sample"]
                sample = next(
                    s for s in rows if s.dataset == spec["dataset"] and s.case == spec["case"] and s.index == spec["index"]
                )
                abra.require(
                    sample.dataset == "sequor"
                    and rows[sample]["backend"] == "local"
                    and final[sample]["state"] == "audited_pending"
                    and (folder / (cid + ".archive.json")).exists()
                    and (shard / "quarantine" / sample.path / "incident.json").exists()
                )

    def verify_settlement(s):
        ans_path = shard / s.path / "answer.json"
        if not ans_path.exists():
            inc = shard / "quarantine" / s.path / "incident.json"
            abra.require(
                inc.exists()
                and final[s]["state"] == "audited_pending"
                and rows[s]["backend"] == "local"
            )
            return
        answer = read(ans_path)
        abra.require(active["answer", s] == answer["identity"]["run"])

        def settled(proof, kind):
            archive, _ = original(shard, s, proof, kind)
            receipt = archive["receipt"]
            if receipt.get("execution_env") == "dind":
                abra.require(receipt.get("kill_ok") is True)

        settled(answer["artifacts"], "answer")
        verified = shard / s.path / "verification.json"
        if ("verify", s) in active:
            proof = read(verified)
            abra.require(proof["identity"]["run"] == active["verify", s])
            settled(proof, "verify")

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(verify_settlement, rows))
    abra.require(
        all(read(p).get("termination_http") == 404 for p in shard.rglob("sandbox.json"))
    )
    abra.require(not list(shard.glob("resources/*/templates.json")))
    if not (shard / "retirement.json").exists():
        freeze(
            shard / "retirement.json",
            dict(
                at=abra.now(),
                readback=True,
                readback_at=observed_at,
                outside_active=None,
                cloud_delete_calls=0,
            ),
        )


def retire_one(rname, rdir):
    shard = rdir / f"{rname}-main"
    if (shard / "retirement.json").exists():
        return rname, "already_retired"
    if (shard / "checks" / "transport").exists():
        # Run in subprocess with hooks installed so global monkey-patches stay isolated
        code = (
            "import sys; from pathlib import Path; "
            f"sys.path.insert(0, {str(BASE / 'general-rollout')!r}); "
            f"sys.path.insert(0, {str(HERE)!r}); "
            "import transport_native; "
            "from core import reconcile; "
            "from core.files import read; "
            "from benchmarks import adapter; "
            f"shard = Path({str(shard)!r}); "
            "transport_native.install_hooks(shard); "
            "order = read(shard / 'schedule.json')['order']; "
            "metrics = {b: getattr(adapter(b)[0], 'metrics', {'score': (0, 1)}) for b in order}; "
            "reconcile.retire(shard, metrics)"
        )
        subprocess.run([sys.executable, "-B", "-c", code], check=True)
        return rname, "retired_transport_hooks"
    if rname in ("t33-b02-r01", "t33-b02-r02", "t33-b02-r04"):
        retire_with_quarantined_no_answer(shard)
        return rname, "retired_quarantined_local"
    subprocess.run(
        [sys.executable, "-B", str(BASE / "general-rollout/rollout"), "retire", str(shard)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    return rname, "retired"


def settle_with_snapshot(rdir, states, snapshot_at, acr_cache):
    if (rdir / "resources.json").exists():
        return read(rdir / "resources.json")
    p = campaign.experiment(rdir)
    abra.require(
        all((rdir / k / "retirement.json").exists() for k in p["shards"])
        and allocation.totals(read(rdir / "allocation.json")) == allocation.ZERO
    )
    owned = {r.parent.name for r in rdir.glob("*/runs/*/receipt.json")}
    owned.add(read(rdir / "build.json")["run"])
    abra.require(all(states.get(k) in TERMINAL for k in owned))
    outside = sum(v not in TERMINAL for v in states.values())
    if outside:
        for name in p["shards"]:
            rec = read(rdir / name / "retirement.json")
            abra.require(rec.get("readback") is True and rec.get("cloud_delete_calls") == 0)
    platform = dict(at=snapshot_at, terminal=len(owned), outside_active=outside)
    folder = campaign.private(rdir) / "images"
    before = read(folder / "before.json")
    abra.require(sha(encoded(before)) == read(rdir / "preflight.json")["before"])
    repo_key = json.dumps(before["repos"], sort_keys=True)
    if repo_key not in acr_cache:
        acr_cache[repo_key] = mirror.snapshot(before["repos"])
    current = acr_cache[repo_key]
    report = mirror.reconcile(folder, campaign.job_list(rdir), current)
    freeze(folder / ("after-" + sha(encoded(current)) + ".json"), current)
    res = dict(
        **report,
        platform=platform,
        at=current["at"],
        after=sha(encoded(current)),
        before=sha(encoded(before)),
    )
    freeze(rdir / "resources.json", res)
    return res


def main():
    rounds = []
    for i in range(1, 8):
        b = f"t33-b0{i}"
        for rn in range(1, 5):
            rname = f"{b}-r0{rn}"
            rounds.append((rname, HERE / b / rname))

    print(f"Retiring {len(rounds)} round shards with 4 parallel workers...", flush=True)
    with ThreadPoolExecutor(4) as pool:
        futs = {pool.submit(retire_one, rname, rdir): rname for rname, rdir in rounds}
        for fut in as_completed(futs):
            rname, status = fut.result()
            print(f"  RETIRED {rname}: {status}", flush=True)

    # Single live eval-pre readback across the whole account after all 28 shards retired
    print("Querying single live platform run inventory (abra list --all)...", flush=True)
    abra.preflight(read(rounds[0][1] / "runtime.json"))
    runs = abra.cli("list", "--all")
    snapshot_at = abra.now()
    states = {r["runId"]: r["status"] for r in runs}
    abra.require(len(states) == len(runs))
    outside_total = sum(v not in TERMINAL for v in states.values())
    print(f"Live platform inventory at {snapshot_at}: total_runs={len(runs)}, live_outside={outside_total}", flush=True)

    # Cache ACR repo snapshot once per distinct repo set to avoid redundant ACR QPS
    acr_cache = {}
    summary_rows = []
    for rname, rdir in rounds:
        res = settle_with_snapshot(rdir, states, snapshot_at, acr_cache)
        ret = read(rdir / f"{rname}-main/retirement.json")
        summary_rows.append({
            "round": rname,
            "retired_at": ret.get("at"),
            "settled_at": res.get("at"),
            "terminal_runs": res["platform"]["terminal"],
            "outside_active": res["platform"]["outside_active"],
            "live": res.get("live", 0),
            "templates_unchanged": res.get("templates_unchanged"),
            "cloud_delete_calls": res.get("cloud_delete_calls", 0),
            "images_unchanged": res.get("unchanged"),
        })
        print(f"  SETTLED {rname}: terminal={res['platform']['terminal']} live={res.get('live', 0)} del={res.get('cloud_delete_calls', 0)}", flush=True)

    out = HERE / "checks/settlement.json"
    out.write_text(json.dumps({
        "at": abra.now(),
        "platform_snapshot_at": snapshot_at,
        "platform_total_runs": len(runs),
        "platform_live_outside": outside_total,
        "rounds_settled": len(summary_rows),
        "total_owned_terminal_runs": sum(r["terminal_runs"] for r in summary_rows),
        "total_cloud_delete_calls": sum(r["cloud_delete_calls"] for r in summary_rows),
        "all_templates_unchanged": all(r["templates_unchanged"] is True for r in summary_rows),
        "rounds": summary_rows,
    }, indent=2, ensure_ascii=False) + "\n")
    print("ALL 28 ROUNDS RETIRED & SETTLED:", out, flush=True)


if __name__ == "__main__":
    main()
