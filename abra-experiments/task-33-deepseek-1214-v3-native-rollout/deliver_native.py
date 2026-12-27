#!/usr/bin/env python3
"""Run campaign.deliver for Task-33 with:
1. Explicit-'N' focus normalization audit (preserves all K/C/V labels).
2. Exhausted-review isolation (task-29 screening.py pattern): any track whose
   post-rollout judgment exhausts >=3 attempts is persisted under
   post-rollout/whole-v1.1/unresolved/<sample_sha256>.json and excluded (DROP
   with reason REVIEW_UNRESOLVED) so it never enters training and retries next round.
"""

import datetime
import json
import sys
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "general-rollout"))

from backends.abra import require  # noqa: E402
from core import campaign  # noqa: E402
from core.files import encoded, freeze, read, sha  # noqa: E402
from training import post_rollout  # noqa: E402

AUDIT_LOG = Path(__file__).resolve().parent / "checks" / "focus-explicit-n.jsonl"
_orig_labels = post_rollout.labels
_orig_decide = post_rollout.decide
_orig_screen = post_rollout.screen


def _patched_labels(mode, content):
    try:
        return _orig_labels(mode, content)
    except ValueError:
        if mode != "focus":
            raise
        value = json.loads(
            content.strip().removeprefix("```json").removesuffix("```").strip()
        )
        post_rollout.check(
            type(value) is dict
            and all(
                k in {str(i) for i in range(1, 13)} and v in ("K", "C", "V", "N")
                for k, v in value.items()
            )
            and any(v == "N" for v in value.values())
        )
        result = "".join(value.get(str(i), "N") for i in range(1, 13))
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_LOG.open("a") as f:
            f.write(
                json.dumps(
                    {
                        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "mode": mode,
                        "keys": len(value),
                        "explicit_n": sum(1 for v in value.values() if v == "N"),
                        "labels": result,
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
        return result


def _failures(folder: Path):
    records = defaultdict(list)
    att_dir = folder / "attempts"
    if not att_dir.exists():
        return records
    for p in sorted(att_dir.glob("*.end")):
        if read(p).get("status") != "invalid":
            continue
        q = p.with_suffix(".start")
        if not q.exists():
            continue
        start = read(q)
        records[start["mode"], start["request"]].append(
            dict(
                path=str(p.relative_to(folder)),
                start=sha(q.read_bytes()),
                end=sha(p.read_bytes()),
            )
        )
    return records


def _patched_screen(folder, version, ordered, *, offline=False):
    history = _failures(folder)

    def pending(row, features, vote, mode, digest, evidence):
        require(len(evidence) >= 3)
        record = dict(
            sample_sha256=row["sample_sha256"],
            projection=row["projection_sha256"],
            identity=row["identity"],
            policy=sha(encoded(version)),
            mode=mode,
            request=digest,
            attempts=evidence,
            action="exclude_pending",
            additional_generation=0,
        )
        freeze(folder / "unresolved" / (row["sample_sha256"] + ".json"), record)
        return dict(
            meta=features["meta"],
            credential=features["credential"],
            all_unseen_404=features["all_unseen_404"],
            votes=vote,
            anchored=None,
            confirmed_bins=None,
            reasons=["REVIEW_UNRESOLVED"],
            review_pending=sha(encoded(record)),
        )

    def check_exhausted(row, features, records):
        require(features["projection"] == row["projection_sha256"])
        if (
            features["credential"]
            or features["meta"] < 15
            or post_rollout.post_scan.blind(features["all_unseen_404"])
        ):
            return None
        valid = {}
        for mode in post_rollout.PROMPTS:
            views = features["views"][mode]
            h = sha(post_rollout.request(version["judge"]["model"], mode, views))
            path = post_rollout.cache_path(
                folder, post_rollout.cache_key(row, mode, h, version)
            )
            if path.exists():
                valid[mode] = post_rollout.classify(folder, version, row, mode, views, True)
            elif len(records.get((mode, h), ())) >= 3:
                return pending(row, features, valid, mode, h, records[mode, h])
        return None

    def patched_decide(base, v, row, features, only_cache):
        require(base == folder and v == version and only_cache == offline)
        if history:
            outcome = check_exhausted(row, features, history)
            if outcome:
                return outcome
        try:
            return _orig_decide(base, v, row, features, only_cache)
        except ValueError as exc:
            if str(exc) != "no valid post-rollout judgment":
                raise
            outcome = check_exhausted(row, features, _failures(folder))
            if not outcome:
                raise
            return outcome

    post_rollout.decide = patched_decide
    try:
        selected, report = _orig_screen(folder, version, ordered, offline=offline)
    finally:
        post_rollout.decide = _orig_decide
    excluded = {read(x)["sample_sha256"] for x in (folder / "unresolved").glob("*.json")} if (folder / "unresolved").exists() else set()
    require(not excluded.intersection(row["sample_sha256"] for _, _, row in selected))
    require(report["reasons"].get("REVIEW_UNRESOLVED", 0) == len(excluded))
    return selected, report


def main():
    rdir = Path(sys.argv[1]).resolve()
    post_rollout.labels = _patched_labels
    post_rollout.screen = _patched_screen
    summary = campaign.deliver(rdir)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
