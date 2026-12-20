"""Paired, case-clustered statistics. Bind raw and trimmed body hashes before exporting."""

import collections as co
import math
import os
import random
import statistics as st
import sys
from pathlib import Path

from core.files import freeze, read, sha

HERE = Path(__file__).resolve().parent
ARMS = ["genv1", "200k", "380k", "high", "medium"]

OUT = HERE / "results"
DIMS = ("goal", "state", "verification", "next", "commit")


def interval(contributions):
    # Each (sum, weight) pair is a case. Keep all its repeated arms and cuts together.
    if not contributions:
        return None
    a, b = zip(*contributions)
    value = sum(a) / sum(b)
    rng = random.Random(251219)
    n = len(a)
    estimates = []
    for _ in range(5000):
        take = rng.choices(range(n), k=n)
        w = sum(b[i] for i in take)
        if w:
            estimates.append(sum(a[i] for i in take) / w)
    estimates.sort()
    return [
        round(x * 100, 2)
        for x in (
            value,
            estimates[int(0.025 * len(estimates))],
            estimates[int(0.975 * len(estimates))],
        )
    ]


def paired(u, v):
    assert len(u) == len(v)
    delta = [a - b for a, b in zip(u, v, strict=True)]
    a = sum(x > 1e-9 for x in delta)
    b = sum(x < -1e-9 for x in delta)
    n = a + b
    p = min(1, 2 * sum(math.comb(n, i) for i in range(min(a, b) + 1)) / 2**n)
    return dict(
        n=len(delta),
        greater=a,
        lower=b,
        ties=len(delta) - n,
        mean=[round(st.mean(x) * 100, 2) for x in (u, v)] if delta else None,
        delta=interval([(d, 1) for d in delta]),
        p=round(p, 6),
    )


def judge(tag):
    p = HERE / "ratings" / (tag + ".json")
    return read(p) if p.exists() else None


def supplement(tag, key, arm, cut, tokens, digest, observed=None):
    file = HERE / "secondary" / (tag + ".json")
    if not file.exists():
        return None
    r = read(file)
    assert (r["key"], r["arm"], r["cut"], r["input"]) == (key, arm, cut, tokens)
    if r["text"] != digest:
        # The SDK supplies the exact content, whereas the audit drops outer
        # whitespace when measuring blank bodies. Prove both hashes on one input.
        from history import recover

        assert observed is not None
        case, features = observed
        path = HERE / "checks/whitespace" / (tag + ".json")
        if not path.exists():
            d = recover(case)
            assert d["input"] == tokens
            raw = d["observed"]
            assert (
                sha(raw.encode()) == r["text"] and sha(raw.strip().encode()) == digest
            )
            freeze(
                path,
                dict(
                    archive=case["archive"],
                    raw=r["text"],
                    trimmed=digest,
                    removed=len(raw) - len(raw.strip()),
                ),
            )
        evidence = read(path)
        assert (
            evidence["archive"] == case["archive"]
            and evidence["raw"] == r["text"]
            and evidence["trimmed"] == digest
            and evidence["removed"] > 0
        )
        features["trim"] = evidence
    return r["ratings"]


def stream():
    from history import ARMS as source_arms
    from review import queue

    assert ARMS == source_arms
    names = {(r["arm"], r["key"], r["cut"]): (tag, r) for tag, r, _ in queue("history")}
    out = []
    for arm in ARMS:
        roots = [
            r for p in sorted((HERE / "audit" / arm).glob("*.json")) for r in read(p)
        ]
        carried = read(HERE / "transfer" / "observed" / (arm + ".json"))
        windows = read(HERE / "windows" / (arm + ".json"))
        for row in roots:
            key = row["key"]
            for c, features in zip(row["cuts"], carried.get(key, []), strict=True):
                assert c["seq"] == features["seq"] and c["hash"] == features["hash"]
                c.update(features)
                tag, record = names[arm, key, c["seq"]]
                j = judge(tag)
                if j:
                    assert (j["key"], j["cut"], j["arm"], j["input"]) == (
                        key,
                        c["seq"],
                        arm,
                        c["input"],
                    )
                    if j["ratings"]:
                        assert j["ratings"]["observed"]["chars"] == c["chars"]
                primary = j["ratings"]["observed"] if j and j["ratings"] else None
                backup = supplement(
                    tag, key, arm, c["seq"], c["input"], c["hash"], (record, c)
                )
                if backup:
                    assert backup["chars"] == c["chars"]
                c.update(
                    ref=tag,
                    semantic=primary or backup,
                    reader="primary" if primary else "single" if backup else None,
                )
            row.update(arm=arm, windows=windows.get(key, []))
            out.append(row)
    assert len(out) == 565 and sum(len(r["cuts"]) for r in out) == 1091
    return out


def matched(rows, kind):
    values = co.defaultdict(list)
    for r in rows:
        for x in r["windows"]:
            if x["kind"] == kind:
                values[r["key"]].append((sum(x["left"]), sum(x["right"])))
    items = [e for l in values.values() for e in l]
    delta = interval([(sum(b - a for a, b in l), len(l) * 5) for l in values.values()])
    return dict(
        cuts=len(items),
        cases=len(values),
        left=sum(t[0] for t in items),
        right=sum(t[1] for t in items),
        delta=delta,
        left_hits=sum(t[0] > 0 for t in items),
        right_hits=sum(t[1] > 0 for t in items),
    )


def semantic(items):
    result = dict(
        n=len(items),
        loss=co.Counter(r["loss"] for r in items),
        errors=co.Counter(r["error"] for r in items),
        exact=co.Counter(r["error_kind"] for r in items if r["exact"]),
        major_exact=sum(r["exact"] and r["error"] == 2 for r in items),
    )
    for field in DIMS:
        result[field] = [sum(r[field] == i for r in items) for i in [0, 1, 2, -1]]
    return result


def progression(rows):
    """First and final ratings within the same episode. Group resampling by case."""
    repeated = [r for r in rows if len(r["cuts"]) >= 2]
    pairs = [(r["key"], r["cuts"][0], r["cuts"][-1]) for r in repeated]
    usable = [
        (k, a["semantic"], b["semantic"])
        for k, a, b in pairs
        if a["chars"] and b["chars"] and a["semantic"] and b["semantic"]
    ]
    both = {}
    for field in DIMS:
        ranks = [
            (k, a[field], b[field])
            for k, a, b in usable
            if min(a[field], b[field]) >= 0
        ]
        by_case = co.defaultdict(list)
        for k, a, b in ranks:
            by_case[k].append(int(b == 2) - int(a == 2))
        both[field] = dict(
            n=len(ranks),
            cases=len(by_case),
            first=sum(a == 2 for k, a, b in ranks),
            last=sum(b == 2 for k, a, b in ranks),
            gained=sum(a < 2 and b == 2 for k, a, b in ranks),
            lost=sum(a == 2 and b < 2 for k, a, b in ranks),
            delta=interval([(sum(v), len(v)) for v in by_case.values()]),
        )
    groups = {}
    for r in rows:
        for w in r["windows"]:
            if w["kind"] != "read":
                continue
            c = r["cuts"][w["seq"] - 1]
            assert w["seq"] == c["seq"] and len(w["left"]) == len(w["right"]) == 5
            grade = c["semantic"]
            label = (
                "blank"
                if not c["chars"]
                else "unread"
                if not grade
                else "full"
                if grade["state"] == grade["next"] == 2
                else "partial"
            )
            t = groups.setdefault(label, dict(n=0, left=0, right=0))
            t["n"] += 1
            t["left"] += sum(w["left"])
            t["right"] += sum(w["right"])
    return dict(
        n=len(repeated),
        usable=len(usable),
        by_field=both,
        cue_loss=sum(a["cue"] and not b["cue"] for k, a, b in pairs),
        cue_gain=sum(not a["cue"] and b["cue"] for k, a, b in pairs),
        first_cue=sum(a["cue"] for k, a, b in pairs),
        last_cue=sum(b["cue"] for k, a, b in pairs),
        read_windows=groups,
    )


def historics(rows):
    cuts = [c for r in rows for c in r["cuts"]]
    events = [d for r in rows for d in r["early"] if d["strict"] and d["gone"]]
    empty = [r for r in rows if any(not c["chars"] for c in r["cuts"])]
    last = [
        (r, r["cuts"][-1])
        for r in rows
        if r["cuts"] and r["cuts"][-1]["next"] and not r["cuts"][-1]["already"]
    ]
    from_first = [(r, next(c for c in r["cuts"] if not c["chars"])) for r in empty]
    after_blank = [
        d for r in rows for c, d in zip(r["cuts"], r["cuts"][1:]) if not c["chars"]
    ]

    def total(key):
        return sum(c.get(key) or 0 for c in cuts)

    rr = {}
    for label, pred in [
        ("all", lambda c: True),
        ("explicit", lambda c: c["needs_commit"]),
        ("cue", lambda c: c["cue"]),
        ("outside", lambda c: not c["cue"] and c["in_context"]),
        ("absent", lambda c: not c["in_context"]),
        ("judged", lambda c: c["semantic"] and c["semantic"]["commit"] == 2),
    ]:
        subset = [(r, c) for r, c in last if pred(c)]
        rr[label] = dict(
            n=len(subset),
            executed=sum(bool(c["post_commit"]) for r, c in subset),
            mentioned_only=sum(
                bool(c["post_mention"]) and not c["post_commit"] for r, c in subset
            ),
            miss=co.Counter(r["label"] for r, c in subset if not c["post_commit"]),
            changed_no_commit=sum(
                bool(r["patch"]["worktree_bytes"]) and not c["post_commit"]
                for r, c in subset
            ),
            dirty_mention=sum(
                r["label"] == "empty_patch"
                and bool(c["post_mention"])
                and bool(r["patch"]["worktree_bytes"])
                and not c["post_commit"]
                for r, c in subset
            ),
        )
    return dict(
        n=len(rows),
        cases=len({r["key"] for r in rows}),
        score=sum(r["score"] for r in rows),
        cuts=len(cuts),
        first=sum(bool(r["cuts"]) for r in rows),
        multiple=sum(len(r["cuts"]) >= 2 for r in rows),
        counts={
            k: total(k)
            for k in (
                "split",
                "next",
                "complete_context",
                "in_context",
                "edits",
                "named",
                "test_calls",
                "counts",
                "count_kept",
                "errors",
                "error_kept",
                "command",
                "done_claim",
                "next_step",
                "cue",
                "input_cue",
                "count_clipped",
                "done_no_cmd",
                "known",
                "total_mentions",
                "filelist",
                "stable",
                "carried",
                "kept",
                "list_after_drop",
                "still_hidden",
                "needs_commit",
                "latest_error",
                "latest_error_kept",
                "http200",
                "test_signal",
                "input_literal",
                "literal",
            )
        },
        latest=[
            sum(c["latest_named"] is True for c in cuts),
            sum(c["latest_named"] is not None for c in cuts),
        ],
        last_test_count=[
            sum(c["last_kept"] > 0 for c in cuts),
            sum(c["last_count"] > 0 for c in cuts),
        ],
        drop=sum(c["input_cue"] and not c["cue"] for c in cuts),
        drop_empty=sum(c["input_cue"] and not c["chars"] for c in cuts),
        missing_stays=sum(not c["input_cue"] and not c["cue"] for c in cuts),
        reappears=sum(not c["input_cue"] and c["cue"] for c in cuts),
        blank=dict(
            events=sum(not c["chars"] for c in cuts),
            transitions=len(after_blank),
            resumed=sum(bool(c["chars"]) for c in after_blank),
            cue_back=sum(c["cue"] for c in after_blank),
            no_context=sum(c["next"] and not c["in_context"] for c in after_blank),
            per_type={
                k: dict(n=len(out), bounds=[min(out), max(out)] if out else None)
                for k, out in [
                    (
                        "first",
                        [c["output"] for c in cuts if not c["chars"] and c["split"]],
                    ),
                    (
                        "update",
                        [
                            c["output"]
                            for c in cuts
                            if not c["chars"] and not c["split"]
                        ],
                    ),
                ]
            },
            episodes=len(empty),
            cases=len({r["key"] for r in empty}),
            labels=co.Counter(r["label"] for r in empty),
            final=sum(not r["cuts"][-1]["chars"] for r in empty),
            had_impl=sum(
                any(t <= c["at"] for t in r["marks"]["impl"]) for r, c in from_first
            ),
            had_green=sum(
                any(t <= c["at"] for t in r["marks"]["local_green"])
                for r, c in from_first
            ),
            had_red=sum(
                any(t <= c["at"] for t in r["marks"]["red"]) for r, c in from_first
            ),
            edited_after=sum(
                any(t > c["at"] for t in r["marks"]["impl"]) for r, c in from_first
            ),
        ),
        last=rr,
        **({"within": progression(rows)} if any(c["semantic"] for c in cuts) else {}),
        reads=matched(rows, "read"),
        bash=matched(rows, "bash"),
        early=dict(
            n=len(events),
            **{
                k: sum(bool(e[k]) for e in events)
                for k in (
                    "specific",
                    "specific_5",
                    "used_in_5",
                    "exact_again",
                    "file_list",
                    "filename",
                    "retained_copy",
                    "content_in_body",
                    "error",
                )
            },
            no_edit_repeat=sum(
                e["exact_again"] and not e["edits_after"] for e in events
            ),
        ),
        semantic=semantic([c["semantic"] for c in cuts if c["semantic"]]),
        method={
            m: semantic([c["semantic"] for c in cuts if c["reader"] == m])
            for m in ("primary", "single")
        },
        missing=sum(not c["semantic"] for c in cuts),
        later=semantic(
            [
                c["semantic"]
                for c in cuts
                if c["semantic"] and c["seq"] > 1 and c["chars"]
            ]
        ),
        first_read=semantic(
            [
                c["semantic"]
                for c in cuts
                if c["semantic"] and c["seq"] == 1 and c["chars"]
            ]
        ),
        semantic_nonblank=semantic(
            [c["semantic"] for c in cuts if c["semantic"] and c["chars"]]
        ),
    )


def pair_data():
    result = []
    stats = {a: read(HERE / "transfer" / "paired" / (a + ".json")) for a in ARMS}
    for i, r in enumerate(read(HERE / "states.json")):
        p = read(HERE / "pairs" / f"{i:02}.json")
        x = stats[r["arm"]][r["key"]][0]
        assert (x["seq"], r["key"], r["cut"]) == (p["cut"], p["key"], p["cut"])
        assert len({s["messages"] for s in p["results"].values()}) == 1 and all(
            s["valid"] and s["input"] == p["input"] for s in p["results"].values()
        )
        reviews, cross = {}, {}
        for folder, answers in (("ratings", reviews), ("cross", cross)):
            for order in ("a", "b"):
                tag = f"p{i:02}{order}"
                path = HERE / folder / (tag + ".json")
                if not path.exists():
                    continue
                v = read(path)
                if not v["ratings"]:
                    continue
                assert (
                    v["key"] == r["key"]
                    and v["cut"] == r["cut"]
                    and v["input"] == p["input"]
                )
                assert all(
                    x[k]["chars"] == v["ratings"][k]["chars"] for k in ("kd", "gen")
                )
                first = "gen" if (i % 2 == 1) != (order == "b") else "kd"
                assert v["order"][0] == first
                if folder == "cross":
                    fingerprints = [
                        read(HERE / "calls" / name / tag / "receipt.json")["messages"]
                        for name in ("audit-medium", "cross")
                    ]
                    assert len(set(fingerprints)) == 1
                answers[first] = v["ratings"]
        singles = {}
        for k, a in p["results"].items():
            digest = a["hash"] if a["stop"] == "stop" else sha(b"")
            q = supplement(
                f"p{i:02}-{k}", r["key"], r["arm"], r["cut"], p["input"], digest
            )
            if q:
                assert q["chars"] == x[k]["chars"]
                singles[k] = q
        result.append(
            dict(
                **p,
                case=r["case"],
                sample=r["sample"],
                identity=r["identity"],
                original_score=r["score"],
                facts=x,
                reviews=reviews,
                cross=cross,
                singles=singles,
            )
        )
    return result


def grade_summary(r, order="mean"):
    # Restrict to common applicable dimensions in each judgment.
    labels = []
    source = (
        r["reviews"]
        if order != "single"
        else ({"single": r["singles"]} if len(r["singles"]) == 2 else {})
    )
    for name, ratings in source.items():
        if order not in ("mean", name):
            continue
        fields = [f for f in DIMS if min(ratings[k][f] for k in ("kd", "gen")) >= 0]
        vals = {k: {f: ratings[k][f] / 2 for f in fields} for k in ("kd", "gen")}
        for k in vals:
            vals[k]["overall"] = st.mean(vals[k].values())
            vals[k]["contradiction"] = int(
                bool(ratings[k]["error"] and ratings[k]["exact"])
            )
        labels.append(vals)
    if not labels:
        return {}
    return {
        key: tuple(
            st.mean(v[k][key] for v in labels if key in v[k]) for k in ("kd", "gen")
        )
        for key in (*DIMS, "overall", "contradiction")
        if any(key in v["gen"] for v in labels)
    }


def pair_stats(data):
    def valid(r):
        return all(row["stop"] == "stop" for row in r["results"].values())

    def effect(group, order="mean"):
        z = [grade_summary(r, order) for r in group]
        keys = (*DIMS, "overall", "contradiction")
        return {
            f: paired(*zip(*[v[f] for v in z if f in v]))
            for f in keys
            if any(f in v for v in z)
        }

    def facts(rows, k):
        z = [r["facts"][k] for r in rows]
        results = [r["results"][k] for r in rows]
        return dict(
            cases=len(z),
            cap=sum(item["stop"] == "length" for item in results),
            blank=sum(item["stop"] == "stop" and not item["chars"] for item in results),
            median_chars=st.median(a["chars"] for a in z),
            median_output=st.median(a["output"] for a in results),
            latest_named=[
                sum(bool(x["latest_named"]) for x in z),
                sum(x["latest_named"] is not None for x in z),
            ],
            **{
                f: sum(x[f] for x in z)
                for f in (
                    "edits",
                    "named",
                    "cue",
                    "next_step",
                    "needs_commit",
                    "errors",
                    "error_kept",
                    "last_count",
                    "last_kept",
                )
            },
        )

    rev = [r for r in data if len(r["reviews"]) == 2]
    report = dict(
        n=len(data),
        reviewed=co.Counter(len(r["reviews"]) for r in data),
        input=[
            min(r["input"] for r in data),
            st.median(r["input"] for r in data),
            max(r["input"] for r in data),
        ],
        both=sum(valid(r) for r in data),
        first=sum(r["split"] for r in data),
    )
    report["availability"] = paired(
        *[[int(r["results"][k]["stop"] == "stop") for r in data] for k in ("kd", "gen")]
    )
    for key, s in [
        ("full", data),
        ("valid", [r for r in data if valid(r)]),
        ("prefix", [r for r in data if r["split"]]),
        ("update", [r for r in data if not r["split"]]),
    ]:
        report[key] = dict(**{k: facts(s, k) for k in ("kd", "gen")}, quality=effect(s))

    def cross_data(r):
        return dict(r, reviews=r["cross"])

    complete = [r for r in data if valid(r)]
    report["cross_valid"] = effect([cross_data(r) for r in complete])
    report["cross_full"] = effect([cross_data(r) for r in data])
    common = [(r, r["reviews"].keys() & r["cross"].keys()) for r in complete]
    # Compare the readers on identical states AND identical available orders.
    report["common"] = {
        method: effect(
            [
                dict(r, reviews={k: r[method][k] for k in sorted(shared)})
                for r, shared in common
                if shared
            ]
        )
        for method in ["reviews", "cross"]
    }
    report["valid_order"] = {
        key: effect([r for r in rev if valid(r)], key).get("overall")
        for key in ("kd", "gen")
    }
    report["length"] = {}
    for short in ("kd", "gen"):
        other = "gen" if short == "kd" else "kd"
        selection = [
            r
            for r in complete
            if r["facts"][short]["chars"] < r["facts"][other]["chars"]
        ]
        report["length"][short] = dict(
            n=len(selection),
            primary=effect(selection).get("overall"),
            cross=effect([cross_data(r) for r in selection]).get("overall"),
        )
    report["order"] = {key: effect(rev, key).get("overall") for key in ("kd", "gen")}
    report["two_orders"] = effect(rev)
    report["complete_valid"] = effect([r for r in rev if valid(r)])
    report["single"] = effect(data, "single")
    report["single_valid"] = effect([r for r in data if valid(r)], "single")
    for key in ("full", "valid"):
        rows = [r for r in data if key == "full" or valid(r)]
        for numerator, denominator in [
            ("named", "edits"),
            ("count_kept", "counts"),
            ("error_kept", "errors"),
        ]:
            groups = [r["facts"] for r in rows if r["facts"]["kd"][denominator] > 0]
            assert all(u["kd"][denominator] == u["gen"][denominator] for u in groups)
            report[key][numerator + "_paired"] = paired(
                *[
                    [u[k][numerator] / u[k][denominator] for u in groups]
                    for k in ("kd", "gen")
                ]
            )
            report[key][numerator + "_weighted"] = interval(
                [
                    (u["kd"][numerator] - u["gen"][numerator], u["kd"][denominator])
                    for u in groups
                ]
            )
    report["same_direction"] = co.Counter()
    for r in rev:
        ls = [grade_summary(r, k)["overall"] for k in ("kd", "gen")]
        signs = [int(x > y) - int(x < y) for x, y in ls]
        report["same_direction"][
            "agree"
            if signs[0] == signs[1]
            else "reverse"
            if 0 not in signs
            else "one_tie"
        ] += 1
    return report


def review_log():
    """Bind applied, capped and invalid readings to individual pre-request receipts."""
    import re

    from core.files import encoded

    log = {}
    ids = set()
    for source, folder in [
        ("audit-medium", "ratings"),
        ("cross", "cross"),
        ("single", "secondary"),
    ]:
        by_tag = {}
        for path in sorted((HERE / "calls" / source).glob("*/receipt.json")):
            tag = path.parent.name
            if not re.fullmatch(
                r"(?:(?:genv1|high|medium|200k|380k)-\d{3}-\d{2}|p\d{2}(?:[ab]|-(?:gen|kd)))",
                tag,
            ):
                continue
            before = read(path)
            after = read(path.parent / "result.json")
            assert all(after[k] == v for k, v in before.items())
            assert before["id"] not in ids and after["valid"] and after["match"]
            ids.add(before["id"])
            verdict = HERE / folder / (tag + ".json")
            record = read(verdict) if verdict.exists() else {}
            outcome = (
                "rated"
                if record.get("ratings")
                else "capped"
                if after["stop"] == "length"
                else "invalid"
            )
            by_tag[tag] = dict(
                id=before["id"],
                at=before["at"],
                status=after["status"],
                stop=after["stop"],
                model=before["model"],
                effort=before["effort"],
                limit=before["limit"],
                messages=before["messages"],
                request=before["body"],
                reply=after["hash"],
                outcome=outcome,
                verdict=sha(encoded(record)) if record else None,
            )
        log[source] = by_tag
    assert list(map(len, log.values())) == [1191, 100, 269]
    failed = {
        k
        for k, v in log["audit-medium"].items()
        if not k.startswith("p") and v["outcome"] != "rated"
    }
    assert failed == {k for k in log["single"] if not k.startswith("p")}
    assert all(
        log["audit-medium"][k]["messages"] == v["messages"]
        for k, v in log["cross"].items()
    )
    return log


if __name__ == "__main__":
    os.umask(0o077)
    rows = stream()
    data = pair_data()
    summary = {
        "history": {
            arm: historics([r for r in rows if arm in ("all", r["arm"])])
            for arm in ["all", *ARMS]
        },
        "pairs": pair_stats(data),
    }
    if "--seal" in sys.argv:
        freeze(OUT / "reviews.json", review_log())
        freeze(OUT / "compact.json", summary)
        freeze(OUT / "paired.json", data)
        freeze(OUT / "checkpoints.json", rows)
    print(summary["history"]["all"]["blank"], summary["pairs"]["reviewed"])
