"""Rebuild the offline candidate page and the marked tables in the task report."""

import json
import math
import os
from collections import Counter
from statistics import median
from unittest.mock import patch

import occ_report
import summary
from scan import BASE, DEST, ENG, HERE, ID, OLD, ROOT
from training.occ import check, read, save, sha
from training.occ.naming import SOURCES, asset_name
from training.occ.release import F, S, summarize
from verify import CHECKS, INDEX, TARGET, sealed_rows

DOC = ROOT / "abra-tasks" / HERE.name
ACT = (
    "kept",
    "displaced",
    "duplicate_prompt",
    "source_removed",
    "added",
    "unused",
    "pending",
)
DOMAINS = ("SWE", "终端操作", "数学", "科学", "检索", "指令与对话", "算法编程", "办公")


def page():
    stat = read(DEST / "statistics.json")
    v = read(CHECKS / "verified.json")
    check(v["validation_sha256"] == sha(INDEX / "validation.json"))
    check(v["sample_sha256"] == stat["sample_sha256"] == sha(INDEX / "sample.jsonl"))
    check(v["totals"] == stat["totals"] and stat == read(INDEX / "statistics.json"))
    with (INDEX / "sample.jsonl").open("rb") as f:
        ts = list(map(json.loads, f))
    data = summarize(ts)
    data["occ"] = v["sample_sha256"]
    check(data["totals"] == v["totals"] and data["categories"] == stat["categories"])
    cards = {}
    reg = read(TARGET.parent.parent / "reports/assets.json")["assets"]
    check(reg[ID]["sha256"] == v["asset_sha256"])
    for t in ts:
        key = t["item"]
        check(
            asset_name(t["version"], key) == t["asset"]
            and summary.DOMAIN[key] == t["category"]
        )
        cards[key] = (SOURCES[key]["name"], t["asset"])
    check(
        {card: data["sources"][k] for k, (_, card) in cards.items()} == stat["sources"]
    )
    check(all(reg[x["data_id"]]["totals"] == x["available"] for x in stat["sampling"]))
    with (
        patch.object(occ_report, "OUT", CHECKS),
        patch.object(summary, "HERE", HERE),
        patch.object(summary, "TARGET", cards),
    ):
        occ_report.lengths(INDEX / "sample.jsonl", ts, v["totals"])
        html = summary.html(data, mixture_id=ID, cards=cards)
    check(
        html.count('class="copy"') == len(cards) + 1
        and all(
            x not in html for x in ("oss://", "/SPX", "http://", "https://", ".data/")
        )
    )
    (DOC / "summary.html").write_text(html)


def length(g, key):
    x = sorted(r[key] for r in g)
    if x:
        return [
            median(x),
            x[math.ceil(0.95 * len(x)) - 1],
            x[math.ceil(0.99 * len(x)) - 1],
            max(x),
        ]
    return None


def budget(g):
    return {"n": len(g), "sup": sum(r["sup"] for r in g)}


def measure(g):
    a = budget(g)
    check(len(g) == len({r["q"] for r in g}))
    a.update(
        full=sum(r["full"] for r in g),
        segments=len(g),
        prior_review=dict(Counter(r["old_review"] or "none" for r in g)),
        lengths={key: length(g, key) for key in ("full", "thought", "sup", "turns")},
        long=budget([r for r in g if r["full"] > 131072]),
        pre=sum(r["pre"] for r in g),
        reasoning=sum(r["rc"] for r in g if r["edited"]),
        recovery=sum(bool(r["retry_checks"]) for r in g),
        exact=sum(any(link[3] == 2 for link in r["retry_checks"]) for r in g),
        strong=sum(r["verified"] == 2 and r["checked_last"] for r in g),
        checks_after_error=sum(bool(r["failures"]) and r["checked_last"] for r in g),
        cycle_long=sum(r["cycle"] and r["full"] > 131072 for r in g),
        long_search=budget(
            [r for r in g if r["domain"] == "检索" and r["turns"] >= 15]
        ),
        extra_calls=sum(r["calls"] - r["tool_turns"] for r in g),
        tool_turns=sum(r["tool_turns"] for r in g),
        total_calls=sum(r["calls"] for r in g),
        repeated_read_or_failure=sum(r["stalled"] for r in g),
        pass_within_two_turns_of_end=sum(
            r["tested_green"] and r["tail"] <= 2 for r in g
        ),
        cycle_and_final_green=sum(r["cycle"] and r["final_green"] for r in g),
        multi_image_input=sum(r["n_images"] > 1 for r in g),
        shared_questions=sum(r["common"] for r in g),
        short=sum(r["answer"] < 20 for r in g),
        long_science=sum(
            r["domain"] == "科学" and 30000 <= r["thought"] <= 80000 for r in g
        ),
        common_long_science=sum(
            r["domain"] == "科学" and r["common"] and 30000 <= r["thought"] <= 80000
            for r in g
        ),
        long_math=sum(r["domain"] == "数学" and r["thought"] > 40000 for r in g),
    )
    for k in (
        "watch",
        "edited",
        "cycle",
        "strict",
        "retest",
        "tested_green",
        "final_green",
        "same_green",
        "checked_last",
        "failures",
        "stalled",
        "calls",
        "final_tb",
        "tb",
    ):
        a[k] = sum(bool(r[k]) for r in g)
    return a


def compare(g):
    before = [r for r in g if r["base"]]
    after = [r for r in g if r["take"]]
    flow = {key: budget([r for r in g if r["action"] == key]) for key in ACT}
    a, b = measure(before), measure(after)
    for k in ("n", "sup"):
        check(
            a[k] == sum(flow[t][k] for t in ACT[:4])
            and b[k] == flow["kept"][k] + flow["added"][k]
        )
        check(budget(g)[k] == sum(v[k] for v in flow.values()))
    return {"v3": a, "v31": b, "flow": flow}


def metrics():
    rows, _ = sealed_rows()
    items = sorted({r["item"] for r in rows})
    sources = {i: compare([r for r in rows if r["item"] == i]) for i in items}
    for s0 in read(DEST / "statistics.json")["sampling"]:
        for i in items:
            if asset_name(s0["version"], i) == s0["data_id"]:
                sources[i].update(
                    name=SOURCES[i]["name"],
                    parent="V1.1" if s0["version"] == OLD else "V2",
                    domain=summary.DOMAIN[i],
                )
    a = {
        "total": compare(rows),
        "domain": {d: compare([r for r in rows if r["domain"] == d]) for d in DOMAINS},
        "source": sources,
    }
    for v, p in (("v3", BASE), ("v31", DEST)):
        st = read(p / "statistics.json")
        for k, src in [
            ("total", {"all": a["total"]}),
            ("domain", a["domain"]),
            ("source", sources),
        ]:
            for i, x in src.items():
                if not x[v]["n"]:
                    continue
                m = (
                    st["totals"]
                    if k == "total"
                    else st["categories"][i]
                    if k == "domain"
                    else next(
                        s0["selected"]
                        for s0 in st["sampling"]
                        if asset_name(s0["version"], i) == s0["data_id"]
                    )
                )
                check(
                    (m["tracks"], m["segments"], m[S], m[F])
                    == tuple(x[v][key] for key in ("n", "segments", "sup", "full"))
                )
            check(sum(x[v]["sup"] for x in src.values()) == st["totals"][S])
    a["reviews"] = {
        key: dict(
            Counter(r["action"] for r in rows if r["watch"] and r["review"] == key)
        )
        for key in sorted({r["review"] for r in rows if r["watch"]})
    }
    a["ranking"] = {
        d: {
            k: dict(
                Counter(
                    r["action"] for r in rows if r["domain"] == d and r["reason"] == k
                )
            )
            for k in sorted({r["reason"] for r in rows if r["domain"] == d})
        }
        for d in ENG
    }
    a["decision_groups"] = {
        d: {
            key: measure([r for r in rows if r["domain"] == d and r["action"] == key])
            for key in ("added", "kept", "displaced", "unused")
        }
        for d in ENG
    }
    a["ordinary_swe"] = {
        key: measure(
            [
                r
                for r in rows
                if r["domain"] == "SWE" and r["level"] == 4 and r["take"] == keep
            ]
        )
        for key, keep in (("selected", True), ("below_cut", False))
    }
    a["non_retrieval_watch"] = {
        key: measure(
            [
                r
                for r in rows
                if r["watch"] and r["domain"] != "检索" and r["action"] == key
            ]
        )
        for key in ACT
    }
    a["long_reasoning"] = {
        key: budget(
            [
                r
                for r in rows
                if r["domain"] == key
                and r["take"]
                and (
                    r["thought"] > 40000
                    if key == "数学"
                    else 30000 <= r["thought"] <= 80000
                )
            ]
        )
        for key in ("数学", "科学")
    }
    save(CHECKS / "comparison.json", a)
    return a


def pair(a, b):
    return f"{a} → {b}"


def number(n):
    return f"{n:,}" if n is not None else "—"


def pct(n, t):
    return f"{n / t:.2%}" if t else "—"


def grid(header, rows):
    return "\n".join(
        [
            "| " + " | ".join(header) + " |",
            "| --- |" + " ---: |" * (len(header) - 1),
            *["| " + " | ".join(row) + " |" for row in rows],
        ]
    )


def tables(result):
    docs = {}
    total = result["total"]
    original = total["v3"]["sup"]
    candidate = total["v31"]["sup"]
    kept = total["flow"]["kept"]["sup"]
    added = total["flow"]["added"]["sup"]
    check(kept + added == candidate)
    docs["retention"] = (
        f"**V3.1 合版共 {number(total['v31']['n'])} 条，含 {number(candidate)} 个有效监督 tokens。** "
        f"其中保留 V3 原轨的 {number(kept)} 个监督 tokens，原版监督保留率为 **{pct(kept, original)}**。"
        f"计入回补的 {number(added)} 个监督 tokens 后，合版总量相当于 V3 的 **{pct(candidate, original)}**。"
    )
    sources = result["source"]
    order = sorted(
        sources,
        key=lambda k: (DOMAINS.index(sources[k]["domain"]), -sources[k]["v3"]["sup"]),
    )
    names = {k: sources[k]["name"] for k in sources}
    names.update(
        swe_rebench="SWE-rebench",
        smith="SWE-smith",
        feature="FeatureBench",
        swe_gym="SWE-Gym",
        tmax="TMax",
        lego="Terminal Lego",
        openthoughts="OpenThoughts",
        nemotron="Nemotron Terminal",
    )

    def compose(name, x):
        a, b = x["v3"], x["v31"]
        return [
            name,
            *[pair(number(a[k]), number(b[k])) for k in ("n", "full", "sup")],
            pair(pct(a["sup"], total["v3"]["sup"]), pct(b["sup"], total["v31"]["sup"])),
        ]

    def dist(x):
        def two(u):
            return (
                " / ".join(number(int(n) if int(n) == n else n) for n in u[:2])
                if u
                else "—"
            )

        return [
            pair(*[two(x[v]["lengths"][k]) for v in ("v3", "v31")])
            for k in ("full", "thought", "turns")
        ] + [pair(*[number(x[v]["long"]["n"]) for v in ("v3", "v31")])]

    def movement(k):
        f = sources[k]["flow"]
        return [
            names[k],
            *[number(f[a]["n"]) for a in ("kept", "displaced", "added", "unused")],
            *[number(f[a]["sup"]) for a in ("displaced", "added")],
        ]

    def behavior(k, cols, extra):
        x = sources.get(k, result["domain"].get(k))
        return [
            names.get(k, k),
            *[pair(*[number(x[v][c]) for v in ("v3", "v31")]) for c in cols],
            *[pair(*[fn(x[v]) for v in ("v3", "v31")]) for fn in extra],
        ]

    head = ["原轨 / 独立题数", "整轨 tokens", "有效监督 tokens", "全库监督占比"]
    lens = ["整轨 P50 / P95", "思考 P50 / P95", "助手轮 P50 / P95", ">128K 条数"]
    docs["domains"] = grid(
        ["领域", *head], [compose(d, x) for d, x in result["domain"].items()]
    )
    docs["lengths"] = grid(
        ["领域", *lens],
        [[d, *dist(x)] for d, x in [*result["domain"].items(), ("全库", total)]],
    )
    docs["flow"] = grid(
        ["来源", "保留", "换出", "补入", "池内未选", "换出监督", "补入监督"],
        [movement(k) for k in order if sources[k]["domain"] in ENG],
    )
    docs["swe"] = grid(
        [
            "来源",
            "独立复测",
            "独立通过",
            "末改后通过",
            "失败改测",
            "改实现再测",
            "首改前思考",
            "超长监督",
        ],
        [
            behavior(
                k,
                ["retest", "tested_green", "final_green", "cycle", "strict"],
                [
                    lambda x: pct(x["pre"], x["reasoning"]),
                    lambda x: pct(x["long"]["sup"], x["sup"]),
                ],
            )
            for k in ["swe_gym", "smith", "swe_rebench", "feature", "SWE"]
        ],
    )
    docs["terminal"] = grid(
        [
            "来源",
            "独立检查",
            "测试或断言",
            "有异常信号",
            "异常后检查",
            "同目标重试并检查",
            "同调用重试并检查",
        ],
        [
            behavior(
                k,
                [
                    "checked_last",
                    "strong",
                    "failures",
                    "checks_after_error",
                    "recovery",
                    "exact",
                ],
                [],
            )
            for k in ["tmax", "lego", "openthoughts", "nemotron", "终端操作"]
        ],
    )
    docs["sources"] = grid(
        ["领域 · 来源 · 父版", *head],
        [
            compose(
                " · ".join((sources[k]["domain"], names[k], sources[k]["parent"])),
                sources[k],
            )
            for k in order
        ],
    )
    docs["source_lengths"] = grid(
        ["来源", *lens], [[names[k], *dist(sources[k])] for k in order]
    )
    return docs


if __name__ == "__main__":
    os.umask(0o077)
    page()
    blocks = tables(metrics())
    file = DOC / "report.md"
    if file.exists():
        doc = file.read_text()
        for name, table in blocks.items():
            start, end = f"<!-- {name} -->", f"<!-- /{name} -->"
            check(doc.count(start) == doc.count(end) == 1)
            doc = (
                doc.split(start)[0]
                + start
                + "\n"
                + table
                + "\n"
                + end
                + doc.split(end)[1]
            )
        file.write_text(doc)
    else:
        for name in ("domains", "swe", "terminal", "lengths", "flow"):
            print(blocks[name])
