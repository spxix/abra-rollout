"""Deterministic quality ranking and frozen selection. No model or network calls."""

import json
import os
import sys
from collections import Counter, defaultdict
from statistics import median

import yaml
from scan import (
    BASE,
    DEST,
    DR,
    DROP,
    ENG,
    HERE,
    ID,
    PARENT,
    VERSION,
    WORK,
    prior,
    supply,
)
from training.occ import ROOT, check, digest, line, mix, private, read, save, sha


def review(r):
    if r["item"] in DROP:
        return "source_removed"
    if r["item"] in DR:
        return "fixed_dr"
    if r["final_tb"] and r["item"] == "science_python":
        v = r["fallback"]
        if (
            v["claim"]
            or v["thought_claim"]
            or v["partial"]
            or not (v["reason"] and v["answer_eq"])
        ):
            return "pending"
        return "post_exception_derivation"
    if r["last_status"] not in (None, 0) and r["claims_success"] and not r["caveat"]:
        return "pending"
    if (
        r["streak"] >= 3
        or r["repeats_failed"] >= 3
        or (r["repetition"][1] >= 3 and r["repetition"][2] >= 10)
    ):
        return "pending"
    if r["domain"] in ENG:
        if r["same_green"]:
            return "same_test_repaired"
        if r["final_green"]:
            return "implementation_pass"
        if r["checked_last"]:
            return "result_checked"
    if r["tb"] and not r["final_tb"]:
        return "later_non_traceback"
    if any(r["recovery"]):
        return "linked_retry"
    if r["failures"]:
        return "grade_only_after_signal"
    if r["watch"]:
        return "no_corroborating_issue"
    return "parent_accepted"


def swe(r):
    # Class is evidence strength, not a second grading of the archived patch.
    diagnostic = r["cycle"] or r["strict"]
    # A passing tally from a write turn or before a later test error is insufficient.
    if r["tested_green"] and not r["late_test_error"]:
        if r["same_green"]:
            return 6, "same_command_pass"
        if diagnostic:
            return 5, "diagnostic_and_pass"
        if r["item"] == "feature":
            return 5, "rare_feature_pass"
    if r["last_bad"] and r["turns"] - 1 in r["mutations"]:
        return 2, "late_write_uncertain"
    if r["final_green"]:
        return 4, "final_impl_pass"
    if diagnostic and (r["caveat"] or r["checked_last"]):
        return 3, "diagnostic_with_support"
    if r["tested_green"]:
        return 2, "earlier_pass"
    if diagnostic:
        return 2, "diagnostic_attempt"
    if r["retest"]:
        return 1, "test_attempt"
    return 0, "no_independent_test"


def terminal(r):
    if not r["work"]:
        return 0, "no_observed_action"
    if r["checked_last"]:
        if r["verified"] == 2:
            return 5, "test_or_assert"
        if any(link[3] == 2 for link in r["retry_checks"]):
            return 4, "rerun_and_read"
        return 3, "result_read"
    if (
        r["last_status"] == 0
        and not r["last_bad"]
        and r["completion"]
        and (not r["failures"] or any(r["recovery"]))
    ):
        return 2, "shell_and_publisher"
    if r["verified"]:
        return 1, "check_before_error"
    return 0, "independent_check_unclear"


def efficiency(r):
    # Relative within-domain ranks. Avoid favoring short unverified samples.
    return (
        r["productive"] / max(r["tool_turns"], 1),
        -r["stalled"] / max(1, r["calls"]),
        -r["repeated_chars"] / max(1, r["rc"]),
        -(r["tail"] if r["tail"] is not None else r["turns"]),
        -r["pre"] / max(r["rc"], 1),
    )


def rank(g):
    keys = {r["id"]: efficiency(r) for r in g}
    distributions = []
    for col in zip(*keys.values(), strict=True):
        counts = Counter(col)
        prior_n = 0
        dist = {}
        for value in sorted(counts):
            dist[value] = (prior_n + counts[value] / 2) / len(g)
            prior_n += counts[value]
        distributions.append(dist)
    for r in g:
        level, reason = (swe if r["domain"] == "SWE" else terminal)(r)
        pct = [d[v] for d, v in zip(distributions, keys[r["id"]], strict=True)]
        score = round(sum(pct) / len(pct), 8)
        r.update(level=level, reason=reason, efficiency=score)
    g.sort(key=lambda r: (-r["level"], -r["efficiency"], r["sup"], r["id"]))
    for j, r in enumerate(g, 1):
        r["rank"] = j


def groups(rows):
    prompts = defaultdict(list)
    for r in rows:
        r["review"] = review(r)
        prompts[r["prompt"]].append(r)
    for g in prompts.values():
        if len(g) < 2:
            continue
        if all(x["item"] == "scienceworld" for x in g):
            check(
                len({r["first_action"] for r in g}) == 1
                and len({r["first_observation"] for r in g}) == len(g)
            )
            for r in g:
                r["review"] = "distinct_simulator"
        else:
            check(
                len(g) == 2
                and all(
                    x["item"] == "deepcoder"
                    and not x["calls"]
                    and not x["repeated_chars"]
                    for x in g
                )
            )
            # Identical single-turn input, both independently passed. Stable ID tie break.
            keep, drop = sorted(g, key=lambda x: x["id"])
            keep["review"] = "unique_prompt"
            drop["review"] = "duplicate_prompt"
    check(Counter(r["review"] for r in rows)["duplicate_prompt"] == 1)
    ranked = {}
    for d in ENG:
        g = [r for r in rows if r["domain"] == d and r["review"] != "pending"]
        rank(g)
        ranked[d] = g
    return ranked


def describe(g):
    sup = sum(r["sup"] for r in g)
    return (
        len(g),
        sum(r["base"] for r in g),
        sup,
        round(sum(r["sup"] for r in g if r["full"] > 131072) / sup * 100, 2),
        round(
            sum(r["pre"] for r in g)
            / max(1, sum(r["rc"] for r in g if r["edited"]))
            * 100,
            2,
        ),
        median(r["full"] for r in g),
        *[
            sum(bool(r[k]) for r in g)
            for k in ("final_green", "cycle", "strict", "checked_last")
        ],
    )


def profile(rows):
    for d, g in groups(rows).items():
        print(d, len(g), Counter(r["reason"] for r in g))
        for x in sorted({r["level"] for r in g}, reverse=True):
            print(x, describe([r for r in g if r["level"] >= x]))
        if d == "SWE":
            for n in range(360, 461, 10):
                print(describe(g[:n]))
    print(Counter(r["review"] for r in rows))


# Below this value, most of the extra SWE weight buys fewer productive steps
# or a less direct finish. Never applies to the protected diagnostic tiers.
EFF = 0.38


def decide(rows):
    ranked = groups(rows)
    for r in rows:
        if r["review"] in ("source_removed", "duplicate_prompt", "pending"):
            action = r["review"]
        else:
            if r["domain"] == "SWE":
                take = r["level"] >= 5 or r["level"] == 4 and r["efficiency"] >= EFF
            elif r["domain"] == "终端操作":
                take = r["level"] >= 2
            else:
                take = True
            action = (
                ("kept" if r["base"] else "added")
                if take
                else ("displaced" if r["base"] else "unused")
            )
        r["action"] = action
        r["take"] = action in ("kept", "added")
    chosen = [r for r in rows if r["take"]]
    check({r["item"] for r in chosen} == {r["item"] for r in rows} - DROP)
    check(len({r["q"] for r in chosen}) == len(chosen))
    check(
        not any(
            r["item"] in DROP and r["take"] or r["item"] in DR and not r["take"]
            for r in rows
        )
    )
    check(all(r["base"] or r["item"] in {"swe_rebench", "tmax"} for r in chosen))
    for g in ranked.values():
        check(
            [r["rank"] for r in g if r["take"]]
            == list(range(1, 1 + sum(r["take"] for r in g)))
        )
    for g in (rows, chosen):
        math = [r for r in g if r["domain"] == "数学" and r["thought"] > 40000]
        sci = [r for r in g if r["domain"] == "科学" and 30000 <= r["thought"] <= 80000]
        check((len(math), len(sci), sum(r["common"] for r in sci)) == (13, 28, 13))
    check(
        sum(r["strict"] and r["item"] == "swe_rebench" and not r["base"] for r in rows)
        == 7
    )
    return chosen


def inputs():
    return {
        str(p.relative_to(ROOT)): sha(p)
        for p in [
            BASE / "recipe.yaml",
            BASE / "statistics.json",
            prior.T24_REVIEW_CSV,
            prior.V3_EVENTS,
            prior.V3_REVIEW,
            PARENT / "audit.json",
            PARENT / "judge/final.json",
            prior.NV1_LENGTHS,
            WORK / "signals.jsonl",
            WORK / "decisions.jsonl",
            HERE / "scan.py",
            HERE / "ranking.py",
            HERE.parent / "task-37-general-data-v3-review/analyze_datasets.py",
            *(
                HERE.parent / "task-21-genv1-regression" / p
                for p in ("behavior.py", "phases.py", "execution.py")
            ),
            *(
                ROOT / "general-rollout/training/occ" / p
                for p in ("mix.py", "recipe.py")
            ),
        ]
    }


def freeze(rows):
    private(WORK)
    chosen = decide(rows)
    tracks, base, parents = supply()
    keyed = {r["id"]: r for r in rows}
    check(len(keyed) == len(tracks) == len(rows))
    for t in tracks:
        r = keyed[t["id"]]
        check(
            (t["id"] in base) == r["base"]
            and t["item"] == r["item"]
            and digest(t["question"].encode()) == r["q"]
        )
        check(
            r["sup"] == t["parts"][0]["supervision_tokens"]
            and r["full"] == t["parts"][0]["full_tokens"]
        )
    members = [mix.member(t) for t in tracks if keyed[t["id"]]["take"]]
    selection = b"".join(line(t) for t in sorted(members, key=lambda t: t["id"]))
    save(WORK / "selection.jsonl", selection)
    save(WORK / "decisions.jsonl", b"".join(line(r) for r in rows))
    cfg = read(PARENT / "release.json")
    save(WORK / "release.json", {k: cfg[k] for k in ("model", "root", "raw")})
    old = yaml.safe_load((BASE / "recipe.yaml").read_bytes())
    assets = {t["asset"] for t in members}
    sources = [
        {
            "version": s["version"],
            "mode": "frozen" if s["data_id"] in assets else "exclude",
            "data_id": s["data_id"],
        }
        for s in old["sources"]
    ]
    spec = {
        "name": "General",
        "data_id": ID,
        "version": VERSION,
        "unit": "supervision_tokens",
        "total": sum(r["sup"] for r in chosen),
        "seed": old["seed"],
        "shortage": "error",
        "oversample": False,
        "catalogs": {v: str((PARENT / "catalog").relative_to(ROOT)) for v in parents},
        "frozen": {
            "sha256": digest(selection),
            "parents": {v: p["receipt"] for v, p in parents.items()},
        },
        "sources": sources,
    }
    DEST.mkdir(exist_ok=True)
    save(DEST / "recipe.yaml", yaml.safe_dump(spec, sort_keys=False).encode())
    save(HERE / "bindings.json", inputs())
    replay, stats, _ = mix.prepare(WORK, DEST / "recipe.yaml")
    check({r["id"] for r in chosen} == {t["id"] for t in replay})
    check(sum(r["sup"] for r in chosen) == stats["totals"]["supervision_tokens"])
    print("bound", stats["totals"], Counter(r["action"] for r in rows))
    for d in ENG:
        print(d, describe([r for r in chosen if r["domain"] == d]))


if __name__ == "__main__":
    os.umask(0o077)
    with (WORK / "signals.jsonl").open("rb") as f:
        rows = list(map(json.loads, f))
    {"profile": profile, "freeze": freeze}[sys.argv[1]](rows)
