"""Reconcile the historical mixture, sealed asset directories and final OCC membership."""

import json
import math
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
from statistics import median

import summary
import yaml
from training.occ import MODEL, PIN, check, private, read, save, sha
from training.occ.mix import plan, version_inputs
from training.occ.naming import SOURCES, asset_name, resolve
from training.occ.release import F, S, summarize, totals
from versions import CHECKS, PRIVATE, V1, V2, V3, d

ROOT = PRIVATE / "occ"
OUT = CHECKS / "occ"
V0 = d.old.VERSION
RECIPE = d.WORK / "data-recipes/general_2026_12_23_v3"
VERS = [V0, V1, V2, V3]
LABELS = ["V1", "V1.1", "V2", "V3"]


def lengths(sample, rows, total):
    bins = [
        {"segments": 0, "supervision_tokens": 0} for _ in range(len(summary.LIMITS) + 1)
    ]
    values = defaultdict(list)
    for t in rows:
        data = totals([t])
        for key, field in [("full", F), ("supervised", S)]:
            values[key].append(data[field])
        for z in t["parts"]:
            bucket = bins[bisect_left(summary.LIMITS, z[F])]
            bucket["segments"] += 1
            bucket[S] += z[S]
            values["segment"].append(z[F])
    stats = {}
    for key, x in values.items():
        x.sort()
        n = len(x)
        check(n == total["segments" if key == "segment" else "tracks"])
        check(sum(x) == total[S if key == "supervised" else F])
        stats[key] = {
            "mean": sum(x) / n,
            "median": median(x),
            "p95": x[math.ceil(0.95 * n) - 1],
            "p99": x[math.ceil(0.99 * n) - 1],
            "max": x[-1],
        }
    save(
        OUT / "lengths.json",
        {
            "index": sha(sample),
            "totals": total,
            "lengths": stats,
            "bins": bins,
            "upper_inclusive": list(summary.LIMITS),
        },
    )


def load():
    private(OUT)
    proof = read(ROOT / "catalog/versions.json")["versions"]
    findings = read(ROOT / "findings.json")
    check(findings["audit"] == sha(ROOT / "audit.json"))
    audit = read(ROOT / "audit.json")
    alltracks = {}
    assets = {}
    for ver, n in zip(VERS, [16, 16, 25]):
        folder = ROOT / "catalog" / ver
        checked = read(folder / "validation.json")
        check(len(checked) == n == proof[ver]["assets"])
        for a, q in checked.items():
            check(a not in assets)
            check(q["directory"]["ok"] and all(z["ok"] for z in q["files"]))
            check(q["paired"] and q["loss_ranges"] and q["source_equality"])
            assets[a] = {
                "version": ver,
                "totals": q["totals"],
                "path": "datasets/" + a,
                "readme": q["readme"],
                "queries": q["queries"],
                "files": [z["sha256"] for z in q["files"]],
                "valid": True,
            }
        with (folder / "tracks.jsonl").open("rb") as f:
            members = list(map(json.loads, f))
        check(len({t["question"] for t in members}) == len(members))
        check(summarize(members) == proof[ver]["after"])
        alltracks[ver] = {t["id"]: t for t in members}
        check(alltracks[ver].keys() <= audit.keys())
    manifest = read(Path(read(ROOT / "release.json")["root"]) / "reports/assets.json")[
        "assets"
    ]
    check(len(assets) == 57 and assets.keys() <= manifest.keys())
    for name, entry in assets.items():
        check(all(entry[k] == manifest[name][k] for k in ["version", "totals", "path"]))
    index = ROOT / "mixtures" / V3
    sample = index / "sample.jsonl"
    with sample.open("rb") as f:
        members = list(map(json.loads, f))
    stat = read(index / "statistics.json")
    check(
        stat == read(RECIPE / "statistics.json")
        and stat["sample_sha256"] == sha(sample)
    )
    recipe = resolve(yaml.safe_load((RECIPE / "recipe.yaml").read_text()))
    pools, _ = version_inputs(ROOT, recipe)
    expected, counts = plan(recipe, pools)
    check(
        [z["id"] for z in expected] == [t["id"] for t in members]
        and counts["totals"] == stat["totals"]
    )
    check(
        len(members)
        == len({t["question"] for t in members})
        == len({t["id"] for t in members})
    )
    selected = defaultdict(set)
    for t in members:
        h = t["id"]
        selected[t["version"]].add(h)
        parent = alltracks[t["version"]][h]
        check(
            t["sha256"] == parent["sha256"]
            and t["parts"] == parent["parts"]
            and not t["repeat"]
        )
    check(set(selected) == {V1, V2} and selected[V2] == set(alltracks[V2]))
    check(
        all(
            t["id"] in selected[V1]
            for t in alltracks[V1].values()
            if t["item"] == "arena"
        )
    )
    check(
        len(stat["sources"]) == 37
        and not {
            asset_name(V1, k)
            for k in ("docvqa", "infographicvqa", "chartqa", "textvqa")
        }
        & stat["sources"].keys()
    )
    with (CHECKS / (V3 + "-tracks.jsonl")).open("rb") as f:
        original = list(map(json.loads, f))
    old = {t["id"] for t in original}
    new = {t["id"] for t in members}
    check(len(old) == len(original) == 13022 and old <= audit.keys())
    valid = set(alltracks[V1]) | set(alltracks[V2])
    prior = read(CHECKS / "json-replay/releases.json")["versions"][V3]
    release = read(ROOT / "release.json")
    quality = set(release["confirmed_exclusions"])
    raw = set().union(*(release["source_errors"][v].keys() for v in [V1, V2]))
    check(old - valid == old & (raw | quality))
    review = read(ROOT / "judge/report.json")
    check(sha(ROOT / "judge/report.json") == release["judge_sha256"])
    check(len(quality) == review["actions"].get("DROP", 0))
    review["versions"] = {}
    for ver in VERS[:3]:
        excluded = read(ROOT / "catalog" / ver / "excluded.json")
        fmt = set(release["source_errors"][ver])
        affected = {x["id"] for x in excluded} & quality
        review["versions"][ver] = dict(
            flagged=proof[ver]["flagged"],
            format=len(fmt),
            confirmed=len(affected),
            both=len(affected & fmt),
            additional=len(affected - fmt),
            excluded=len(excluded),
        )
        check(len(excluded) == len(fmt | affected))
    for name, detail in findings["checks"].items():
        detail["confirmed_reason"] = review["reasons"].get(name, 0)
        detail["on_excluded_original"] = sum(
            any(s["check"] == name for s in audit[h]["signals"]) for h in quality
        )
    save(OUT / "judge.json", review)
    comparison = {
        "original": len(old),
        "covered": len(old & audit.keys()),
        "original_flagged": sum(bool(audit[h]["signals"]) for h in old),
        "original_tokens": prior["totals"],
        "reused": len(old & new),
        "format_exclusions": len(old & raw),
        "quality_additional": len((old & quality) - raw),
        "resampled_out": len((old & valid) - new),
        "added": len(new - old),
    }
    valid = read(index / "validation.json")
    check(valid["tracks"] == len(new) and all(q["ok"] for q in valid["files"]))
    mix = dict(
        **summarize(members),
        occ=sha(sample),
        contributions={
            k: totals([t for t in members if t["version"] == k])
            for k in sorted(selected)
        },
    )
    check(
        mix["totals"] == stat["totals"]
        and mix["sources"] == counts["sources"]
        and stat["sources"]
        == {
            r["data_id"]: r["selected"]
            for r in counts["sampling"]
            if r["selected"]["tracks"]
        }
    )
    key = recipe["data_id"]
    check(
        valid["directory"]["ok"]
        and manifest[key]["type"] == "mixture"
        and manifest[key]["totals"] == stat["totals"]
        and manifest[key]["path"] == "mixtures/" + key
    )
    check(all(manifest[a]["type"] == "dataset" for a in assets))
    check(len(assets) == 57 and key not in assets)
    for row in assets.values():
        row["type"] = "dataset"
    path = Path(valid["directory"]["dir"])
    assets[key] = dict(
        type="mixture",
        version=V3,
        path=manifest[key]["path"],
        totals=stat["totals"],
        readme=sha(path / "README.md"),
        queries=sha(path / "benchmark_query_ids.txt"),
        files=[z["sha256"] for z in valid["files"]],
        valid=True,
    )
    lengths(sample, members, mix["totals"])
    result = {
        "base": proof,
        "mixture": mix,
        "previous_mix": comparison,
        "model": MODEL,
        "upstream": PIN,
        "asset_count": len(assets),
        "dataset_count": len(assets) - 1,
        "mixture_data_id": key,
        "validation_sha256": sha(index / "validation.json"),
    }
    save(OUT / "versions.json", result)
    save(OUT / "assets.json", assets)
    save(OUT / "findings.json", findings)
    (summary.DOC / "summary.html").write_text(summary.occ_html(result))
    print(comparison, mix["contributions"])
    return result


def tables(result):
    views = [result["base"][v]["after"] for v in VERS[:3]] + [result["mixture"]]
    report = [
        "## OCC 各版类别和来源",
        "",
        "各格按原轨数、分段数、整轨 tokens、有效监督 tokens、监督量占本版比例排列。破折号表示该版本未采用该来源。图文题归入原学科，旧视觉来源单列。",
        "",
    ]
    for kind, items in [
        ("categories", [*summary.CATEGORIES, "多模态理解"]),
        ("sources", list(d.names)),
    ]:
        report.extend(
            [
                "| "
                + ("类别" if kind == "categories" else "数据集")
                + " | V1 | V1.1 | V2 | V3 |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for k in items:
            row = [SOURCES[k]["name"] if kind == "sources" else k]
            for view in views:
                value = view[kind].get(k)
                row.append(
                    "—"
                    if not value
                    else f"{value['tracks']:,} / {value['segments']:,} / {value[F]:,} / {value[S]:,} / {value[S] / view['totals'][S]:.2%}"
                )
            report.append("| " + " | ".join(row) + " |")
        report.append("")
    return "\n".join(report) + "\n"


if __name__ == "__main__":
    result = load()
    report = summary.DOC / "report.md"
    text = report.read_text()
    start = (
        text.index("## OCC 各版类别和来源")
        if "## OCC 各版类别和来源" in text
        else text.index("## V3 实际混合与版本对比")
    )
    report.write_text(
        text[:start] + tables(result) + text[text.index("## 原件抽查", start) :]
    )
