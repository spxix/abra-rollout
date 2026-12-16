"""Verify the three frozen samples. Emit only identities, digests and metrics."""

import json
import os
import sys

from backends import abra, analysis_host
from core import campaign, decisions, ledger, replay, trajectories, workspace
from core.errors import public
from core.files import read, sha


def receipt(batch, build):
    (p,) = batch.glob("runs/*/receipt.json")
    rec = read(p)
    rid = rec["run_id"]
    (submit,) = p.parent.glob("submit-*.json")
    accepted = read(submit)
    abra.require(
        accepted["accepted"]
        and rec["prepared"] <= accepted["at"]
        and rid == p.parent.name
    )
    status = abra.cli("status", rid, "--json")
    (result,) = status["result"]
    abra.require(
        status["status"] == "COMPLETED"
        and result["state"] == "completed"
        and result["image"] == build["image"]
        and rec["commit"] == build["commit"]
        and status["cleanup"]["state"] == "completed"
    )
    return dict(
        run=rid,
        session=result["sessionId"],
        task=result["taskId"],
        prepared=rec["prepared"],
        accepted=accepted["at"],
        status=status["status"],
        session_state=result["state"],
        cleanup=status["cleanup"]["state"],
        payload_sha256=rec["payload_sha256"],
    )


def verify(root, name):
    batch = root / name
    cfg = read(batch / "config.json")
    workspace.validate(cfg)
    analysis_host.configure(cfg)
    samples = ledger.manifest(batch, workspace.BASE, historical=True)
    (s,) = samples
    run = receipt(batch, read(root / "build.json"))
    decision = decisions.effective(batch, samples)[s]
    identity = decision["identity"]
    abra.require(all(run[k] == identity[k] for k in ("run", "session", "task")))
    actual = replay.recorded_score(batch, s, samples[s])
    abra.require(
        decision["replay_verified"]
        and decision["archive_verified"]
        and actual == decision["result"]
    )
    exported = read(batch / "evaluation.json")
    abra.require(trajectories.verify_index(batch, samples, exported) == 1)
    report = read(batch / "report.json")
    abra.require(report["scored_all"] and report["groups"][s.dataset]["planned"] == 1)
    return dict(
        batch=name,
        dataset=s.dataset,
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        **run,
        layout=identity["layout"],
        timing=report["timing"]["totals"],
        benchmark_sha256=report["groups"][s.dataset]["benchmark_sha256"],
        manifest=decision["protocol"],
        archive_sha256=decision["archive_sha256"],
        termination=decision["termination"],
        complete=decision["complete"],
        replayed=True,
        score=actual["score"],
        strict=actual.get("strict"),
        raw=actual.get("raw_score"),
        stages=decision.get("stages"),
        selected=decision.get("selected"),
        full_tokens=decision["k3"]["full_tokens"],
        supervision=decision["k3"]["supervision_tokens"],
        exported=exported["exported"],
        evaluation_sha256=exported["sha256"],
    )


def main():
    root = workspace.path("experiments/t18")
    exp = campaign.experiment(root)
    runtime = read(root / "runtime.json")
    abra.require(runtime["source_commit"] == campaign.source_version())
    abra.preflight(runtime)
    build = read(root / "build.json")
    control = receipt(root / "default", build)
    abra.require(
        build["answer_verified"] and build["image"] == runtime["image"]
        and all(build[k] == control[k] for k in ("run", "session", "task"))
    )
    rows = [verify(root, n) for n in (sys.argv[1:] or exp["shards"])]
    print(
        json.dumps(
            dict(
                at=abra.now(),
                commit=runtime["source_commit"],
                index=exp["config"]["index_sha256"],
                control=dict(**control, answer_verified=True),
                rows=rows,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        sys.exit(public(exc))
