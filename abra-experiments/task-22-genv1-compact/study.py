"""DeepSWE follow-up. Summarize request limits, exact re-reads and paired outcomes."""

import statistics
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from analyze import (
    BASE,
    LOCAL,
    REF,
    behavior,
    cm,
    encoded,
    ev,
    freeze,
    read,
    read_packet,
    remote,
    require,
    sha,
)
from experiment import abra, analysis_host, audit, campaign, ledger


def requests(folder, s, row, entry):
    _, a, queries = read_packet(folder, s)
    require(row["requests"] == len(queries))
    caps, long = [], []
    first = None
    query = None
    for tag, event in a["wire"]:
        if tag == "abra.request":
            query = event
            audit.check_params(event["params"], entry, event["output_limit"])
            caps.append(event["output_limit"])
        if tag != "abra.response":
            continue
        require(query is not None)
        reason = event.get("reasoning", {}).get("reasoning_content")
        if first is None:
            first = reason
        n = event.get("prompt_tokens") or 0
        if n > 320000:
            long.append([n, query["output_limit"], event.get("finish_reason")])
        query = None
    require(first and first != sha(b""))
    return {
        "first_hash": first,
        "min": min(caps),
        "clamped": sum(n < 65536 for n in caps),
        "long": long,
        "first_input": row["positions"][0][0],
    }


def local(name):
    records = read(LOCAL / "derived" / name / "samples.json")
    rows = [r for r in behavior(name, records) if r["unit"] == "deepswe"]
    require(len(rows) == 113)
    batch = BASE if name == REF else LOCAL / ("t22-" + name) / ("t22-" + name + "-main")
    cfg = read(batch / "config.json")
    analysis_host.configure(cfg)
    entry = abra.entry(cfg, read(batch / "schedule.json"), "deepswe", tools=True)
    sample = {
        ev.sample_key(s): s
        for s in ledger.manifest(batch, campaign.BASE, archived=True)
        if s.dataset == "deepswe"
    }
    require(list(sample) == [r["key"] for r in rows])
    root = LOCAL / "derived" / name / "study"

    def part(i):
        path = root / f"{i:03d}.json"
        group = rows[i : i + 24]
        if not path.exists():
            if name == REF:
                source = read(ev.CACHE / "probes/deepswe_actions.json")
            else:
                fields = (
                    "key",
                    "identity",
                    "sources",
                    "turns",
                    "model",
                    "answer_hash",
                    "unit",
                    "archive",
                )
                bindings = {r["key"]: {name: {k: r[k] for k in fields}} for r in group}
                source = remote.process(
                    "execution", encoded([ev.HOST_ROOT, bindings]), tokenize=False
                )
            detail = {}
            for row in group:
                key = row["key"]
                x = source[key][name]
                require(
                    x["archive"] == row["archive"]
                    and x["compactions"] == row["compactions"]
                )
                reading = x["follow"]["reading"]
                require(row["same"] == reading["by_kind"].get("same_text", 0))
                detail[key] = {
                    "archive": row["archive"],
                    "requests": requests(batch, sample[key], row, entry),
                    "kinds": reading["by_kind"],
                    "counts": reading["counts"],
                    "pre": x["pre_cut"],
                    "claim": x["final_claim"],
                    "retained": len(x["retained"]),
                    "post_calls": x["calls_to_end"],
                    "passed": x["clean_signals"],
                    "first_test": x["first_test"],
                    "last_test": x["last_test"],
                    "first_change": x["follow"]["first_change"],
                    "recovered": x["follow"]["same_command_recovery"],
                    "mentions": x["mentions"],
                    "explicit": x["explicit"],
                }
            freeze(path, detail)
        data = read(path)
        require(all(data[r["key"]]["archive"] == r["archive"] for r in group))
        return data

    with ThreadPoolExecutor(2) as pool:
        extra = {
            k: v
            for group in pool.map(part, range(0, len(rows), 24))
            for k, v in group.items()
        }
    return [dict(r, detail=extra[r["key"]]) for r in rows]


def levels(rows):
    return {
        "n": len(rows),
        "score": sum(r["score"] for r in rows),
        "attempts": sum(bool(r["commit_attempts"]) for r in rows),
        "submitted": sum(bool(r["patch"]["patch_bytes"]) for r in rows),
        "empty": sum(r["label"] == "empty_patch" for r in rows),
        "clean": sum(bool(r["post_edit_clean"]) for r in rows),
    }


def windows(rows):
    return [sum(r["around"][i]["half"] for r in rows) for i in range(3)]


def measures(rows):
    req = [r["detail"]["requests"] for r in rows]
    extra = [v for x in req for v in x["long"]]
    follow = [r["pass_follow"] for r in rows if r["pass_follow"]]
    cues = [r for r in rows if r["absent"]]
    prefix = [
        t for r in rows for t in r["positions"][: (r["compactions"] or [None])[0]]
    ]
    post = [
        t
        for r in rows
        if r["compactions"]
        for t in r["positions"][r["compactions"][0] :]
    ]
    return {
        "case_count": len(rows),
        "termination": Counter(r["term"] for r in rows),
        "http": sum((Counter(r["http"]) for r in rows), Counter()),
        "minimum": min(x["min"] for x in req),
        "clamped": sum(x["clamped"] for x in req),
        "above_320k": {
            "cases": sum(bool(x["long"]) for x in req),
            "n": len(extra),
            "min_limit": min((v[1] for v in extra), default=None),
            "full": sum(v[1] == 65536 for v in extra),
            "max_input": max((v[0] for v in extra), default=None),
            "finish": Counter(str(v[2]) for v in extra),
        },
        "before_first": cm.metrics(prefix),
        "after_first": cm.metrics(post) if post else None,
        "medians": {
            k: statistics.median(r[k] for r in rows)
            for k in (
                "first_thought",
                "thought",
                "output",
                "requests",
                "calls",
                "compact",
                "reads",
                "test_signals",
                "duration_ms",
            )
        },
        "repeated_thought": [sum(r["repeat"][i] for r in rows) for i in (0, 1)],
        "max_repeat": max(r["repeat"][2] for r in rows),
        "reads": sum((Counter(r["detail"]["kinds"]) for r in rows), Counter()),
        "read_counts": sum((Counter(r["detail"]["counts"]) for r in rows), Counter()),
        "tests": sum(r["test_signals"] for r in rows),
        "test_failures": sum(r["failure_signals"] for r in rows),
        "mismatches": sum(r["edit_mismatches"] for r in rows),
        "post_first_green": {
            "n": len(follow),
            "new_failure": sum(o["another_failure"] for o in follow),
            "calls": sum(o["calls"] for o in follow),
            "median_calls": statistics.median(o["calls"] for o in follow)
            if follow
            else None,
            "writes": sum(o["writes"] for o in follow),
        },
        "missing_cue": {
            "outcomes": levels(cues),
            "pre": sum(bool(r["detail"]["pre"]) for r in cues),
            "post": sum(bool(r["after_cut"]) for r in cues),
        },
        "empty_patch": {
            "post_edit_clean": sum(
                bool(r["post_edit_clean"]) for r in rows if r["label"] == "empty_patch"
            ),
            "post_cut_mention": sum(
                bool(r["after_cut"]) for r in rows if r["label"] == "empty_patch"
            ),
        },
        "outcomes_by_cuts": {
            k: levels([r for r in rows if min(r["compact"], 3) == k]) for k in range(4)
        },
    }


def paired(old, rows):
    pairs = list(zip(old, rows, strict=True))
    require(all(x["key"] == y["key"] and x["first"] == y["first"] for x, y in pairs))
    dual = [
        (x, y)
        for x, y in pairs
        if x["patch"]["patch_bytes"] and y["patch"]["patch_bytes"]
    ]
    cuts = [(x, y) for x, y in pairs if x["around"] and y["around"]]
    aligned = [
        (x, y)
        for x, y in pairs
        if x["detail"]["requests"]["first_input"]
        == y["detail"]["requests"]["first_input"]
    ]

    def score(p):
        return {
            "n": len(p),
            "ref": sum(x["score"] for x, y in p),
            "new": sum(y["score"] for x, y in p),
            "wins": sum(x["score"] < y["score"] for x, y in p),
            "losses": sum(x["score"] > y["score"] for x, y in p),
        }

    return {
        "first_input_equal": len(aligned),
        "first_thought_identical": sum(
            x["detail"]["requests"]["first_hash"]
            == y["detail"]["requests"]["first_hash"]
            for x, y in pairs
        ),
        "both_submitted": score(dual),
        "gained_patch": score(
            [
                (x, y)
                for x, y in pairs
                if y["patch"]["patch_bytes"] and not x["patch"]["patch_bytes"]
            ]
        ),
        "lost_patch": score(
            [
                (x, y)
                for x, y in pairs
                if x["patch"]["patch_bytes"] and not y["patch"]["patch_bytes"]
            ]
        ),
        "both_windows": {"n": len(cuts), "counts": [windows(g) for g in zip(*cuts)]},
        "fewer_calls": score([(x, y) for x, y in pairs if x["calls"] > y["calls"]]),
        "shorter": score([(x, y) for x, y in pairs if x["output"] > y["output"]]),
        "no_timeout": score(
            [
                (x, y)
                for x, y in pairs
                if all(v["label"] not in ("timeout", "tests_timeout") for v in (x, y))
            ]
        ),
        "lost_to": Counter(y["label"] for x, y in pairs if x["score"] > y["score"]),
        "won_from": Counter(x["label"] for x, y in pairs if x["score"] < y["score"]),
    }


if __name__ == "__main__":
    for name in sys.argv[1:]:
        data = local(name)
        result = measures(data)
        if name != REF:
            result["paired"] = paired(local(REF), data)
        if name == "medium":
            result["versus_high"] = paired(local("high"), data)
        freeze(LOCAL / f"study-{name}.json", result)
        print(
            name,
            result["above_320k"],
            result.get("paired", {}).get("both_submitted"),
            flush=True,
        )
