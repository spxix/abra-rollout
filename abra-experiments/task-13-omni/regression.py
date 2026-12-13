"""Reconcile the legacy ledger and exercise real batch discovery on renamed inputs."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from selection import POLICY, selection

D = Path(__file__).resolve().parent
BASE = D.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))
from core.files import encoded, freeze, read, sha
from core.ledger import Sample
from core.archive import packet
from backends.abra import require

DATA = BASE / ".data/processed/omni"


def bound(path, digest):
    raw = path.read_bytes()
    require(sha(raw) == digest)
    return raw


def check_one(pair, old):
    x, row = pair
    s = Sample(x["dataset"], x["id"], 1)
    key = sha(encoded(vars(s)))
    require(
        key == row["sample_sha256"]
        and x["item"] == row["item"]
        and row["case_sha256"] == sha(s.case.encode())
        and row["sample"] == 1
    )
    result = dict(sample_sha256=key, item=row["item"], score=None, historical=False)
    if not row["attempts"]:
        require(row["held"] and "score" not in row and "batch" not in row)
        return dict(result, state="undispatched")
    (a,) = row["attempts"]
    root = D / row["batch"]
    dest = root / s.path
    proof = read(D / a["proof_path"])
    require(a["run"] == row["archive_run"] == row["selected_run"])
    require(
        all(
            proof["identity"][k] == a[k]
            for k in ("run", "session", "task", "execution")
        )
    )
    require(proof["archive_sha256"] == a["archive_sha256"] and a["archive_verified"])
    archive = json.loads(
        bound(
            packet(root, s, "answer") / a["run"] / "archive.json", a["archive_sha256"]
        )
    )
    require(archive["source"] == proof["source"])
    ap = (dest / "answer.json").read_bytes()
    answer = json.loads(ap)
    require(
        answer["sample"] == vars(s)
        and answer["identity"] == proof["identity"]
        and answer["artifacts"] == proof
    )
    result.update(
        batch=root.name,
        run=a["run"],
        session=a["session"],
        task=a["task"],
        archive_sha256=a["archive_sha256"],
    )
    if "score" in row:
        evidence = row.get("independent_adjudication")
        p = D / evidence["evidence"] if evidence else dest / "score.json"
        record = json.loads(bound(p, row["score_sha256"]))
        require(record["sample"] == vars(s) and record["answer_sha256"] == sha(ap))
        if evidence:
            require(
                record["archive_sha256"] == a["archive_sha256"]
                and record["identity"] == proof["identity"]
            )
        else:
            bound(
                old / "replay-versions" / (row["replay_version"] + ".json"),
                row["replay_version"],
            )
        grade = record["result"]
        require(
            grade["score"] == row["score"]
            and grade.get("raw_score") == row["raw_score"]
            and row["replay_verified"]
        )
        result.update(
            score=grade["score"], state="scored", score_sha256=row["score_sha256"]
        )
    else:
        require(row["quarantine"] and not (dest / "score.json").exists())
        result["state"] = "pending"
    if row["item"] == "swe_rebench":
        require(
            archive["receipt"]["network"] == "none"
            and row["offline_test"]["network"] == "none"
        )
        require(row["offline_test"]["score"] == result["score"])
    if "strict" in row:
        result["historical"] = all(v is True for v in row["strict_stages"].values())
        require(result["historical"] == row["strict"])
    # The legacy assessment omitted the terminal state used by current selection.
    row["termination"] = archive["receipt"]["stop_reason"]
    row["ready_matches"] = archive["ready_matches"]
    result["incomplete"] = row["incomplete"]
    if archive["receipt"].get("budget_exhausted") and archive["receipt"][
        "stop_reason"
    ] not in ("stop", "end_turn"):
        result["incomplete"] = "timeout"
    return result


def reconcile(stage, cfg):
    require(stage in ("before", "after"))
    (entry,) = read(D / "data/history.json")[cfg["history"][-1]]
    old = (D / "checks" / entry["index"]).parent
    out = D / "checks" / cfg["name"]
    digest = entry["assessment"]
    assessment = json.loads(bound(old / f"assessment-{digest}.json", digest))
    require(
        old / assessment["index"] == D / "checks" / entry["index"]
        and assessment["index_sha256"] == entry["sha256"]
    )
    raw = bound(old / assessment["index"], assessment["index_sha256"])
    rows = list(map(json.loads, raw.splitlines()))
    plan = read(D / "data" / (entry["summary"] + ".json"))
    require(plan["manifest_sha256"] == assessment["manifest_sha256"])
    path = DATA / entry["manifest"]
    frozen = json.loads(bound(path, plan["manifest_sha256"]))["rows"]
    with ThreadPoolExecutor(8) as workers:
        results = list(
            workers.map(
                lambda pair: check_one(pair, old), zip(frozen, rows, strict=True)
            )
        )
    require(
        len(results) == len({r["sample_sha256"] for r in results}) == plan["selected"]
    )
    historical = [r["sample_sha256"] for r in results if r["historical"]]
    states = Counter(r["state"] for r in results)
    summary = dict(
        assessment=digest,
        index=assessment["index_sha256"],
        manifest=plan["manifest_sha256"],
        states=states,
        historical=len(historical),
        historical_sha256=sha(encoded(historical)),
        rows_sha256=sha(encoded(results)),
        batches=len({r["batch"] for r in results if "batch" in r}),
    )
    current = {}
    for r, row in zip(results, rows, strict=True):
        if (
            assessment["items"][r["item"]]["strict_denominator"]
            and r["state"] != "undispatched"
        ):
            current[r["sample_sha256"]] = selection(
                dict(row, incomplete=r["incomplete"], score=r["score"])
            )
    for item, stats in assessment["items"].items():
        group = [r for r in results if r["item"] == item]
        require(
            len(group) == stats["planned"]
            and sum(r["historical"] for r in group) == (stats["strict"] or 0)
            and sum(r["state"] == "scored" for r in group) == stats["scored"]
            and sum(r["state"] == "undispatched" for r in group) == stats["held"]
        )
    chosen = [k for k, v in current.items() if v["selected"]]
    delta = set(chosen) ^ set(historical)
    summary.update(
        training_archived=len(current),
        current=len(chosen),
        current_sha256=sha(encoded(chosen)),
        changes=[r for r in results if r["sample_sha256"] in delta],
        swe=Counter(
            str(r["score"])
            for r in results
            if r["item"] == "swe_rebench" and r["state"] != "undispatched"
        ),
    )
    freeze(out / "historical.json", results)
    out = out / "offline" / POLICY / entry["summary"]
    freeze(out / "reselection.json", current)
    freeze(out / "comparison.json", summary)
    freeze(
        out / f"{stage}.json",
        dict(checked=len(results), comparison=sha(encoded(summary))),
    )
    print({k: v for k, v in summary.items() if k != "changes"}, "delta", len(delta))


def renamed(cfg, cache, docs):
    """Run the production pilot lookup, assessment and report on unrelated names."""
    import tempfile
    from unittest.mock import patch
    import experiment, report
    from core import archive

    out = D / "checks" / cfg["name"] / "offline" / POLICY
    compared = {}
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        private = base / "private"
        (private / "experiments").mkdir(parents=True)
        (base / "checks").symlink_to(D / "checks")
        (base / "data").symlink_to(D / "data")
        for model in ("deepseek", "gemini"):
            summary, _ = experiment.manifest(cfg, model)
            aliases = set()
            for root in experiment.batch_roots(summary):
                name = "sample-" + sha(root.name.encode())[:16]
                aliases.add(name)
                renamed_root = base / name
                renamed_root.mkdir()
                for child in root.iterdir():
                    (renamed_root / child.name).symlink_to(child)
                (private / "experiments" / name).symlink_to(
                    archive.PRIVATE / "experiments" / root.name
                )
                (base / "cache").mkdir(exist_ok=True)
                (base / "cache" / name).symlink_to(cache / root.name)
            with (
                patch.object(experiment, "D", base),
                patch.object(report, "D", base),
                patch.object(archive, "PRIVATE", private),
            ):
                pilot = experiment.pilot_receipt(summary, cfg[model])
                require(pilot.parents[1].name in aliases)
                records, times, runs = report.batches(
                    cfg, model, True, summary, base / "cache"
                )
                require(set(times) == aliases)
            raw = (out / docs[model]["index"]).read_bytes()
            require(docs[model]["index"] == model + "-" + sha(raw) + ".jsonl")
            for expected in map(json.loads, raw.splitlines()):
                actual = records.pop(expected["sample_sha256"])
                require(actual.pop("batch") in aliases)
                require(all(expected[k] == v for k, v in actual.items()))
            require(not records)
            compared[model] = dict(
                batches=len(times),
                runs=len(runs),
                checked=len(raw.splitlines()),
                index=sha(raw),
            )
    freeze(out / "renamed.json", compared)
    print("renamed", compared)


if __name__ == "__main__":
    import traceback

    try:
        reconcile(
            sys.argv[1],
            read(Path(sys.argv[2]) if len(sys.argv) > 2 else D / "round6.json"),
        )
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
