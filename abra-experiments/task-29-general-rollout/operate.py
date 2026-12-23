"""One campaign at a time. All controls use the framework's original ledger and locks."""

import os, sys, time, subprocess, traceback
from pathlib import Path
from collections import Counter

from batch import (
    HERE,
    WORK,
    PRIVATE,
    T28,
    T16,
    HARNESS,
    PIN,
    PILOTS,
    FIRST,
    draw_batch,
    root_for,
)
from backends import abra, analysis_host
from backends.abra import require, now
from core import campaign, scheduler, allocation, ledger, grade, decisions, build
from core.files import read, freeze, sha, write, encoded
from core.quota import QuotaPaused

OLD = "2026-12-16-v1.1"


def initialize(n, take):
    root, index = draw_batch(n, take)
    cfg = read(root / "checks/config.json")
    require(
        build.version(HARNESS, "github-tree:" + str(PIN), cfg["commit"])
        == cfg["commit"]
    )
    require(cfg["limits"].keys() == allocation.ZERO.keys())
    for role in [cfg["teachers"]["gemini"]["provider"], cfg["judge"]]:
        if grade.quota(role).paused():
            raise QuotaPaused()
    with ledger.locked(root):
        if not (root / "experiment.sha256").exists():
            campaign.initialize(root, index, root / "checks/config.json")
        require(campaign.experiment(root)["config"] == cfg)
        write(root / "build.json", (T28 / "gateway/history/build.json").read_bytes())
        workers = read(T16 / "review-workers.json")
        workers.pop("read_timeout_seconds")
        freeze(
            root / "post-rollout/whole-v1.1/review-workers.json", dict(config=workers)
        )
        if not (root / "runtime.json").exists():
            require(
                allocation.totals(read(root / "allocation.json")) == allocation.ZERO
            )
            source = campaign.source_version()
            ref = (
                subprocess.check_output(
                    ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"],
                    cwd=WORK,
                    stderr=subprocess.DEVNULL,
                )
                .decode()
                .split()
            )
            require(ref == [source, "refs/heads/main"])
            c = read(WORK / "general-rollout/configs/config.json")
            c.update(revision=abra.cli("profile", "--json")["revision"])
            clear = abra.preflight(c)
            mount = analysis_host.sessions(c)
            require(
                analysis_host.ssh(f"test -r {mount} && echo ready").strip() == b"ready"
            )
            from core import inventory

            active = inventory.scan()
            require(not active)
            stamp = dict(
                time=now(),
                active=0,
                mount=True,
                revision=c["revision"],
                source=source,
                image=build.verified(root, cfg["commit"]),
                cleared={k: len(v) for k, v in clear.items()},
                protocol=read(root / "experiment.sha256"),
                teacher_paused=False,
                judge_paused=False,
            )
            freeze(
                root / "checks" / ("account-" + sha(encoded(stamp))[:12] + ".json"),
                stamp,
            )
            campaign.control(root, HARNESS, "github-tree:" + str(PIN))
        runtime = read(root / "runtime.json")
        require(runtime["source_commit"] == campaign.source_version())
        print(now(), root.name, "ready", runtime["source_commit"], flush=True)
    return root


def inspect(group, batch):
    rows = ledger.manifest(batch, campaign.BASE, archived=True)
    ((s, r),) = decisions.effective(batch, rows).items()
    require(
        r["item"] == PILOTS[group]
        and r["stages"]["thinking"]
        and r["reasoning_responses"] > 0
    )
    require(r["complete"] and r["archive_verified"] and r["replay_verified"])
    require(
        r["http"]["answer"][-1]["status"] == 200
        and r["trace"]["turns"] == r["trace"]["requests"]
    )
    if group == "vision":
        require(r["k3"]["images"] and r["k3"]["image_tokens"])
    if group == "tool":
        require(r["trace"]["calls"] > 0 and not r["trace"]["unpaired"])
    if group == "dialogue":
        require(r["trace"]["turns"] > 1)
    print(
        now(),
        group,
        r["identity"]["run"],
        r["score"],
        r["k3"]["supervision_tokens"],
        flush=True,
    )
    return {
        k: r[k]
        for k in (
            "sample_sha256",
            "identity",
            "score",
            "k3",
            "trace",
            "termination",
            "reasoning_responses",
        )
    }


def gate():
    proof = read(HERE / "checks" / (OLD + ".json"))
    t = proof["totals"]
    require(
        t["tracks"] == 7146
        and t["segments"] == 7155
        and t["turns"] == 38120
        and t["supervision_tokens"] == 52213797
    )
    import hashlib

    for k, h in proof["hashes"].items():
        path = PRIVATE / OLD / k
        if not path.exists():
            path = WORK.parent / "general-rollout-traj" / "legacy" / OLD / k
        with path.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == h)
    return sha(encoded(proof))


def watch(root):
    snaps = [read(p) for p in root.glob("t29-*/status.json")]
    runs = [r for s in snaps for r in s["reserved_runs"]]
    stats = Counter()
    statuses = Counter()
    for s in snaps:
        stats.update(s["reserved"])
        stats.update(
            scored=s["scored"],
            issues=s["quarantined"],
            holds=len(s["holds"]),
            unknown=len(s["unknown"]),
            quota=int(s["quota_paused"]),
            judge_paused=int(s["judge_paused"]),
        )
        statuses.update(s["states"])
    print(
        now(),
        root.name,
        dict(stats),
        dict(statuses),
        "runs",
        len(runs),
        "capacity",
        allocation.totals(read(root / "allocation.json")),
        flush=True,
    )
    return stats


def schedule(root):
    protocol = scheduler.load(root)
    steps = protocol["config"]["scheduler"]["steps"]
    q = grade.quota(protocol["config"]["teachers"]["gemini"]["provider"])
    if q.paused():
        raise QuotaPaused()
    proc = subprocess.Popen(scheduler.command(root, "schedule"))
    while proc.poll() is None:
        time.sleep(20)
        stats = watch(root)
        if q.paused() or stats["quota"] or not (root / "scale.json").exists():
            continue
        cap = read(root / "scale.json")[-1]["slots"]
        if (
            not cap
            or cap == steps[-1]
            or stats["unknown"]
            or stats["answer"] < cap * 0.75
        ):
            continue
        snapshots = [read(p) for p in root.glob("t29-*/activity.json")]
        busy = [
            r
            for snap in snapshots
            for r in snap["sessions"].values()
            if r.get("requests")
        ]
        if busy and not any(
            r.get("limited") or r.get("payment_required") for r in busy
        ):
            scheduler.scale(root, steps[steps.index(cap) + 1])
    require(proc.returncode == 0)


def launch(root):
    freeze(root / "checks/old-readback.sha256", gate())
    scheduler.calibrate(root, inspect)
    schedule(root)


def main():
    os.umask(0o077)
    action = sys.argv[1]
    n = int(sys.argv[2])
    root = root_for(n)
    if action == "prepare":
        initialize(n, FIRST if n == 1 else read(root / "checks/forecast.json")["take"])
    elif action == "run":
        launch(root)
    elif action == "watch":
        watch(root)
    else:
        raise ValueError("action")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            now(),
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
            flush=True,
        )
        sys.exit(1)
