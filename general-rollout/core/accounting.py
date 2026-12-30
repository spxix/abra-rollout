"""Offline receipt accounting for a live or settled batch. No model or platform calls."""

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from backends.abra import require

from . import controller, ledger, recovery
from .files import encoded, read, sha


def category(incident, answer):
    """Report uncertainty separately. Only recovery.classify can authorize release."""
    tag = incident.get("verifier_failure")
    if tag:
        return "review" if tag.endswith("_review") else tag
    if incident["stage"] != "grade":
        return incident["stage"]
    if incident["error"] == "JudgeExhausted":
        return "judge_format"
    if incident["error"] == "TransportExhausted":
        return "judge_transport"
    if not answer or answer["termination"] == "error":
        return "answer_audit"
    return "grading"


def validate_release(folder, cid, sample):
    item = read(folder / (cid + ".released.json"))
    require(
        item["id"] == cid
        and item["run"] == folder.name
        and item["no_valid_answer"] is True
        and item["infra_confirmed"] is True
    )
    root = folder.parent.parent
    proof = (root / item["proof"]).resolve()
    require(proof.is_relative_to(root) and recovery.digest(proof) == item["sha256"])
    if (folder / (cid + ".infra.json")).exists() or "answer" in item:
        require(
            item["sample"] == vars(sample)
            and item["manifest"] == read(root / "manifest.sha256")
        )
        require(
            proof == folder / (cid + ".infra.json")
            and dict(read(proof), proof=item["proof"], sha256=item["sha256"]) == item
        )
        prior = (
            recovery.evidence_path(root, sample, item)
            if item["failure"] == "image_pull_timeout"
            else folder / (cid + ".superseded.json")
        )
        require(
            recovery.digest(prior) == item["answer"]
            and recovery.digest(folder / (cid + ".quarantine.json")) == item["incident"]
            and recovery.digest(folder / "receipt.json") == item["receipt"]
        )
    return item["failure"]


def answer_concurrency(roots):
    """Count from durable reservation through answer completion, including retry Runs."""
    events = []
    totals = Counter()
    for root in roots:
        for rid, rec in controller.receipts(root).items():
            if rec["kind"] != "answer":
                continue
            start = datetime.fromisoformat(rec["prepared"]).timestamp()
            for cid in rec["inputs"]:
                events.append((start, 1))
                totals["submitted"] += 1
                path = root / "runs" / rid / (cid + ".archive.json")
                if not path.exists():
                    totals["unreturned"] += 1
                    continue
                proof = read(path)
                require(proof["identity"]["run"] == rid)
                end = (
                    proof.get("observation", {})
                    .get("receipt", {})
                    .get("answer_finished_ms")
                )
                if not end:
                    totals["missing_end"] += 1
                    continue
                require(end / 1000 >= start)
                events.append((end / 1000, -1))
                totals["finished"] += 1
    peak = active = 0
    for _, delta in sorted(events):
        active += delta
        peak = max(peak, active)
    require(active == totals["unreturned"] + totals["missing_end"])
    return {**totals, "peak": peak, "open": active}


def audit(root):
    root = root.resolve()
    require(read(root / "manifest.sha256") == recovery.digest(root / "manifest.json"))
    manifest = read(root / "manifest.json")
    frozen = {
        ledger.Sample(x["dataset"], x["case"], i): x["inputs"]
        for x in manifest["cases"]
        for i in range(1, x["count"] + 1)
    }
    require(len(frozen) == sum(x["count"] for x in manifest["cases"]))
    records = controller.receipts(root)
    owners = controller.owners(root, records, frozen)
    costs = recovery.counts(records)
    history = defaultdict(list)
    states, failures, isolated, resolved = Counter(), Counter(), Counter(), Counter()
    final = None
    if (root / "evaluation.json").exists() and (root / "decisions.sha256").exists():
        from . import decisions

        final = decisions.effective(root, frozen)
        require(final is not None)
    for rid, rec in records.items():
        if rec["kind"] != "answer":
            continue
        require(rec["endpoint_sha256"] == read(root / "answer-endpoint.sha256"))
        require(
            all(
                rec[k] == manifest["config"][k]
                for k in ("commit", "owner", "tenant", "image", "revision")
            )
        )
        for cid, v in rec["inputs"].items():
            sample = ledger.Sample(**v["sample"])
            files = frozen[sample]["files"]
            # FC replaces the template binding in task_spec at dispatch. It must
            # still be identical between attempts of the same sample.
            require(
                v["files"].keys() == files.keys()
                and all(
                    h == v["files"][k]
                    or (v["backend"] == "fc" and k == "task_spec.json")
                    for k, h in files.items()
                )
            )
            folder = root / "runs" / rid
            history[sample].append((rec["prepared"], rid, sha(encoded(v))))
            if (folder / (cid + ".released.json")).exists():
                failures[validate_release(folder, cid, sample)] += 1
    for s, runs in history.items():
        require(
            len(runs) == costs[s] <= recovery.MAX_ATTEMPTS
            and len({h for _, _, h in runs}) == 1
        )
        current = owners.get(("answer", s))
        if current is None:
            states["waiting"] += 1
            continue
        require(max(runs)[1] == current)
        answer = root / s.path / "answer.json"
        incident = root / "quarantine" / s.path / "incident.json"
        if len(runs) == 1 and not incident.exists():
            continue
        result = read(answer) if answer.exists() else None
        if result:
            require(result["identity"]["run"] == current)
        if len(runs) > 1:
            states["returned_" + result["termination"] if result else "in_flight"] += 1
        if incident.exists():
            reason = category(read(incident)["incident"], result)
            if final and final[s]["result"] is not None:
                require(final[s]["replay_verified"] and final[s]["archive_verified"])
                resolved[reason] += 1
                continue
            if (
                reason in ("audit", "answer_audit")
                and len(runs) == recovery.MAX_ATTEMPTS
            ):
                (cid,) = [
                    k
                    for k, v in records[current]["inputs"].items()
                    if v["sample"] == vars(s)
                ]
                exhausted = root / "runs" / current / (cid + ".exhausted.json")
                if exhausted.exists():
                    proof = read(exhausted)
                    require(
                        proof["run"] == current
                        and proof["sample"] == vars(s)
                        and proof["incident"] == recovery.digest(incident)
                        and proof["answer"]
                        == recovery.digest(recovery.evidence_path(root, s, proof))
                    )
                    reason = "answer_attempts_exhausted"
            isolated[reason] += 1
    require(
        sum(costs.values()) == len(costs) + sum(failures.values()) - states["waiting"]
    )
    binding = root / "recovery-update.json"
    return {
        "planned_questions": len(manifest["cases"]),
        "planned_samples": len(frozen),
        "unique_questions": len({(s.dataset, s.case) for s in costs}),
        "unique_samples": len(costs),
        "answer_attempts": sum(costs.values()),
        "repeat_attempts": sum(costs.values()) - len(costs),
        "failures": failures,
        "replacements": states,
        "isolated": isolated,
        "resolved_by_replay": resolved,
        "commit": read(binding)["source_commit"]
        if binding.exists()
        else manifest["config"].get("source_commit"),
        "receipts": sha(
            encoded(sorted((rid, sha(encoded(rec))) for rid, rec in records.items()))
        ),
    }


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), sort_keys=True))
