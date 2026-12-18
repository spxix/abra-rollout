"""Summaries specific to an evaluation protocol. Only diagnoses with attributable evidence are cross-tabulated."""

import argparse
from collections import Counter
from statistics import mean

from contrast import contrasts
from evidence import CACHE, HERE, LANES, ORDER, by_lane, read, require, save
from mixture import rows as train_rows
from paired import MATH, delivered, feature, med, paired_p, probe, split
from strata import metadata


def present(a, field):
    return sum(bool(x.get(field)) for x in a)


def rate(a, b):
    return round(a / b, 6) if b else None


def per_key_fields(group, fields):
    return {k: present(group, k) for k in fields.split()}


def med_fields(group, fields):
    return dict(
        n=len(group), **{k: med(e.get(k) for e in group) for k in fields.split()}
    )


def readout(x):
    result = Counter()
    for e in x:
        for k, s in e["replay"].items():
            if k.startswith("candidate_"):
                k = "box_all"
            result[k + "_graded"] += int(s is not None)
            result[k + "_error"] += int(s is None)
            result[k + "_pass"] += int(s == 1)
    return result


def checkpoint_results(group):
    """Time-local diagnosis using the same seven rules. A missing window is never a miss."""
    from closure import CHECKPOINTS, TRIMS

    fixed = [str(n) for n in CHECKPOINTS]
    trimmed = [f"trim{n}" for n in TRIMS]
    by_time = {}
    for tag in [*fixed, *trimmed, "full"]:
        obs = [
            [v for name, v in rec["replay"].items() if name.startswith(tag + "/")]
            for rec in group
            if tag in rec["windows"]
        ]
        by_time[tag] = {
            "available": len(obs),
            "any_candidate": sum(bool(xs) for xs in obs),
            "hit": sum(any(xs) for xs in obs),
            "error_cases": sum(None in xs for xs in obs),
            "unresolved": sum(None in xs and not any(xs) for xs in obs),
            "candidates": sum(len(xs) for xs in obs),
        }
    result = {"n": len(group), "by_time": by_time}
    simple_rules = {"cue_last", "frac_last", "equality_last", "box_nonempty_last"}
    simple = [
        [
            value
            for name, value in rec["replay"].items()
            if name.split("/")[1] in simple_rules
        ]
        for rec in group
    ]
    result["four_rules_all_windows"] = {
        "hit": sum(any(values) for values in simple),
        "candidates": sum(len(values) for values in simple),
        "errors": sum(values.count(None) for values in simple),
    }
    for kind, tags in (("fixed", fixed), ("with_trims", fixed + trimmed)):
        totals = Counter()
        for rec in group:
            seen = {
                name.split("/", 1)[0] for name, s in rec["replay"].items() if s == 1
            }
            available = [t for t in tags if t in rec["windows"]]
            early = seen.intersection(available)
            hit = bool(early) or "full" in seen
            failed = sum(
                v is None
                for name, v in rec["replay"].items()
                if name.split("/", 1)[0] in tags or name.startswith("full/")
            )
            totals.update(
                has_prior=int(bool(available)),
                prior_hit=int(bool(early)),
                extra_over_full=int(bool(early) and "full" not in seen),
                multiple_times=int(len(early) >= 2),
                any_including_full=int(hit),
                candidates=sum(
                    y["n"]
                    for name, y in rec["windows"].items()
                    if name in tags or name == "full"
                ),
                errors=failed,
                error_cases=int(failed > 0),
                errors_without_hit=int(failed > 0 and not hit),
            )
        require(
            totals["any_including_full"]
            == totals["extra_over_full"] + by_time["full"]["hit"]
        )
        result[kind] = totals
    return result


def prefix_replay(earlier, lost, passed, incorrect):
    from closure import CHECKPOINTS, TRIMS

    rec = probe("prefix_math")
    require(
        set(rec) == set(earlier)
        and set(lost) == {k for k, v in rec.items() if "shifted" in v}
    )
    for k in earlier:
        for l in LANES[:2]:
            keep = {
                kind.removeprefix("full/"): v
                for kind, v in rec[k][l]["replay"].items()
                if kind.startswith("full/")
            }
            require(keep == earlier[k][l]["replay"])

    def group(keys, lanes):
        return {l: checkpoint_results([rec[k][l] for k in keys]) for l in lanes}

    paired = {}
    for tag in [str(c) for c in CHECKPOINTS] + [f"trim{c}" for c in TRIMS]:
        pool = [k for k in lost if all(tag in rec[k][l]["windows"] for l in LANES[:2])]
        paired[tag] = {
            l: checkpoint_results([rec[k][l] for k in pool])["by_time"][tag]
            for l in LANES[:2]
        }
    return {
        "loss_length": group(lost, ("genv1", "kd", "shifted")),
        "genv1_pass": group(passed, ("genv1",)),
        "genv1_wrong_stop": group(incorrect, ("genv1",)),
        "joint_windows": paired,
        "rechecked_full": len(earlier) * 2,
    }


def at_signals(rec, history=None, *, direct):
    """Keep coverage, ordering, overlap with fixed-window readouts and grader errors separate."""
    trials = sorted(
        (v["offset"], key)
        for key, v in rec["at"].items()
        if not direct or v["channel"] == "direct"
    )
    grades = [rec["replay"][key] for _, key in trials]
    earlier = [] if history is None else list(history["replay"].values())
    accepted = [pos for pos, key in trials if rec["replay"][key] == 1]
    wrong = [pos for pos, key in trials if rec["replay"][key] == 0]
    return {
        "n": 1,
        "slots": len(grades),
        "available": int(bool(grades)),
        "errors": grades.count(None),
        "error_cases": int(None in grades),
        "unresolved": int(not accepted and None in grades),
        "hit": int(bool(accepted)),
        "last_tenth": int(any(pos * 10 >= rec["chars"] * 9 for pos in accepted)),
        "later_failed_candidate": int(
            bool(accepted and wrong and max(wrong) > min(accepted))
        ),
        "extra_over_history": int(bool(accepted) and not any(earlier)),
        "with_history": int(bool(accepted) or any(earlier)),
        "unresolved_with_history": int(
            not accepted and not any(earlier) and (None in grades or None in earlier)
        ),
    }


def candidate_replay(d, lost, passed):
    book = probe("signaled")
    history = probe("prefix_math")
    require(set(book) == set(lost + passed))
    require(all(("shifted" in book[k]) == (k in lost) for k in book))

    def group(keys, lanes):
        result = {}
        for l in lanes:
            result[l] = {}
            for name in ("direct", "all"):
                totals = Counter()
                for k in keys:
                    rec = book[k][l]
                    require(rec["at"].keys() == rec["replay"].keys())
                    totals.update(
                        at_signals(rec, history[k].get(l), direct=name == "direct")
                    )
                require(
                    totals["hit"] + totals["unresolved"]
                    <= totals["available"]
                    <= len(keys)
                )
                if l == "genbio":
                    for key in (
                        "extra_over_history",
                        "with_history",
                        "unresolved_with_history",
                    ):
                        del totals[key]
                result[l][name] = totals
        return result

    return {
        "loss_length": group(lost, ("genv1", "kd", "genbio", "shifted")),
        "genv1_pass": group(passed, LANES[:3]),
        "loss_genbio_correct": group(
            [k for k in lost if d["genbio"][k]["score"]], LANES[:3]
        ),
    }


def earlier_candidates(d, lost, passed):
    """A second check on candidate selection, without asserting symbolic equivalence."""
    from math import fsum

    book = probe("anchors")
    require(set(book) == set(lost + passed))

    def count(keys, lane, method):
        results = [book[k][lane][method] for k in keys]
        return {
            "n": len(results),
            "distinct_median": med(z["values"] for z in results),
            "hit": present(results, "hit"),
            "last_tenth": present(results, "last_tenth"),
            "null_comparisons": sum(z["null_n"] for z in results),
            "null_hits": sum(z["null_hits"] for z in results),
            "expected_unrelated": round(
                fsum(z["null_hits"] / z["null_n"] for z in results), 4
            ),
            "hit_or_rhs": present(results, "accept_rhs"),
            "unrelated_or_rhs": round(
                fsum(z["null_with_rhs"] / z["null_n"] for z in results), 4
            ),
        }

    def compare(keys):
        return {
            l: {method: count(keys, l, method) for method in ("any", "signaled")}
            for l in LANES[:3]
        }

    partial = [
        book[k]["genv1"]["partial"] for k in lost if "partial" in book[k]["genv1"]
    ]
    require(len(partial) == 2)
    return {
        "loss_length": compare(lost),
        "genv1_pass": compare(passed),
        "loss_genbio_correct": compare([k for k in lost if d["genbio"][k]["score"]]),
        "visible_partial": checkpoint_results(partial),
    }


def math(d, keys):
    c = probe("closure_math")
    boxes = {k: z for unit in MATH for k, z in probe(unit).items()}
    require(set(keys) == set(boxes) == set(c))

    def summary(ids, l):
        z = [d[l][k] for k in ids]
        f = [feature(r, l) for r in z]
        signals_ = [feature(r, l, "signals") for r in z]
        spans = [x["thought"] for x in f]
        selected = [x["milestones"] for x in signals_ if x["milestones"]["markers"]]
        same_tokens = [x for x in spans if x["tokens"] >= 4096]
        result = {
            "n": len(ids),
            "passed": sum(r["score"] for r in z),
            "cut": sum(r["label"] == "length" for r in z),
            "no_answer": sum(not x["final_chars"] for x in f),
            "visible_box": sum(bool(x["outcome"]["visible_boxes"]) for x in f),
            "visible_total": sum(x["visible_tokens"] for x in f),
            "median_visible": med(x["visible_tokens"] for x in f),
            "visible_zero": sum(x["visible_tokens"] == 0 for x in f),
            "visible_longer_than_kd": sum(
                x["visible_tokens"] > feature(d["kd"][k], "kd")["visible_tokens"]
                for k, x in zip(ids, f, strict=True)
            ),
            "answer_markers": len(selected),
            "resume_check": present(selected, "check_after"),
            "full_support": sum(r["last_out"] == r["last_limit"] for r in z),
            "first_4096": med_fields(
                [x["early"] for x in same_tokens],
                "latex wait exclamation question budget",
            ),
            "repeated_24gram_share": med(
                [a["repeat"][0] / max(1, a["repeat"][1]) for a in spans]
            ),
            "dollars": med([a["dollar_delta"] for a in spans]),
            "total_tokens": med([r["output"] for r in z]),
        }
        if l == "genbio":
            return result
        probes = [boxes[k][l] for k in ids]
        exp = [c[k][l] for k in ids]
        certain = [a for a in probes if a["distinctive"]]
        return result | {
            "original_box_replay": readout(probes),
            "has_complete_box": present(probes, "positions"),
            "any_correct_box": sum(
                any(k.startswith("candidate_") and v for k, v in x["replay"].items())
                for x in probes
            ),
            "nonempty_box": present(exp, "n_nonempty"),
            "same_readout": readout(exp),
            "distinctive": len(certain),
            "text_hit": present(certain, "match"),
            "other_hits": sum(x["null_matches"] for x in certain),
            "other_pairs": sum(x["null_n"] for x in certain),
            "oracle_union": sum(
                any(
                    e["replay"].get(name)
                    for name in (
                        "cue_last",
                        "frac_last",
                        "equality_last",
                        "box_nonempty_last",
                    )
                )
                for e in exp
            ),
            "all_rule_union": sum(any(e["replay"].values()) for e in exp),
            "all_rule_union_no_box": sum(
                any(e["replay"].values()) and not p["positions"]
                for e, p in zip(exp, probes, strict=True)
            ),
            "any_formula_error": sum(
                any(score is None for score in e["replay"].values()) for e in exp
            ),
            "fraction_target": present(exp, "fractional"),
            "fraction_seen": present(exp, "fraction_hits"),
        }

    def evaluate(ids):
        return {l: summary(ids, l) for l in LANES[:3]}

    limited = [
        k for k in keys if d["kd"][k]["score"] and d["genv1"][k]["label"] == "length"
    ]
    controls = [k for k in keys if d["genv1"][k]["score"]]
    incorrect = [
        k for k in keys if delivered(d["genv1"][k]) and d["genv1"][k]["score"] == 0
    ]
    no_final = [
        k
        for k in keys
        if d["genv1"][k]["term"] == "stop" and not d["genv1"][k]["ready"]
    ]
    require(
        len(controls)
        + len(incorrect)
        + len(no_final)
        + sum(d["genv1"][k]["term"] == "length" for k in keys)
        == len(keys)
    )
    return {
        "prefixes": prefix_replay(c, limited, controls, incorrect),
        "anchors": earlier_candidates(d, limited, controls),
        "at_signals": candidate_replay(d, limited, controls),
        "all": evaluate(keys),
        "loss_length": evaluate(limited),
        "genv1_pass": evaluate(controls),
        "genv1_wrong_stop": evaluate(incorrect),
        "genv1_empty_stop": evaluate(no_final),
        "consensus": evaluate(
            [k for k in keys if all(d[l][k]["score"] == 1 for l in LANES[1:])]
        ),
    }


def read_summary(seq):
    rows = [s["reading"] for s in seq]

    def total(items):
        merged = Counter()
        for r in items:
            merged.update(r)
        return merged

    kind = total(r["by_kind"] for r in rows)
    facts = total(r["counts"] for r in rows)
    require(sum(kind.values()) == facts["read"])
    blocks = total(r["new_argument_blocks"] for r in rows)
    require(
        blocks["windows"] == sum(blocks[k] for k in ("retained", "dropped", "novel"))
    )
    out = {
        "n": len(rows),
        "categories": kind,
        "events": facts,
        "blocks": blocks,
        "lines": {
            k: total(r["new_argument_lines"][k] for r in rows)
            for k in ("16", "24", "40")
        },
        "topics_with_exact_repeat": sum(
            r["by_kind"].get("same_text", 0) > 0 for r in rows
        ),
        "prior_block_fraction_median": med(
            1 - b["novel"] / b["windows"]
            for r in rows
            if (b := r["new_argument_blocks"]).get("windows")
        ),
        "near_first_compaction": {},
    }
    for width in ("3", "5", "10"):
        events = [r["first_cut"][width] for r in rows if width in r["first_cut"]]
        if not events:
            continue
        groups = [total(y[i] for y in events) for i in range(3)]
        need_n = len(events) * int(width)
        require(
            all(0 <= z["half"] <= z["any"] <= z["eligible"] <= need_n for z in groups)
        )
        item = {
            "sessions": len(events),
            "read_calls_per_period": need_n,
            "periods": groups,
        }
        for key in ("any", "half"):
            delta = [event[2][key] - event[1][key] for event in events]
            item[key] = {
                "more": sum(a > 0 for a in delta),
                "fewer": sum(a < 0 for a in delta),
                "equal": delta.count(0),
                "sign_p": paired_p([(a > 0) - (a < 0) for a in delta]),
            }
        complete = [r for r in events if all(t["eligible"] == int(width) for t in r)]
        item["all_eligible"] = {
            "sessions": len(complete),
            "half": [sum(z[i]["half"] for z in complete) for i in range(3)],
        }
        out["near_first_compaction"][width] = item
    return out


def follow_up(d, keys, actions):
    """Compare the number of subsequent actions at matched milestones, never count parallel calls as replies."""
    examples = list(probe("teacher_swe").values())
    require(len(examples) == 344 and sum(r["n"] for r in examples) == 20690)
    require(
        all(
            actions[k][l]["follow"]["n"] == d[l][k]["calls"]
            for k in keys
            for l in LANES[:3]
        )
    )
    pools = {
        "all": keys,
        "both_pass": [
            k for k in keys if d["genv1"][k]["score"] and d["kd"][k]["score"]
        ],
        "test_loss": [
            k
            for k in keys
            if d["genv1"][k]["label"] == "tests_failed" and d["kd"][k]["score"]
        ],
    }

    def one(stage):
        base = [e[stage] for e in examples if e[stage]]
        upper = max(x["calls"] for x in base)

        def calc(rows):
            return {
                "n": len(rows),
                "median": med_fields(rows, "calls turns without_read writes tests"),
                "over_teacher_max": sum(r["calls"] > upper for r in rows),
                "no_read_over_teacher_max": sum(
                    r["without_read"] > upper for r in rows
                ),
                "write_again": present(rows, "writes"),
                "failure_after": present(rows, "another_failure"),
            }

        active = {
            l: {
                k: actions[k][l]["follow"][stage]
                for k in keys
                if actions[k][l]["follow"][stage]
            }
            for l in LANES[:3]
        }
        out = {"teacher_max": upper, "teacher": calc(base)}
        for l, s in active.items():
            out[l] = calc(list(s.values()))
            out[l + "_pass"] = calc([v for k, v in s.items() if d[l][k]["score"]])
        out["genv1_test_loss"] = calc(
            [active["genv1"][k] for k in pools["test_loss"] if k in active["genv1"]]
        )
        for name, ks in pools.items():
            pairs = [
                (active["genv1"][k], active["kd"][k])
                for k in ks
                if k in active["genv1"] and k in active["kd"]
            ]
            out["paired_" + name] = {
                "n": len(pairs),
                "genv1": calc([g for g, _ in pairs]),
                "kd": calc([q for _, q in pairs]),
                "more": sum(g["calls"] > q["calls"] for g, q in pairs),
                "no_read_more": sum(g["without_read"] > q["calls"] for g, q in pairs),
            }
        return out

    out = {s: one(s) for s in ("first_change", "local_pass", "same_command_recovery")}

    def toggles(seq):
        return {
            "n": len(seq),
            "matched": present(seq, "pytest_switches"),
            "test_path_only": present(seq, "pytest_test_path_only"),
        }

    units = {
        "teacher": examples,
        "genv1_test_loss": [actions[k]["genv1"]["follow"] for k in pools["test_loss"]],
    }
    for l in LANES[:3]:
        units[l] = [actions[k][l]["follow"] for k in keys]
        units[l + "_pass"] = [actions[k][l]["follow"] for k in keys if d[l][k]["score"]]
    out["pytest"] = {name: toggles(z) for name, z in units.items()}
    out["reads"] = {name: read_summary(z) for name, z in units.items()}
    return out


def swe(d, keys):
    test = probe("deepswe")
    acts = probe("deepswe_actions")

    def summary(ids, l):
        z = [d[l][k] for k in ids]
        a = [acts[k][l] for k in ids]
        t = [feature(v, l) for v in z]
        s = [feature(v, l, "signals") for v in z]
        down = [r["patch"] for r in z if r["label"] == "tests_failed"]
        # Avoid treating an unverified diagnostic patch or an empty diff as a submitted attempt.
        real = [r for r in z if r["patch"].get("patch_bytes")]
        q = [v for v in a if v["compactions"]]
        miss = [r for r in z if r["label"] == "empty_patch"]
        st = [probe("stops")[r["identity"]["session"]] for r in miss]
        p_fail = [
            r["patch"]
            for r in z
            if r["label"] == "tests_failed"
            and r["patch"]["p2p"][0] != r["patch"]["p2p"][1]
        ]
        test_details = [test[r["key"]][l] for r in real]
        return {
            "n": len(ids),
            "passed": sum(v["score"] for v in z),
            "failure_labels": Counter(v["label"] for v in z if not v["score"]),
            "attempts": present(a, "commit_attempts"),
            "first_commit_final": sum(v["calls_to_end"] == 0 for v in a),
            "commits_visible": present([r["user"] for r in s], "branch_commit"),
            "time_limit_200": sum(
                r["label"] == "timeout" and set(r["http"]) == {"200"} for r in z
            ),
            "solve_timeout_all_ms": sorted(
                v["elapsed_ms"] for v in z if v["label"] == "timeout"
            ),
            "shortened": sum(
                v["label"] == "length" and v["last_limit"] < v["first_limit"] for v in z
            ),
            "explicit_edit": sum(x["actions"]["tags"].get("edit", 0) > 0 for x in t),
            "explicit_read": sum(x["actions"]["tags"].get("read", 0) > 0 for x in t),
            "median": med_fields(z, "output calls turns errors"),
            "first_edit": med(x["first_edit"] for x in a),
            "flags": per_key_fields(
                a,
                "test_signals failure_signals post_edit_test post_edit_clean edit_mismatches test_edit_after_failure",
            ),
            "compression": {
                "any": len(q),
                "total": sum(len(r["summaries"]) for r in q),
                "summary_no_hint": sum(not s[1] for r in q for s in r["summaries"]),
                "first_missing": sum(not r["summaries"][0][1] for r in q),
                "last_missing": sum(not r["summaries"][-1][1] for r in q),
                "lost_on_update": sum(
                    i[1] and not j[1]
                    for r in q
                    for i, j in zip(r["summaries"], r["summaries"][1:])
                ),
                "recovered_on_update": sum(
                    not i[1] and j[1]
                    for r in q
                    for i, j in zip(r["summaries"], r["summaries"][1:])
                ),
                "no_hint": sum(not v["contexts"][-1] for v in q),
                "no_hint_or_retained": present(q, "absent"),
                "empty_no_hint": sum(acts[r["key"]][l]["absent"] for r in miss),
                "compressed_empty": sum(
                    bool(acts[r["key"]][l]["compactions"]) for r in miss
                ),
            },
            "intermediate_changes": per_key_fields(
                [x["test_changes"] for x in s],
                "attempts insert removed_check replaced_check write_test test_def unparsed",
            ),
            "removed_check_without_replacement": sum(
                x["test_changes"].get("removed_check", 0)
                > x["test_changes"].get("replaced_check", 0)
                for x in s
            ),
            "patch": {
                "nonempty": len(real),
                "files": med(v["patch"]["files"] for v in real),
                "adds": med(v["patch"]["adds"] for v in real),
                "testfiles": sum(
                    v["patch"].get("test_files", 0) > 0 for v in test_details
                ),
                "removed_check": sum(
                    v["patch"].get("test_removed_check", 0) > 0 for v in test_details
                ),
            },
            "tests_failed": {
                "n": len(down),
                "failed_new": sum(v["f2p"][0] < v["f2p"][1] for v in down),
                "existing_failed": len(p_fail),
                "new_only": Counter(
                    min(3, v["f2p"][1] - v["f2p"][0])
                    for v in down
                    if v["p2p"][0] == v["p2p"][1]
                ),
                "changes": sum(
                    test[r["key"]][l]["patch"].get("test_removed_check", 0) > 0
                    for r in z
                    if r["label"] == "tests_failed"
                ),
                "build_failure": sum(
                    test[r["key"]][l].get("build_failure", False)
                    for r in z
                    if r["label"] == "tests_failed"
                ),
            },
            "empty_patch": {
                "n": len(miss),
                "uncommitted": sum(
                    bool(r["patch"].get("worktree_bytes")) for r in miss
                ),
                "zero_commits": sum(
                    not acts[r["key"]][l]["commit_attempts"] for r in miss
                ),
                "hint_in_thought": sum(
                    bool(acts[r["key"]][l]["mentions"]) for r in miss
                ),
                "only_thought": present(st, "only"),
                "missing_open": sum(
                    x["tags"]["end"] and not x["tags"]["call"] for x in st
                ),
                "not_full": sum(x["reported"] < x["max_tokens"] for x in st),
                "wire_verified": present(st, "channel_match"),
                "normal_visible": present(st, "visible"),
            },
        }

    ks, loss, gain = split(keys, d)
    return {
        "after_turn": follow_up(d, keys, acts),
        "all": {l: summary(keys, l) for l in LANES[:3]},
        "genv1_loss": summary(loss, "genv1"),
        "genv1_test_loss": summary(
            [k for k in loss if d["genv1"][k]["label"] == "tests_failed"], "genv1"
        ),
        "kd_loss": summary(gain, "kd"),
        "common_pass": {
            l: summary(
                [k for k in ks if d["genv1"][k]["score"] == d["kd"][k]["score"] == 1], l
            )
            for l in LANES[:2]
        },
        "solo": {
            label: summary(
                [k for k in keys if d["genv1"][k]["label"] == label], "genv1"
            )
            for label in ("tests_failed", "correct")
        },
    }


def company(d, keys):
    office = probe("office")
    more = probe("closure_office")

    def visit(ids, l):
        profiles = [office[k][l] for k in ids]
        adds = [more[k][l] for k in ids]
        return {
            "n": len(ids),
            "n_numeric_target": present(profiles, "target"),
            "long_number": present(profiles, "long_num"),
            "shape": Counter(r["format"] for r in profiles),
            "errors": sum((Counter(r["errors"]) for r in profiles), Counter()),
            "last_xml": readout(profiles),
            "with_any_match": present(adds, "hits"),
            "short_scalar": present(adds, "scalars"),
            "winner_in_singleton": sum(any(o[-1] for o in r["hits"]) for r in adds),
            "recovered": readout(adds),
            "any_scale": sum(
                any(s for k, s in x["replay"].items() if k != "short_scalar")
                for x in adds
            ),
            "matches_in_thought": present(profiles, "hit_think"),
            "same_in_reply": present(profiles, "hit_prose"),
        }

    _, loss, gain = split(keys, d)
    return {
        "genv1_loss": visit(loss, "genv1"),
        "kd_loss": visit(gain, "kd"),
        "genv1_win": visit([k for k in keys if d["genv1"][k]["score"]], "genv1"),
    }


def automate(d, keys):
    logs = probe("automation")
    acts = probe("automation_actions")

    def visit(ids, l):
        a = [acts[k][l] for k in ids]
        z = [logs[k][l] for k in ids]
        return {
            "n": len(ids),
            "partial": round(mean(x["partial"] for x in z), 6),
            "guard_failure": present(z, "broken_guards"),
            "guards": sum(x["broken_guards"] for x in z),
            "missing": Counter(item for x in z for item in x["failed"]),
            "one_miss": sum(len(x["failed"]) == 1 for x in z),
            "non_get": med(len(x["non_get"]) for x in a),
            "get": med(x["get"] for x in a),
            "errors": med(len(x["errors"]) for x in a),
        }

    _, loss, gain = split(keys, d)
    return {
        "lanes": {l: visit(keys, l) for l in LANES[:3]},
        "genv1_loss": visit(loss, "genv1"),
        "kd_loss": visit(gain, "kd"),
    }


def browse(d, keys):
    a = probe("browsecomp")

    def visit(ids, l):
        t = [a[k][l]["tracking"] for k in ids if "tracking" in a[k][l]]
        z = [a[k][l] for k in ids if a[k][l]["replayed"]]
        return {
            "n": len(ids),
            "eligible": len(t),
            "tracked": per_key_fields(
                t, "in_input tools post_tool thought queries final summaries"
            ),
            "negative_tools": sum(x["null_tools"] for x in t),
            "negative_thought": sum(x["null_thought"] for x in t),
            "negative_n": sum(x["null_n"] for x in t),
            "confidence_n": len(z),
            "below_20": sum(x["confidence"] < 20 for x in z),
            "at_least_90": sum(x["confidence"] >= 90 for x in z),
        }

    _, loss, gain = split(keys, d)
    return {
        "genv1_loss": visit(loss, "genv1"),
        "kd_loss": visit(gain, "kd"),
        "complete": {
            l: {
                label: visit([k for k in keys if d[l][k]["label"] == label], l)
                for label in ("correct", "incorrect")
            }
            for l in LANES[:2]
        },
    }


def split_conditions(d, ids, seq=("genv1", "kd")):
    g, b = d["genv1"], d["kd"]
    _, loss, gain = split(ids, d)
    pair = [
        k
        for k in ids
        if all(
            x[k]["label"] not in ("length", "empty", "timeout") and x[k]["ready"]
            for x in (g, b)
        )
    ]
    return {
        "n": len(ids),
        "scores": {l: sum(d[l][k]["score"] for k in ids) for l in seq},
        "length": {l: sum(d[l][k]["label"] == "length" for k in ids) for l in seq},
        "loss": len(loss),
        "gain": len(gain),
        "loss_labels": Counter(g[k]["label"] for k in loss),
        "gain_labels": Counter(b[k]["label"] for k in gain),
        "normal": {
            "n": len(pair),
            "scores": {l: sum(d[l][k]["score"] for k in pair) for l in seq},
        },
    }


def stratify(d, keys, u):
    meta = metadata(u)
    out = {}
    for field in next(iter(meta.values())):
        if field == "cluster":
            continue
        if field == "subject":
            cells = Counter()
            for v in sorted({x[field] for x in meta.values()}):
                group = [k for k in keys if meta[k][field] == v]
                require(len(group) == 10)
                cells[
                    sum(d["genv1"][k]["score"] - d["kd"][k]["score"] for k in group)
                ] += 1
            out[field + "_difference_histogram"] = cells
        else:
            out[field] = {
                v: split_conditions(d, [k for k in keys if meta[k][field] == v])
                for v in sorted({p[field] for p in meta.values()})
            }
    if u == "aa_lcr":
        delta = Counter()
        for k in keys:
            delta[meta[k]["cluster"]] += d["genv1"][k]["score"] - d["kd"][k]["score"]
        out["document_cluster_difference_histogram"] = Counter(delta.values())
        out["cluster_p"] = paired_p(list(delta.values()))
    return out


def decisions(d, keys, u):
    logs = probe(u + "_answers")
    raw = probe(u)

    def tally(ids, l):
        x = [logs[k][l]["decision"] for k in ids]
        if u == "mmmu_pro":
            return {
                "n": len(ids),
                "fields": per_key_fields(
                    x,
                    "field_letter field_disagrees proposed first_correct last_correct ever_correct switches",
                ),
                "replay": per_key_fields(
                    [raw[k][l] for k in ids],
                    "no_extraction selected_matches last_explicit_correct explicit",
                ),
                "switched_from_right": sum(
                    k["first_correct"] and not k["last_correct"] for k in x
                ),
                "switched_to_right": sum(
                    k["last_correct"] and not k["first_correct"] for k in x
                ),
            }
        return {
            "n": len(ids),
            "fields": per_key_fields(
                x,
                "parsed judge_disagrees judge_vs_field field_letter field_disagrees proposed first_correct last_correct ever_correct switches",
            ),
        }

    common, loss, gain = split(keys, d)
    result = {}
    for l in LANES[:2]:
        groups = {
            "recorded": [
                k for k in common if d[l][k]["label"] not in ("length", "empty")
            ],
            "own_loss": [
                k
                for k in (loss if l == "genv1" else gain)
                if d[l][k]["label"] not in ("length", "empty")
            ],
            "cut": [k for k in common if d[l][k]["label"] == "length"],
        }
        result[l] = {
            name: tally([k for k in ids if "decision" in logs[k][l]], l)
            for name, ids in groups.items()
        }
    return result


def choices_in_common(d, keys, u):
    """Compare the first *recorded stance* with the actual grade on the same fixed subset."""
    data = probe(u + "_answers")
    entries = [
        k
        for k in keys
        if all(delivered(d[l][k]) and "decision" in data[k][l] for l in LANES[:2])
    ]
    active = [
        k for k in entries if all(data[k][l]["decision"]["proposed"] for l in LANES[:2])
    ]
    out = {"common": len(entries), "both_marked": len(active)}
    for l in LANES[:2]:
        pairs = [(data[k][l]["decision"], d[l][k]["score"]) for k in active]
        out[l] = {
            "first": sum(r["first_correct"] for r, _ in pairs),
            "final": sum(v for _, v in pairs),
            "first_fraction": med(r["timeline"][0][0] for r, _ in pairs),
            "changed_to_wrong": sum(r["first_correct"] and not v for r, v in pairs),
            "changed_to_correct": sum(
                not r["first_correct"] and bool(v) for r, v in pairs
            ),
            "others_correct": sum(d[l][k]["score"] for k in entries if k not in active),
        }
    loss = [k for k in active if d["kd"][k]["score"] > d["genv1"][k]["score"]]
    out["loss"] = len(loss)
    out["loss_split_first"] = sum(
        data[k]["kd"]["decision"]["first_correct"]
        and not data[k]["genv1"]["decision"]["first_correct"]
        for k in loss
    )
    return out


def abstention(d, keys):
    logs = probe("aa_answers")

    def summarize(ids, l):
        views = [logs[k][l] for k in ids]
        candidates = [
            v["other_answer_in_thought"] for v in views if v["other_answer_in_thought"]
        ]
        peers = [[d[j][k]["label"] for j in ("kd", "genbio", "suwen")] for k in ids]
        return {
            "n": len(ids),
            "points": sum(d[l][k]["score"] for k in ids),
            "delta": sum(d["genv1"][k]["score"] - d["kd"][k]["score"] for k in ids),
            "med_tokens": med(d[l][k]["output"] for k in ids),
            "kd_median_same_set": med(d["kd"][k]["output"] for k in ids),
            "genv1_longer": sum(
                d["genv1"][k]["output"] > d["kd"][k]["output"] for k in ids
            ),
            "extra_tokens": sum(
                d["genv1"][k]["output"] - d["kd"][k]["output"] for k in ids
            ),
            "not_known": sum(
                feature(d[l][k], l, "signals")["final"]["not_known"] for k in ids
            ),
            "comparable": len(candidates),
            "appears_in_thought": present(candidates, "seen"),
            "other_three_pass": sum(set(x) == {"A"} for x in peers),
            "other_three_wrong": sum(set(x) == {"B"} for x in peers),
        }

    def switch(k):
        left, right = d["genv1"][k], d["kd"][k]
        if left["label"] == "D":
            return "genv1_abstention"
        if right["label"] == "D":
            return "kd_abstention"
        if left["label"] in ("A", "B") and right["label"] in ("A", "B"):
            return "both_decisive"
        return "remaining"

    changed = [k for k in keys if d["genv1"][k]["score"] != d["kd"][k]["score"]]
    by_type = {
        name: summarize([k for k in changed if switch(k) == name], "genv1")
        for name in ("genv1_abstention", "kd_abstention", "both_decisive", "remaining")
    }
    return {
        "changing": by_type,
        "same_outcome": {
            label: summarize(
                [
                    k
                    for k in keys
                    if d["genv1"][k]["label"] == d["kd"][k]["label"] == label
                ],
                "genv1",
            )
            for label in ("A", "B", "D")
        },
        "labels": {
            l: {
                name: summarize([k for k in keys if d[l][k]["label"] == name], l)
                for name in ("A", "B", "C", "D", "length", "empty")
            }
            for l in LANES[:2]
        },
        "transitions": {
            a + " to " + b: summarize(
                [
                    k
                    for k in changed
                    if (d["kd"][k]["label"], d["genv1"][k]["label"]) == (a, b)
                ],
                "genv1",
            )
            for a, b in sorted(
                {(d["kd"][k]["label"], d["genv1"][k]["label"]) for k in changed}
            )
        },
    }


def calibration(d, u, keys):
    logs = probe(u)
    normal = [k for k in keys if all(logs[k][l]["replayed"] for l in LANES[:2])]

    def tally(ids, l):
        a = [(logs[k][l]["confidence"], d[l][k]["score"]) for k in ids]
        compare = [
            (feature(d[l][k], l, "signals")["final"]["conf"], logs[k][l]["confidence"])
            for k in ids
        ]
        return {
            "n": len(a),
            "at_least_90": sum(c >= 90 for c, v in a),
            "wrong_at_least_90": sum(c >= 90 and not v for c, v in a),
            "claim_median": med(c for c, v in a),
            "mean_confidence": rate(sum(c for c, v in a), len(a)),
            "correct": sum(v for c, v in a),
            "text_parsed": sum(c is not None for c, k in compare),
            "text_equal": sum(c == k for c, k in compare),
            "wrong_literal_90": sum(
                c is not None and c >= 90 and not v
                for (c, z), (w, v) in zip(compare, a, strict=True)
            ),
            "brier": rate(sum((c / 100 - v) ** 2 for c, v in a), len(a)),
        }

    out = {}
    for l in LANES[:2]:
        ids = [k for k in keys if logs[k][l]["replayed"]]
        both_text = [
            k
            for k in normal
            if all(
                feature(d[j][k], j, "signals")["final"]["conf"] is not None
                for j in LANES[:2]
            )
        ]

        def direct(k, l=l):
            return feature(d[l][k], l, "signals")["final"]["conf"]

        high = [k for k in both_text if direct(k) >= 90]
        misses = [k for k in both_text if all(d[j][k]["score"] == 0 for j in LANES[:2])]
        out[l] = {
            "recorded": tally(ids, l),
            "paired": tally(normal, l),
            "claims": {
                "n": len(both_text),
                "high": len(high),
                "correct_high": sum(d[l][k]["score"] for k in high),
                "actual": sum(d[l][k]["score"] for k in both_text),
                "median": med(direct(k) for k in both_text),
                "overrides": sum(
                    direct(k) != logs[k][l]["confidence"] for k in both_text
                ),
                "paired_misses": len(misses),
                "high_on_paired_misses": sum(direct(k) >= 90 for k in misses),
            },
            "only_loss": tally(
                [
                    k
                    for k in normal
                    if not d[l][k]["score"]
                    and d["kd" if l == "genv1" else "genv1"][k]["score"]
                ],
                l,
            ),
        }
    return out


def hle_literal(d, keys):
    """Conservative recomparison of the extracted field against the frozen short answer."""
    import json

    from evidence import MAIN, OLD, archive, campaign, lookup
    from probes import verified_reference

    u = "hle_diamond"
    logs = probe(u)
    meta = metadata(u)
    out = {
        l: {"all": Counter(), "paired": Counter(), "loss": Counter()} for l in LANES[:2]
    }
    for k in keys:
        if meta[k]["answer_type"] != "exactMatch":
            continue
        s = lookup()[k]
        expected = verified_reference(s)["answer"].strip()
        for l in LANES[:2]:
            if not logs[k][l]["replayed"]:
                continue
            files = (
                campaign.private(OLD.ROOT) / "rejudge/kd" / k / "calls"
                if l == "kd"
                else archive.material(MAIN, s) / s.path.name / "judge"
            )
            record = read(files / f"{logs[k][l]['tries'] - 1}.json")
            body = json.loads(record["content"])["extracted_final_answer"].strip()
            score = d[l][k]["score"]
            entry = Counter(
                n=1,
                correct=score,
                identical=int(expected == body),
                declined_identical=int(expected == body and not score),
            )
            out[l]["all"].update(entry)
            if all(logs[k][o]["replayed"] for o in LANES[:2]):
                out[l]["paired"].update(entry)
                if not score and max(d[j][k]["score"] for j in LANES[:2]):
                    out[l]["loss"].update(entry)
    return out


def style_summary(view, corpus):
    def side(sig):
        first = [x["prefix"] for x in sig if x["prefix"]]
        flow = [x["flow"] for x in sig]
        short = [r["early"] for r in flow if r["early"]]
        fields = "wait_bang hesitation restart spec intent closing"
        announced = [x["whole"] for x in flow if x["whole"]["closing"]]
        return {
            "total": len(sig),
            "prefix": med_fields(
                first,
                "exclamation question wait latex revision check code final adjacent",
            ),
            "final": per_key_fields(
                [v["final"] for v in sig], "not_known hedge box xml format"
            ),
            "conf": sum(v["final"]["conf"] is not None for v in sig),
            "tools": Counter(
                " ".join(z["schemas"]) or ("other" if z["n_schemas"] else "none")
                for z in sig
            ),
            "tool_counts": Counter(z["n_schemas"] for z in sig),
            "first_4096": med_fields(short, fields),
            "first_4096_any": per_key_fields(short, fields),
            "all": per_key_fields([r["whole"] for r in flow], fields),
            "announced": med_fields(announced, "remaining first_announcement"),
            "after": per_key_fields(announced, "restart_after wait_after"),
            "markers": per_key_fields(
                [r["final"] for r in flow],
                "dsml only_dsml bash end_think endoftext extra_close no_tools",
            ),
            "no_tool_emitted": sum(
                x["final"]["only_dsml"] and x["final"]["no_tools"] for x in flow
            ),
        }

    teacher = {
        name: side([c["signals"] for c in corpus if c["item"] == name])
        for name in sorted({c["item"] for c in corpus})
    }
    contrasts = {}
    for u, group in view.items():
        ids = [
            k
            for k in group["genv1"]
            if all(feature(group[l][k], l, "signals")["prefix"] for l in LANES[:3])
        ]
        full = [
            k
            for k in ids
            if all(
                feature(group[l][k], l, "signals")["flow"]["early"] for l in LANES[:3]
            )
        ]
        contrasts[u] = {
            l: {
                "total": side([feature(v, l, "signals") for v in group[l].values()]),
                "matched_long": side(
                    [feature(group[l][k], l, "signals") for k in full]
                ),
                "matched": side([feature(group[l][k], l, "signals") for k in ids]),
            }
            for l in LANES[:3]
        }
    return {"teacher": teacher, "evaluation": contrasts}


def stops(view):
    z = probe("stops")
    m = probe("markers")
    sessions = {
        r["identity"]["session"]
        for group in view.values()
        for l in LANES[:3]
        for r in group[l].values()
    }
    require(set(m) == sessions)
    result = {}
    empty = {
        k
        for group in view.values()
        for k, r in group["genv1"].items()
        if not r["request_tools"] and r["term"] == "stop" and not r["ready"]
    }

    def spacing(records, l):
        deltas = Counter()
        for r in records:
            item = feature(r, l)
            require(r["turns"] == 1 and not r["request_tools"])
            delta = r["last_out"] - item["max_think"] - item["final_tokens"]
            deltas[delta] += 1
        return {
            "n": len(records),
            "normal": sum(delivered(r) for r in records),
            "net_points": sum(r["score"] for r in records),
            "delta": deltas,
        }

    for l in LANES[:3]:
        samples = [r for group in view.values() for r in group[l].values()]
        spells = [m[r["identity"]["session"]] for r in samples]
        require(
            all(
                x.get("k3_thought", 0) + x.get("k3_reply", 0)
                == sum(v for k, v in x.items() if k.startswith("spelling_"))
                for x in spells
            )
        )
        closed_rows = [
            r
            for group in view.values()
            for r in group[l].values()
            if not r["request_tools"]
        ]
        pairs = [
            (r, z[r["identity"]["session"]])
            for group in view.values()
            for r in group[l].values()
            if r["term"] == "stop"
            and (not r["ready"] or r["conflict"] or r["label"] == "empty_patch")
        ]
        require(all(r["archive"] == x["archive"] for r, x in pairs))

        def tally(zz, l=l):
            return {
                "n": len(zz),
                "tags": Counter(r["unit"] for r, x in zz),
                "underneath": sum(x["reported"] < x["max_tokens"] for _, x in zz),
                "channel_verified": sum(x["channel_match"] for _, x in zz),
                "reason_only": sum(x["only"] for _, x in zz),
                "extra": med(x["extra"] for _, x in zz),
                "native_extra_one": sum(x["extra"] == 1 for _, x in zz),
                "positive_score": sum(r["score"] > 0 for r, x in zz),
                "worse_than_other": sum(
                    r["score"]
                    < view[r["unit"]]["kd" if l != "kd" else "genv1"][r["key"]]["score"]
                    for r, x in zz
                ),
                "reconstructed_parser_reject": sum(
                    x["would_parse"] is False for _, x in zz
                ),
            }

        result[l] = {
            "spelling_counts": Counter(
                {
                    k: sum(x.get(k, 0) for x in spells)
                    for k in sorted(set().union(*spells))
                }
            ),
            "spelling_cases": Counter(k for x in spells for k in x),
            "spelling_sessions": len(spells),
            "spelling_turns": sum(r["turns"] for r in samples),
            "all": tally(pairs),
            "closed_delivered": spacing([r for r in closed_rows if delivered(r)], l),
            "closed_genv1_empty": spacing(
                [r for r in closed_rows if r["key"] in empty], l
            ),
            "reason_only": tally([(r, x) for r, x in pairs if x["only"]]),
            "dangling": tally(
                [(r, x) for r, x in pairs if x["tags"]["end"] and not x["tags"]["call"]]
            ),
        }
    return result


def rules(d, keys):
    raw = probe("ifbench")

    def tally(ids, l):
        rows = [raw[k][l] for k in ids]
        require(all(d[l][k]["archive"] == raw[k][l]["archive"] for k in ids))
        return {
            "n": len(ids),
            "replay": sum(r["replay"] for r in rows),
            "strict": sum(r["strict"] for r in rows),
            "unwrapped": sum(r["unwrapped"] for r in rows),
            "changed": present(rows, "changed"),
            "changed_into_success": sum(
                x["unwrapped"] and not x["replay"] for x in rows
            ),
            "median": med_fields(rows, "words nonempty_lines chars"),
            "code_fences": present(rows, "fence"),
            "single_rule": sum(len(v["kinds"]) == 1 for v in rows),
            "fail": Counter(name for v in rows for name in v["failed"]),
            "draft": per_key_fields(
                [v["draft"] for v in rows],
                "exact first_ten last_ten count_cue check_after",
            ),
        }

    all_, loss, gain = split(keys, d)
    # Summaries for conditional validators are descriptive. One prompt may contain several requirements.
    seq = LANES[:3]
    transfer = probe("instruction_transfer")
    position = {}
    for rule in ("KeywordSpecificPosition", "WordsPosition", "NthWordJapanese"):
        group = [k for k in keys if rule in raw[k]["genv1"]["kinds"]]
        require(all(raw[k][l]["kinds"] == [rule] for k in group for l in seq))
        position[rule] = {
            "n": len(group),
            **{l: sum(d[l][k]["score"] for k in group) for l in seq},
        }
    require(position["KeywordSpecificPosition"]["n"] == transfer["eval_position"])
    return {
        "instruction_transfer": transfer,
        "position": position,
        "lanes": {l: tally(all_, l) for l in seq},
        "genv1_loss": tally(loss, "genv1"),
        "kd_loss": tally(gain, "kd"),
        "common_wrong": tally(
            [k for k in keys if d["genv1"][k]["score"] == d["kd"][k]["score"] == 0],
            "genv1",
        ),
        "rules": {
            n: split_conditions(d, [k for k in keys if n in raw[k]["genv1"]["kinds"]])
            for n in sorted({n for k in keys for n in raw[k]["genv1"]["kinds"]})
        },
    }


def variants(d, keys, u):
    obs = probe(u + "_answers")
    verdict = probe(u) if u != "mmmu_pro" else {}

    def tally(ids, l):
        z = [obs[k][l] for k in ids]
        a = [
            obs[k][l]["other_answer_in_thought"]
            for k in ids
            if obs[k][l]["other_answer_in_thought"]
        ]
        t = [
            verdict[k][l]["tracking"]
            for k in ids
            if k in verdict and "tracking" in verdict[k][l]
        ]
        filtered = {}
        if u == "hle_diamond":
            meta = metadata(u)
            for typ in ("multipleChoice", "exactMatch"):
                sub = [k for k in ids if meta[k]["answer_type"] == typ]
                candidates = [
                    verdict[k][l]["tracking"]
                    for k in sub
                    if "tracking" in verdict[k][l]
                ]
                clean = [
                    c
                    for c in candidates
                    if c["kind"] in ("mixed", "text") and not c["in_input"]
                ]
                filtered[typ] = {
                    "n": len(sub),
                    "eligible": len(candidates),
                    "found": present(candidates, "thought"),
                    "cleaned": len(clean),
                    "found_clean": present(clean, "thought"),
                    "in_answer": present(clean, "final"),
                    "mismatched": sum(x["generic_filtered_n"] for x in clean),
                    "mismatched_hits": sum(x["generic_filtered_hits"] for x in clean),
                }
        return {
            "n": len(ids),
            "flags": per_key_fields(
                z,
                "field eligible_numbers shared in_thought in_thought_not_final same_normalized sentence_hint mentions_alternatives",
            ),
            "filtered": filtered,
            "scalar": Counter(x["scalar_relation"] or "not_pair" for x in z),
            "chars": med(x["field_chars"] for x in z),
            "comparable": len(a),
            "matches": present(a, "seen"),
            "trackable": len(t),
            "tracked": present(t, "thought"),
            "tracked_in_final": present(t, "final"),
            "null_hit": sum(x["null_thought"] for x in t),
            "null_n": sum(x["null_n"] for x in t),
        }

    common, loss, gain = split(keys, d)
    return {
        l: {
            tag: tally(ks, l)
            for tag, ks in (
                ("all", common),
                ("losing", loss if l == "genv1" else gain),
                (
                    "cut_losing",
                    [
                        k
                        for k in (loss if l == "genv1" else gain)
                        if d[l][k]["label"] == "length"
                    ],
                ),
                (
                    "delivered_losing",
                    [
                        k
                        for k in (loss if l == "genv1" else gain)
                        if d[l][k]["term"] == "stop" and d[l][k]["ready"]
                    ],
                ),
                (
                    "correct_pair",
                    [
                        k
                        for k in common
                        if d["genv1"][k]["score"] == d["kd"][k]["score"] == 1
                    ],
                ),
            )
        }
        for l in LANES[:2]
    }


def summaries(view):
    from phases import summarize

    corpus = train_rows()
    out = {"style": style_summary(view, corpus), "stops": stops(view)}
    if len(view) == len(ORDER):
        out["contrasts"] = contrasts(view, corpus)
        out["phases"] = summarize(view, corpus)
    for u, fn in (
        ("deepswe", swe),
        ("office", company),
        ("automation", automate),
        ("browsecomp", browse),
        ("ifbench", rules),
    ):
        if u in view:
            g = view[u]
            out[u] = fn(g, list(g["genv1"]))
            if u == "ifbench":
                out[u]["gap_replay"] = probe("gap_test")
    if all(u in view for u in MATH):
        sub = {l: {k: r for u in MATH for k, r in view[u][l].items()} for l in LANES}
        out["math"] = math(sub, list(sub["genv1"]))
        out["math"]["teacher_candidates"] = probe("teacher_candidates")
        out["math"]["student_candidates"] = probe("student_candidates")
    for u in ("hle_diamond", "mmmu_pro", "aa_lcr", "aa", "browsecomp"):
        if u not in view:
            continue
        g = view[u]
        keys = list(g["genv1"])
        bucket = out.setdefault(u, {})
        if u != "browsecomp":
            bucket["strata"] = stratify(g, keys, u)
        if u in ("hle_diamond", "mmmu_pro"):
            bucket["choices"] = decisions(g, keys, u)
            bucket["same_proposals"] = choices_in_common(g, keys, u)
        if u in ("hle_diamond", "browsecomp"):
            bucket["confidence"] = calibration(g, u, keys)
        if u == "hle_diamond":
            bucket["literal"] = hle_literal(g, keys)
        if u == "aa":
            bucket["choices"] = abstention(g, keys)
        bucket["answer_comparison"] = variants(g, keys, u)
    return out


def build(full):
    data = by_lane()
    view = {}
    for u in ORDER:
        subset = {
            l: {k: r for k, r in g.items() if r["unit"] == u} for l, g in data.items()
        }
        if subset["genv1"].keys() == subset["kd"].keys():
            view[u] = subset
    if full:
        require(
            read(CACHE / "genv1.json")["certified"] and len(view) == len(ORDER) == 11
        )
    result = summaries(view)
    if full:
        from resample import result as budget_result

        result["budget"] = budget_result()
    dest = HERE if full else CACHE / "preview"
    save(dest / "mechanisms.json", result)
    print("units", len(view), "rows", sum(len(z["genv1"]) for z in view.values()))


if __name__ == "__main__":
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--final", action="store_true")
    build(opts.parse_args().final)
