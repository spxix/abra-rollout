"""Offline paired comparison. Reject any prompt, projection or membership drift."""

import sys
import traceback
from collections import Counter
from pathlib import Path

from core.files import sha as digest
from training.occ import ROOT, check, judge, read, save, sha, upstream, verdict

HERE = Path(__file__).resolve().parent
R = ROOT / ".data/processed" / HERE.name / "occ"
OUT = HERE / "checks/occ"


def main():
    upstream()
    proof = verdict.binding(R)
    api = verdict.client()
    folders = {"context": "evidence-check", "focused": "challenge"}
    reference = read(R / "evidence-check/sample.json")
    saved = {}
    verify = 0
    for mode, key in folders.items():
        report = read(OUT / (key + ".json"))
        path = R / key
        check(
            sha(path / "results.json") == report["results"]
            and sha(path / "sample.json") == report["indices"]
            and report["reference"] == proof["judge_sha256"]
        )
        check(
            all(
                read_ref == reference[h]
                for h, read_ref in read(path / "sample.json").items()
                if h in reference
            )
        )
        saved[mode] = read(path / "results.json")
    config = read(R / "judge/policy.json")["judge"]
    observed = []
    for a, ctx, path, start, size, hsh in judge.jobs(R):
        h = a["id"]
        if h not in reference:
            continue
        with path.open("rb") as f:
            f.seek(start)
            raw = f.read(size)
        check(digest(raw) == hsh)
        active = judge.scope(a)
        votes = {}
        by_signal = ("focused", "context") if active & {2, 4} else verdict.QUALITY
        for mode in by_signal:
            parts = judge.evidence(
                a, ctx, judge.original(raw), focused=mode == "focused"
            )
            vote = saved[mode][h]["rounds"][0]["vote"]
            check(
                vote["input_sha256"]
                == digest(api.request(config["model"], mode, parts))
            )
            votes[mode] = verdict.interpret(vote, parts, active, mode)
            verify += 1
        row = dict(**reference[h])
        for policy, order in [
            ("by_signal", by_signal),
            ("context", verdict.QUALITY),
            ("focused", verdict.QUALITY[::-1]),
        ]:
            first, other = (votes[x] for x in order)
            rounds = [first] if first["action"] == "KEEP" else [first, other]
            verdict.budget(verdict.GAME, len(rounds))
            row[policy] = (first["action"], verdict.decide(rounds)[0], len(rounds))
        observed.append(row)
    check(len(observed) == len(reference) == 128 and verify == 256)
    stats = {}
    for policy in ["by_signal", "context", "focused"]:
        stats[policy] = dict(second=sum(x[policy][2] == 2 for x in observed))
        for target in ("KEEP", "DROP"):
            items = [x for x in observed if x["reference"] == target]
            stats[policy][target] = dict(
                original=Counter(x["old"] for x in items),
                first=Counter(x[policy][0] for x in items),
                final=Counter(x[policy][1] for x in items),
            )
    check(verdict.binding(R) == proof)
    print(stats, flush=True)
    save(
        OUT / "paired.json",
        dict(
            reference=proof["judge_sha256"],
            sample=sha(R / "evidence-check/sample.json"),
            requests_verified=verify,
            comparison=stats,
        ),
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)
            ],
        )
        sys.exit(1)
