"""Project measured platform usage and slot time from a settled Task-13 assessment."""

import argparse
from pathlib import Path

from live import D, need
from core.files import encoded, freeze, read, sha
from round4_sample import PUBLIC, TRAIN

FIELDS = (
    "answer_input_tokens",
    "answer_cache_read_tokens_included_in_input",
    "answer_output_tokens",
    "answer_slot_hours",
    "verification_slot_hours",
    "judge_input_tokens",
    "judge_output_tokens",
    "judge_hours",
)


def linear(costs, factor):
    return {
        k: 0 if factor == 0 else (value * factor if value is not None else None)
        for k, value in costs.items()
    }


def sum_cost(records):
    result = {}
    for key in FIELDS:
        values = [r[key] for r in records]
        result[key] = sum(values) if all(x is not None for x in values) else None
    return result


def physical(assessment, folder):
    index = folder / assessment["index"]
    need(sha(index.read_bytes()) == assessment["index_sha256"])
    result = {}
    for item, stats in assessment["items"].items():
        n = stats["logical_with_receipt"]
        billed = stats["platform_billed_attempts"] == stats["attempt_receipts"]
        result[item] = {
            "attempted": n,
            "population": stats["population"],
            "planned": stats["planned"],
            "unseen": stats["remaining_after_frozen"],
            "verified_trajectories": stats["strict"],
            "full": stats["strict_full_tokens"],
            "supervision": stats["strict_supervision_tokens"],
            "observed": {
                "answer_input_tokens": stats["platform_input_tokens"]
                if billed
                else None,
                "answer_cache_read_tokens_included_in_input": stats[
                    "billing_matched_cache_read_tokens"
                ]
                if billed and stats["billing_matches"] == stats["attempt_receipts"]
                else None,
                "answer_output_tokens": stats["platform_output_tokens"]
                if billed
                else None,
                "answer_slot_hours": stats["platform_run_seconds"] / 3600
                if stats["platform_timed_attempts"] == stats["attempt_receipts"]
                else None,
                "verification_slot_hours": stats["verify_run_seconds"] / 3600
                if stats["verify_timed_attempts"] == stats["verify_attempts"]
                else None,
                "judge_input_tokens": stats["judge_known_input_tokens"]
                if not stats["judge_calls_missing_usage"]
                else None,
                "judge_output_tokens": stats["judge_known_output_tokens"]
                if not stats["judge_calls_missing_usage"]
                else None,
                "judge_hours": stats["judge_known_seconds"] / 3600
                if not stats["judge_untimed_calls"]
                else None,
            },
            "platform_billed_attempts": stats["platform_billed_attempts"],
            "verification_attempts": stats["verify_attempts"],
        }
    return result


def project(path):
    a = read(path)
    need(
        a["manifest_sha256"] == read(D / "data/round5.json")["manifest_sha256"]
        and a["total"]["planned"] == 1312
    )
    # A known admission hold remains in the yield denominator. Work awaiting
    # dispatch, collection, scoring or a trace audit is not a settled experiment.
    invalid = {
        "not_submitted",
        "receipt_pending_archive",
        "archive_pending_grade",
        "audit_pending",
    }
    need(not any(a["total"]["outcomes"].get(k) for k in invalid))
    need(
        a["total"]["attempts_unchecked_for_405"] == 0
        and a["total"]["replay_verified"] == a["total"]["scored"]
    )
    costs = physical(a, path.parent)
    pub = {}
    for k in PUBLIC:
        row = costs[k]
        pub[k] = (
            linear(row["observed"], PUBLIC[k] / row["attempted"])
            if row["attempted"]
            else dict.fromkeys(FIELDS)
        )
    public = dict(
        planned=sum(PUBLIC.values()), by_item=pub, total=sum_cost(list(pub.values()))
    )
    tr = {k: costs[k] for k in TRAIN}
    # Both mixes preserve the observed item-wide admission/quality losses. These
    # are conditional production scenarios, not additional benchmark scores.
    mixes = {}
    for name, weights in [
        ("equal_item", {k: 1 / len(tr) for k in tr}),
        (
            "remaining_pool",
            {
                k: r["unseen"] / sum(v["unseen"] for v in tr.values())
                for k, r in tr.items()
            },
        ),
    ]:
        outcomes = {}
        base = sum_cost(
            [linear(r["observed"], weights[k] / r["planned"]) for k, r in tr.items()]
        )
        for kind in ("full", "supervision"):
            rate = sum(weights[k] * r[kind] / r["planned"] for k, r in tr.items())
            if not rate:
                continue
            draws = 1_000_000_000 / rate
            projected = {k: draws * w for k, w in weights.items()}
            outcomes[kind] = dict(
                planned_draws=draws,
                projected_model_attempts=sum(
                    projected[k] * r["attempted"] / r["planned"] for k, r in tr.items()
                ),
                cost=linear(base, draws),
                pool_shortfalls={
                    k: round(n - tr[k]["unseen"], 1)
                    for k, n in projected.items()
                    if n > tr[k]["unseen"]
                },
            )
        mixes[name] = outcomes
    return dict(
        assessment_sha256=sha(path.read_bytes()),
        manifest_sha256=a["manifest_sha256"],
        sources=costs,
        public_full=public,
        billion_tokens=mixes,
        remaining_capacity_basis="Never previously selected: official population minus distinct historical inputs minus first-seen fifth-round inputs. A new Teacher allowed to revisit inputs can draw from the full population.",
        missing_price="No contracted unit prices in the frozen configuration",
        units="Answer: platform input/output tokens and per-session platform run hours. External judge: reply usage. Verification: per-session platform run hours.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assessment", type=Path)
    args = parser.parse_args()
    result = project(args.assessment)
    out = D / "checks/round5" / ("cost-" + sha(encoded(result)) + ".json")
    freeze(out, result)
    print(out.name)
