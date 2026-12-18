"""Summarize the observed delivery, including counterfactual weighting and window policies."""

import math
import statistics
from collections import Counter

from delivery import CAPS
from evidence import CACHE, HERE, REPO, read, require, save


def median(z):
    return statistics.median(z) if z else None


def stats(a):
    ordered = sorted(a)
    if not a:
        return None
    return {
        "p50": median(ordered),
        "p95": ordered[math.ceil(0.95 * len(a)) - 1],
        "maximum": ordered[-1],
    }


def rows():
    files = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )["files"]
    result = []
    for info in files:
        name = info["name"] + ".json"
        base = read(CACHE / "delivery" / name)
        other = read(CACHE / "contract" / name)
        signals = read(CACHE / "signals/teacher" / name)
        require(len(base["rows"]) == len(signals) == len(other["rows"]) == info["rows"])
        require(
            base["calibration"]
            == {
                "turns": 2,
                "control_eos": 2,
                "naive_eos": 3,
                "reordered": True,
                "unpaired_rejected": True,
            }
        )
        require(len(other["checks"]) == 3 and all(other["checks"].values()))
        for x, y in zip(base["rows"], other["rows"], strict=True):
            require(all(x[k] == y[k] for k in ("key", "full", "loss", "turns")))
            x.update(y)
            x["signals"] = signals[x["key"]]
            stats_ = x["control_totals"]
            require(
                x["loss"]
                == x["reasoning"]
                + 2 * x["turns"]
                + x["final_text"]
                + stats_["call_body"]
            )
            require(
                x["reasoning"] == stats_["reasoning"]
                and x["final_text"] == stats_["response"]
            )
            require(
                stats_["tool_turns"] == x["turns"] - 1 and stats_["eos"] == x["turns"]
            )
            result.append(x)
    require(len(result) == len({x["key"] for x in result}) == 7146)
    return result


def total(g, k):
    return sum(x[k] for x in g)


def window(g, cap):
    z = [x for x in g if x["full"] > cap]
    lost, unclosed, last, visible = [
        sum(x["cuts"][str(cap)][j] for x in z) for j in range(4)
    ]
    return {
        "over": len(z),
        "old_over": sum(x["k3_len"] > cap for x in g),
        "new_over": sum(x["k3_len"] <= cap for x in z),
        "new_under": sum(x["k3_len"] > cap >= x["full"] for x in g),
        "if_prefix_loss": lost,
        "if_drop_entire": total(z, "loss"),
        "affected_eos": unclosed,
        "final_turn_absent": last,
        "no_visible_start": visible,
        "if_prefix_retained": total(g, "loss") - lost,
    }


def describe(g):
    def frac_top(n):
        return sum(
            sorted((v["loss"] for v in g), reverse=True)[: math.ceil(n * len(g))]
        ) / total(g, "loss")

    sums = "full loss k3_len k3_loss k3_image reasoning final_text turns final_turn nonlast_loss images image_tokens empty_final empty_think tool_only mixed_args reorder parallel preamble tool_message_count k3_hit_eos k3_overlap k3_overflow error_mark_loss error_mark_turns"
    d = {key: total(g, key) for key in sums.split()}
    count = lambda field: sum(bool(r[field]) for r in g)
    d.update(
        rows=len(g),
        declared=count("tool_decl"),
        with_tools=count("tool_message_count"),
        with_image=count("images"),
        with_tool_image=count("tool_image"),
        command_commit=sum(bool(x["actions"]["tags"].get("commit")) for x in g),
        read=sum(bool(x["tools"].get("read")) for x in g),
        edit=sum(bool(x["tools"].get("edit")) for x in g),
        write=sum(bool(x["tools"].get("write")) for x in g),
        call_body=sum(x["control_totals"]["call_body"] for x in g),
        control_labels=2 * d["turns"],
        top_tenth_share=round(frac_top(0.1), 6),
        with_error_mark=count("error_mark_turns"),
        with_repeated_calls=sum(
            bool(x["actions"]["stats"].get("repeated_calls")) for x in g
        ),
        with_compaction=count("compacted"),
        with_empty_think=count("empty_think"),
        with_zero_system=count("no_system"),
        schema_header_counts=Counter(
            "/".join(map(str, (x["header_open"], x["header_close"], x["header_dsml"])))
            for x in g
        ),
        same_old_mask=count("k3_same"),
        text_disagreement=count("mismatch"),
        tokens_disagreement=len(g) - count("plain_match"),
        default_jinja_other=len(g) - count("default_effort_only"),
        special_in_content=count("controls"),
        parse_errors=count("roundtrip"),
        above_32768_thinking=sum(x["max_think"] > 32768 for x in g),
        boxed_finals=sum(x["signals"]["final"]["box"] for x in g),
        visible_confidence=sum(x["signals"]["final"]["conf"] is not None for x in g),
    )
    d["distribution"] = {
        field: stats([x[field] for x in g])
        for field in (
            "loss",
            "full",
            "turns",
            "max_think",
            "final_text",
            "tool_message_count",
        )
    }
    d["cuts"] = {str(cap): window(g, cap) for cap in CAPS}
    if any(x["tools"].get("bash") for x in g):
        d["git"] = {
            source: Counter(
                k for x in g for k, y in x["signals"].get(source, {}).items() if y
            )
            for source in ("system", "user", "think", "answer")
        }
        d["test_ops"] = {
            name: {
                "rows": sum(
                    bool(x["signals"].get("test_changes", {}).get(name)) for x in g
                ),
                "total": sum(
                    x["signals"].get("test_changes", {}).get(name, 0) for x in g
                ),
            }
            for name in (
                "attempts",
                "unparsed",
                "hunks",
                "edit",
                "write",
                "write_test",
                "insert",
                "test_def",
                "removed_check",
                "replaced_check",
            )
        }
    return d


def weights(g, reason_weight=1, equal_rows=False):
    by_domain = Counter()
    by_part = Counter()
    for v in g:
        body = {
            "reasoning": v["reasoning"] * reason_weight,
            "tool_and_preamble": v["control_totals"]["call_body"],
            "final_visible": v["final_text"],
            "controls": 2 * v["turns"],
        }
        s = sum(body.values())
        norm = s if equal_rows else 1
        for key, val in body.items():
            by_part[key] += val / norm
        by_domain[v["item"]] += s / norm
    weight = sum(by_domain.values())

    def normed(cnt):
        return {k: round(n / weight, 7) for k, n in sorted(cnt.items())}

    return {
        "total_weight": weight,
        "share": normed(by_part),
        "domains": normed(by_domain),
    }


def final_positions(data):
    """Compare the displayed answer transition's absolute position and its within-turn depth."""
    for row in data:
        lo, mid, hi = row["last"]
        require(
            0 < lo <= mid < hi == row["full"]
            and hi - mid - 2 == row["final_text"]
            and mid - lo <= row["max_think"]
        )
    result = {}
    for level in (8192, 16384, 32768, 65536, 98304, 122986, 131072):
        deep = [x for x in data if x["last"][1] - x["last"][0] > level]
        late = [x for x in data if x["last"][1] > level]
        result[str(level)] = {
            "late_rows": len(late),
            "late_domains": Counter(x["item"] for x in late),
            "deep_rows": len(deep),
            "deep_domains": Counter(x["item"] for x in deep),
            "deep_no_tool": sum(not x["tool_decl"] for x in deep),
            "any_turn": sum(x["max_think"] > level for x in data),
        }
    return result


def main():
    from selection import order_check, retention_summary, tool_headers

    data = rows()
    names = sorted({v["item"] for v in data})
    label_map = dict(sorted({(r["dataset"], r["item"]) for r in data}))
    require(len(names) == len(label_map) == 16 and sorted(label_map.values()) == names)
    require(all(label_map[r["dataset"]] == r["item"] for r in data))
    headers, markers = tool_headers(data)
    book = {
        "dataset_to_domain": label_map,
        "total": describe(data),
        "domains": {n: describe([v for v in data if v["item"] == n]) for n in names},
        "selection": retention_summary(data),
        "final_positions": final_positions(data),
        "file_order": order_check(data),
        "tool_headers": headers,
        "stored_markers": markers,
        "weighting": {
            "uniform_tokens": weights(data),
            "uniform_examples": weights(data, equal_rows=True),
            "half_reasoning": weights(data, 0.5),
            "quarter_reasoning": weights(data, 0.25),
        },
    }
    top = book["total"]
    require(
        (top["k3_len"], top["k3_loss"], top["turns"], top["tool_message_count"])
        == (120564672, 52213797, 38120, 61485)
    )
    require(
        not any(
            top[name]
            for name in (
                "reorder",
                "parse_errors",
                "special_in_content",
                "text_disagreement",
                "tokens_disagreement",
                "empty_final",
            )
        )
    )
    require(top["loss"] == sum(x["loss"] for x in book["domains"].values()))
    save(HERE / "delivery.json", book)
    print(len(names), top["rows"], top["full"], top["loss"])


if __name__ == "__main__":
    main()
