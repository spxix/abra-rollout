"""Phase-2 extension driver (t33-ext: global R5-R8) for the 1,253 missing V3 native tracks.

Reuses frozen t33-b06-r01 / t33-b07-r01 ACR image bindings (0 ACR API calls), runs up to
4 sequential early-stopping rounds at 500 answer concurrency with post_rollout gating,
and actively monitors & auto-recovers any unaccepted (404 / HTTP 413) submits without stalling.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
CHECKS = HERE / "checks"
DATA_DIR = BASE / ".data/processed/task-33-deepseek-1214-v3-native-rollout"
OCC_WORK = DATA_DIR / "occ"
EXT_ROOT = HERE / "t33-ext"
HARNESS = BASE.parent / ".codex/worktrees/task-28-next-data-integration/AbraNext"
UPSTREAM = f"github-tree:{BASE}/abra-experiments/task-28-next-data-integration/gateway/history.json"

os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
sys.path.insert(0, str(HERE))

from backends.abra import now, require
from core import allocation, assets, campaign, ledger, native, reconcile
from core.files import encoded, read, sha, write

import run as base_run
import transport_native

PRIORITY_ORDER = [
    "feature",
    "swe_gym",
    "swe_rebench",
    "smith",
    "office_rl",
    "dr_tulu2_web",
    "dr_tulu2_finance",
    "sheetcopilot",
    "appworld",
    "tmax",
    "lego",
    "nemotron",
    "openthoughts",
    "scienceworld",
    "sequor",
    "orbit",
    "workplace",
    "bigcode",
    "contests",
    "deepcoder",
    "kodcode",
    "science_python",
    "science_open",
    "phys",
    "mechanics",
    "mathconstruct",
    "sand_math",
    "deepmath",
    "geometry",
    "finqa",
    "tatqa",
    "hotpot",
    "multi_if",
    "ifevalg",
    "nemotron_if",
    "collie",
    "arena",
]


def build_ext_index():
    v3_idx = read(DATA_DIR / "v3-index.json")
    v3_raw = (DATA_DIR / "v3-index.json").read_bytes()
    require(sha(v3_raw) == "1ee677601bd8c1583070a36f3f00da508cde044e6c5198d33467e78603431dea")

    released_keys = set()
    sample_path = OCC_WORK / "mixtures/2026-12-25-v1.0/sample.jsonl"
    for line in sample_path.read_bytes().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        released_keys.add((row["item"], row["question"]))
    require(len(released_keys) == 11912)

    by_item = {}
    for r in v3_idx["rows"]:
        k = (r["item"], r["id"])
        if k in released_keys:
            continue
        by_item.setdefault(r["item"], []).append(r)

    order = [it for it in PRIORITY_ORDER if it in by_item]
    require(set(order) == set(by_item))
    rows = [r for it in order for r in by_item[it]]
    require(len(rows) == 13165 - 11912 == 1253)

    ext_idx = {"sources": v3_idx["sources"], "rows": rows}
    assets.check_index(ext_idx)
    payload = encoded(ext_idx)
    idx_path = DATA_DIR / "ext-index.json"
    write(idx_path, payload, replace=True)

    counts = {it: len(by_item[it]) for it in order}
    summary = {
        "at": now(),
        "v3_total": 13165,
        "v1_0_released": 11912,
        "ext_queries": len(rows),
        "items": len(order),
        "order": order,
        "counts_by_item": counts,
        "index_sha256": sha(payload),
    }
    write(CHECKS / "ext-index-summary.json", encoded(summary), replace=True)
    return idx_path, summary


def init_ext():
    idx_path, summary = build_ext_index()
    base_cfg = read(HERE / "t33-b06/native.json")["config"]
    cfg = dict(base_cfg)
    cfg["name"] = "t33-ext"
    cfg["index_sha256"] = summary["index_sha256"]
    cfg["max_attempts"] = 4
    cfg["pass_policy"] = "post_rollout"
    cfg["order"] = summary["order"]
    cfg["training"] = list(summary["order"])
    cfg["limits"] = {
        "slots": 700,
        "service_slots": 732,
        "verification_slots": 32,
        "judge_workers": 32,
        "sandbox_slots": 732,
    }
    cfg_path = DATA_DIR / "ext-config.json"
    write(cfg_path, encoded(cfg), replace=True)

    if not (EXT_ROOT / "native.json").exists():
        EXT_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copy2(HERE / "t33-b01/build.json", EXT_ROOT / "build.json")
        native.initialize(EXT_ROOT, idx_path, cfg_path)
    return summary


def reuse_v1_images(rdir):
    img_list_path = campaign.private(rdir) / "images.json"
    if not img_list_path.is_file():
        return 0
    jobs = read(img_list_path)
    if not jobs:
        return 0
    sources = [
        campaign.private(HERE / "t33-b06/t33-b06-r01") / "images",
        campaign.private(HERE / "t33-b07/t33-b07-r01") / "images",
    ]
    dst_images = campaign.private(rdir) / "images"
    dst_bind = dst_images / "bindings"
    before = read(dst_images / "before.json")
    copied = 0
    for j in jobs:
        rel = Path(j["group"]) / j["case_sha256"]
        want = assets.identity(j)
        found = False
        for src_root in sources:
            sdir = src_root / "bindings" / rel
            if not ((sdir / "source.json").is_file() and (sdir / "bound.json").is_file()):
                continue
            src_obj = read(sdir / "source.json")
            bnd_obj = read(sdir / "bound.json")
            if all(
                src_obj.get(k) == v and bnd_obj.get(k) == v
                for k, v in want.items()
                if k != "manifest_sha256"
            ):
                src_obj["manifest_sha256"] = want["manifest_sha256"]
                bnd_obj["manifest_sha256"] = want["manifest_sha256"]
                ddir = dst_bind / rel
                ddir.mkdir(mode=0o700, parents=True, exist_ok=True)
                write(ddir / "source.json", encoded(src_obj), replace=True)
                write(ddir / "bound.json", encoded(bnd_obj), replace=True)
                copied += 1
                found = True
                break
        require(found)

    linked_reused = 0
    for src_root in sources:
        src_mirror = src_root / "mirror"
        if not src_mirror.is_dir():
            continue
        for rj in src_mirror.rglob("reused.json"):
            rel = rj.relative_to(src_mirror)
            rname = rel.parts[0]
            tag = rel.parts[-2]
            if rname in before["repos"] and before["repos"][rname]["tags"].get(tag) == read(rj)["digest"]:
                dst = dst_images / "mirror" / rel
                dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if not dst.exists():
                    shutil.copy2(rj, dst)
                    linked_reused += 1
    print(
        now(),
        f"{rdir.name}: reused {copied}/{len(jobs)} verified v1 ACR bindings + {linked_reused} reused.json (0 ACR calls)",
        flush=True,
    )
    return copied


def prep_round(round_num):
    rdir = native.round_dir(EXT_ROOT, round_num)
    if not (rdir / "experiment.json").exists():
        res = native.prepare_round(EXT_ROOT, round_num, build_file=EXT_ROOT / "build.json")
        print(now(), f"prepared native round {round_num} (global R{round_num + 4}):", json.dumps(res, ensure_ascii=False), flush=True)
    main = rdir / f"{rdir.name}-main"
    if not (rdir / "runtime.json").is_file():
        base_run.rollout_cmd("build", rdir, ("--harness", str(HARNESS), "--upstream", UPSTREAM))
    reuse_v1_images(rdir)
    if not (main / "manifest.sha256").is_file():
        base_run.rollout_cmd("prepare", main)


def find_unaccepted_runs(main: Path, min_age_sec: int = 90):
    """Return list of (rid, kind, datasets) for runs with accepted==False and no accepted==True."""
    runs_dir = main / "runs"
    if not runs_dir.is_dir():
        return []
    cutoff = time.time() - min_age_sec
    found = []
    for rdir in sorted(runs_dir.iterdir()):
        if not rdir.is_dir() or not (rdir / "receipt.json").is_file():
            continue
        if (rdir / "settled.json").exists():
            continue
        submits = sorted(rdir.glob("submit-*.json"))
        if not submits:
            continue
        if any(read(f).get("accepted") for f in submits):
            continue
        latest_mtime = max(f.stat().st_mtime for f in submits)
        if latest_mtime > cutoff:
            continue
        rec = read(rdir / "receipt.json")
        datasets = sorted({v["sample"]["dataset"] for v in rec["inputs"].values()})
        found.append((rdir.name, rec["kind"], datasets))
    return found


def recover_unaccepted(main: Path):
    """Recover any stale accepted==False runs under original UUIDs (413 chunking or 404 resume)."""
    unaccepted = find_unaccepted_runs(main, min_age_sec=30)
    if not unaccepted:
        return 0
    print(now(), main.name, "recovering unaccepted runs:", unaccepted, flush=True)
    code = "\n".join([
        "import sys",
        "from pathlib import Path",
        f"sys.path.insert(0, {str(BASE / 'general-rollout')!r})",
        f"sys.path.insert(0, {str(HERE)!r})",
        "from core import archive, ledger, reconcile",
        "from core.prepare import BASE",
        "from core.files import read",
        "import transport_native",
        f"shard = Path({str(main)!r}).resolve()",
        "_orig = ledger.manifest",
        "ledger.manifest = lambda r, b, archived=False, historical=False: _orig(r, b, archived=True, historical=historical)",
        "transport_native._ORIG_MANIFEST = ledger.manifest",
        "rows = ledger.manifest(shard, BASE, archived=True)",
        "need_413 = False",
        f"for rid, kind, datasets in {unaccepted!r}:",
        "    rec = read(shard / 'runs' / rid / 'receipt.json')",
        "    is_413 = False",
        "    if kind == 'verify' and datasets == ['contests']:",
        "        for cid in rec['ids']:",
        "            sp = rec['inputs'][cid]['sample']",
        "            s = next(k for k in rows if k.dataset == sp['dataset'] and k.case == sp['case'] and k.index == sp['index'])",
        "            inp = archive.inputs(shard, s, 'verify', 'dind')",
        "            if (inp / 'input.gz').exists() and (inp / 'input.gz').stat().st_size > transport_native.SPLIT_THRESHOLD:",
        "                is_413 = True",
        "    elif kind == 'answer' and datasets == ['openthoughts']:",
        "        for cid in rec['ids']:",
        "            sp = rec['inputs'][cid]['sample']",
        "            s = next(k for k in rows if k.dataset == sp['dataset'] and k.case == sp['case'] and k.index == sp['index'])",
        "            inp = archive.inputs(shard, s, 'answer', 'dind')",
        "            if (inp / 'seeds.json').exists() and (inp / 'seeds.json').stat().st_size > transport_native.SPLIT_THRESHOLD:",
        "                is_413 = True",
        "    if is_413:",
        "        need_413 = True",
        "    else:",
        "        reconcile.resume(shard, rid)",
        "        print('RESUMED_404', rid, kind, datasets, flush=True)",
        "if need_413:",
        "    transport_native.recover_main(shard)",
        "    print('RECOVERED_413', flush=True)",
    ])
    subprocess.run([sys.executable, "-B", "-c", code], check=True, env=base_run._env(), close_fds=True)
    return len(unaccepted)


def launch_with_watchdog(round_num, slots, verify, judge):
    rdir = native.round_dir(EXT_ROOT, round_num)
    main = rdir / f"{rdir.name}-main"
    require((main / "manifest.sha256").is_file())
    require(not (main / "retirement.json").exists())

    with ledger.locked(CHECKS / f"supervisor-t33-ext-r{round_num:02d}"):
        alloc = read(rdir / "allocation.json")
        if alloc[main.name]["target"]["slots"] == 0:
            allocation.grant(rdir, {main.name: base_run.grant_for(slots, verify, judge)})

        mon = subprocess.Popen(
            [sys.executable, "-B", str(HERE / "run.py"), "monitor", "t33-ext", str(round_num)],
            env=base_run._env(),
            close_fds=True,
        )
        try:
            while True:
                # Always verify/recover any pending unaccepted runs before starting controller
                recover_unaccepted(main)

                # Run controller with git-verified manifest + transport hooks if present
                runner_code = "\n".join([
                    "import sys",
                    "from pathlib import Path",
                    f"sys.path.insert(0, {str(BASE / 'general-rollout')!r})",
                    f"sys.path.insert(0, {str(HERE)!r})",
                    "from core import controller, ledger",
                    "import transport_native",
                    f"shard = Path({str(main)!r}).resolve()",
                    "_orig = ledger.manifest",
                    "ledger.manifest = lambda r, b, archived=False, historical=False: _orig(r, b, archived=True, historical=historical)",
                    "transport_native._ORIG_MANIFEST = ledger.manifest",
                    "if (shard / 'checks' / 'transport').exists():",
                    "    transport_native.install_hooks(shard)",
                    "controller.run(shard)",
                ])
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-c", runner_code],
                    env=base_run._env(),
                    close_fds=True,
                )
                interrupted_for_recovery = False
                while proc.poll() is None:
                    time.sleep(60)
                    stale = find_unaccepted_runs(main, min_age_sec=120)
                    if not stale:
                        continue
                    # Only interrupt immediately when tail/idle or stale > 180s
                    status_file = main / "status.json"
                    st = read(status_file) if status_file.exists() else {}
                    res_ans = (st.get("reserved") or {}).get("answer", 0)
                    res_ver = (st.get("reserved") or {}).get("verify", 0)
                    stale_3m = find_unaccepted_runs(main, min_age_sec=180)
                    if stale_3m or (res_ans + res_ver <= len(stale)):
                        print(
                            now(),
                            main.name,
                            f"watchdog detected {len(stale)} stale unaccepted run(s); pausing controller to recover",
                            stale,
                            flush=True,
                        )
                        proc.terminate()
                        try:
                            proc.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
                        interrupted_for_recovery = True
                        break
                if interrupted_for_recovery:
                    continue
                if proc.returncode != 0:
                    raise subprocess.CalledProcessError(proc.returncode, "controller")
                print(now(), f"t33-ext-r{round_num:02d} controller exited cleanly", flush=True)
                break
        finally:
            mon.terminate()
            mon.wait()


def run_all(slots=500, verify=32, judge=32):
    init_ext()
    for rn in range(1, 5):
        rdir = native.round_dir(EXT_ROOT, rn)
        if (rdir / "training.json").exists():
            print(now(), f"t33-ext-r0{rn} (global R{rn + 4}) already finished", flush=True)
            continue
        prep_round(rn)
        main = rdir / f"{rdir.name}-main"
        if not (main / "decisions.json").exists():
            launch_with_watchdog(rn, slots, verify, judge)
        base_run.finish("t33-ext", rn)
        st = native.status(EXT_ROOT)
        print(now(), f"AFTER t33-ext-r0{rn} (global R{rn + 4}):", json.dumps(st, ensure_ascii=False), flush=True)
        if st["rounds"][-1]["remaining"] == 0:
            print(now(), "ALL 1,253 EXT QUERIES PASSED EARLY!", flush=True)
            break

    # Deliver raw native summary for t33-ext ONLY (do NOT seal/release OCC per user instruction)
    res = native.deliver(EXT_ROOT)
    print(now(), "t33-ext NATIVE DELIVERED (UNSEALED):", json.dumps(res, ensure_ascii=False), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["init", "prep", "run-all"])
    p.add_argument("--round", type=int, default=1)
    p.add_argument("--slots", type=int, default=500)
    p.add_argument("--verify", type=int, default=32)
    p.add_argument("--judge", type=int, default=32)
    args = p.parse_args()
    if args.cmd == "init":
        print(json.dumps(init_ext(), indent=2, ensure_ascii=False))
    elif args.cmd == "prep":
        prep_round(args.round)
    elif args.cmd == "run-all":
        run_all(args.slots, args.verify, args.judge)


if __name__ == "__main__":
    main()
