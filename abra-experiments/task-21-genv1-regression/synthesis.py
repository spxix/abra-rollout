"""Reconcile the closed Task-20/22 experiments with the read-only Task-21 probes."""

import argparse
import base64
import hashlib
import json
import math
import subprocess
import sys
import tarfile
from collections import Counter
from pathlib import Path
from statistics import median

import evidence as ev
from compact import ARMS, HARNESS, STUDENTS, VARIANTS, arm_rows
from phases import CAP, weights

ROOT = ev.HERE
T22 = ROOT.parent / "task-22-genv1-compact"
sys.path.append(str(T22))
import context_metrics as cm

need = ev.require
read = ev.read
ORIGINAL = "kd"  # ledger key
SOFTWARE = "deepswe"
CASES = (
    "59a1fe75",
    "90f5931e",
    "ce74c5fa",
    "2b68a7ed",
    "dd0d22e9",
    "4c23752d",
    "7d23475a",
    "8fc1a130",
    "e47c4883",
)


def probe(name):
    return read(ev.CACHE / "probes" / (name + ".json"))


def runtime():
    """Check each source pin and the Pi files used by the no-network fixture."""
    base = ev.REPO.parent / "AbraNext"
    revisions = [read(ev.MAIN.parent / "build.json")["commit"]]
    revisions += [
        read(T22 / ("t22-" + arm) / "build.json")["commit"] for arm in VARIANTS
    ]
    need(revisions[0] == revisions[3] == revisions[4] == HARNESS)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(base), *args])

    pins = {
        git("rev-parse", rev + ":package-lock.json").decode().strip()
        for rev in revisions
    }
    need(len(pins) == 1)
    pkg = "node_modules/@earendil-works/pi-coding-agent"
    lock = json.loads(git("show", HARNESS + ":package-lock.json"))["packages"][pkg]
    need(lock["version"] == read(base / pkg / "package.json")["version"] == "1.0.0")
    sha512 = base64.b64decode(lock["integrity"].removeprefix("sha512-")).hex()
    artifact = (
        Path.home()
        / ".npm/_cacache/content-v2/sha512"
        / sha512[:2]
        / sha512[2:4]
        / sha512[4:]
    )
    need(hashlib.sha512(artifact.read_bytes()).hexdigest() == sha512)
    files = [
        "compaction/compaction.js",
        "compaction/utils.js",
        "session-manager.js",
        "agent-session.js",
    ]
    with tarfile.open(artifact) as archive:
        for file in files:
            need(
                archive.extractfile("package/dist/core/" + file).read()
                == (base / pkg / "dist/core" / file).read_bytes()
            )
    text = base / pkg / "node_modules/@earendil-works/pi-ai/dist/utils/text.js"
    need(
        ev.sha(text.read_bytes())
        == "95037d5b787075ffb951cdeaf3b93aeb89735d10b31b82e19d2921f505ac2b04"
    )
    result = json.loads(
        subprocess.check_output(["node", str(ROOT / "check_compact.mjs")])
    )
    need(result["history"] == result["prefix"] and len(result["history"]) == 7)
    return {
        "harness": HARNESS,
        "lock": pins.pop(),
        "pi": lock["version"],
        "both_paths": result["history"],
    }


def mass(positions):
    m = cm.metrics(positions)
    return {k: m[k] for k in ("tokens", "mean", "ge200k_pct")}


def teachers():
    records = probe("compact_train")
    need(records["harness"] == [HARNESS] * 10)
    swe = [r for r in records["rows"] if r["item"] == "swe_rebench"]
    kept = [r for r in swe if r["stage"] == "retained"]
    tools = {r["tools"] for r in kept}
    need(len(swe) == 459 and len(kept) == 344 and len(tools) == 1)

    def group(rows):
        cuts = [c for r in rows for c in r["cuts"]]
        need(all(len(r["cuts"]) <= 1 for r in rows))
        need(
            all(
                c["next"] == c["visible"]
                and not c["full_match"]
                and not c["body_match"]
                for c in cuts
            )
        )
        return [
            len(rows),
            len(cuts),
            sum(c["next"] for c in cuts),
            sum(c["after"] for c in cuts),
            sum(c["calls"] for c in cuts),
        ]

    by_stage = {
        stage: group([r for r in swe if r["stage"] == stage])
        for stage in sorted({r["stage"] for r in swe})
    }
    ph = probe("phases_train")
    need(set(ph) == {r["projection"] for r in kept} and CAP == 400000)
    for r in kept:
        need(r["turns"] == len(r["positions"]) == len(ph[r["projection"]]["spans"]))
        need(
            r["platform"]
            == sum(d for _, d in r["positions"])
            + sum(c["summary_out"] for c in r["cuts"])
        )
        for c in r["cuts"]:
            need(c["body_chars"] > 0 and c["after"] == r["turns"] - c["at"])
            if c["next"]:
                need(c["at"] == c["removed"] + c["replayed"])
    out = {
        "delivered": records["n"],
        "affected": records["affected"],
        "tools": tools.pop(),
        "columns": ["rows", "cuts", "continued", "turns_after", "calls_after"],
        "screen": by_stage,
        "turns": sum(r["turns"] for r in kept),
        "calls": sum(r["calls"] for r in kept),
        "main": mass([pos for r in kept for pos in r["positions"]]),
        "summary_tokens": sum(c["summary_out"] for r in kept for c in r["cuts"]),
    }
    for key in ("target", "thought"):
        post = 0
        positions = []
        for r in kept:
            data = ph[r["projection"]]
            spans = weights(data)[key]
            positions.extend(
                (v[0], n) for v, n in zip(data["spans"], spans, strict=True) if n
            )
            if r["cuts"]:
                post += sum(spans[r["cuts"][0]["at"] :])
        out[key] = {**mass(positions), "after": post}
    return out


def task20(lanes):
    original = read(ev.T20 / "comparison.json")
    more = read(ev.T20 / "budget-256k/comparison.json")
    paired = read(ROOT / "pairs.json")
    g = lanes["genv1"]
    old = lanes[ORIGINAL]
    need(paired["config"]["commit"] == HARNESS and paired["config"]["certified"])
    need(
        set(original["results"]) == set(more["results"]) == set(ev.ORDER)
        and len(g) == 2679
    )
    for unit in ev.ORDER:
        for lane in ev.LANES:
            row = original["results"][unit][lane]
            stats = paired["units"][unit]["lanes"][lane]
            need(
                all(
                    row[key] == more["results"][unit][lane][key]
                    for key in (
                        "n",
                        "score",
                        "scored",
                        "lengths",
                        "failures",
                        "pending",
                    )
                )
            )
            need((row["score"], row["scored"]) == (stats["score"], stats["scored"]))
        need(
            more["results"][unit]["simulated"]["score"]
            == original["results"][unit]["genv1"]["score"]
            + more["recovery"].get(unit, {}).get("net", 0)
        )
    all_binary = [k for k, r in g.items() if r["unit"] != "aa"]
    no_compact = [
        k for k in all_binary if not g[k]["compactions"] and not old[k]["compactions"]
    ]

    def compare(keys):
        return [
            len(keys),
            sum(old[k]["score"] for k in keys),
            sum(g[k]["score"] for k in keys),
        ]

    retry = more["all_selected"]
    need(
        retry["old_output"] == 131072 * retry["n"]
        and retry["retruncated_output"] == 262144 * retry["length"]
    )
    need(retry["output"] - retry["old_output"] == retry["delta"])
    need(len(more["recovery"]) == 6 and retry["n"] == 543)
    return {
        "columns": ["n", "original", "genv1"],
        "binary": compare(all_binary),
        "both_no_cut": compare(no_compact),
        "supplement": {
            k: retry[k]
            for k in (
                "n",
                "normal",
                "empty",
                "length",
                "correct",
                "correct_above_128k",
                "delta",
            )
        },
        "recut_extra": retry["retruncated_output"] // 2,
        "original_output": original["total"]["genv1"]["total"],
        "simulated_output": more["total"]["simulated"]["total"],
    }


def submitted(row):
    # Includes patches with a verification timeout. A verdict is stricter than a patch.
    return row["label"] in {"correct", "tests_failed", "tests_timeout"}


def contrast(base, rows):
    both = [k for k in rows if submitted(base[k]) and submitted(rows[k])]

    def delta(keys):
        return sum(rows[k]["score"] - base[k]["score"] for k in keys)

    changed = [k for k in rows if submitted(rows[k]) != submitted(base[k])]
    need(delta(rows) == delta(both) + delta(changed))
    return {
        "paired": len(both),
        "quality": delta(both),
        "delivery": delta(changed),
        "won": sum(rows[k]["score"] > base[k]["score"] for k in rows),
        "lost": sum(rows[k]["score"] < base[k]["score"] for k in rows),
    }


def before(r, turn):
    return sum(t[0] for t in r["turns"][:turn])


def progress(base, rows):
    counts = Counter()
    for key, r in rows.items():
        budget = base[key]["output"]
        edit = r["marks"]["write"]
        cut = r["cuts"]
        counts["observed"] += bool(edit)
        counts["before_edit"] += bool(cut and edit and cut[0]["at"] < edit[0])
        counts["cut_no_edit"] += bool(cut and not edit)
        if edit and before(r, edit[0]) <= budget:
            counts["finished"] += 1
        elif edit and before(r, edit[0] - 1) < budget:
            counts["within"] += 1
        elif before(r, len(r["turns"])) >= budget:
            counts["not_started"] += 1
            if not cut or before(r, cut[0]["at"]) > budget:
                counts["no_cut_yet"] += 1
        else:
            counts["short_unedited"] += 1
    need(
        sum(counts[k] for k in ("finished", "within", "not_started", "short_unedited"))
        == len(base)
    )
    return counts


def events(rows):
    return [c for r in rows.values() for c in r["cuts"]]


def rereads(rows):
    reads = Counter()
    for r in rows.values():
        reads.update(r["reads"])
    early = [
        (e, r["cuts"][e["cut"] - 1])
        for r in rows.values()
        for e in r["early"]
        if e["gone"]
    ]
    need(len(early) == sum(c["first5_old_match"] for c in events(rows)))
    e = [z for z, c in early]
    return {
        "all": reads["all"],
        "same": reads["exact"],
        "gone": reads["lost"],
        "first5": sum(min(5, c["next_reads"]) for c in events(rows)),
        "matches": len(e),
        "long_body": sum(c["body"] > 1000 for z, c in early),
        "strict_name": sum(z["filename"] and z["strict"] for z in e),
        "third_or_more": sum(z["seen"] >= 3 for z in e),
        **{
            key: sum(bool(z[key]) for z in e)
            for key in (
                "filename",
                "whole_name",
                "path",
                "file_list",
                "strict",
                "lines",
                "body_cover",
                "content_in_body",
                "retained_copy",
                "used_in_5",
                "specific_5",
                "specific",
                "exact_again",
            )
        },
    }


def blank_index(r):
    return next((i for i, c in enumerate(r["cuts"]) if not c["body"]), None)


def handoff(rows, refs):
    cuts = events(rows)
    last = [
        (k, r["cuts"][-1])
        for k, r in rows.items()
        if r["cuts"] and r["cuts"][-1]["next"]
    ]
    missing = [k for k, c in last if not c["context"] and not c["assistant"]]
    blank = [k for k, r in rows.items() if blank_index(r) is not None]
    body = [c for c in cuts if not c["body"]]
    need(all(c["complete_context"] == c["next"] for c in cuts))
    need(
        all(c["http200"] and c["headers"] == 1 and not c["stream_record"] for c in body)
    )
    return {
        "n": len(cuts),
        "resumed": sum(c["next"] for c in cuts),
        "no_cue": sum(not c["cue"] for c in cuts),
        "body_no_cue": sum(not c["body_cue"] for c in cuts),
        "blank": len(body),
        "blank_rows": len(blank),
        "blank_then_resume": sum(c["next"] for c in body),
        "last_missing": len(missing),
        "of_missing_empty": sum(refs[k]["label"] == "empty_patch" for k in missing),
        "of_missing_prior_blank": len(set(missing) & set(blank)),
        "last_missing_even_tools": sum(not c["in_context"] for k, c in last),
        "blank_outcomes": Counter(refs[k]["label"] for k in blank),
    }


def compare_arms(arm, rows, refs, old, base):
    z = read(T22 / (arm + ".json"))[SOFTWARE]
    detail = read(T22 / ("study-" + arm + ".json"))
    official = {
        r["key"]: r
        for r in read(T22 / "derived" / arm / "samples.json")
        if r["unit"] == SOFTWARE
    }
    extra = Counter()
    for key, r in rows.items():
        s = official[key]
        need(
            (s["archive"], s["label"], s["score"])
            == (refs[key]["archive"], refs[key]["label"], refs[key]["score"])
        )
        need(bool(r["git"]) == submitted(s))
        cost = s["platform_total"] - s["output"] - sum(c["output"] for c in r["cuts"])
        surplus = s["http"]["200"] - s["requests"] - len(r["cuts"])
        need((cost, surplus) in {(0, 0), (8192, 1), (13107, 1)})
        if cost:
            extra[str(cost)] += 1
    reads = rereads(rows)
    hand = handoff(rows, refs)
    swe = z["swe"]
    need(
        hand["n"] == z["compact"]
        and hand["last_missing"] == swe["no_commit_cue"]
        and hand["of_missing_empty"] == swe["missing_empty"]
    )
    need(
        reads["all"] == swe["reads"]
        and reads["same"] == swe["same"]
        and reads["gone"] == detail["read_counts"]["dropped_origin"]
    )
    need(
        sum(submitted(r) for r in refs.values()) == swe["tested_nonempty"]
        and sum(r["score"] for r in refs.values()) == z["full"]
    )
    need(
        sum(r["output"] for r in refs.values()) == z["output"]
        and sum(r["calls"] for r in refs.values()) == z["calls"]
    )
    threshold = {"200k": 200000, "380k": 380000}.get(arm, 303616)
    need(all(c["before_tokens"] > threshold for c in events(rows)))
    delta = contrast(base, refs)
    if arm in VARIANTS:
        p = detail["paired"]
        need(p["first_input_equal"] == 113 and not p["first_thought_identical"])
        need(p["both_submitted"]["n"] == delta["paired"])
        need(
            p["both_submitted"]["new"] - p["both_submitted"]["ref"] == delta["quality"]
        )
        need(p["gained_patch"]["new"] - p["lost_patch"]["ref"] == delta["delivery"])
    return {
        "pass": z["full"],
        "submitted": swe["tested_nonempty"],
        "empty": swe["empty"],
        "mean": z["mean"],
        "ge200": z["ge200k_pct"],
        "output": z["output"],
        "calls": z["calls"],
        "original": contrast(old, refs),
        "default": delta,
        "progress": progress(old, rows),
        "handoff": hand,
        "read": reads,
        "extra_http_by_output": extra,
    }


def checkpoints(arms, refs):
    """Match at first blank with a later request. Never require a clean future in controls."""
    records = [(l, k, r) for l in STUDENTS for k, r in arms[l].items()]
    targets = []
    risk = []

    def stage(r, c):
        t = c["at"]
        return (any(v <= t for v in r["marks"]["write"]), any(v <= t for v in r["git"]))

    for l, k, r in records:
        for i, c in enumerate(r["cuts"]):
            if not c["next"]:
                break
            row = (l, k, i, stage(r, c), before(r, c["at"]), c["at"])
            if not c["body"]:
                targets.append(row)
                break
            risk.append(row)

    def match(same):
        chosen = []
        for lane, key, i, state, total, t in targets:

            def distance(z, amount=total, at=t):
                return abs(math.log(z[4] / amount)), abs(z[5] - at), z[0], z[1]

            pool = [
                z
                for z in risk
                if z[2] == i
                and z[3] == state
                and (key == z[1]) == (same == "item")
                and (lane == z[0]) == (same == "config")
            ]
            if pool:
                ctrl = min(pool, key=distance)
                chosen.append((total, ctrl))
        rows = [refs[z[0]][z[1]] for _, z in chosen]
        return {
            "pairs": len(chosen),
            "distinct": len({z[:2] for _, z in chosen}),
            "submitted": sum(map(submitted, rows)),
            "passed": sum(r["score"] for r in rows),
            "later_blank": sum(
                blank_index(arms[z[0]][z[1]]) is not None for _, z in chosen
            ),
            "target_median": median(n for n, _ in chosen),
            "control_median": median(z[4] for _, z in chosen),
        }

    selected = [(l, k, r) for l, k, r in records if blank_index(r) is not None]
    exposed = [(l, k, arms[l][k], arms[l][k]["cuts"][i]) for l, k, i, *_ in targets]
    empty = [(l, k, r) for l, k, r in records if refs[l][k]["label"] == "empty_patch"]
    need(all(not r["git"] and not submitted(refs[l][k]) for l, k, r in selected))
    need(all(r["end"]["reason"] == "stop" for _, _, r in empty))

    def ends(rows):
        return {
            "n": len(rows),
            "visible": sum(r["end"]["text"] > 0 for _, _, r in rows),
            "dsml": sum(r["end"]["suffix"] for _, _, r in rows),
        }

    return {
        "cases": len({k for l, k, r in selected}),
        "all": len(selected),
        "exposed": len(targets),
        "before": sum(c["before"] for l, k, r, c in exposed),
        "post": sum(bool(c["post_mention"]) for l, k, r, c in exposed),
        "remaining_median": median(c["remaining"] for l, k, r, c in exposed),
        "outcomes": Counter(refs[l][k]["label"] for l, k, r, c in exposed),
        "all_empty_patches": ends(empty),
        "after_blank": ends(
            [
                (l, k, r)
                for l, k, r, c in exposed
                if refs[l][k]["label"] == "empty_patch"
            ]
        ),
        "same_item": match("item"),
        "same_config": match("config"),
    }


def failure_sets(lane, key, ref):
    """Compare only the hashes of test identifiers in independent verifier logs."""
    s = ev.lookup()[key]
    root = (
        ev.MAIN
        if lane == "genv1"
        else T22 / ("t22-" + lane) / ("t22-" + lane + "-main")
    )
    v = read(root / s.path / "verification.json")
    need(v["identity"] == ref["patch"]["verify"])
    packet = (
        ev.archive.packet(root, s, "verify") / v["identity"]["run"] / "files/ctrf.json"
    )
    raw = packet.read_bytes()
    need(ev.sha(raw) == v["files"]["ctrf.json"])
    tests = json.loads(raw)["results"]["tests"]
    universe = {ev.sha(t["name"].encode()) for t in tests}
    failed = {ev.sha(t["name"].encode()) for t in tests if t["status"] != "passed"}
    counts = [ref["patch"][tag] for tag in ("f2p", "p2p")]
    need(len(failed) == sum(n - hits for hits, n in counts))
    return universe, failed


def recurring(refs):
    out = Counter()
    for k in refs["genv1"]:
        attempts = [
            (l, refs[l][k]) for l in STUDENTS if refs[l][k]["label"] == "tests_failed"
        ]
        if len(attempts) < 2:
            continue
        runs = [failure_sets(l, k, r) for l, r in attempts]
        need(all(scope == runs[0][0] for scope, missing in runs))
        missed = [m for scope, m in runs]
        size = sum(map(len, missed))
        common = len(set.union(*missed)) < size
        out["eligible"] += 1
        out["patches"] += len(runs)
        out["any_overlap"] += common
        out["intersection"] += bool(set.intersection(*missed))
        out["identical"] += all(m == missed[0] for m in missed)
        out["solved"] += any(refs[l][k]["score"] for l in STUDENTS)
        out["original"] += refs[ORIGINAL][k]["score"]
        # Exclude regressions and cases where the target count forces an overlap.
        if all(
            r["patch"]["p2p"][0] == r["patch"]["p2p"][1]
            and r["patch"]["f2p"][1] >= size
            for l, r in attempts
        ):
            out["unforced"] += 1
            out["unforced_overlap"] += common
    return out


def compared(arms, refs):
    base = refs["genv1"]
    old = refs[ORIGINAL]
    common = [k for k in base if all(submitted(refs[l][k]) for l in STUDENTS)]
    uncut = [
        k
        for k in base
        if not arms["genv1"][k]["cuts"] and not arms[ORIGINAL][k]["cuts"]
    ]
    none = [k for k in base if not any(refs[l][k]["score"] for l in STUDENTS)]
    none_submitted = [
        k for k in none if not any(submitted(refs[l][k]) for l in STUDENTS)
    ]

    def results(keys):
        return {
            "n": len(keys),
            "scores": [
                sum(refs[l][k]["score"] for k in keys) for l in (ORIGINAL, *STUDENTS)
            ],
        }

    return {
        "order": ["1214", *STUDENTS],
        "all_submitted": results(common),
        "both_uncut": results(uncut),
        "no_cut_losses": Counter(
            base[k]["label"] for k in uncut if old[k]["score"] > base[k]["score"]
        ),
        "always_failed": results(none),
        "never_submitted": results(none_submitted),
        "original_cut": results([k for k in base if arms["genv1"][k]["cuts"]]),
        "repeated": recurring(refs),
    }


def examples(arms, refs):
    index = {}
    facts = {}
    for tag in CASES:
        (k,) = [i for i, r in refs["genv1"].items() if r["case"].startswith(tag)]
        index[tag] = {}
        for lane in (ORIGINAL, *STUDENTS):
            s = refs[lane][k]
            index[tag][lane] = {
                **{key: s[key] for key in ("identity", "unit", "sample")},
                "case_sha256": s["case"],
                "archive_sha256": s["archive"],
            }
        r = arms["genv1"][k]
        if blank_index(r) is not None:
            c = r["cuts"][blank_index(r)]
            facts[tag] = {
                **{
                    key: c[key] for key in ("at", "output", "remaining", "post_mention")
                },
                "last_visible": r["end"]["text"],
                "dsml": r["end"]["suffix"],
            }
        else:
            facts[tag] = {
                l: [
                    refs[l][k]["label"],
                    refs[l][k]["calls"],
                    len(arms[l][k]["cuts"]),
                    arms[l][k]["reads"].get("exact", 0),
                ]
                for l in STUDENTS
            }
    return facts, index


def positions():
    original, old = cm.summarize(cm.historical(ORIGINAL))
    student, new = cm.summarize(cm.historical("genv1"))
    need(original.keys() == student.keys())
    prefix = []
    for key, turns in original.items():
        n = sum(d for p, d in turns)
        prefix.extend(cm.prefix(student[key], n))
    need(sum(d for p, d in prefix) == old["tokens"] == 8798829)
    return {
        "original": {k: old[k] for k in ("tokens", "mean", "ge200k_pct")},
        "same_output": mass(prefix),
        "genv1": {k: new[k] for k in ("tokens", "mean", "ge200k_pct")},
    }


def build():
    lanes = ev.by_lane()
    teacher = teachers()
    refs = {}
    arms = {}
    others = {}
    for lane in ARMS:
        source = arm_rows(lane)
        cache = probe("compact_" + lane)
        need(source.keys() == cache.keys())
        need(
            all(
                source[k]["archive"] == q["archive"]
                and source[k]["compact"] == len(q["cuts"])
                for k, q in cache.items()
            )
        )
        refs[lane] = {k: r for k, r in source.items() if r["unit"] == SOFTWARE}
        arms[lane] = {k: cache[k] for k in refs[lane]}
        need(
            len(arms[lane]) == 113
            and all(r["tool_hashes"] == [teacher["tools"]] for r in arms[lane].values())
        )
        need(
            all(
                sum(t[0] for t in cache[k]["turns"]) == r["output"]
                and sum(t[1] for t in cache[k]["turns"]) == r["calls"]
                for k, r in refs[lane].items()
            )
        )
        if lane not in VARIANTS:
            others[lane] = Counter(
                source[k]["unit"]
                for k, r in cache.items()
                if k not in arms[lane]
                for c in r["cuts"]
                if not c["body"]
            )
    base = refs["genv1"]
    need(all(r.keys() == base.keys() for r in refs.values()))
    need(
        read(ROOT / "mechanisms.json")["budget"]["summary_sha256"]
        == ev.sha((ev.T20 / "budget-256k/comparison.json").read_bytes())
    )
    new = {l: compare_arms(l, arms[l], refs[l], refs[ORIGINAL], base) for l in STUDENTS}
    need(sum(r["handoff"]["n"] for r in new.values()) == 1091)
    need(read(T22 / "settlement.json")["counts"]["answer"] == {"COMPLETED": 452})
    selected, index = examples(arms, refs)
    result = {
        "task20": task20(lanes),
        "runtime": runtime(),
        "teacher": teacher,
        "positions": positions(),
        "variants": new,
        "historical": {
            ("1214" if l == ORIGINAL else l): handoff(arms[l], refs[l])
            for l in (ORIGINAL, "genbio")
        },
        "other_blanks": {
            ("1214" if l == ORIGINAL else l): v for l, v in others.items()
        },
        "paired": compared(arms, refs),
        "blank": checkpoints(arms, refs),
        "cases": selected,
    }
    return result, index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Write the aggregate and local, redacted case links",
    )
    args = parser.parse_args()
    findings, examples_index = build()
    for path, content in (
        (ROOT / "findings.json", findings),
        (ev.CACHE / "case_links.json", examples_index),
    ):
        if args.refresh:
            ev.save(path, content)
        else:
            need(read(path) == content)
    print(
        "Reconciled 11 benchmarks, 543 resamples, 7 SWE arms and 459 pre-screen SWE traces."
    )
