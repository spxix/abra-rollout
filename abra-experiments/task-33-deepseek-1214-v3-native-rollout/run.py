"""Supervisor, live resize, and minute-level telemetry for Task-33 batched native rollout."""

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
REVIEW_WORKERS = HERE.parent / "task-16-general-rollout" / "review-workers.json"
HARNESS = BASE.parent / ".codex/worktrees/task-28-next-data-integration/AbraNext"
UPSTREAM = f"github-tree:{BASE}/abra-experiments/task-28-next-data-integration/gateway/history.json"

os.umask(0o077)
os.chdir(BASE)
sys.path.insert(0, str(BASE / "general-rollout"))
from backends.abra import now, require
from core import allocation, campaign, ledger, native
from core.files import read


def _env():
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    paths = [
        BASE / ".local/omni/main-extra",
        BASE / "general-rollout",
        Path.home() / ".cache/abra-leaderboard-official/venv/lib/python3.12/site-packages",
        Path.home() / ".cache/abra-coding-eval/venv/lib/python3.12/site-packages",
        BASE / "abra-experiments/task-29-general-rollout",
        BASE / "abra-experiments/task-28-next-data-integration",
        BASE / ".local/omni/runtime/env/lib/python3.12/site-packages",
        Path.home() / ".cache/abra-easy-bench-official/venv/lib/python3.12/site-packages",
        BASE / ".local/general-rollout/dialogue",
    ]
    env["PYTHONPATH"] = os.pathsep.join(map(str, paths))
    return env


def rollout_cmd(action, target, extra=()):
    print(now(), action, target, *extra, flush=True)
    subprocess.run(
        [sys.executable, "-B", "general-rollout/rollout", action, str(target), *extra],
        check=True,
        env=_env(),
        close_fds=True,
    )


def grant_for(slots, verify=32, judge=32):
    return {
        "slots": slots,
        "verification_slots": verify,
        "judge_workers": judge,
        "service_slots": slots + judge,
        "sandbox_slots": slots + verify,
    }


def monitor_round(batch, round_num):
    root = HERE / batch
    rdir = native.round_dir(root, round_num)
    main = rdir / f"{rdir.name}-main"
    status_file = main / "status.json"
    out = CHECKS / f"{batch}-r{round_num:02d}-pace.jsonl"
    CHECKS.mkdir(mode=0o700, parents=True, exist_ok=True)
    while not status_file.exists():
        time.sleep(2)
    while True:
        try:
            s = read(status_file)
            trace = s.get("trace") or {}
            row = {
                "at": now(),
                "status_at": s.get("at"),
                "limits": s.get("limits"),
                "applied": s.get("applied_capacity"),
                "reserved": s.get("reserved"),
                "scored": s.get("scored"),
                "quarantined": s.get("quarantined"),
                "planned": s.get("planned"),
                "judge_reserved": s.get("judge_reserved"),
                "judge_backlog": s.get("judge_backlog"),
                "verify_backlog": s.get("verify_backlog"),
                "archive_backlog": s.get("archive_backlog"),
                "free": s.get("free"),
                "idle_reason": s.get("idle_reason"),
                "holds": s.get("holds"),
                "quota_paused": s.get("quota_paused"),
                "tps": trace.get("observed_tokens_per_second"),
                "limited": trace.get("limited"),
                "new_limits": trace.get("new_limits"),
                "long_headers": trace.get("long_headers"),
                "pending": trace.get("pending"),
                "visible": trace.get("visible"),
                "paired_sessions": trace.get("paired_sessions"),
            }
            with out.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception as exc:
            with out.open("a") as f:
                f.write(json.dumps({"at": now(), "monitor_error": type(exc).__name__}) + "\n")
        time.sleep(60)


def reuse_r01_images(batch, round_num):
    """Re-stamp verified Round-1 ACR image bindings (source.json + bound.json) for Round N manifest."""
    if round_num < 2:
        return False
    from core import assets
    from core.files import encoded, write

    root = HERE / batch
    r01 = native.round_dir(root, 1)
    rdir = native.round_dir(root, round_num)
    img_list_path = campaign.private(rdir) / "images.json"
    if not img_list_path.is_file():
        return True
    jobs = read(img_list_path)
    if not jobs:
        return True
    src_root = campaign.private(r01) / "images" / "bindings"
    dst_root = campaign.private(rdir) / "images" / "bindings"
    copied = 0
    for j in jobs:
        rel = Path(j["group"]) / j["case_sha256"]
        sdir = src_root / rel
        ddir = dst_root / rel
        if not ((sdir / "source.json").is_file() and (sdir / "bound.json").is_file()):
            return False
        want = assets.identity(j)
        src_obj = read(sdir / "source.json")
        bnd_obj = read(sdir / "bound.json")
        for k, v in want.items():
            if k == "manifest_sha256":
                continue
            if src_obj.get(k) != v or bnd_obj.get(k) != v:
                return False
        src_obj["manifest_sha256"] = want["manifest_sha256"]
        bnd_obj["manifest_sha256"] = want["manifest_sha256"]
        ddir.mkdir(mode=0o700, parents=True, exist_ok=True)
        write(ddir / "source.json", encoded(src_obj), replace=True)
        write(ddir / "bound.json", encoded(bnd_obj), replace=True)
        copied += 1
    if copied:
        print(now(), f"{batch}-r{round_num:02d} reused {copied} verified r01 ACR image bindings (0 ACR calls)", flush=True)
    return True


def prep_round(batch, round_num, sync_images=False):
    root = HERE / batch
    rdir = native.round_dir(root, round_num)
    main = rdir / f"{rdir.name}-main"
    if not (rdir / "runtime.json").is_file():
        rollout_cmd(
            "build",
            rdir,
            ("--harness", str(HARNESS), "--upstream", UPSTREAM),
        )
    if sync_images:
        if not reuse_r01_images(batch, round_num):
            rollout_cmd("sync-images", rdir)
    if not (main / "manifest.sha256").is_file():
        rollout_cmd("prepare", main)


def launch(batch, round_num, slots, verify, judge):
    root = HERE / batch
    rdir = native.round_dir(root, round_num)
    main = rdir / f"{rdir.name}-main"
    require((main / "manifest.sha256").is_file())
    require(not (main / "retirement.json").exists())
    with ledger.locked(CHECKS / f"supervisor-{batch}-r{round_num:02d}"):
        alloc = read(rdir / "allocation.json")
        if alloc[main.name]["target"]["slots"] == 0:
            allocation.grant(rdir, {main.name: grant_for(slots, verify, judge)})
        mon = subprocess.Popen(
            [sys.executable, "-B", __file__, "monitor", batch, str(round_num)],
            env=_env(),
            close_fds=True,
        )
        try:
            if (main / "checks" / "transport").exists():
                subprocess.run(
                    [sys.executable, "-B", str(HERE / "transport_native.py"), "run", str(main)],
                    check=True,
                    env=_env(),
                    close_fds=True,
                )
            else:
                rollout_cmd("run", main)
        finally:
            mon.terminate()
            mon.wait()
        print(now(), f"{batch}-r{round_num:02d} controller exited", flush=True)


def finish(batch, round_num):
    root = HERE / batch
    rdir = native.round_dir(root, round_num)
    main = rdir / f"{rdir.name}-main"
    if not (main / "decisions.json").exists():
        if (main / "checks" / "transport").exists():
            subprocess.run(
                [sys.executable, "-B", str(HERE / "certify_native.py"), str(main)],
                check=True,
                env=_env(),
                close_fds=True,
            )
        else:
            try:
                rollout_cmd("certify", main)
            except subprocess.CalledProcessError:
                print(now(), "falling back to certify_native for quarantined non-pass samples", main, flush=True)
                subprocess.run(
                    [sys.executable, "-B", str(HERE / "certify_native.py"), str(main)],
                    check=True,
                    env=_env(),
                    close_fds=True,
                )
    rollout_cmd("report", main)
    policy = read(rdir / "pass-policy.json")["pass_policy"]
    if policy == "post_rollout":
        pr_dir = rdir / "post-rollout" / "whole-v1.1"
        pr_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        rw = pr_dir / "review-workers.json"
        if not rw.exists() or "config" not in read(rw):
            cfg = {
                "config": {
                    "initial": 16,
                    "probe": 32,
                    "window": 64,
                    "baseline_rps": {"screen": 0.33684, "a": 0.63441, "b": 0.82813},
                    "view_batch": 120,
                }
            }
            rw.write_text(json.dumps(cfg, indent=2) + "\n")
            os.chmod(rw, 0o600)
        subprocess.run(
            [sys.executable, "-B", str(HERE / "deliver_native.py"), str(rdir)],
            check=True,
            env=_env(),
            close_fds=True,
        )
    rollout_cmd("native-status", root)


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("prep")
    pr.add_argument("batch")
    pr.add_argument("round", type=int)
    pr.add_argument("--sync-images", action="store_true")

    l = sub.add_parser("launch")
    l.add_argument("batch")
    l.add_argument("round", type=int)
    l.add_argument("--slots", type=int, default=500)
    l.add_argument("--verify", type=int, default=32)
    l.add_argument("--judge", type=int, default=32)

    r = sub.add_parser("resize")
    r.add_argument("batch")
    r.add_argument("round", type=int)
    r.add_argument("slots", type=int)
    r.add_argument("--verify", type=int, default=32)
    r.add_argument("--judge", type=int, default=32)

    m = sub.add_parser("monitor")
    m.add_argument("batch")
    m.add_argument("round", type=int)

    f = sub.add_parser("finish")
    f.add_argument("batch")
    f.add_argument("round", type=int)

    args = p.parse_args()
    if args.cmd == "prep":
        prep_round(args.batch, args.round, sync_images=args.sync_images)
    elif args.cmd == "launch":
        launch(args.batch, args.round, args.slots, args.verify, args.judge)
    elif args.cmd == "resize":
        root = HERE / args.batch
        rdir = native.round_dir(root, args.round)
        main_name = f"{rdir.name}-main"
        res = allocation.grant(rdir, {main_name: grant_for(args.slots, args.verify, args.judge)})
        print(json.dumps(res, indent=2))
    elif args.cmd == "monitor":
        monitor_round(args.batch, args.round)
    elif args.cmd == "finish":
        finish(args.batch, args.round)


if __name__ == "__main__":
    main()
