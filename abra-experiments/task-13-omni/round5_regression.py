"""Replay the round-five protocol on the fixed round-four originals. No dispatch."""

import argparse
import json
import os
import sys
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import accept
from live import D, G, archive, encoded, freeze, grade, ledger, need, private, read, sha
from rescore import recorded_judge, recorded_verification
from round4_sample import JUDGE, hashobj

AUDIT = "0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51"
INDEX = "95b58fa2e74a478c74a72401b32f7f14f20a437268dec6f1bc9becfb662d2c40"
ANALYSIS = "f9a7cc8b71968a0276b14615e9412f94a27402c04d63321cd697a0e5d424e3f7"
BINARY = {"ifevalg", "docvqa", "infographicvqa", "textvqa"}


def bound(path, digest):
    data = path.read_bytes()
    need(sha(data) == digest)
    return data


def jsonl(path, digest):
    return [json.loads(line) for line in bound(path, digest).splitlines()]


@lru_cache(maxsize=None)
def inputs(batch):
    return ledger.manifest(D / batch, G, historical=True)


@lru_cache(maxsize=1)
def judges():
    return {
        hashobj(r): r for r in read(JUDGE)["rows"] if r.get("group") == "representative"
    }


def compare(index, audit, analysis, refresh):
    root = D / index["batch"]
    s = ledger.Sample(**index["sample"])
    item = index["item"]
    identity = index["identity"]
    need(all(identity[k] == audit[k] for k in ("run", "session", "task")))
    need(
        audit["selected_score"]
        and audit["item"] == item
        and audit["batch"] == root.name
    )
    need(audit["verification"] == "raw_archive_compared")
    folder = archive.packet(root, s, "answer") / identity["run"]
    archived = json.loads(bound(folder / "archive.json", index["archive_sha256"]))
    need(audit["archive_sha256"] == index["archive_sha256"])
    rc = archived["receipt"]
    need(
        rc["stop_reason"] == audit["stop_receipt"]
        and bool(rc.get("step_limit_reached")) == audit["step_limit"]
    )
    need(archived["assistants"][-1]["stopReason"] == audit["last"])
    old = index["result"]
    original = audit["grade_source"]
    if original == "none":
        need(old is None and audit["score"] is None)
        current = accept.unresolved(root, s)
        need(current["incident_sha256"] == index["pending_evidence"]["incident_sha256"])
        result = None
    else:
        need(old["score"] == audit["score"] and index["verified"])
        answer_path = accept.answer_path(root, s)
        answer = json.loads(bound(answer_path, index["answer_sha256"]))
        proof = answer["artifacts"]
        need(
            answer["identity"] == proof["identity"] == identity
            and proof["archive_sha256"] == index["archive_sha256"]
        )
        for name, digest in proof["files"].items():
            bound(folder / "files" / name, digest)
        if original == "original":
            old_score = json.loads(
                bound(root / s.path / "score.json", audit["grade_sha256"])
            )
            need(
                old_score["result"] == old
                and old_score["answer_sha256"] == index["answer_sha256"]
            )
            if not index["reused"]:
                accept.checked_sample(root, s, None)
        elif original == "32k":
            record = judges()[audit["grade_sha256"]]
            need(
                record["result"] == old
                and record["identity"] == identity
                and audit["grade_sha256"] == index["comparison_row_sha256"]
            )
        else:
            need(
                original == "replay"
                and accept.adjudication(root, s)["replay_result"] == old
            )
            need(index["independent_replay"]["sha256"] == audit["grade_sha256"])
        reason = grade.round5_incomplete(archived)
        if reason in ("step_limit", "length"):
            result = dict(score=0, incomplete=reason)
        else:
            result = grade.round5_metric(s.dataset, item, old)
        if refresh and original in ("original", "32k"):
            replay = recorded_judge
            if original == "32k":
                relative = Path(root.name) / s.path
                binding = read(JUDGE.parent / relative / "binding.json")
                need(binding["request_sha256"] == record["request_sha256"])
                base = private / "rejudge" / JUDGE.parent.name / relative

                def replay(batch, sample, ref, answer):
                    return recorded_judge(batch, sample, ref, answer, folder=base)

            checked = grade.evaluate(
                root,
                s,
                inputs(root.name)[s],
                verify=recorded_verification,
                replay_judge=replay,
                protocol=grade.TASK13_ROUND5,
            )
            need(
                all(
                    checked.get(k) == result[k]
                    for k in ("score", "incomplete", "raw_score")
                    if k in result
                )
            )
    old_kept = False
    new_kept = False
    if analysis and analysis.get("training") == "candidate":
        need(
            analysis["identity"] == identity
            and analysis["recovered"]
            and analysis["verified"]
        )
        old_kept = (
            audit["missing_thought"] == 0
            and (analysis["review"] or {}).get("quality_ok") is not False
        )
        new_kept = (
            old_kept
            and accept.training_review(
                s.dataset,
                result["score"],
                item.removeprefix("dr_tulu2_"),
                analysis["measure"]["full_tokens"],
                protocol=grade.TASK13_ROUND5,
            )
            == "candidate"
        )
    return dict(
        item=item,
        sample_sha256=audit["sample_sha256"],
        run=identity["run"],
        archive=index["archive_sha256"],
        original=original,
        replay=refresh and original in ("original", "32k"),
        old=old["score"] if old else None,
        score=result["score"] if result else None,
        raw_score=result.get("raw_score") if result else None,
        incomplete=result.get("incomplete") if result else None,
        step=bool(rc.get("step_limit_reached")),
        unreturned=bool(audit["unreturned"]),
        http405=any("405" in e[3] and e[4] for e in audit["errors"]),
        reused=index["reused"],
        old_kept=old_kept,
        new_kept=new_kept,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="also rerun unchanged adapter functions against archived answers and recorded judges/tests",
    )
    parser.add_argument("items", nargs="*")
    args = parser.parse_args()
    base = private / "round4"
    attempts = jsonl(D / "checks/round4" / f"traj-audit-attempts-{AUDIT}.jsonl", AUDIT)
    audits = {r["sample_sha256"]: r for r in attempts if r.get("selected_score")}
    analyses = {
        r["key"]: r for r in jsonl(base / f"analysis/{ANALYSIS}.jsonl", ANALYSIS)
    }
    index = jsonl(base / f"index/{INDEX}.jsonl", INDEX)
    need(len(audits) == len(index) == 1312 and len(analyses) == 1277)
    items = {r["item"] for r in index}
    need(set(args.items) <= items)
    out = D / "checks/round5/regression"
    versions = {
        str(p.relative_to(D.parents[1])): sha(p.read_bytes())
        for p in (Path(__file__), Path(grade.__file__), Path(accept.__file__))
    }
    directory = out / hashobj(dict(versions=versions, fresh=args.fresh))
    freeze(directory / "version.json", versions)

    def one(row):
        key = sha(encoded(row["sample"]))
        path = directory / "rows" / (key + ".json")
        if path.exists():
            return read(path)
        result = compare(row, audits[key], analyses.get(key), args.fresh)
        freeze(path, result)
        return result

    totals = []
    for item in args.items or sorted(items):
        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(one, [r for r in index if r["item"] == item]))
        summary = dict(
            item=item,
            checked=len(rows),
            scored=sum(r["score"] is not None for r in rows),
            changes=sum(r["old"] != r["score"] for r in rows),
        )
        freeze(directory / (item + ".json"), summary)
        print(item, summary["checked"], summary["scored"], flush=True)
        totals.extend(rows)
    if set(r["item"] for r in totals) == items:
        full = {
            k: sum(
                r["score"] == 1 and not r["reused"] for r in totals if r["item"] == k
            )
            for k in sorted(BINARY)
        }
        counts = Counter(r["incomplete"] for r in totals)
        need(full == dict(ifevalg=29, docvqa=40, infographicvqa=23, textvqa=28))
        need(
            counts["step_limit"] == 27
            and counts["length"] == 4
            and sum(r["step"] for r in totals) == 28
        )
        need(
            sum(
                r["step"] and r["incomplete"] is None and r["score"] == 1
                for r in totals
            )
            == 1
        )
        need(
            sum(r["unreturned"] and r["incomplete"] == "step_limit" for r in totals)
            == 11
        )
        need(
            sum(
                r["item"] == "automation"
                and r["old"] == 1
                and r["incomplete"] == "step_limit"
                for r in totals
            )
            == 1
        )
        need(
            sum(r["old_kept"] for r in totals) == 509
            and sum(r["new_kept"] for r in totals) == 482
        )
        need(sum(r["score"] == -1 and r["item"] == "aa" for r in totals) == 22)
        need(
            sum(r["score"] is not None for r in totals) == 1306
            and sum(r["http405"] for r in totals) == 36
        )
        need(
            sum(r["http405"] and r["score"] == 0 for r in totals) == 33
            and sum(
                r["http405"] and r["score"] is None and r["item"] == "office"
                for r in totals
            )
            == 3
        )
        freeze(
            directory / "summary.json",
            dict(
                versions=versions,
                round4_index=INDEX,
                round4_analysis=ANALYSIS,
                round4_attempts=AUDIT,
                fresh_adapters=args.fresh,
                cases=1312,
                scored=1306,
                pending=6,
                unchanged_scores=sum(
                    r["old"] == r["score"] for r in totals if r["old"] is not None
                ),
                step_limit_unsubmitted=27,
                normal_submission_at_limit=1,
                missing_terminal_tool_response=11,
                length=4,
                binary_new_full=full,
                binary_new_denominator=196,
                aa_negative=22,
                previous_strict=509,
                revised_strict=482,
                strict_denominator=732,
                blocked_405=36,
                blocked_405_zeros=33,
                blocked_405_pending=3,
                new_model_requests=0,
                row_digest=hashobj(totals),
            ),
        )
    print(directory.relative_to(D), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
            flush=True,
        )
        sys.exit(1)
