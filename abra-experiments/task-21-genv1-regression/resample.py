"""Bind Task-20's 256K follow-up without changing any result or initiating generation."""

import argparse
import json
import os
from collections import Counter
from statistics import median

from evidence import (
    CACHE,
    HOST_ROOT,
    T20,
    by_lane,
    campaign,
    decisions,
    detail,
    encoded,
    grade_only,
    ledger,
    now,
    read,
    require,
    sample_key,
    samples,
    save,
    sha,
)
from paired import MATH
from probes import math_score
from remote import process

# evidence binds the local Task-20 and general-rollout import paths.
# isort: split
from budget import AFTER, BEFORE, MAIN, SIZES, WORK
from budget_check import paired_request

PENDING = CACHE / "probes/retry"
SCOPE = "34d773ee77ba0546b0ca5c8a831ec645ed3d4da8221de63dede8a9ebc630f64d"


def cohort():
    manifest = ledger.manifest(MAIN, campaign.BASE, archived=True)
    seal = read(WORK / "scope.json")
    require(seal["index_sha256"] == SCOPE)
    require(sha(encoded([vars(s) for s in manifest])) == seal["ordered"])
    require(sha(encoded(list(manifest.values()))) == seal["materials"])
    require(Counter(s.dataset for s in manifest) == SIZES and len(manifest) == 543)
    require(all(v == samples()[s] for s, v in manifest.items()))
    return manifest


def bind(sample, original):
    proof = paired_request(sample)
    base = grade_only(MAIN, sample)
    follow = detail(MAIN, sample, base)
    key = sample_key(sample)
    require(base["case"] == original["case"] == proof["case"])
    require(
        original["identity"] == proof["original"]
        and base["identity"] == proof["identity"]
    )
    require(follow["archive"] == proof["archive_sha256"] == base["archive"])
    require(original["unit"] == sample.dataset and original["label"] == "length")
    require(original["output"] == BEFORE and follow["last_limit"] == AFTER)
    require(follow["turns"] == original["turns"] == 1)
    require(follow["output"] == proof["output"] and follow["finish"] == proof["finish"])
    require(
        all(
            follow[k] == original[k]
            for k in ("model", "request_context", "params", "prompt_tokens", "input")
        )
    )
    return dict(
        follow, key=key, unit=sample.dataset, case=base["case"], sample=sample.index
    )


def collect(*, partial=False):
    lanes = by_lane(("genv1", "kd"))
    g = lanes["genv1"]
    manifest = cohort()
    pool = [
        s for s in manifest if not partial or (MAIN / s.path / "score.json").is_file()
    ]
    require(all((MAIN / s.path / "score.json").is_file() for s in pool))
    rows = {}
    for s in pool:
        k = sample_key(s)
        rows[k] = bind(s, g[k])
    for u in SIZES:
        keys = [k for k, r in rows.items() if r["unit"] == u]
        if not keys:
            continue
        path = PENDING / (u + ".json")
        cache = read(path) if path.exists() else {}
        remain = [k for k in keys if k not in cache]
        for i in range(0, len(remain), 15):
            batch = {
                k: {"trial": rows[k], "original": g[k], "kd": lanes["kd"][k]}
                for k in remain[i : i + 15]
            }
            result = process(
                "closure",
                json.dumps([HOST_ROOT, "retry", batch]).encode(),
                tokenize=u in MATH,
            )
            require(batch.keys() == result.keys())
            if u in MATH:
                math_score(result, workers=2, batch_size=18)
            for k, pair in result.items():
                fresh = pair["trial"]
                require(not fresh.pop("controls", {}))
                if u in MATH and rows[k]["score"] == 1:
                    require(fresh["replay"].get("official") == 1)
                cache[k] = fresh
            save(path, cache)
            print(now(), u, len(cache), flush=True)
        require(set(rows).issuperset(cache) and len(cache) == len(keys))
        for k in keys:
            require(
                cache[k]["archive"] == rows[k]["archive"]
                and cache[k]["original"] == g[k]["archive"]
            )
            rows[k]["readout"] = cache[k]
    if partial:
        print("not published", len(rows), flush=True)
        return
    verify(manifest, rows)
    retry_cases(rows, by_lane(("genv1", "kd", "genbio")))
    save(CACHE / "probes/retry.json", rows)


def retry_cases(rows, lanes):
    """On already selected examples, check distinct thought boxes and reuse both journal readers."""
    tags = {"23b592a9", "5fb05140", "c8225a49", "569a1c19", "93a55369", "be580973"}
    picked = {
        k: {**{l: m[k] for l, m in lanes.items()}, "trial": r}
        for k, r in rows.items()
        if r["unit"] == "arxivmath" and r["case"][:8] in tags
    }
    require(len(picked) == len(tags))
    native = process("trail", json.dumps([HOST_ROOT, picked]).encode(), tokenize=False)
    search = {k: {"kd": p["kd"], "trial": p["trial"]} for k, p in picked.items()}
    probes = process(
        "probes", json.dumps([HOST_ROOT, "arxivmath", search]).encode(), tokenize=False
    )
    graded = {k: {"trial": obs["trial"]} for k, obs in probes.items()}
    math_score(graded, workers=1, batch_size=20)
    report = {}
    for k, p in picked.items():
        short = p["trial"]["case"][:8]
        t = native[k]["trial"]
        require(t["reader"]["output_matches"] and t["archive"] == p["trial"]["archive"])
        box = graded[k]["trial"]
        require("controls" not in box)
        if short == "23b592a9":
            t["arithmetic"] = native[k]["genv1"]["facts"]["no_box"]["algebra"]["trial"]
        if short == "5fb05140":
            t["strategy"] = native[k]["genv1"]["facts"]["no_box"]["trial"]
        report[short] = {"verify": t, "boxes": box}
    save(CACHE / "probes/retry_cases.json", report)


def aggregate(rows, data):
    """Split nominal budget gains by the old KD result and by realized length."""
    left = data["kd"]
    counts = Counter()
    for r in rows:
        status = (
            "truncated"
            if r["finish"] == "length"
            else "empty"
            if r["label"] == "empty"
            else "correct"
            if r["score"] == 1
            else "other"
        )
        counts[status] += 1
    pairs = {
        "n": len(rows),
        "outcomes": counts,
        "output": sum(r["output"] for r in rows),
        "new_net": sum(r["score"] for r in rows),
        "above": sum(r["output"] > BEFORE for r in rows),
        "correct_above": sum(r["score"] == 1 and r["output"] > BEFORE for r in rows),
        "fits": sum(r["score"] == 1 and r["output"] <= BEFORE for r in rows),
        "also_kd": sum(left[r["key"]]["score"] == 1 and r["score"] == 1 for r in rows),
        "comparison_prefix": {
            "median": median(r["readout"]["prefix"] for r in rows) if rows else None,
            "identical_first_thought": sum(
                r["readout"]["prefix"] == r["readout"]["original_chars"] for r in rows
            ),
            "at_least_1024_chars": sum(r["readout"]["prefix"] >= 1024 for r in rows),
            "max": max((r["readout"]["prefix"] for r in rows), default=None),
        },
    }
    require(counts["correct"] == pairs["correct_above"] + pairs["fits"])
    require(all(r["output"] == AFTER for r in rows if r["finish"] == "length"))
    return pairs


def verify(manifest, rows):
    from budget import CHECKS

    verdicts = decisions.effective(MAIN, manifest)
    a = read(CHECKS / "audit.json")
    b = read(WORK / "comparison.json")
    require(len(verdicts) == len(rows) == a["rows"] == 543 and not a["discrepancies"])
    require(a["decisions"] == read(MAIN / "decisions.sha256"))
    require(a["baseline_sha256"] == sha((T20 / "comparison.json").read_bytes()))
    require(a["matched_requests_except_limit"] == 543)
    old = by_lane()
    require(
        set(rows)
        == {
            k
            for k, r in old["genv1"].items()
            if r["label"] == "length" and r["turns"] == 1
        }
    )
    require(
        len(
            {x["identity"]["session"] for x in rows.values()}
            | {r["identity"]["session"] for lane in old.values() for r in lane.values()}
        )
        == 10716 + 543
    )
    for s, v in verdicts.items():
        current = rows[sample_key(s)]
        require(
            v["archive_verified"]
            and v["replay_verified"]
            and current["archive"] == v["archive_sha256"]
        )
        require(
            v["identity"] == current["identity"]
            and v["score"] == current["score"] == v["recorded_score"]
        )

    def compare(items, ref):
        x = aggregate(items, old)
        o = x["outcomes"]
        require(
            o["correct"] == ref["correct"]
            and x["output"] == ref["output"]
            and x["new_net"] == ref["net"]
        )
        require(o["truncated"] == ref["length"] and o["empty"] == ref["empty"])
        require(
            x["correct_above"] == ref["correct_above_128k"]
            and x["fits"] == ref["correct_within_128k"]
        )
        require(x["also_kd"] == ref["kd_recovered"] and x["n"] == ref["n"])

    compare(list(rows.values()), b["all_selected"])
    for u in SIZES:
        compare([r for r in rows.values() if r["unit"] == u], b["recovery"][u])


def readout_table(items, old):
    from paired import probe

    anchors = probe("prefix_math")
    cues = probe("signaled")
    rows = [r for r in items if r["unit"] in MATH and old["kd"][r["key"]]["score"] == 1]

    def recount(group):
        result = {}
        for checkpoint in ("full", "at_128"):
            hits = []
            for r in group:
                t = r["readout"]
                if checkpoint == "at_128" and t["n"] <= BEFORE:
                    continue
                grades = [
                    v for k, v in t["replay"].items() if k.startswith(checkpoint + "/")
                ]
                hits.append(
                    (
                        len(grades),
                        int(1 in grades),
                        int(None in grades and 1 not in grades),
                        int(not grades),
                    )
                )
            result[checkpoint] = {
                "n": len(hits),
                "slots": sum(x[0] for x in hits),
                "hit": sum(x[1] for x in hits),
                "unresolved": sum(x[2] for x in hits),
                "no_candidate": sum(x[3] for x in hits),
            }
        return result

    def prior(r, lane):
        key = r["key"]
        grades = anchors[key][lane]["replay"]
        if any(v == 1 for k, v in grades.items() if k.startswith("full/")):
            return "full"
        all_grades = [*grades.values(), *cues[key][lane]["replay"].values()]
        if 1 in all_grades:
            return "other"
        return "pending" if None in all_grades else "none"

    def by_old_readout(pool, lane):
        result = {}
        for kind in ("full", "other", "pending", "none"):
            chosen = [r for r in pool if prior(r, lane) == kind]
            summary = aggregate(chosen, old)
            lengths = [old["kd"][r["key"]]["output"] for r in chosen]
            summary["median_kd"] = median(lengths) if lengths else None
            result[kind] = summary
        require(sum(c["n"] for c in result.values()) == len(pool))
        return result

    return {
        "prior": {lane: by_old_readout(rows, lane) for lane in ("genv1", "shifted")},
        "prior_both_correct": by_old_readout(
            [
                r
                for r in rows
                if r["unit"] == "arxivmath" and old["genbio"][r["key"]]["score"] == 1
            ],
            "genv1",
        ),
        "paired": recount(rows),
        "correct": recount([r for r in rows if r["score"]]),
        "length": recount([r for r in rows if r["finish"] == "length"]),
        "extended_correct": recount(
            [r for r in rows if r["score"] and r["output"] > BEFORE]
        ),
    }


def result():
    from budget import CHECKS
    from strata import metadata

    rows = read(CACHE / "probes/retry.json")
    old = by_lane()
    hle = metadata("hle_diamond")
    require(len(rows) == 543 and len(set(rows)) == len(rows))
    items = list(rows.values())
    binary = [r for r in items if r["unit"] != "aa"]
    math = [r for r in items if r["unit"] in MATH]
    math_hle = [
        r
        for r in items
        if r["unit"] == "hle_diamond" and hle[r["key"]]["category"] == "Math"
    ]
    hle_other = [
        r
        for r in items
        if r["unit"] == "hle_diamond" and hle[r["key"]]["category"] != "Math"
    ]
    official = read(WORK / "comparison.json")
    require(
        official["all_selected"]["n"] == 543
        and read(CHECKS / "audit.json")["rows"] == 543
    )
    require(sum(r["output"] for r in items) == official["all_selected"]["output"])
    groups = {u: [r for r in items if r["unit"] == u] for u in SIZES}
    groups.update(
        binary=binary,
        contest=math,
        math=math + math_hle,
        hle_math=math_hle,
        hle_other=hle_other,
    )
    slices = {
        key: {
            "all": aggregate(grp, old),
            "kd_pass": aggregate(
                [r for r in grp if old["kd"][r["key"]]["score"] == 1], old
            ),
        }
        for key, grp in groups.items()
    }
    return {
        "groups": slices,
        "replay": readout_table(math, old),
        "summary_sha256": sha((WORK / "comparison.json").read_bytes()),
        "audit_sha256": sha((CHECKS / "audit.json").read_bytes()),
        "decision_digest": read(MAIN / "decisions.sha256"),
    }


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--partial",
        action="store_true",
        help="Cache scored archives only, without publishing.",
    )
    collect(partial=p.parse_args().partial)
