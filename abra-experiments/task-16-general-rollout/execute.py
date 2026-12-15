"""Run a single authorized phase with the existing campaign and audit protocols."""

import json
import os
import subprocess
import sys

import batches
from batches import (
    root_for,
    series,
    HERE,
    WORK,
    PIN,
    protect,
    need,
    read,
    digest,
    freeze,
    checked,
)
from acceptance import sources
from core import campaign, ledger, scheduler, allocation
import launch
import proof
import quality


def verify_offline(root):
    history = HERE / "checks/history"
    verified = read(history / "verified.json")
    need(
        verified["baseline"] == PIN
        and list(verified["batches"]) == [p.name for p in batches.HISTORY]
    )
    for name, h in verified["batches"].items():
        checked(history / (name + ".json"), h)
    current = sources()
    reports = [
        p
        for p in (HERE / "checks").glob("regression-*.json")
        if read(p)["sources"] == current
    ]
    need(reports)
    path = max(reports)
    need(path.stem == "regression-" + digest(path)[:12])
    sched = read(root / "checks/scheduler.json")
    need(
        sched["renamed_identical"]
        and sched["config"] == digest(root / "checks/config.json")
        and sched["jobs"] == campaign.experiment(root)["jobs_sha256"]
    )
    return dict(
        history=digest(history / "verified.json"),
        regression=digest(path),
        scheduling=digest(root / "checks/scheduler.json"),
    )


def remote(cwd, ref):
    data = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", "origin", ref],
        cwd=cwd,
        timeout=120,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    commit, branch = data.split()
    need(branch == ref)
    return commit


def build(root, number):
    evidence = verify_offline(root)
    cfg = read(root / "checks/config.json")
    source = campaign.source_version()
    need(remote(WORK, "refs/heads/main") == source)
    need(
        remote(launch.HARNESS, "refs/heads/" + launch.UPSTREAM.removeprefix("origin/"))
        == cfg["commit"]
    )
    need(
        not subprocess.check_output(
            [
                "git",
                "status",
                "--porcelain",
                "--",
                str(HERE / "*.py"),
                str(HERE / "checks"),
                *(
                    str(root / "checks" / f)
                    for f in [
                        "draw.json",
                        "config.json",
                        "forecast.json",
                        "scheduler.json",
                    ]
                ),
                str(batches.PREVIOUS),
                str(series.OLD),
            ],
            cwd=WORK,
        )
    )
    with ledger.locked(batches.PRIVATE):
        need(batches.freeze_next(number) == read(root / "checks/draw.json"))
    need(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    freeze(
        root / "checks/source-commit.json",
        dict(
            source=source,
            harness=cfg["commit"],
            config=digest(root / "checks/config.json"),
            protocol=read(root / "experiment.sha256"),
            **evidence,
        ),
    )
    launch.start(root, "build")


def pilots(root):
    index = proof.index_for(root)

    def inspect(key, batch):
        (row,) = quality.check_batch(batch, index, root / "checks/quality")
        (decision,) = read(batch / "decisions.json")
        need(row["stages"]["thinking"] and decision["reasoning_responses"] > 0)
        need(row["item"] == series.sample.PILOTS[key])
        if key == "vision":
            need(row["k3"]["images"] == 1 and row["k3"]["image_tokens"] > 0)
        if key == "tool":
            need(
                row["trace"]["turns"] >= 2
                and row["trace"]["calls"] > 0
                and not row["trace"]["unpaired"]
            )
        print(
            key,
            batch.name,
            row["identity"]["run"],
            row["score"],
            row["k3"]["supervision_tokens"],
            flush=True,
        )
        return dict(returned=decision["reasoning_responses"], **row)

    scheduler.calibrate(root, inspect)


def images(root):
    # Finish each group, including any recoverable transfers, before moving on.
    jobs = campaign.job_list(root)
    folder = campaign.private(root) / "images/bindings"
    if not scheduler.bound(folder, jobs):
        launch.images(root)
    need(scheduler.bound(folder, jobs))


def closeout(root, number, ordered):
    import release

    release.summarize(root, ordered)
    release.seal(root)
    prior = batches.accepted(number)
    prior[root.name] = series.contribution(root)
    return release.summarize_batches(
        prior,
        batches.HISTORY,
        [root_for(i) for i in range(1, number + 1)],
        HERE,
        len(batches.NAMES),
    )


def audit(root, number, action):
    import screen
    import adjudicate
    import inspection

    if action in ("assess", "fill-reviews", "fill-challenges"):
        import pending
        from training import review

        where = root / "checks"
        need(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
        config = read(HERE / "review-workers.json")
        seconds = config.pop("read_timeout_seconds")
        need(type(seconds) is int and seconds > 0)
        workers = where / "review-workers.json"
        existing = read(workers) if workers.exists() else None
        source = campaign.source_version()
        freeze(
            workers,
            dict(
                config=config,
                source=existing["source"] if existing else source,
                collection=read(where / "source-commit.json")["source"],
                policy=proof.policy(root),
            ),
        )
        need(review.settings(where)["probe"] <= 32)
        if not (where / "review-performance.json").exists():
            transport = where / "review-transport.json"
            initial = read(transport)["source"] if transport.exists() else source
            freeze(
                where / "review-transport.json",
                dict(
                    workers=digest(workers),
                    source=initial,
                    timeout=seconds,
                    stage="resume"
                    if existing and existing["source"] != initial
                    else "initial",
                ),
            )
            if initial != source:
                freeze(
                    where / "review-resume" / (source + ".json"),
                    dict(
                        source=source,
                        transport=digest(transport),
                        regression=verify_offline(root)["regression"],
                    ),
                )
            with (
                pending.review_client(screen.blind, seconds),
                pending.review_client(screen.post, seconds),
            ):
                if action == "fill-reviews":
                    return pending.resume_review(root, fill="a")
                if action == "fill-challenges":
                    return pending.resume_review(root, fill="b")
                pending.resume_review(root)
        return freeze(where / "review-performance.json", review.summarize(where))
    if action == "clearance":
        return inspection.clearance(root)
    if action == "repository":
        return inspection.repository_checks(root)
    if action == "chronology":
        adjudicate.scan(root)
        adjudicate.detail(root)
        adjudicate.neutral(root)
        return adjudicate.position(root)
    if action == "findings":
        return adjudicate.adjudicate(root, json.load(sys.stdin))
    if action == "retire":
        need(read(root / "checks/delivery.json")["screen"]["new_judge_requests"] == 0)
        for n in campaign.experiment(root)["shards"]:
            if not (root / n / "retirement.json").exists():
                launch.call("retire", root / n)
        return launch.call("settle", root)
    ordered = proof.ordered_rows(root, partial=action == "partial")
    if action in ("partial", "replay"):
        return print(
            "replayed",
            len(ordered),
            "eligible",
            sum(r["selected"] for _, _, r in ordered),
        )
    if action == "publish":
        return proof.publish(root, ordered)
    if action == "release":
        return print(closeout(root, number, ordered)["cumulative"]["readback"])
    if action == "conclude":
        return screen.conclude(root, ordered, read(root / "checks/findings.json"))
    rows = proof.candidates(ordered)
    need(action == "source")
    screen.source_audit(root, rows, ordered)


def main(number, action):
    protect()
    root = root_for(number)
    if action == "init":
        with ledger.locked(root / "operator"):
            return launch.start(root, "init")
    if action == "preflight":
        return launch.inspect(root)
    if action == "build":
        with ledger.locked(root / "operator"):
            return build(root, number)
    if action == "images":
        with ledger.locked(root / "transfers"):
            scheduler.load(root)
            return images(root)
    if action == "pilots":
        return pilots(root)
    if action == "schedule":
        return scheduler.schedule(root)
    if action == "scale":
        return scheduler.scale(root, int(sys.argv[3]))
    with ledger.locked(root / "checks/independent"):
        audit(root, number, action)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(int(sys.argv[1]), sys.argv[2])
    except Exception as e:
        series.fail(e)
