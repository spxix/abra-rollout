"""Reconcile paired differences, completion evidence and uncertainty. No totals across unlike metrics."""

import argparse
import math
import statistics
from collections import Counter
from functools import lru_cache

from evidence import (
    CACHE,
    CONFIG,
    HERE,
    LANES,
    OLD,
    ORDER,
    T20,
    by_lane,
    encoded,
    read,
    require,
    samples,
    save,
    sha,
)

NAMES = {
    "deepswe": "DeepSWE",
    "office": "OfficeQA",
    "browsecomp": "BrowseComp Plus",
    "automation": "AutomationBench",
    "apex": "Apex",
    "arxivmath": "ArXivMath",
    "hle_diamond": "HLE-Diamond",
    "mmmu_pro": "MMMU-Pro",
    "ifbench": "IFBench",
    "aa_lcr": "AA-LCR",
    "aa": "AA-OmniScience",
}
LIMITED = {
    "length",
    "timeout",
    "step_limit",
    "empty",
    "empty_patch",
    "tests_timeout",
    "content_filter",
}
MATH = ("apex", "arxivmath")


@lru_cache(None)
def probe(name):
    return read(CACHE / "probes" / (name + ".json"))


@lru_cache(None)
def features(folder, unit, lane):
    return read(CACHE / folder / lane / (unit + ".json"))


def feature(r, lane, folder="traces"):
    x = features(folder, r["unit"], lane)[r["key"]]
    require(x["archive"] == r["archive"])
    return x


def med(seq):
    z = [x for x in seq if x is not None]
    return statistics.median(z) if z else None


def split(keys, d, lane="genv1", baseline="kd"):
    left, right = d[lane], d[baseline]
    paired = [
        k
        for k in keys
        if left[k]["score"] is not None and right[k]["score"] is not None
    ]
    losses = [k for k in paired if left[k]["score"] < right[k]["score"]]
    gains = [k for k in paired if left[k]["score"] > right[k]["score"]]
    return paired, losses, gains


def paired_p(changes):
    """Conditional on nonzero magnitudes, swap the sides on each item with probability 1/2."""
    threshold = abs(sum(changes))
    if not threshold:
        return 1.0
    n = Counter(abs(x) for x in changes)
    require(set(n) <= {0, 1, 2})

    def pmf(size):
        return [(2 * i - size, math.comb(size, i)) for i in range(size + 1)]

    x, y = pmf(n[1]), pmf(n[2])
    return sum(
        w * v for i, w in x for j, v in y if abs(i + 2 * j) >= threshold
    ) / 2 ** (n[1] + n[2])


def holm(units):
    prev = 0.0
    rank = sorted(units, key=lambda u: units[u]["kd"]["p"])
    for j, u in enumerate(rank):
        prev = max(prev, min(1, (len(rank) - j) * units[u]["kd"]["p"]))
        units[u]["kd"]["holm_p"] = prev


def comparison(d, keys, base):
    g, b = d["genv1"], d[base]
    common, loss, win = split(keys, d, baseline=base)
    changes = [g[k]["score"] - b[k]["score"] for k in common]
    both_done = [k for k in common if delivered(g[k]) and delivered(b[k])]

    def causes(group, loser):
        return Counter(loser[k]["label"] for k in group)

    delta = sum(changes)
    return {
        "n": len(common),
        "loss": len(loss),
        "gain": len(win),
        "tie": len(common) - len(loss) - len(win),
        "points_down": -sum(min(0, t) for t in changes),
        "points_up": sum(max(0, t) for t in changes),
        "diff": delta,
        "pp": round(100 * delta / len(common), 4),
        "p": paired_p(changes),
        "loss_labels": causes(loss, g),
        "gain_labels": causes(win, b),
        "loss_unready": sum(not g[k]["ready"] for k in loss),
        "gain_unready": sum(not b[k]["ready"] for k in win),
        "both_delivered": {
            "n": len(both_done),
            "genv1": sum(g[k]["score"] for k in both_done),
            "other": sum(b[k]["score"] for k in both_done),
            "loss": len(set(loss) & set(both_done)),
            "gain": len(set(win) & set(both_done)),
        },
        "both_pass": sum(g[k]["score"] == b[k]["score"] == 1 for k in common),
        "transitions": Counter(
            str(b[k]["label"]) + " -> " + str(g[k]["label"]) for k in common
        ),
    }


def delivered(r):
    return (
        r["score"] is not None
        and r["label"] not in LIMITED
        and r["term"] == "stop"
        and r["ready"]
        and not r["conflict"]
    )


def point(r, extra=False):
    p = {
        "case_sha256": r["case"],
        "sample": r["sample"],
        "sample_sha256": r["key"],
        "identity": r["identity"],
        "archive_sha256": r["archive"],
        "score": r["score"],
        "label": r["label"],
        "unit": r["unit"],
        "output_tokens": r["output"],
    }
    if extra:
        p.update(
            calls=r["calls"],
            errors=r["errors"],
            turns=r["turns"],
            compactions=r["compactions"],
            finish=r["finish"],
            term=r["term"],
            final_limit=r["last_limit"],
            last_out=r["last_out"],
        )
        if "patch" in r:
            p["patch"] = r["patch"]
    return p


def lane_summary(data, keys, lane):
    rows = [data[lane][k] for k in keys]
    scored = [r for r in rows if r["score"] is not None]
    lengths = [r for r in scored if r["label"] == "length"]
    out = {
        "n": len(rows),
        "scored": len(scored),
        "score": sum(r["score"] for r in scored),
        "labels": Counter(r["label"] for r in scored),
        "complete": sum(delivered(r) for r in scored),
        "median": {
            t: med(r[t] for r in scored)
            for t in (
                "output",
                "turns",
                "calls",
                "errors",
                "elapsed_ms",
                "headers_ms",
                "tool_ms",
                "prompt_tokens",
            )
        },
        "output_total": sum(r["output"] or 0 for r in scored),
        "with_compaction": sum(r["compactions"] > 0 for r in scored),
        "waits": sum(r["headers_ms"] for r in scored),
        "wire_attempts": sum(sum(r["http"].values()) for r in scored),
        "http_codes": sum((Counter(r["http"]) for r in scored), Counter()),
        "shortened_when_cut": sum(r["last_limit"] < r["first_limit"] for r in lengths),
        "full_when_cut": sum(r["last_limit"] == r["last_out"] for r in lengths),
    }
    if rows[0]["unit"] in ("ifbench", "office"):
        require(all(r["strict"] in (0, 1) for r in scored))
        out["strict"] = sum(r["strict"] for r in scored)
    out["median"]["wall_tokens_per_second"] = med(
        r["output"] * 1000 / r["elapsed_ms"]
        for r in scored
        if r["output"] is not None and r["elapsed_ms"] > 0
    )
    recorded = sorted(r["output"] for r in scored if r["output"] is not None)
    out["output_n"] = len(recorded)
    out["output_avg"] = statistics.mean(recorded)
    out["output_p95"] = recorded[math.ceil(0.95 * len(recorded)) - 1]
    if lane == "suwen":
        return out
    ff = [feature(r, lane) for r in scored]
    out.update(
        wire_final_stops=Counter(r["finish"] or "none" for r in scored),
        terminations=Counter(r["term"] for r in scored),
        not_ready=sum(not r["ready"] for r in scored),
        ready_conflict=sum(r["conflict"] for r in scored),
        wire_output=sum(r["nresp"] for r in scored),
        retained_with_proof=sum(
            r["term"] != "stop" and r["score"] == 1 for r in scored
        ),
        cut_at_server=sum(r["finish"] == "length" for r in scored),
        token_thinking=med(x["thought"]["tokens"] for x in ff),
        token_visible=med(x["final_tokens"] for x in ff),
        repeated_calls=med(x["actions"]["stats"].get("repeated_calls", 0) for x in ff),
        no_visible_when_cut=sum(feature(r, lane)["final_chars"] == 0 for r in lengths),
        reasoning_only_stop=sum(
            r["term"] == "stop"
            and feature(r, lane)["final_chars"] == 0
            and feature(r, lane)["thought"]["tokens"] > 0
            for r in scored
        ),
        replay_refs=sum(r["replay_check"]["refs"] for r in scored),
        replay_unequal=sum(r["replay_check"]["unequal"] for r in scored),
        http_other_samples=sum(
            any(code != "200" for code in r["http"]) for r in scored
        ),
        sources_verified=sum(bool(r["verified"]) for r in scored),
    )
    return out


def risk(keys, d):
    g, b = d["genv1"], d["kd"]
    consensus = [k for k in keys if all(d[l][k]["score"] == 1 for l in LANES[1:])]

    def subset(ids):
        return {
            "n": len(ids),
            "genv1": sum(g[k]["score"] for k in ids),
            "kd": sum(b[k]["score"] for k in ids),
            "genv1_pass": sum(g[k]["score"] == 1 for k in ids),
            "cut": sum(g[k]["label"] == "length" for k in ids),
            "genv1_output": med(g[k]["output"] for k in ids),
            "kd_output": med(b[k]["output"] for k in ids),
        }

    result = {
        "consensus": subset(consensus),
        "pass_both": subset([k for k in keys if g[k]["score"] == b[k]["score"] == 1]),
    }
    passed = sorted(
        [k for k in keys if b[k]["score"] == 1], key=lambda k: (b[k]["output"], k)
    )
    result["kd_pass_by_length"] = [
        subset(passed[len(passed) * j // 4 : len(passed) * (j + 1) // 4])
        for j in range(4)
    ]
    for l in ("genv1", "genbio"):
        result[l + "_kd"] = {
            field: sum(d[l][k][field] == b[k][field] for k in keys)
            for field in (
                "input",
                "first",
                "request_context",
                "prompt_tokens",
                "request_tools",
                "first_limit",
                "params",
            )
        }
    if any(b[k]["images"] for k in keys):
        for present in (False, True):
            z = [k for k in keys if bool(b[k]["images"]) == present]
            result["image" if present else "text"] = subset(z)
    return result


def check_judge(u, keys):
    counters = {l: Counter() for l in LANES[:2]}
    old = Counter()
    a = probe(u)
    require(set(a) == set(keys))
    for k in keys:
        for l in LANES[:2]:
            x = a[k][l]
            counters[l]["checked"] += int(x["replayed"])
            counters[l]["retry"] += int(x.get("tries", 0) > 1)
            if x["replayed"] and l == "kd":
                r = read(OLD.ROOT / "rejudge/kd" / (k + ".json"))
                if r["original"] is not None:
                    old[
                        str(r["original"]["score"]) + " -> " + str(r["result"]["score"])
                    ] += 1
    return {"replay": counters, "original_kd_judge_to_common": old}


def spot(d, unit, keys, inspected):
    pool = [
        k
        for k in keys
        if k in inspected and all(d[l][k]["score"] is not None for l in LANES)
    ]
    require(pool)
    k = next((k for k in pool if d["kd"][k]["score"] > d["genv1"][k]["score"]), pool[0])
    return {l: point(d[l][k]) for l in LANES}


def inspection(r, l, view):
    u = r["unit"]
    k = r["key"]
    tr = feature(r, l)
    out = {
        "reader": view["reader"],
        "milestones": view["facts"],
        "compact_at": tr.get("compact_at", []),
        "final_chars": tr["final_chars"],
        "thought_tokens": tr["thought"]["tokens"],
        "visible_tokens": tr["visible_tokens"],
        "actions": tr["actions"]["stats"],
        "flow": feature(r, l, "signals")["flow"],
    }
    if r["identity"]["session"] in probe("stops"):
        out["terminal"] = probe("stops")[r["identity"]["session"]]
    if u in MATH and k in probe("anchors"):
        out["anchors"] = probe("anchors")[k][l]
        out["signaled"] = probe("signaled")[k][l]
    if l == "genbio":
        return out
    names = [u]
    if u in MATH:
        names.extend(["closure_math", "prefix_math"])
    if u == "office":
        names.append("closure_office")
    if u in ("deepswe", "automation"):
        names.append(u + "_actions")
    if u in ("hle_diamond", "mmmu_pro", "browsecomp", "aa_lcr", "aa"):
        names.append(u + "_answers")
    for name in names:
        entry = probe(name)[k][l].copy()
        if name == "office":
            entry.pop("ratio", None)
        if "archive" in entry:
            require(entry.pop("archive") == r["archive"])
        out[name] = entry
    return out


def result(d, u, keys, full):
    unit = {
        "name": NAMES[u],
        "n": len(keys),
        "lanes": {l: lane_summary(d, keys, l) for l in LANES},
        "risk": risk(keys, d),
    }
    for l in LANES[1:]:
        diff = comparison(d, keys, l)
        require(diff["loss"] + diff["gain"] + diff["tie"] == diff["n"])
        if diff["n"] == len(keys):
            require(
                diff["diff"]
                == unit["lanes"]["genv1"]["score"] - unit["lanes"][l]["score"]
            )
        unit[l] = diff
    if full:
        require(
            all(
                n == len(keys)
                for l in LANES[:3:2]
                for n in unit["risk"][l + "_kd"].values()
            )
        )
    if u in ("hle_diamond", "aa", "aa_lcr", "browsecomp"):
        unit["judge"] = check_judge(u, keys)
    for l in LANES[:3]:
        require(unit["lanes"][l]["replay_unequal"] == 0)
    return unit


def primary_summary(d, units):
    binary = [
        k for k, r in d["genv1"].items() if r["unit"] in units and r["unit"] != "aa"
    ]
    common, loss, win = split(binary, d)
    require(len(common) == len(binary))
    labels = {}
    for direction, ids, lane in (("loss", loss, "genv1"), ("gain", win, "kd")):
        labels[direction] = Counter(d[lane][k]["label"] for k in ids)

    def group(u, lab):
        if lab == "length":
            return "length"
        if lab in ("timeout", "step_limit", "tests_timeout"):
            return lab
        if lab == "empty_patch":
            return lab
        if lab == "empty" or (u == "office" and lab == "incorrect"):
            return "check"
        if lab == "tests_failed":
            return "tests_failed"
        return "other_incorrect"

    def bucket(r):
        name = group(r["unit"], r["label"])
        return (
            name
            if name != "check"
            else (
                "other_incorrect"
                if r["ready"] and r["label"] != "empty"
                else "no_answer"
            )
        )

    net = Counter(bucket(d["genv1"][k]) for k in loss)
    net.subtract(bucket(d["kd"][k]) for k in win)
    require(sum(net.values()) == len(loss) - len(win))
    normal = [k for k in binary if all(delivered(d[l][k]) for l in LANES[:2])]
    classified_as_normal = {
        k
        for l, ids in (("genv1", loss), ("kd", win))
        for k in ids
        if bucket(d[l][k]) in {"tests_failed", "other_incorrect"}
    }
    require(classified_as_normal == set(normal) & (set(loss) | set(win)))
    immediate = {
        l: Counter(bucket(d[l][k]) for k in ids)
        for l, ids in (("genv1", loss), ("kd", win))
    }
    require(all(net[k] == immediate["genv1"][k] - immediate["kd"][k] for k in net))

    def group_summary(ks):
        return {
            "n": len(ks),
            "wins": sum(d["genv1"][k]["score"] > d["kd"][k]["score"] for k in ks),
            "losses": sum(d["genv1"][k]["score"] < d["kd"][k]["score"] for k in ks),
            "scores": {l: sum(d[l][k]["score"] for k in ks) for l in LANES[:2]},
        }

    subgroups = {}
    for tag, els in (
        (
            "pure_rules",
            [
                "apex",
                "arxivmath",
                "mmmu_pro",
                "ifbench",
                "deepswe",
                "office",
                "automation",
            ],
        ),
        ("llm", ["hle_diamond", "aa_lcr", "browsecomp"]),
        ("math_and_hle", ["apex", "arxivmath", "hle_diamond"]),
    ):
        group_keys = [k for k in binary if d["genv1"][k]["unit"] in els]
        subgroups[tag] = group_summary(group_keys)
    return {
        "binary_n": len(binary),
        "losses": len(loss),
        "gains": len(win),
        "net_loss": len(loss) - len(win),
        "subgroups": subgroups,
        "total": {l: sum(d[l][k]["score"] for k in binary) for l in LANES[:3]},
        "regular": {
            "n": len(normal),
            "scores": {l: sum(d[l][k]["score"] for k in normal) for l in LANES[:2]},
        },
        "loser_buckets": immediate,
        "labels": labels,
        "lost_by": net,
        "by_unit": {u: -p["kd"]["diff"] for u, p in units.items() if u != "aa"},
    }


def protocol(d, units):
    prompts = probe("prompts")
    schemas = probe("schema")
    trained = read(HERE / "delivery.json")["tool_headers"]
    r = {}
    for u in units:
        ids = [x["identity"]["session"] for x in d["kd"].values() if x["unit"] == u]
        group = [prompts[i] for i in ids]
        tools = [schemas[i] for i in ids if i in schemas]
        require(
            all(
                prompts[x["identity"]["session"]]["context"] == x["request_context"]
                for x in d["kd"].values()
                if x["unit"] == u
            )
        )
        r[u] = {
            "n": len(ids),
            "with_images": sum(x["images"] > 0 for x in group),
            "raw_deltas": Counter(x["delta"] for x in group),
            "schema_hashes": len({x["sha"] for x in tools}),
            "same_as_delivery": sum(x["sha"] in trained for x in tools),
            "matching_domains": sorted(
                {
                    name
                    for x in tools
                    if x["sha"] in trained
                    for name in trained[x["sha"]]["domains"]
                }
            ),
            "schema_sorted_deltas": Counter(
                x["offsets"]["sort_schemas"] for x in tools
            ),
        }
    return r


def historical_control(d, units):
    """Hold the evaluated subset and adjudicator fixed while switching the baseline service."""

    def compare(keys):
        common = [
            k
            for k in keys
            if all(d[l][k]["score"] is not None for l in ("suwen", "kd", "genv1"))
        ]

        def change(left, right):
            values = [d[left][k]["score"] - d[right][k]["score"] for k in common]
            return {
                "lower": sum(v < 0 for v in values),
                "higher": sum(v > 0 for v in values),
                "delta": sum(values),
            }

        return {
            "n": len(common),
            "suwen_vs_kd": change("suwen", "kd"),
            "genv1_vs_kd": change("genv1", "kd"),
            "genv1_vs_suwen": change("genv1", "suwen"),
        }

    pools = {u: [k for k, r in d["genv1"].items() if r["unit"] == u] for u in units}
    binary = [k for u, z in pools.items() if u != "aa" for k in z]
    return {
        "binary": compare(binary),
        "units": {u: compare(z) for u, z in pools.items()},
    }


def additional_audit(d, examples):
    """Same sample identities for the edited traces, plus the separate 256K run."""
    from phases import split_metric

    editing = {}
    for k, records in probe("phases_eval").items():
        tag = d["genv1"][k]["case"][:8]
        if tag not in examples:
            continue
        detail = {}
        for lane, record in records.items():
            if lane not in examples[tag]:
                continue
            row = d[lane][k]
            require(
                examples[tag][lane]["archive_sha256"]
                == record["archive"]
                == row["archive"]
            )
            at = record["marks"].get("write", [None])[0]
            sizes = [v[0] for v in feature(row, lane)["turn_sizes"]]
            summary = {"at": at, "patch": record["patch"]}
            if at:
                summary["thought"] = split_metric(sizes, at)
                summary["turns"] = split_metric([1] * len(sizes), at)
            if record["cuts"]:
                cut = record["cuts"][-1]
                summary["last_replayed_cut"] = {
                    key: v for key, v in cut.items() if key != "arguments"
                }
                summary["last_replayed_cut"]["in_tool_arguments"] = cut["arguments"]
            detail[lane] = summary
        editing[tag] = detail

    repeated = probe("retry")
    notes = probe("retry_cases")
    chosen = {}
    columns = {}
    for k, r in sorted(repeated.items()):
        old = d["genv1"][k]
        tag = old["case"][:8]
        require(old["case"] == r["case"] and old["archive"] == r["readout"]["original"])
        require(r["archive"] == r["readout"]["archive"] and r["unit"] == old["unit"])
        require(r["sample"] == old["sample"] == 1 and k == r["key"])
        if r["unit"] not in columns:
            columns[r["unit"]] = {
                "kd": point(d["kd"][k]),
                "genv1": point(old),
                "retry": point(r),
            }
        if tag in notes:
            require(
                tag in examples
                and examples[tag]["genv1"]["archive_sha256"] == old["archive"]
            )
            item = notes[tag]
            require(
                item["verify"]["archive"] == r["archive"]
                and item["verify"]["reader"]["output_matches"]
            )
            chosen[tag] = {**point(r, True), "readout": r["readout"], **item}
    require(chosen.keys() == notes.keys() and len(columns) == 6)
    return {"editing": editing, "budget_examples": chosen, "budget_columns": columns}


def build(full):
    d = by_lane()
    checks = {}
    units = {}
    inspected = probe("trail")
    for u in ORDER:
        keys = [k for k, v in d["kd"].items() if v["unit"] == u]
        if not set(keys) <= d["genv1"].keys():
            require(not full)
            continue
        require(all(d[l][k]["score"] is not None for k in keys for l in LANES[:3]))
        checks[u] = spot(d, u, keys, inspected)
        units[u] = result(d, u, keys, full)
    holm(units)
    summary = primary_summary(d, units)
    lengths = {}
    for lane in LANES:
        data = sorted(
            r["output"]
            for r in d[lane].values()
            if r["unit"] in units and r["score"] is not None and r["output"] is not None
        )
        lengths[lane] = {
            "n": len(data),
            "avg": statistics.mean(data),
            "p50": med(data),
            "p95": data[math.ceil(0.95 * len(data)) - 1],
        }
    book = {
        "summary": summary,
        "units": units,
        "wire": protocol(d, units),
        "historical_control": historical_control(d, units),
        "lengths": lengths,
        "config": {
            "order_sha256": sha(encoded([vars(s) for s in samples()])),
            "commit": CONFIG["commit"],
            "model_lanes": {l: next(iter(d[l].values()))["model"] for l in d},
            "certified": full,
        },
    }
    examples = {}
    for k, pair in inspected.items():
        if d["genv1"][k]["unit"] not in units:
            continue
        detail = {}
        for l, view in pair.items():
            r = d[l][k]
            require(
                view["archive"] == r["archive"]
                and view["reader"]["output_matches"]
                and view["reader"]["tools"] == r["calls"]
            )
            detail[l] = dict(point(r, True), **inspection(r, l, view))
        tag = d["genv1"][k]["case"][:8]
        require(tag not in examples)
        examples[tag] = detail
    folder = HERE if full else CACHE / "preview"
    if full:
        require(
            all(read(CACHE / (l + ".json"))["certified"] for l in LANES)
            and len(units) == len(ORDER) == 11
        )
        require(
            len({r["identity"]["session"] for v in d.values() for r in v.values()})
            == 4 * 2679
        )
        require(all(r["sample"] == 1 for v in d.values() for r in v.values()))
        book["config"]["task20_comparison_sha256"] = sha(
            (T20 / "comparison.json").read_bytes()
        )
    audit = {"columns": checks, "examples": examples}
    if full:
        audit.update(additional_audit(d, examples))
    save(folder / "pairs.json", book)
    save(folder / "audit.json", audit)
    for u, t in units.items():
        print(
            u,
            t["n"],
            *[t["lanes"][l]["score"] for l in LANES],
            t["kd"]["loss"],
            t["kd"]["gain"],
            round(t["kd"]["pp"], 2),
            format(t["kd"]["p"], ".4g"),
        )
    print("binary net", summary["net_loss"], dict(summary["lost_by"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--final", action="store_true")
    build(p.parse_args().final)
