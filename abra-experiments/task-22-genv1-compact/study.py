"""DeepSWE follow-up. Summarize request limits, exact re-reads and paired outcomes."""

import itertools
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


def runtime_positions(name, rows):
    """Check exact runtime sizes including tool results against attested session bytes."""
    import json
    import shlex

    path = LOCAL / ("cuts-" + name + ".json")
    if path.exists():
        require(read(path)["n"] == sum(r["compact"] for r in rows))
        return
    group = [
        [r["identity"]["session"], r["identity"]["task"], r["sources"], r["compact"]]
        for r in rows
        if r["compact"]
    ]
    code = """
from pathlib import Path
import sys,re,json,hashlib
root,group=json.load(sys.stdin)
out=[]
for sid,tid,files,count in group:
 assert re.fullmatch(r'ses_[A-Za-z0-9_-]+',sid)
 (file,)=files
 path=Path(root)/sid/'state'/file
 assert path.resolve()==path and file==path.name and file.endswith('.jsonl')
 h=hashlib.sha256();starts=[];cuts=[]
 with path.open('rb') as f:
  for line in f:
   h.update(line)
   if b'runner_request_start' in line or b'"compaction"' in line:
    e=json.loads(line)
    if e.get('customType')=='runner_request_start':starts.append(e['data']['id'])
    if e['type']=='compaction':cuts.append(e['tokensBefore'])
 assert h.hexdigest()==files[file] and starts==[tid] and len(cuts)==count and all(type(c) is int for c in cuts)
 out.extend(cuts)
print(json.dumps(out))
"""
    cuts = json.loads(
        analysis_host.ssh(
            "python3 -c " + shlex.quote(code), encoded([ev.HOST_ROOT, group])
        )
    )
    threshold = {"200k": 200000, "380k": 380000}.get(name, 303616)
    freeze(
        path,
        {
            "n": len(cuts),
            "cases": len(group),
            "threshold": threshold,
            "minimum": min(cuts, default=None),
            "median": statistics.median(cuts) if cuts else None,
            "maximum": max(cuts, default=None),
            "not_above": sum(v <= threshold for v in cuts),
            "sizes_sha256": sha(encoded(cuts)),
        },
    )


def operations(name, rows):
    from core import decisions, timing

    root = LOCAL / ("t22-" + name)
    batch = root / (root.name + "-main")
    decisions_by_sample = decisions.effective(
        batch, ledger.manifest(batch, campaign.BASE, archived=True)
    )
    points = []
    for row, record in zip(rows, decisions_by_sample.values(), strict=True):
        require(
            row["case"] == record["case_sha256"]
            and row["identity"] == record["identity"]
        )
        start = min(h["started_ms"] for h in record["http"]["answer"])
        points.extend(((start, 1), (start + row["duration_ms"], -1)))
    actual = active = 0
    for _, delta in sorted(points):
        active += delta
        actual = max(actual, active)
    require(active == 0)
    log = batch / "events.jsonl"
    with log.open("rb") as stream:
        ticks = list(timing.snapshots(stream, log.stat().st_size))
    peaks = {
        "answer": max(t["reserved"].get("answer", 0) for t in ticks),
        "verify": max(t["reserved"].get("verify", 0) for t in ticks),
        "combined": max(sum(t["reserved"].values()) for t in ticks),
        "queued": max(t["states"].get("queued", 0) for t in ticks),
        "dispatchable": max(t["dispatchable"] for t in ticks),
        "simultaneous_answers": actual,
    }
    require(
        peaks["answer"] <= 128
        and actual <= 128
        and peaks["verify"] <= 8
        and peaks["combined"] <= 136
    )
    receipts = [read(p) for p in batch.glob("runs/*/receipt.json")]
    times = sorted(r["prepared"] for r in receipts if r["kind"] == "answer")
    resources = read(root / "resources.json")
    retirement = read(batch / "retirement.json")
    require(
        resources["live"] == 0
        and retirement["readback"]
        and not resources["cloud_delete_calls"]
    )
    require(
        all(
            x["archive_verified"]
            and x["replay_verified"]
            and x["recorded_score"] == x["score"]
            for x in decisions_by_sample.values()
        )
    )
    info = {
        "runs": Counter(r["kind"] for r in receipts),
        "peaks": peaks,
        "first": times[0],
        "last_answer_prepared": times[-1],
        "all_scored": read(batch / "status.json")["at"],
        "settled": resources["at"],
        "decision": read(batch / "decisions.sha256"),
        "n": len(rows),
        "incidents": Counter(
            read(f)["stage"] + "/" + read(f)["error"]
            for f in batch.glob("incidents/*.json")
        ),
        "observations": len(ticks),
        "timing": timing.timeline(batch),
        "platform": resources["platform"],
    }
    freeze(root / "checks/operations.json", info)
    print(name, peaks, flush=True)


def crosscheck():
    """Summarize all five lanes with the same sampling unit and no outcome filtering."""
    import math
    import random

    names = (REF, "200k", "380k", "high", "medium")
    lanes = {name: local(name) for name in names}
    base = lanes[REF]
    result = {}
    cases = {}
    for name, rows in lanes.items():
        require(
            len(rows) == 113
            and all(
                r["key"] == b["key"] and r["first"] == b["first"]
                for r, b in zip(rows, base, strict=True)
            )
        )
        summaries = read(LOCAL / (name + ".json"))["deepswe"]
        require(sum(r["score"] for r in rows) == summaries["net"])
        position = [sum(d for p, d in r["positions"]) for r in rows]
        require(sum(position) == summaries["output"])
        by_cut = [
            sum(
                x["score"]
                for x, y in zip(rows, base, strict=True)
                if bool(y["compact"]) == k
            )
            for k in (False, True)
        ]
        result[name] = {
            "base_no_cut_then_cut": by_cut,
            "first_thought_zero": sum(not r["first_thought"] for r in rows),
            "exposed_ge200k": sum(
                max(0, min(d, p + d - 200000)) for r in rows for p, d in r["positions"]
            ),
            "max_first_moment": max(r["first_moment"] for r in rows),
        }
        for j in (0, 37, 47, 50, 76):
            r = rows[j]
            item = {
                k: r[k]
                for k in (
                    "sample",
                    "identity",
                    "label",
                    "score",
                    "requests",
                    "first_thought",
                    "output",
                    "thought",
                    "calls",
                    "compact",
                    "compactions",
                    "summaries",
                    "absent",
                    "after_cut",
                    "first_edit",
                    "last_edit",
                    "test_signals",
                    "post_edit_clean",
                    "commit_index",
                    "reads",
                    "same",
                    "around",
                    "patch",
                )
            }
            item["first_thought_matches_base"] = (
                r["detail"]["requests"]["first_hash"]
                == base[j]["detail"]["requests"]["first_hash"]
            )
            item["mentioned_before_last_cut"] = r["detail"]["pre"]
            cases.setdefault(r["case"], {})[name] = item
        if name == REF:
            continue
        for ref in [REF, "high"] if name == "medium" else [REF]:
            rng = random.Random(22)
            fields = (
                "output",
                "thought",
                "first_thought",
                "calls",
                "compact",
                "reads",
                "same",
                "duration_ms",
            )
            summary = {}
            for k in fields:
                vals = [(a[k], b[k]) for a, b in zip(lanes[ref], rows, strict=True)]
                more = sum(b > a for a, b in vals)
                less = sum(b < a for a, b in vals)
                n = less + more
                p = min(
                    1,
                    2 * sum(math.comb(n, i) for i in range(min(less, more) + 1)) / 2**n,
                )

                def diff(pairs):
                    a, b = zip(*pairs)
                    return round(100 * (sum(b) / sum(a) - 1), 3)

                # Ratios of paired sums. Ties excluded only in the sign test.
                values = sorted(
                    diff(rng.choices(vals, k=len(vals))) for _ in range(10000)
                )
                summary[k] = {
                    "fewer": less,
                    "more": more,
                    "paired_sign_p": p,
                    "relative_pct": diff(vals),
                    "ci95_pct": [values[250], values[9749]],
                }
            result[name]["versus_" + ref] = summary
    common = Counter(
        str(sum(r["score"] for r in group))
        for group in zip(*lanes.values(), strict=True)
    )
    require(sum(common.values()) == 113)
    freeze(
        LOCAL / "comparison.json",
        {"arms": result, "pass_count_histogram": common, "examples": cases},
    )


def distribution():
    """Render the response-based distribution on a shared 0–100 percent scale."""
    import io

    from core.files import write
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (2600, 1060), "white")
    draw = ImageDraw.Draw(image)
    ink = "#122b43"
    gray = "#536a80"
    colors = ("#d1e9f2", "#5daac0", "#f5bd65", "#c04d28")

    def text(x, y, s, size=21, color=ink, anchor="lm", bold=False, chinese=False):
        family = (
            "droid/DroidSansFallbackFull"
            if chinese
            else "dejavu/DejaVuSans" + ("-Bold" if bold else "")
        )
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/" + family + ".ttf", size * 2
        )
        draw.text((x * 2, y * 2), s, font=font, fill=color, anchor=anchor)

    def box(a, b, c, d, color):
        draw.rectangle(
            (round(a * 2), round(b * 2), round(c * 2), round(d * 2)), fill=color
        )

    text(34, 40, "生成位置的上下文分布", 29, chinese=True)
    for i, label in enumerate(("<100K", "100–200K", "200–300K", "≥300K")):
        left = 386 + i * 176
        box(left, 31, left + 20, 51, colors[i])
        text(left + 29, 41, label, 19)
    text(34, 99, "配置", 20, gray, chinese=True)
    text(1094, 99, "≥200K", 20, gray, "mm", True)
    text(1232, 99, "均值", 20, gray, "mm", chinese=True)
    x, w = 218, 773
    for p in range(0, 101, 20):
        xx = x + w * p / 100
        box(xx, 122, xx + 0.55, 504, "#cdd8df")
        text(xx, 99, str(p) + "%", 17, gray, "mm")
    for j, (name, label) in enumerate(
        (
            (REF, "max · Task-20"),
            ("200k", "max · 200K"),
            ("380k", "max · 380K"),
            ("high", "high"),
            ("medium", "medium"),
        )
    ):
        data = read(LOCAL / (name + ".json"))["deepswe"]
        y = 160 + j * 76
        text(34, y, label, 21, ink, bold=True)
        text(1094, y, f"{data['ge200k_pct']:.2f}%", 22, "#a23819", "mm", True)
        text(1232, y, f"{data['mean'] / 1000:.1f}K", 21, ink, "mm")
        bounds = [0] + [100 - data[f"ge{k}k_pct"] for k in (100, 200, 300)] + [100]
        for k, (a, b) in enumerate(itertools.pairwise(bounds)):
            if a == b:
                continue
            left, right = x + a * w / 100, x + b * w / 100
            box(left, y - 22, right - 0.65, y + 22, colors[k])
            if b - a > 10:
                text(
                    (left + right) / 2,
                    y,
                    f"{b - a:.1f}%",
                    18,
                    ink if k != 3 else "white",
                    "mm",
                    True,
                )
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    write(LOCAL / "distribution.png", buf.getvalue())


if __name__ == "__main__":
    for name in sys.argv[1:]:
        if name == "chart":
            distribution()
            continue
        if name == "compare":
            crosscheck()
            continue
        data = local(name)
        result = measures(data)
        runtime_positions(name, data)
        if name != REF:
            result["paired"] = paired(local(REF), data)
            operations(name, data)
        if name == "medium":
            result["versus_high"] = paired(local("high"), data)
        freeze(LOCAL / f"study-{name}.json", result)
        print(
            name,
            result["above_320k"],
            result.get("paired", {}).get("both_submitted"),
            flush=True,
        )
