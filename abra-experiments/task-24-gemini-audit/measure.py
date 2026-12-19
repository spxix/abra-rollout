"""Reconcile all sources. No text fields in exported diagnostics."""

import itertools
import json
from collections import Counter, defaultdict
from math import ceil
from statistics import median

from audit import CACHE, ROOT, ex, sources
from evidence import HERE, T20, read, sha
from loader_gate import compare_population, stable
from selection import source_rows
from verdicts import decisions

CAP = 400000


def dump(name, obj):
    (ROOT / name).write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    )


def dist(values):
    if not values:
        return None
    values = sorted(values)
    return {
        "n": len(values),
        "total": sum(values),
        "p50": median(values),
        "p95": values[ceil(0.95 * len(values)) - 1],
        "maximum": values[-1],
    }


def join():
    data = read(CACHE / "corpus.json")
    rows = data["rows"]
    raw = {q["id"]: q for j in range(36) for q in read(CACHE / f"{j:02}.json")}
    assert len(rows) == len(raw) == 7146
    votes = decisions()
    cov = read(CACHE / "coverage.json")
    fp = {}
    for r, ref in zip(rows, sources(), strict=True):
        key = r["id"]
        assert key == ref["id"] and r["domain"] == ref["item"]
        a = raw[key]
        r["v"] = votes[key]
        r["cov"] = cov.get(key)
        assert bool(r["cov"]) == r["v"]["vote"]
        r.update(a)
        turns = r["turns"]
        n = len(turns)
        assert len(r["flags"]) == n == a["k"]["high"]
        assert all(
            not a["k"].get(k)
            for k in [
                "text_diff",
                "count_gap",
                "detail_diff",
                "extra_gap",
                "order_changed",
            ]
        )
        assert n == a["k"]["wire_exact"] + a["k"]["no_wire"]
        assert (
            len(ref["source"]["contexts"]) == 1 or r["cuts"] or a["k"]["image_requests"]
        )
        assert all(
            lo <= mid < hi and (hi <= CAP or lo >= CAP) for lo, mid, hi, *_ in turns
        )
        assert all(j[2] < k[0] for j, k in itertools.pairwise(turns))
        fp[key] = {
            "full": turns[-1][2],
            "loss": sum(t[2] - t[0] for t in turns),
            "turns": n,
            "ids_sha256": a["ids"],
            "targets_sha256": a["targets"],
            "spans_sha256": stable([t[:3] for t in turns]),
            "supervised_eos": n,
            "supervised_think_end": n,
            "masked_input": True,
            "invalid_spans": 0,
        }
        for c, error in zip(r["calls"], a["error"], strict=True):
            c["error"] = error
        r["mass"] = sum(t[2] - t[0] for t in turns if t[2] <= CAP)
        r["final"] = turns[-1][1] - turns[-1][0] if turns[-1][2] <= CAP else -1
        r["ctx"] = len(ref["source"]["contexts"])
    assert not compare_population(
        read(HERE / "loader_reference.json")["population"], fp
    )
    assert sum(r["mass"] for r in rows) == 53548792
    assert sum(len(r["calls"]) for r in rows) == 61485
    assert not any(
        c.get("invalid") or c.get("id_reuse") for r in rows for c in r["calls"]
    )
    return data


def positions(rows):
    # Count target tokens in a positional interval; tool and terminal targets split by END_THINK.
    groups = defaultdict(Counter)
    for r in rows:
        for i, t in enumerate(r["turns"], 1):
            lo, mid, hi, _, _, _, post, *_ = t
            if hi > CAP:
                continue
            for bound in (
                0,
                32768,
                65536,
                131072,
                200000,
                250000,
                262144,
                300000,
                320000,
                360000,
            ):
                if hi <= bound:
                    continue
                g = groups[bound]
                n = hi - max(lo, bound)
                g.update(
                    total=n,
                    thought=max(0, mid - max(lo, bound)),
                    tool=n * (i < len(r["turns"])),
                    post=n * post,
                    ends=int(i == len(r["turns"]) and mid >= bound),
                    post_ends=int(i == len(r["turns"]) and mid >= bound and post),
                )
    return groups


def mass(rows):
    return {"n": len(rows), "loss": sum(r["mass"] for r in rows)}


def describe(rows):
    out = Counter()
    for r in rows:
        d = Counter()
        lengths = r["turns"]
        by = defaultdict(list)
        for c in r["calls"]:
            by[c["at"]].append(c)
        out.update(
            rows=1,
            loss=r["mass"],
            k3=r["k3"],
            reviewed=r["v"]["vote"],
            local=int(bool(r["v"]["bins"])),
            local_mass=r["mass"] * bool(r["v"]["bins"]),
            used=int(bool(r["calls"])),
            no_system=int(r["system"] == ex.fingerprint([])),
        )
        for j, (t, f) in enumerate(zip(lengths, r["flags"], strict=True), 1):
            a, b, h, _, _, _, cut, img, _, dup, _ = t
            if h > CAP:
                continue
            last = j == len(lengths)
            calls = by[j]
            n = h - a
            d.update(
                targets=n,
                turns=1,
                thought=b - a,
                call_body=(h - b - 2) * (not last),
                answer=(h - b - 2) * last,
                ends=last,
                parallel=len(calls) > 1,
                post=cut,
                post_mass=n * cut,
                visual_mass=n * img,
                overlap32=dup,
                windows32=max(0, b - a - 31),
                nonfinal=n * (not last),
                tail_thought=(b - a) * last,
            )
            for k in f:
                d["flag_" + k] += 1
                d["flag_" + k + "_mass"] += n
            flags = Counter(
                k for c in calls for k, v in c.items() if k not in ("kind", "at") and v
            )
            if calls:
                d["calls"] += len(calls)
                for key, val in flags.items():
                    d[key] += val
                    d[key + "_turns"] += 1
                    d[key + "_mass"] += n
                if all(c["error"] for c in calls):
                    d["all_error_turns"] += 1
                    d["all_error_mass"] += n
                    d["all_error_body"] += h - b - 2
                    d["next_final"] += j + 1 == len(lengths)
                d["read"] += sum(c["kind"] == "read" for c in calls)
                d["error_test"] += sum(c["error"] and c.get("test", 0) for c in calls)
                d["error_repeated_same"] += sum(
                    c["error"] and c.get("equal", 0) for c in calls
                )
                d["error_editor"] += sum(
                    c["error"] and c["kind"] in ("edit", "write") for c in calls
                )
                d["clip_read"] += sum(
                    c.get("clipped", 0) and c["kind"] == "read" for c in calls
                )
        assert (
            d["targets"]
            == r["mass"]
            == d["thought"] + d["call_body"] + d["answer"] + 2 * d["turns"]
        )
        out.update(d)
        for key in [
            "error",
            "all_error_turns",
            "error_editor",
            "post",
            "clipped",
            "flag_expect",
            "flag_meta",
            "equal",
            "dup",
            "visual_mass",
            "error_repeated_same",
        ]:
            out["rows_" + key] += bool(d[key])
    out["top10"] = sum(
        sorted([r["mass"] for r in rows], reverse=True)[: ceil(len(rows) / 10)]
    )
    out["ess"] = round(out["loss"] ** 2 / sum(r["mass"] ** 2 for r in rows), 1)
    return out


def depth(rows):
    out = {}
    for limit in [0, 4096, 8192, 16384, 32768, 65536, 98304]:
        rr = [r for r in rows if r["final"] > limit]
        selected = [r for r in rr if r["cov"]]
        flagged = [r for r in rr if r["v"]["bins"]]

        def suffix(rs, limit=limit):
            return sum(r["final"] - limit for r in rs)

        out[limit] = dict(
            **mass(rr),
            tail=suffix(rr),
            reviewed=len(selected),
            redacted=sum(r["cov"]["chars"] for r in selected),
            shown=sum(r["cov"]["shown"] for r in selected),
            flagged=mass(flagged),
            flag_tail=suffix(flagged),
            agree=sum(r["v"]["agree"] > 0 for r in rr),
            double=sum(r["v"]["bins"] == 2 for r in rr),
            remaining_one=sum(r["v"]["bins"] < 1 for r in rr),
        )
    return out


def cut_report(rows):
    result = []
    fixed = {r["id"]: r for r in read(CACHE / "repair.json")}
    for r in rows:
        if not r["cuts"]:
            continue
        (c,) = r["cuts"]
        turns = r["turns"]
        post = turns[c["at"] :]
        fix = fixed.pop(r["id"])
        assert (
            len(post)
            == fix["after"]
            == r["k"].get("summary_requests", 0)
            == r["k"].get("original_user_replaced", 0)
        )
        assert not c["present"]
        if post:
            assert fix["targets_sha256"] == r["targets"] and fix["supervised"] == sum(
                t[2] - t[0] for t in post
            )
        result.append(
            dict(
                **fix,
                domain=r["domain"],
                **c,
                turns=len(turns),
                prompt_before=turns[c["at"] - 1][3],
                prompt_after=post[0][3] if post else None,
                post_calls=sum(x["at"] > c["at"] for x in r["calls"]),
                retained=sum(x[2] - x[0] for x in post if x[2] <= CAP),
                full_loss=r["mass"],
            )
        )
    assert not fixed
    return result


def pairs(data):
    rows = data["rows"]

    def repeats(key):
        c = Counter(r[key] for r in rows if r[key])
        return [
            [r["id"][:12] for r in rows if r[key] == k] for k, v in c.items() if v > 1
        ]

    return {
        "exact": repeats("user"),
        "normalized_text": repeats("norm"),
        "long_final": repeats("end"),
        "eligible": data["eligible"],
        "edges": [
            [rows[i]["domain"], rows[i]["id"][:12], rows[j]["id"][:12], v]
            for i, j, v in data["edges"]
        ],
    }


def examples(rows, ids):
    index = {
        r["id"]: r
        for r in map(json.loads, (ex.FINAL / ex.INDEX).read_bytes().splitlines())
    }
    result = []
    for r in rows:
        k = r["id"]
        if k[:12] not in ids:
            continue
        item = index[k]
        result.append(
            {
                "id": k,
                "shard": r["batch"] - 1,
                "row0": r["i"],
                "session": item["session_id"],
                "task": item["task_id"],
                "domain": r["domain"],
                "mass": r["mass"],
                "final": r["final"],
                "vote": r["v"],
                "coverage": r["cov"],
                "turns": len(r["turns"]),
                "calls": len(r["calls"]),
                "errors": sum(r["error"]),
                "repeat32": max(t[-1] for t in r["turns"]),
            }
        )
    return result


def phases(rows):
    from evidence import CACHE as prior

    profiles = read(prior / "probes/phases_train.json")
    assert set(profiles) == {r["id"] for r in rows if r["domain"] == "swe_rebench"}
    out = defaultdict(Counter)
    for r in rows:
        if r["id"] not in profiles:
            continue
        q = profiles[r["id"]]
        assert [t[:3] for t in r["turns"]] == q["spans"]
        first = q["marks"]["write"][0]
        for i, t in enumerate(r["turns"], 1):
            a, b, h = t[:3]
            if h > CAP:
                continue
            s = "before" if i < first else "at" if i == first else "after"
            out[s].update(
                loss=h - a,
                thought=b - a,
                nonthink=h - b - 2,
                post=(h - a) * t[6],
                post_thought=(b - a) * t[6],
                n=1,
            )
    return out


def channels(rows):
    turns = read(CACHE / "channels.json")
    py = [t for t in turns if not t["last"]]
    final = [t for t in turns if t["last"]]
    assert len(final) == 7145 and len(py) == 409
    assert all(t["domain"] == "science_python" for t in py)
    assert {(r["id"], len(r["turns"])) for r in rows if r["final"] >= 0} == {
        (t["id"], t["turn"]) for t in final
    }
    index = {r["id"]: r for r in rows}
    for t in turns:
        r = index[t["id"]]
        a, b, h = r["turns"][t["turn"] - 1][:3]
        assert (t["thought"], t["body"]) == (b - a, h - b - 2)
        if t["lead"] or t["visible"] >= 8192:
            r.setdefault("visible", []).append(t["turn"])
        if t["traceback"]:
            r.setdefault("tracebacks", []).append(t["turn"])

    triggered = []
    by_key = Counter()
    for t in turns:
        by_key[t["id"]] += t["route"]
    for key, added in by_key.items():
        r = index[key]
        v = r["v"]
        if not v["vote"] and added + v["meta"] >= 15:
            assert v["meta"] < 15
            triggered.append({"id": key, "thought_hits": v["meta"], "extra": added})
            r["route_extra"] = added

    def stats(sub):
        return dict(
            n=len(sub),
            rows=len({t["id"] for t in sub}),
            empty=sum(not t["thought"] for t in sub),
            **{
                k: sum(t[k] for t in sub)
                for k in (
                    "visible",
                    "body",
                    "thought",
                    "wait",
                    "traceback",
                    "route",
                    "predict",
                    "decide",
                )
            },
        )

    return {
        "new_route": triggered,
        "python_calls": stats(py),
        "python_terminal": stats([t for t in final if t["domain"] == "science_python"]),
        "traceback": stats([t for t in py if t["traceback"]]),
        "lead": stats([t for t in py if t["lead"]]),
        "terminal": stats(final),
        "long": stats([t for t in final if t["visible"] >= 8192]),
        "long_wait": stats(
            [t for t in final if t["visible"] >= 8192 and t["wait"] >= 3]
        ),
        "anomalies": [t for t in turns if t["lead"] or t["visible"] >= 8192],
    }


def scenarios(rows, visible):
    """Counterfactual normalized shares. A cap changes per-token weight, never context."""
    marked = {t["id"] for t in visible["anomalies"] if t["last"] and t["wait"] >= 3}
    baseline = Counter()
    result = {}
    for name, cut, boost in [
        ("tokens", None, 1),
        ("cap32768", 32768, 1),
        ("cap16384", 16384, 1),
        ("per_row", 1, 1),
        ("answer4", None, 4),
    ]:
        sums = Counter()
        for r in rows:
            n = r["mass"]
            _a, b, h = r["turns"][-1][:3]
            answer = (h - b - 2) if h <= CAP else 0
            d = n + (boost - 1) * answer
            w = 1 if cut is None or d <= cut else cut / d
            sums.update(
                total=w * d,
                squares=(w * d) ** 2,
                answer=w * boost * answer,
                long_visible=w * boost * answer * (r["id"] in marked),
                late=w * max(0, r["final"] - 65536),
                after_compact=w
                * sum(t[2] - t[0] for t in r["turns"] if t[6] and t[2] <= CAP),
                swe_tmax=w * d * (r["domain"] in ("swe_rebench", "tmax")),
                flagged=w * d * bool(r["v"]["bins"]),
            )
        if not baseline:
            baseline = sums
        result[name] = {
            "ess": round(sums["total"] ** 2 / sums["squares"], 1),
            "share": {
                k: round(v / sums["total"], 9)
                for k, v in sums.items()
                if k not in ("total", "squares")
            },
        }
    assert (
        baseline["total"] == 53548792
        and baseline["long_visible"] == visible["long_wait"]["visible"]
    )
    return result


def queue(rows, dupe):
    import csv

    duplicate = {k for a in dupe["exact"] for k in a}
    records = []
    for r in rows:
        key = r["id"]
        failures = [
            str(i)
            for i, c in enumerate(r["calls"], 1)
            if c["error"] and c["kind"] in ("edit", "write")
        ]
        cues = [
            str(b["bin"]) + b["kind"] for b in (r["cov"] or {}).get("confirmed", [])
        ]
        changed = sum(t[6] for t in r["turns"])
        long = r["final"] > 32768
        clipped = r["turns"][-1][2] > CAP
        if not (
            failures
            or cues
            or changed
            or long
            or key[:12] in duplicate
            or r.get("visible")
            or r.get("route_extra")
            or r.get("tracebacks")
        ):
            continue
        records.append(
            [
                key,
                r["domain"],
                r["batch"] - 1,
                r["i"],
                r["mass"],
                r["final"] if not clipped else "",
                changed,
                int(clipped),
                int(key[:12] in duplicate),
                " ".join(cues),
                " ".join(failures),
                " ".join(map(str, r.get("visible", []))),
                " ".join(map(str, r.get("tracebacks", []))),
                r.get("route_extra", ""),
            ]
        )
    records.sort(key=lambda x: (-x[6], -x[4]))
    with (ROOT / "review.csv").open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(
            [
                "id",
                "item",
                "shard0",
                "row0",
                "labels400k",
                "last_thought400k",
                "post_compact_turns",
                "clipped",
                "same_input",
                "review_bins1",
                "failed_editor_calls1",
                "visible_turns1",
                "traceback_turns1",
                "new_route_extra_hits",
            ]
        )
        writer.writerows(records)
    return {"rows": len(records), "sha256": sha((ROOT / "review.csv").read_bytes())}


def build():
    data = join()
    rows = data["rows"]
    old = read(HERE / "delivery.json")
    selection = list(source_rows())
    assert sum(len(batch) for batch, _ in selection) == 10000
    outcomes = Counter(stage for batch, _ in selection for _, _, stage, _ in batch)
    assert (
        sum(
            n
            for (stage, n) in outcomes.items()
            if stage in ("retained", "screen_exclusion")
        )
        == 7944
    )
    bydom = {name: [r for r in rows if r["domain"] == name] for name in ex.NAMES}
    for key in bydom:
        assert (
            Counter(
                stage
                for batch, _ in selection
                for dom, _, stage, _ in batch
                if dom == key
            )
            == old["selection"]["datasets"][key]["all"]
        )
    cuts = cut_report(rows)
    dupe = pairs(data)
    keys = {r["id"][:12] for r in rows if r["cuts"] or r["final"] > 65536}
    keys.update(r["id"][:12] for r in rows if any(t[3] is None for t in r["turns"]))
    keys.update(k for group in dupe["exact"] + dupe["long_final"] for k in group)
    keys.update(
        max(group, key=lambda r: max(t[-1] for t in r["turns"]))["id"][:12]
        for group in bydom.values()
    )
    allturns = [t for r in rows for t in r["turns"]]
    flags = Counter()
    for r in rows:
        flags.update(r["k"])
    coverage = [b for r in rows if r["cov"] for b in r["cov"]["confirmed"]]
    visible = channels(rows)
    keys.update(t["id"][:12] for t in visible["anomalies"])
    keys.update(t["id"][:12] for t in visible["new_route"])
    result = {
        "overlap": read(CACHE / "overlap.json"),
        "channels": visible,
        "mix": scenarios(rows, visible),
        "pins": {
            str(p.relative_to(ex.WORK)): sha(p.read_bytes())
            for p in [
                ex.HERE / "checks/2026-12-16-v1.json",
                HERE / "loader_reference.json",
                HERE / "delivery.json",
                HERE / "scores.csv",
                HERE / "derived/probes/phases_train.json",
                HERE / "pairs.json",
                HERE / "derived/probes/phases_prescreen.json",
                HERE / "derived/probes/retry.json",
                T20 / "comparison.json",
                T20 / "budget-256k/comparison.json",
                HERE.parent / "task-22-genv1-compact/comparison.json",
            ]
        },
        "index_sha256": sha((ex.FINAL / ex.INDEX).read_bytes()),
        "events": sum(r["events"] for r in rows),
        "journal": sum(r["journal"] for r in rows),
        "status": outcomes,
        "flags": flags,
        "contexts": Counter(r["ctx"] for r in rows),
        "caps": Counter(
            str(t[5]) if t[5] in (65536, 131072) else "adjusted" for t in allturns
        ),
        "usage_gaps": [
            {"id": r["id"], "turn": i + 1, "evidence": read(CACHE / "missing.json")[i]}
            for r in rows
            for i, t in enumerate(r["turns"])
            if None in t[3:5]
        ],
        "calls_pre_cap": Counter(
            k
            for r in rows
            for c in r["calls"]
            for k, v in c.items()
            if v and k not in ("kind", "at")
        ),
        "retrace": phases(rows),
        "review": queue(rows, dupe),
        "max_repeat": dist([max(t[-1] for t in r["turns"]) for r in rows]),
        "duplicates": dupe,
        "compact": cuts,
        "positions": positions(rows),
        "swe_positions": positions(bydom["swe_rebench"]),
        "seen": {
            "actual": sum(len(t["turns"]) for t in rows),
            "tokens_before": sum(t["turns"][-1][2] for t in rows),
            "no_usage": sum(x[3] is None for r in rows for x in r["turns"]),
        },
        "whole": describe(rows),
        "domains": {k: describe(v) for k, v in bydom.items()},
        "depth": {k: depth(v) for k, v in {"all": rows, **bydom}.items()},
        "risk": {
            "types": Counter(b["kind"] for b in coverage),
            "overlap": sum(max(b["overlap"]) > 0 for b in coverage),
            "both": mass([r for r in rows if r["v"]["agree"]]),
            "two": mass([r for r in rows if r["v"]["bins"] >= 2]),
            "reviewed": mass([r for r in rows if r["v"]["vote"]]),
            "max_bin": Counter(b["bin"] for b in coverage),
        },
        "examples": examples(rows, keys),
    }
    dump("audit.json", result)


if __name__ == "__main__":
    build()
