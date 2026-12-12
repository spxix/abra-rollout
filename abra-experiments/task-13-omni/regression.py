"""Reconcile the frozen fifth-round ledger without generating or judging again."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from selection import selection

D = Path(__file__).resolve().parent
BASE = D.parents[1]
sys.path.insert(0, str(BASE / "general-rollout"))
from core.files import encoded, freeze, read, sha
from core.ledger import Sample
from core.archive import packet
from backends.abra import require

ASSESSMENT = "3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469"
OLD = D / "checks/round5"
OUT = D / "checks/round6"
DATA = BASE / ".data/processed/omni"


def bound(path, digest):
    raw = path.read_bytes()
    require(sha(raw) == digest)
    return raw


def check_one(pair, lookup=None):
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
    root = D / (row["batch"] if lookup is None else lookup[row["batch"]])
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
                OLD / "replay-versions" / (row["replay_version"] + ".json"),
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
    result["incomplete"] = row["incomplete"]
    if archive["receipt"].get("budget_exhausted") and archive["receipt"][
        "stop_reason"
    ] not in ("stop", "end_turn"):
        result["incomplete"] = "timeout"
    return result


def reconcile(stage):
    assessment = json.loads(bound(OLD / f"assessment-{ASSESSMENT}.json", ASSESSMENT))
    raw = bound(OLD / assessment["index"], assessment["index_sha256"])
    rows = list(map(json.loads, raw.splitlines()))
    plan = read(D / "data/round5.json")
    require(plan["manifest_sha256"] == assessment["manifest_sha256"])
    path = DATA / "round5/manifest.json"
    frozen = json.loads(bound(path, plan["manifest_sha256"]))["rows"]
    with ThreadPoolExecutor(8) as workers:
        results = list(workers.map(check_one, zip(frozen, rows, strict=True)))
    require(
        len(results) == len({r["sample_sha256"] for r in results}) == plan["selected"]
    )
    historical = [r["sample_sha256"] for r in results if r["historical"]]
    states = Counter(r["state"] for r in results)
    summary = dict(
        assessment=ASSESSMENT,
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
    if stage == "renamed":
        names = sorted(set(r["batch"] for r in results if "batch" in r))
        rename = {name: f"batch-{i}" for i, name in enumerate(names)}
        source = {alias: name for name, alias in rename.items()}
        aliases = [
            dict(row, batch=rename[row["batch"]]) if "batch" in row else row
            for row in rows
        ]
        with ThreadPoolExecutor(8) as workers:
            alternate = list(
                workers.map(
                    lambda x: check_one(x, source), zip(frozen, aliases, strict=True)
                )
            )
        require(alternate == results)
        fresh = {
            r["sample_sha256"]: selection(
                dict(row, incomplete=r["incomplete"], score=r["score"])
            )
            for r, row in zip(alternate, aliases, strict=True)
            if r["sample_sha256"] in current
        }
        require(fresh == current)
    freeze(OUT / "historical.json", results)
    freeze(OUT / "reselection.json", current)
    freeze(OUT / "comparison.json", summary)
    freeze(
        OUT / f"{stage}.json",
        dict(checked=len(results), comparison=sha(encoded(summary))),
    )
    print({k: v for k, v in summary.items() if k != "changes"}, "delta", len(delta))


if __name__ == "__main__":
    import traceback

    try:
        reconcile(sys.argv[1])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
