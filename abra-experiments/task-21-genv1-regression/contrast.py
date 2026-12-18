"""Historical and training-side controls for the two largest behavior shifts.
The topic strata are defined on the dataset, never on generated text or a model score.
"""

from evidence import LANES, require
from paired import MATH, comparison, feature, med, probe
from strata import metadata

CLOSED = MATH + ("hle_diamond",)


def topics(d):
    hle = metadata("hle_diamond")
    base = [k for k, r in d["kd"].items() if r["unit"] != "aa"]
    math_benchmark = [k for k in base if d["kd"][k]["unit"] in MATH]
    hle_math = [k for k, v in hle.items() if v["category"] == "Math"]
    rest_hle = [k for k, v in hle.items() if v["category"] != "Math"]
    require(
        len(math_benchmark) == 163 and len(hle_math) == 246 and len(rest_hle) == 754
    )
    other = [k for k in base if d["kd"][k]["unit"] not in CLOSED]
    return {
        "math_benchmarks": math_benchmark,
        "hle_math": hle_math,
        "combined_math": math_benchmark + hle_math,
        "other_hle": rest_hle,
        "other_benchmarks": other,
    }


def describe(d, keys):
    out = {}
    for name, picks in (
        ("all", keys),
        (
            "kd_genbio_correct",
            [k for k in keys if d["kd"][k]["score"] == d["genbio"][k]["score"] == 1],
        ),
        (
            "three_correct",
            [k for k in keys if all(d[l][k]["score"] == 1 for l in LANES[1:])],
        ),
    ):
        out[name] = {
            l: {
                "scored": sum(v[k]["score"] is not None for k in picks),
                "correct": sum(v[k]["score"] == 1 for k in picks),
                "cut": sum(v[k]["label"] == "length" for k in picks),
                "missing": sum(v[k]["score"] is None for k in picks),
            }
            for l, v in d.items()
        }
    for l in LANES[1:]:
        item = comparison(d, keys, l)
        out["vs_" + l] = {
            k: v for k, v in item.items() if k not in ("p", "transitions")
        }
    return out


def at_risk(d, keys, topics):
    """Compare all 330 KD-correct HLE items by pre-existing subject and KD length."""
    order = sorted(
        [k for k in keys if d["kd"][k]["score"] == 1],
        key=lambda k: (d["kd"][k]["output"], k),
    )
    result = []
    for j in range(4):
        part = order[len(order) * j // 4 : len(order) * (j + 1) // 4]
        row = {
            "n": len(part),
            "first": d["kd"][part[0]]["output"],
            "last": d["kd"][part[-1]]["output"],
        }
        for group in ("hle_math", "other_hle"):
            sub = [k for k in part if k in topics[group]]
            row[group] = dict(
                n=len(sub),
                **{
                    l: {
                        "passed": sum(d[l][k]["score"] for k in sub),
                        "clipped": sum(d[l][k]["label"] == "length" for k in sub),
                    }
                    for l in ("genv1", "genbio")
                },
            )
        result.append(row)
    return result


def trajectory(records, limits):
    """Only single-turn traces. Exclude shorter ones for disjoint first and last windows."""
    require(
        records
        and all(
            x.get("turns", 1) == 1 and x["max_think"] == x["thought"]["tokens"]
            for x in records
        )
    )
    lengths = [x["max_think"] for x in records]
    out = {
        "n": len(records),
        "median": med(lengths),
        "total": sum(lengths),
        "maximum": max(lengths),
        "exceed": {
            str(mark): {
                "rows": sum(t > mark for t in lengths),
                "tokens_after": sum(max(0, t - mark) for t in lengths),
            }
            for mark in limits
        },
    }
    long = [x for x in records if x["max_think"] >= 8192]
    out["long"] = len(long)
    for phase in ("early", "late"):
        view = [x["thought"][phase] for x in long]
        out[phase] = {
            field: {
                "any": sum(row[field] > 0 for row in view),
                "median": med(row[field] for row in view),
            }
            for field in (
                "wait",
                "revision",
                "latex",
                "question",
                "exclamation",
                "check",
                "final",
                "mathbox",
            )
        }
    for group, ls in (("markers", records), ("long_markers", long)):
        z = [x["signals"]["milestones"] for x in ls]
        out[group] = {
            "named": sum(bool(v["markers"]) for v in z),
            "last_tenth": sum("9" in v["markers"] for v in z),
            "narrow_intent": sum(
                x["signals"]["flow"]["whole"]["closing"] > 0 for x in ls
            ),
            "check_after": sum(v["check_after"] for v in z),
            "valid": sum(v["seen_box"] for v in z),
            "first_valid": med(v["first_valid"] for v in z),
            "first_marker": med(v["first_marker"] for v in z),
        }
    return out


def placement(d, groups, teacher):
    math = [x for x in teacher if x["item"] == "deepmath"]
    science = [x for x in teacher if x["item"] == "science_open"]
    maxima = [
        max(x["max_think"] for x in subset) for subset in (math, science, teacher)
    ]
    limits = sorted([4096, 8192, 16384, 32768, 65536, 98304] + maxima)
    out = {
        "maxima": dict(
            zip(("deepmath", "science_open", "any_turn"), maxima, strict=True)
        ),
        "teacher_math": trajectory(math, limits),
        "teacher_science": trajectory(science, limits),
    }

    def trace(k, l):
        r = d[l][k]
        return dict(feature(r, l), turns=r["turns"], signals=feature(r, l, "signals"))

    def select(keys):
        return {l: trajectory([trace(k, l) for k in keys], limits) for l in LANES[:3]}

    mk = groups["math_benchmarks"]
    limit = [
        k for k in mk if d["genv1"][k]["label"] == "length" and d["kd"][k]["score"] == 1
    ]
    matched = [
        k
        for k in limit
        if all(feature(d[l][k], l)["max_think"] >= 8192 for l in LANES[:3])
    ]
    out.update(
        matched_long_loss=select(matched),
        pass_on_genv1=select([k for k in mk if d["genv1"][k]["score"]]),
        raw_math=select(mk),
        matched_all_length_loss=select(limit),
    )
    for scope in ("combined_math", "other_hle"):
        out[scope + "_kd_correct"] = select(
            [k for k in groups[scope] if d["kd"][k]["score"]]
        )
    return out


def tool_actions(records, maximum):
    actions = [x["actions"] for x in records]
    fields = ("read", "edit", "locate", "test", "commit", "repeat")
    return {
        "n": len(actions),
        "total_calls": sum(r["n"] for r in actions),
        "read_calls": sum(r["tags"].get("read", 0) for r in actions),
        "commit_signals": sum(r["tags"].get("commit_ok", 0) > 0 for r in actions),
        "longer": sum(r["n"] > maximum for r in actions),
        "calls": med(r["n"] for r in actions),
        "maximum": max(r["n"] for r in actions),
        "compacted": sum(
            bool(r.get("compacted", r.get("compact_at"))) for r in records
        ),
        "tags": {
            k: {
                "present": sum(k in r["idx"] for r in actions),
                "first": med(r["idx"][k][0] for r in actions if k in r["idx"]),
                "count": med(r["tags"].get(k, 0) for r in actions),
            }
            for k in fields
        },
    }


def tools(d, teacher):
    train = [r for r in teacher if r["item"] == "swe_rebench"]
    maximum = max(r["actions"]["n"] for r in train)
    out = {
        "teacher": tool_actions(train, maximum),
        "teacher_tmax": tool_actions(
            [x for x in teacher if x["item"] == "tmax"], maximum
        ),
    }
    ids = [k for k, r in d["kd"].items() if r["unit"] == "deepswe"]
    for tag, pool in (
        ("all", ids),
        (
            "both_win",
            [k for k in ids if d["kd"][k]["score"] == d["genv1"][k]["score"] == 1],
        ),
        ("loss", [k for k in ids if d["kd"][k]["score"] > d["genv1"][k]["score"]]),
        ("gain", [k for k in ids if d["kd"][k]["score"] < d["genv1"][k]["score"]]),
    ):
        out[tag] = {
            l: tool_actions([feature(d[l][k], l) for k in pool], maximum)
            for l in LANES[:3]
        }
    return out


def matched_items(rows, reference_length, limit):
    """Find the maximum number of disjoint, similar-length pairs in a single stratum.

    Among equal counts minimize the sum of log-distance. Sorting suffices since
    uncrossing any crossing pair preserves the caliper and cannot increase cost.
    """
    import math

    length = {k: math.log(reference_length[k]) for group in rows for k in group}
    left, right = (sorted(group, key=lambda k: (length[k], k)) for group in rows)
    old = [(0, 0, []) for _ in range(len(right) + 1)]
    for a in left:
        nxt = [old[0]]
        for j, b in enumerate(right, 1):
            best = max(old[j], nxt[-1], key=lambda x: x[:2])
            gap = abs(length[a] - length[b])
            if max(reference_length[a], reference_length[b]) <= limit * min(
                reference_length[a], reference_length[b]
            ):
                count, loss, pairs = old[j - 1]
                if (count + 1, loss - gap) > best[:2]:
                    best = (count + 1, loss - gap, [*pairs, (a, b)])
            nxt.append(best)
        old = nxt
    return old[-1][-1]


def hle_control(d):
    """Compare the modes of failure within HLE. Use neither GenV1 nor GenBio to select questions."""
    from collections import defaultdict

    historical = ("kd", "suwen")
    hle = metadata("hle_diamond")
    groups = defaultdict(lambda: [[], []])
    length = {}
    for k, x in hle.items():
        if any(d[l][k]["score"] is None or not d[l][k]["output"] for l in historical):
            continue
        key = (
            x["partition"],
            x["answer_type"],
            bool(d["kd"][k]["images"]),
            *(d[l][k]["score"] for l in historical),
        )
        groups[key][int(x["category"] != "Math")].append(k)
        length[k] = sum(d[l][k]["output"] for l in historical) / len(historical)
    result = {"eligible": len(length), "total": len(hle), "ratios": {}}
    for ratio in (1.10, 1.25, 1.50):
        pairs = [
            pair
            for group in groups.values()
            for pair in matched_items(group, length, ratio)
        ]
        require(len(pairs) * 2 == len({k for pair in pairs for k in pair}))
        groups_by_topic = [list(group) for group in zip(*pairs, strict=True)]
        require(
            all(
                hle[i]["category"] == "Math" and hle[j]["category"] != "Math"
                for i, j in pairs
            )
        )
        stats = {
            "pairs": len(pairs),
            "median_reference": [
                med(length[k] for k in group) for group in groups_by_topic
            ],
        }
        for l, g in d.items():

            def clipped(k, g=g):
                return g[k]["label"] == "length"

            stats[l] = {
                "correct": [
                    sum(g[k]["score"] for k in group) for group in groups_by_topic
                ],
                "clipped": [
                    sum(clipped(k) for k in group) for group in groups_by_topic
                ],
                "clipped_one_side": [
                    sum(clipped(pair[i]) and not clipped(pair[1 - i]) for pair in pairs)
                    for i in range(2)
                ],
                "clipped_on_kd_correct": [
                    sum(clipped(k) and d["kd"][k]["score"] == 1 for k in group)
                    for group in groups_by_topic
                ],
            }
            if l in historical:
                require(len(set(stats[l]["correct"])) == 1)
        result["ratios"][format(ratio, ".2f")] = stats
    return result


def late_answers(d, keys):
    """Observed continuations of sampled histories. No decoding or alternative budget is simulated."""

    def describe(l, boundary):
        active = [d[l][k] for k in keys if d[l][k]["output"] >= boundary]
        return {
            "n": len(active),
            "correct": sum(x["score"] for x in active),
            "length": sum(x["label"] == "length" for x in active),
            "tail_tokens": sum(x["output"] - boundary for x in active),
        }

    return {
        l: {
            str(boundary): describe(l, boundary)
            for boundary in (0, 16384, 32768, 65536, 98304, 114688, 131072)
        }
        for l in LANES[:3]
    }


def turn_counts(rows, lane):
    """Distinguish model request rounds from individual (possibly parallel) calls."""
    calls = turns = out = tool_tokens = thought = 0
    for row in rows:
        item = feature(row, lane)
        active = {turn for turn, _ in item["seq"]}
        require(len(active) == item["n_act_turns"] and len(item["seq"]) == row["calls"])
        sizes = item["turn_sizes"]
        require(
            all(v[2] is not None for v in sizes)
            and sum(v[2] for v in sizes) == row["output"]
        )
        require(min(active) >= 1 and max(active) <= len(sizes))
        calls += row["calls"]
        turns += len(active)
        out += row["output"]
        tool_tokens += sum(sizes[t - 1][2] for t in active)
        thought += sum(sizes[t - 1][0] for t in active)
    return {
        "n": len(rows),
        "turns": turns,
        "calls": calls,
        "output": out,
        "tool_turn_output": tool_tokens,
        "tool_turn_thought": thought,
        "mean_tool_output": tool_tokens / turns,
        "mean_tool_thought": thought / turns,
    }


def action_phases(d, keys, marker):
    """Decompose calls at comparable events, including recognizable shell writes."""
    from collections import Counter

    from paired import probe

    steps = probe("deepswe_actions")
    pool = [k for k in keys if all(steps[k][l][marker] for l in LANES[:2])]

    def row(l):
        before, during, after = [], [], []
        tags = Counter()
        for k in pool:
            a = steps[k][l]
            start = a[marker]
            stop = a["last_edit"] if marker == "first_edit" else start
            require(1 <= start <= stop <= d[l][k]["calls"])
            before.append(start)
            during.append(stop - start)
            after.append(d[l][k]["calls"] - stop)
            for _, flags in feature(d[l][k], l)["seq"][start:]:
                tags.update(flags)
        post = [i + j for i, j in zip(during, after, strict=True)]
        return post, {
            "through": sum(before),
            "median_through": med(before),
            "after": sum(post),
            "median_after": med(post),
            "between_edits": sum(during) if marker == "first_edit" else None,
            "post_flags": tags,
        }

    post_g, profile_g = row("genv1")
    post_k, profile_k = row("kd")
    return {
        "n": len(pool),
        "more_after": sum(a > b for a, b in zip(post_g, post_k, strict=True)),
        "genv1": profile_g,
        "kd": profile_k,
    }


def dedicated_reads(d, keys):
    """Accounting sensitivity check. Shell reads remain in the comparison, even on KD."""
    from collections import Counter, defaultdict

    def stats(r, lane):
        record = feature(r, lane)
        item = Counter()
        turns = defaultdict(list)
        for t, flags in record["seq"]:
            bucket = next(
                (tag for tag in ("read", "error", "repeat") if tag in flags),
                "remaining",
            )
            item["call_" + bucket] += 1
            turns[t].append(bucket)
        for t, names in turns.items():
            if all(name == "read" for name in names):
                kind = "only_read"
            elif "remaining" in names:
                kind = "any_remaining"
            else:
                kind = "other"
            item["turn_" + kind] += 1
            item["output_" + kind] += record["turn_sizes"][t - 1][2]
        require(
            sum(v for k, v in item.items() if k.startswith("call_")) == r["calls"]
            and len(turns) == record["n_act_turns"]
        )
        return item

    values = {lane: {k: stats(d[lane][k], lane) for k in keys} for lane in LANES[:3]}
    both = [k for k in keys if d["genv1"][k]["score"] == d["kd"][k]["score"] == 1]
    return {
        name: {
            "n": len(seq),
            "exceeds_all_kd_calls": sum(
                values["genv1"][k]["call_remaining"] > d["kd"][k]["calls"] for k in seq
            ),
            "lanes": {
                l: sum((rows[k] for k in seq), Counter()) for l, rows in values.items()
            },
        }
        for name, seq in (("all", keys), ("both_pass", both))
    }


def turn_profiles(d):
    out = {}
    for unit in ("deepswe", "office", "browsecomp", "automation"):
        ids = [k for k, r in d["genv1"].items() if r["unit"] == unit]
        g, b = d["genv1"], d["kd"]
        out[unit] = {
            "by_lane": {l: turn_counts([d[l][k] for k in ids], l) for l in LANES[:3]},
            "more_calls": sum(g[k]["calls"] > b[k]["calls"] for k in ids),
            "fewer_calls": sum(g[k]["calls"] < b[k]["calls"] for k in ids),
        }
        if unit == "deepswe":
            out[unit]["read_adjustment"] = dedicated_reads(d, ids)
            out[unit]["anchors"] = {
                name: action_phases(d, ids, name)
                for name in ("first_edit", "first_test", "first_failure")
            }
            out[unit]["failed_tests"] = action_phases(
                d,
                [
                    k
                    for k in ids
                    if g[k]["label"] == "tests_failed" and b[k]["score"] == 1
                ],
                "first_edit",
            )
    return out


def compare_tokenizers(d, ids):
    """Retokenize the exact same reasoning and visible text, separated by turn.

    Excludes arguments, message wrappers and prompts under both encodings.
    """
    from collections import Counter

    rec = probe("k3")
    metrics = {}
    for lane in LANES[:3]:
        metrics[lane] = {}
        for k, r in d[lane].items():
            m = rec[r["identity"]["session"]]
            f = feature(r, lane)
            require(m["thought_chars"] == f["thought"]["chars"] - r["turns"] + 1)
            if r["turns"] == 1:
                require(m["reply_chars"] == f["final_chars"])
            row = dict(
                m,
                thought_1214=f["thought"]["tokens"],
                reply_1214=f["visible_tokens"],
                turns=r["turns"],
            )
            for unit in ("k3", "1214", "chars", "bytes"):
                row["both_" + unit] = row["thought_" + unit] + row["reply_" + unit]
            metrics[lane][k] = row
    require(len(rec) == sum(len(z) for z in metrics.values()) == 8037)

    def describe(keys):
        info = {"n": len(keys)}
        for l, rows in metrics.items():
            totals = Counter()
            for k in keys:
                totals.update(rows[k])
            info[l] = totals
        info["longer_than_kd"] = {
            metric: sum(
                metrics["genv1"][k][metric] > metrics["kd"][k][metric] for k in keys
            )
            for metric in ("both_1214", "both_k3", "both_chars", "both_bytes")
        }
        return info

    g = d["genv1"]
    math = ids["math_benchmarks"]
    return {
        "all": describe(list(g)),
        "no_tools": describe([k for k in g if not g[k]["request_tools"]]),
        "tools": describe([k for k in g if g[k]["request_tools"]]),
        "combined_math": describe(ids["combined_math"]),
        "math_benchmarks": describe(math),
        "math_length_loss": describe(
            [k for k in math if g[k]["label"] == "length" and d["kd"][k]["score"] == 1]
        ),
        "units": {
            u: describe([k for k in g if g[k]["unit"] == u])
            for u in dict.fromkeys(r["unit"] for r in g.values())
        },
    }


def notation_cost(d, ids, teacher):
    """Decompose thought-token density. Each token belongs to exactly one bin."""
    from collections import Counter

    rec = probe("density")
    lanes = LANES[:3]
    keys = ids["math_benchmarks"]
    train = [rec[x["key"]] for x in teacher if x["item"] == "deepmath"]
    require(len(rec) == len(train) + len(lanes) * len(keys) == 1433)

    def aggregate(parts):
        bins = Counter()
        for z in parts:
            require(sum(z["pieces"].values()) == z["tokens"])
            bins.update(z["pieces"])
        return {
            "n": len(parts),
            "chars": sum(z["chars"] for z in parts),
            "tokens": sum(bins.values()),
            "pieces": bins,
        }

    def describe(group, window):
        rows = {
            l: [rec[d[l][k]["identity"]["session"]][window] for k in group]
            for l in lanes
        }
        require(
            all(
                z is not None and (window == "full" or z["chars"] == 4096)
                for zlist in rows.values()
                for z in zlist
            )
        )
        denser = sum(
            v["tokens"] * q["chars"] > q["tokens"] * v["chars"]
            for v, q in zip(rows["genv1"], rows["kd"], strict=True)
        )
        return {
            **{l: aggregate(z) for l, z in rows.items()},
            "genv1_denser_than_kd": denser,
        }

    g = d["genv1"]
    loss = [k for k in keys if g[k]["label"] == "length" and d["kd"][k]["score"] == 1]
    passed = [k for k in keys if g[k]["score"] == 1]
    return {
        s: {
            "deepmath": aggregate([r[s] for r in train if r[s] is not None]),
            "all": describe(keys, s),
            "loss_length": describe(loss, s),
            "genv1_pass": describe(passed, s),
        }
        for s in ("full", "head")
    }


def visual_targets(d, teacher):
    source = [
        r
        for r in teacher
        if r["item"] in ("chartqa", "infographicvqa", "docvqa", "textvqa")
    ]
    require(len(source) == 361 and all(r["images"] and r["turns"] == 1 for r in source))

    def measure(counts):
        return {
            "n": len(counts),
            "median": med(counts),
            "at_most_eight": sum(n <= 8 for n in counts),
        }

    from paired import delivered

    return {
        "short_vqa": measure([r["final_text"] for r in source]),
        "mmmu_delivered": {
            l: measure(
                [
                    feature(r, l)["visible_tokens"]
                    for r in d[l].values()
                    if r["unit"] == "mmmu_pro" and delivered(r)
                ]
            )
            for l in LANES[:3]
        },
    }


def contrasts(view, teacher):
    d = {
        l: {k: v for group in view.values() for k, v in group[l].items()} for l in LANES
    }
    ids = topics(d)
    partitions = [
        k for u in ("combined_math", "other_hle", "other_benchmarks") for k in ids[u]
    ]
    require(len(partitions) == len(set(partitions)) == 2379)
    breakdown = {name: describe(d, v) for name, v in ids.items()}
    return {
        "topics": breakdown,
        "token_cost": compare_tokenizers(d, ids),
        "notation": notation_cost(d, ids, teacher),
        "visual": visual_targets(d, teacher),
        "hle_matched": hle_control(d),
        "math_observed_tail": late_answers(d, ids["combined_math"]),
        "hle_kd_correct_quartiles": at_risk(d, list(metadata("hle_diamond")), ids),
        "placement": placement(d, ids, teacher),
        "software": tools(d, teacher),
        "tool_turns": turn_profiles(d),
    }
