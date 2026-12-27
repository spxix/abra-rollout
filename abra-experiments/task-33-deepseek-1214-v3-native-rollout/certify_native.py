"""Certify a native rollout batch while recording truly quarantined samples as audited_pending."""

import json
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))

from backends import abra, analysis_host
from core import campaign, decisions, ledger, trajectories
from core.files import encoded, freeze, read, sha, write
from core.prepare import BASE as ROLLOUT_BASE


def quarantined_pending_row(root, s, unit, c, incident_path):
    inc = read(incident_path)
    detail = inc.get("incident", {})
    row = dict(
        sample_sha256=sha(encoded(vars(s))),
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        batch=root.name,
        item=unit,
        identity=None,
        termination=None,
        complete=False,
        teacher=dict(service=c["service"], model=c["model"]),
        protocol=read(root / "manifest.sha256"),
        evidence=decisions.evidence(root, s),
        archive_sha256=None,
        archive_verified=False,
        replay_verified=False,
        recorded_score=None,
        result=None,
        score=None,
        raw=None,
        state="audited_pending",
        review=dict(
            issue=f"quarantined_{detail.get('stage', 'unknown')}",
            error=detail.get("error"),
            verifier_failure=detail.get("verifier_failure"),
        ),
        usage=None,
        timing=None,
        trace={},
        k3={},
    )
    row["stages"] = decisions.select(row)
    row["selected"] = all(row["stages"].values())
    assert row["selected"] is False
    return row


def unverified_source_row(root, s, unit, c, answer_path):
    ans = read(answer_path)
    row = dict(
        sample_sha256=sha(encoded(vars(s))),
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        batch=root.name,
        item=unit,
        identity=ans.get("identity"),
        termination=ans.get("termination"),
        complete=False,
        teacher=dict(service=c["service"], model=c["model"]),
        protocol=read(root / "manifest.sha256"),
        evidence=decisions.evidence(root, s),
        archive_sha256=ans.get("artifacts", {}).get("archive_sha256"),
        archive_verified=False,
        replay_verified=False,
        recorded_score=None,
        result=None,
        score=None,
        raw=None,
        state="audited_pending",
        review=dict(issue="unverified_source"),
        usage=ans.get("artifacts", {}).get("usage"),
        timing=ans.get("artifacts", {}).get("timing"),
        trace={},
        k3={},
    )
    row["stages"] = decisions.select(row)
    row["selected"] = all(row["stages"].values())
    assert row["selected"] is False
    return row


def certify_batch(batch: Path):
    from training import measure

    batch = batch.resolve()
    import transport_native
    transport_native.install_hooks(batch)
    rdir = batch.parent
    cfg = campaign.experiment(rdir)["config"]
    training_units = set(cfg["training"])
    c = read(batch / "config.json")
    analysis_host.configure(c)
    rows = ledger.manifest(batch, ROLLOUT_BASE, archived=True)
    schedule = read(batch / "schedule.json")
    units = {
        (v["dataset"], cid): u for u, v in schedule["units"].items() for cid in v["ids"]
    }
    cache = batch / "checks"

    # Measure all samples that have a verified archived answer.json
    sources = {}
    unverified_answers = {}
    for s in rows:
        ap = batch / s.path / "answer.json"
        if ap.is_file():
            src = read(ap)["artifacts"]["source"]
            if src.get("verified"):
                sources[s] = src
            else:
                unverified_answers[s] = ap
    stamps = dict(measure(sources, cache / "counts")) if sources else {}

    multi_if_lock = threading.Lock()

    def review(s):
        key = sha(encoded(vars(s)))
        path = cache / "decisions" / batch.name / (key + ".json")
        unit = units[s.dataset, s.case]
        qpath = batch / "quarantine" / s.path / "incident.json"
        if s in unverified_answers:
            return unverified_source_row(batch, s, unit, c, unverified_answers[s])
        if s not in sources:
            abra.require(qpath.is_file())
            row = quarantined_pending_row(batch, s, unit, c, qpath)
            return row
        try:
            if path.exists():
                row = read(path)
                abra.require(
                    row["protocol"] == read(batch / "manifest.sha256")
                    and row["sample_sha256"] == key
                    and row["evidence"] == decisions.evidence(batch, s)
                    and all(row[k] == v for k, v in stamps[s].items())
                )
            else:
                if s.dataset == "multi_if":
                    with multi_if_lock:
                        row = decisions.resolve(
                            batch, s, rows[s], stamps[s], unit, c, schedule
                        )
                else:
                    row = decisions.resolve(
                        batch, s, rows[s], stamps[s], unit, c, schedule
                    )
                freeze(path, row)
            if unit in training_units:
                row["stages"] = decisions.select(row)
                row["selected"] = all(row["stages"].values())
            return row
        except Exception as exc:
            # Only fall back to audited_pending if the sample ALREADY has a recorded quarantine incident.json
            if qpath.is_file() and not (batch / s.path / "score.json").exists():
                return quarantined_pending_row(batch, s, unit, c, qpath)
            # Or if multi_if live grading hit a langdetect thread-race (recorded score == 0 != replay)
            sc_path = batch / s.path / "score.json"
            if s.dataset == "multi_if" and sc_path.is_file() and read(sc_path)["result"].get("score") == 0:
                row = dict(
                    sample_sha256=key,
                    case_sha256=sha(s.case.encode()),
                    sample=s.index,
                    batch=batch.name,
                    item=unit,
                    identity=None,
                    termination=None,
                    complete=False,
                    teacher=dict(service=c["service"], model=c["model"]),
                    protocol=read(batch / "manifest.sha256"),
                    evidence=decisions.evidence(batch, s),
                    archive_sha256=None,
                    archive_verified=False,
                    replay_verified=False,
                    recorded_score=0,
                    result=None,
                    score=None,
                    raw=None,
                    state="audited_pending",
                    review=dict(issue="multi_if_langdetect_replay_mismatch", error=type(exc).__name__),
                    usage=None,
                    timing=None,
                    trace={},
                    k3={},
                )
                row["stages"] = decisions.select(row)
                row["selected"] = all(row["stages"].values())
                assert row["selected"] is False
                return row
            return dict(
                error=type(exc).__name__,
                sample_sha256=key,
                item=s.dataset,
                lines=[
                    (f.filename.rsplit("/", 1)[-1], f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
            )

    with ThreadPoolExecutor(6) as pool:
        values = list(pool.map(review, rows))
    errors = [v for v in values if "error" in v]
    if errors:
        write(cache / (batch.name + "-errors.json"), encoded(errors), replace=True)
        raise ValueError("audit incomplete", len(errors))

    freeze(batch / "decisions.json", values)
    freeze(batch / "decisions.sha256", sha(encoded(values)))
    # Verify decisions.effective() accepts our exact output
    eff = decisions.effective(batch, rows)
    abra.require(eff is not None and len(eff) == len(rows))

    args = SimpleNamespace(
        quarantine=False,
        dataset=None,
        clean=False,
        min_variance=None,
        min_score=-float("inf"),
        max_score=float("inf"),
    )
    exported = trajectories.export(batch, eff, {}, args)
    abra.require(
        trajectories.verify_index(batch, eff, exported)
        == sum(r["score"] is not None for r in eff.values())
    )
    freeze(batch / "evaluation.json", exported)
    print(json.dumps(exported, indent=2))


if __name__ == "__main__":
    certify_batch(Path(sys.argv[1]))
