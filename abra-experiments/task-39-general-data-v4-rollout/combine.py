"""Freeze the exact V3.1 and V4 deliveries, then mix only those members offline."""

import json
import os
import sys
from pathlib import Path

import yaml
from training.occ import (
    ROOT,
    assets,
    check,
    digest,
    line,
    mix,
    private,
    read,
    save,
    sha,
)
from training.occ.release import S, totals, unique

HERE = Path(__file__).resolve().parent
BASE = ROOT / ".data/processed"
VERSION = "2026-12-31-v5"
ID = "general_2026_12_31_v5"
WORK = BASE / HERE.name / VERSION
DEST = ROOT / "data-recipes" / ID
CHECKS = HERE / "checks/v5/occ"
PARENTS = {
    "general_2026_12_29_v3_1": BASE
    / "task-38-general-data-v3-1-resampling/2026-12-29-v3.1",
    "general_2026_12_31_v4": BASE / HERE.name / "occ-certified",
}


def freeze():
    cfg, newer = [read(p / "release.json") for p in PARENTS.values()]
    check(cfg["root"] == newer["root"])
    check(all(newer["model"][k] == v for k, v in cfg["model"].items()))
    for path in HERE.glob("t39-*/t39-*-carbon/runs/*/receipt.json"):
        receipt = read(path)
        check(all(receipt[k] in cfg["raw"] for k in ("owner", "tenant")))
    out = assets.delivery(cfg)
    catalogs, parents, sources, inputs = {}, {}, [], {}
    tracks = []
    with assets.registry(out, readonly=True) as rows:
        for name, work in PARENTS.items():
            path = ROOT / "data-recipes" / name
            spec = yaml.safe_load((path / "recipe.yaml").read_bytes())
            index = work / "mixtures" / spec["version"]
            stat = read(index / "statistics.json")
            check(stat == read(path / "statistics.json") and stat["data_id"] == name)
            check(sha(path / "recipe.yaml") == stat["recipe_sha256"])
            check(sha(index / "sample.jsonl") == stat["sample_sha256"])
            check(rows[name]["sha256"] == assets.fingerprint(out / rows[name]["path"]))
            with (index / "sample.jsonl").open("rb") as f:
                items = list(map(json.loads, f))
            check(totals(items) == stat["totals"] == rows[name]["totals"])
            check(
                all(
                    not t["repeat"] and t["sha256"] == t["parent_sha256"] for t in items
                )
            )
            check({t["asset"] for t in items} == stat["sources"].keys())
            tracks.extend(items)
            catalogs.update(spec["catalogs"])
            parents.update(stat["parents"])
            for s in spec["sources"]:
                if s["data_id"] in stat["sources"]:
                    sources.append(
                        {
                            "version": s["version"],
                            "mode": "frozen",
                            "data_id": s["data_id"],
                        }
                    )
            inputs[name] = {
                "sha256": rows[name]["sha256"],
                "sample": stat["sample_sha256"],
                "totals": stat["totals"],
            }
    unique(tracks)
    check(len(tracks) == len({t["question"] for t in tracks}) == 13711)
    check(len(sources) == len({s["data_id"] for s in sources}) == 40)
    selection = b"".join(
        line(mix.member(t)) for t in sorted(tracks, key=lambda t: t["id"])
    )
    spec = {
        "name": "General",
        "data_id": ID,
        "version": VERSION,
        "unit": S,
        "total": totals(tracks)[S],
        "seed": 39,
        "shortage": "error",
        "oversample": False,
        "catalogs": catalogs,
        "frozen": {"sha256": digest(selection), "parents": parents},
        "sources": sources,
    }
    private(WORK)
    save(WORK / "release.json", cfg)
    save(WORK / "selection.jsonl", selection)
    save(private(DEST) / "recipe.yaml", yaml.safe_dump(spec, sort_keys=False).encode())
    save(private(CHECKS) / "inputs.json", inputs)
    print("Frozen", totals(tracks), flush=True)


def report():
    """Keep separate versioned assets in the table, align Finance with V4."""
    from unittest.mock import patch

    from render import occ_report, summary
    from training.occ.naming import SOURCES, asset_name
    from training.occ.release import summarize

    index = WORK / "mixtures" / VERSION
    proof = read(CHECKS / "verified.json")
    stat = read(DEST / "statistics.json")
    check(stat == read(index / "statistics.json"))
    sample = index / "sample.jsonl"
    check(sha(sample) == proof["sample"] == stat["sample_sha256"])
    check(sha(index / "validation.json") == proof["validation"])
    check(sha(DEST / "recipe.yaml") == proof["recipe"] == stat["recipe_sha256"])
    with sample.open("rb") as f:
        tracks = list(map(json.loads, f))
    unique(tracks)
    check(
        len({t["question"] for t in tracks}) == len(tracks) == proof["unique_questions"]
    )
    check(all(t["parent_sha256"] == t["sha256"] and not t["repeat"] for t in tracks))
    check(
        b"".join(line(mix.member(t)) for t in sorted(tracks, key=lambda t: t["id"]))
        == (WORK / "selection.jsonl").read_bytes()
    )
    check(sha(WORK / "selection.jsonl") == proof["selection"])
    cards, domains = {}, {}
    for t in tracks:
        source, item = t["asset"], t["item"]
        check(asset_name(t["version"], item) == source)
        cards[source] = (SOURCES[item]["name"], source)
        domain = {
            "dr_tulu2_finance": "跨文档计算",
            "envfactory_rl": "EnvFactory 多步工具任务",
        }.get(item, t["category"])
        check(domains.setdefault(source, domain) == domain)
        t["item"], t["category"] = source, domain
    data = summarize(tracks)
    check(data["totals"] == stat["totals"] == proof["totals"])
    check(data["sources"] == stat["sources"])
    data["occ"] = proof["sample"]
    order = sorted(data["categories"], key=lambda g: -data["categories"][g][S])
    doc = ROOT / "abra-tasks" / HERE.name / "v5"
    doc.mkdir(exist_ok=True)
    with (
        patch.object(occ_report, "OUT", CHECKS),
        patch.object(summary, "CATEGORIES", order),
        patch.object(summary, "DOMAIN", domains),
        patch.object(summary, "TARGET", cards),
    ):
        occ_report.lengths(sample, tracks, data["totals"])
        profile = read(CHECKS / "lengths.json")
        check(profile["index"] == data["occ"] and profile["totals"] == data["totals"])
        with patch.object(
            summary,
            "length_profile",
            return_value=(profile["lengths"], profile["bins"]),
        ):
            html = summary.html(data, mixture_id=ID, cards=cards)
    check(html.count('class="copy"') == len(cards) + 1)
    check(
        all(x not in html for x in ("oss://", "/SPX", "http://", "https://", ".data/"))
    )
    (doc / "summary.html").write_text(html)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["freeze"]:
        freeze()
    elif sys.argv[1:] == ["verify"]:
        mix.run(WORK, DEST / "recipe.yaml", verify_only=True)
    elif sys.argv[1:] == ["report"]:
        report()
    else:
        raise SystemExit("use freeze, verify or report")
