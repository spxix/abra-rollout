"""Retire and settle all 4 t33-ext (global R5-R8) rounds in parallel."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))
sys.path.insert(0, str(HERE))

from backends import abra, mirror
from core import allocation, campaign, ledger, reconcile
from core.decisions import effective
from core.dispatch import TERMINAL
from core.files import encoded, freeze, read, sha
from core.grade import original
from core.prepare import BASE as PREP_BASE

import transport_native


def retire_ext_shard(rname, rdir):
    shard = rdir / f"{rname}-main"
    if (shard / "retirement.json").exists():
        return rname, "already_retired"
    # Install hooks in a dedicated subprocess so global patches stay isolated per worker
    code = "\n".join([
        "import sys",
        "from concurrent.futures import ThreadPoolExecutor",
        "from pathlib import Path",
        f"sys.path.insert(0, {str(BASE / 'general-rollout')!r})",
        f"sys.path.insert(0, {str(HERE)!r})",
        "from backends import abra",
        "from core import ledger, reconcile",
        "from core.decisions import effective",
        "from core.dispatch import TERMINAL",
        "from core.files import freeze, read",
        "from core.grade import original",
        "from core.prepare import BASE as PREP_BASE",
        "import transport_native",
        f"shard = Path({str(shard)!r}).resolve()",
        "if (shard / 'checks' / 'transport').exists():",
        "    transport_native.install_hooks(shard)",
        "reconcile.activate_mode(shard, read(shard / 'config.json'))",
        "rows = ledger.manifest(shard, PREP_BASE, archived=True)",
        "final = effective(shard, rows)",
        "abra.require(final is not None)",
        "abra.require(all(v['result'] or v['review'].get('issue') for v in final.values()))",
        "abra.require(not any((shard / 'unit-holds').glob('*')))",
        "recs = reconcile.receipts(shard)",
        "active = reconcile.owners(shard, recs, rows)",
        "abra.require(not list((shard / 'holds').glob('*')))",
        "c = read(shard / 'config.json')",
        "abra.preflight(c)",
        "fc = sorted({s.dataset for s, m in rows.items() if m['backend'] == 'fc'})",
        "abra.require(not fc)",
        "runs = []",
        "for rid in recs:",
        "    status = abra.cli('status', rid, '--json')",
        "    abra.require(status['runId'] == rid)",
        "    runs.append(dict(runId=rid, status=status['status']))",
        "states = {r['runId']: r['status'] for r in runs}",
        "abra.require(len(states) == len(runs))",
        "observed_at = abra.now()",
        "for rid, r in recs.items():",
        "    folder = shard / 'runs' / rid",
        "    abra.require(states.get(rid) in TERMINAL and (folder / 'settled.json').exists())",
        "    for cid in r['ids']:",
        "        if not ((folder / (cid + '.validated.json')).exists() or (folder / (cid + '.released.json')).exists()):",
        "            sp = r['inputs'][cid]['sample']",
        "            sample = next(s for s in rows if s.dataset == sp['dataset'] and s.case == sp['case'] and s.index == sp['index'])",
        "            abra.require(final[sample]['state'] == 'audited_pending' and (folder / (cid + '.archive.json')).exists() and (shard / 'quarantine' / sample.path / 'incident.json').exists())",
        "def verify_settlement(s):",
        "    ans_path = shard / s.path / 'answer.json'",
        "    if not ans_path.exists():",
        "        inc = shard / 'quarantine' / s.path / 'incident.json'",
        "        abra.require(inc.exists() and final[s]['state'] == 'audited_pending')",
        "        return",
        "    answer = read(ans_path)",
        "    abra.require(active['answer', s] == answer['identity']['run'])",
        "    def settled(proof, kind):",
        "        arch, _ = original(shard, s, proof, kind)",
        "        receipt = arch['receipt']",
        "        if receipt.get('execution_env') == 'dind':",
        "            abra.require(receipt.get('kill_ok') is True)",
        "    settled(answer['artifacts'], 'answer')",
        "    verified = shard / s.path / 'verification.json'",
        "    if ('verify', s) in active:",
        "        proof = read(verified)",
        "        abra.require(proof['identity']['run'] == active['verify', s])",
        "        settled(proof, 'verify')",
        "with ThreadPoolExecutor(6) as pool:",
        "    list(pool.map(verify_settlement, rows))",
        "abra.require(all(read(p).get('termination_http') == 404 for p in shard.rglob('sandbox.json')))",
        "abra.require(not list(shard.glob('resources/*/templates.json')))",
        "if not (shard / 'retirement.json').exists():",
        "    freeze(shard / 'retirement.json', dict(at=abra.now(), readback=True, readback_at=observed_at, outside_active=None, cloud_delete_calls=0))",
    ])
    import subprocess
    subprocess.run([sys.executable, "-B", "-c", code], check=True)
    return rname, "retired"


def main():
    rounds = [(f"t33-ext-r0{rn}", HERE / "t33-ext" / f"t33-ext-r0{rn}") for rn in range(1, 5)]
    # Ensure allocation is zero on all 4 finished rounds before settling
    for rname, rdir in rounds:
        if allocation.totals(read(rdir / "allocation.json")) != allocation.ZERO:
            allocation.grant(rdir, {f"{rname}-main": dict(allocation.ZERO)})

    print("Retiring 4 t33-ext shards in parallel...", flush=True)
    with ThreadPoolExecutor(4) as pool:
        futs = {pool.submit(retire_ext_shard, rname, rdir): rname for rname, rdir in rounds}
        for fut in as_completed(futs):
            rname, st = fut.result()
            print(f"  RETIRED {rname}: {st}", flush=True)

    print("Querying single live eval-pre platform run inventory (abra list --all)...", flush=True)
    abra.preflight(read(rounds[0][1] / "runtime.json"))
    runs = abra.cli("list", "--all")
    snapshot_at = abra.now()
    states = {r["runId"]: r["status"] for r in runs}
    abra.require(len(states) == len(runs))
    outside_total = sum(v not in TERMINAL for v in states.values())
    print(f"Live platform inventory at {snapshot_at}: total_runs={len(runs)}, live_outside={outside_total}", flush=True)

    acr_cache = {}
    ext_rows = []
    for rname, rdir in rounds:
        if not (rdir / "resources.json").exists():
            p = campaign.experiment(rdir)
            abra.require(
                all((rdir / k / "retirement.json").exists() for k in p["shards"])
                and allocation.totals(read(rdir / "allocation.json")) == allocation.ZERO
            )
            owned = {r.parent.name for r in rdir.glob("*/runs/*/receipt.json")}
            owned.add(read(rdir / "build.json")["run"])
            abra.require(all(states.get(k) in TERMINAL for k in owned))
            platform = dict(at=snapshot_at, terminal=len(owned), outside_active=outside_total)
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
        res = read(rdir / "resources.json")
        ret = read(rdir / f"{rname}-main/retirement.json")
        ext_rows.append({
            "round": rname,
            "retired_at": ret.get("at"),
            "settled_at": res.get("at"),
            "terminal_runs": res["platform"]["terminal"],
            "outside_active": res["platform"]["outside_active"],
            "live": res.get("live", 0),
            "templates_unchanged": res.get("templates_unchanged"),
            "cloud_delete_calls": res.get("cloud_delete_calls", 0),
        })
        print(f"  SETTLED {rname}: terminal={res['platform']['terminal']} live={res.get('live', 0)} del={res.get('cloud_delete_calls', 0)}", flush=True)

    # Combine with R1-R4 settlement.json into unified 32-round settlement-v1.json
    prev = read(HERE / "checks/settlement.json")
    all_rounds = list(prev["rounds"]) + ext_rows
    out = HERE / "checks/settlement-v1.json"
    out.write_text(json.dumps({
        "at": abra.now(),
        "platform_snapshot_at": snapshot_at,
        "platform_total_runs": len(runs),
        "platform_live_outside": outside_total,
        "rounds_settled": len(all_rounds),
        "r1_r4_rounds": len(prev["rounds"]),
        "r5_r8_rounds": len(ext_rows),
        "total_owned_terminal_runs": sum(r["terminal_runs"] for r in all_rounds),
        "r1_r4_owned_terminal_runs": prev["total_owned_terminal_runs"],
        "r5_r8_owned_terminal_runs": sum(r["terminal_runs"] for r in ext_rows),
        "total_cloud_delete_calls": sum(r["cloud_delete_calls"] for r in all_rounds),
        "all_templates_unchanged": all(r["templates_unchanged"] is True for r in all_rounds),
        "rounds": all_rounds,
    }, indent=2, ensure_ascii=False) + "\n")
    print("ALL 32 ROUNDS SETTLED:", out, flush=True)


if __name__ == "__main__":
    main()
