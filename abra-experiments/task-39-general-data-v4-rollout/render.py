"""Publish only aggregate lengths, audited counts and the offline OCC mixture page."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

from training.occ import ROOT, check, private, read, save, sha
from training.occ.assets import delivery, fingerprint, registry
from training.occ.naming import SOURCES, asset_name
from training.occ.release import S, summarize

HERE = Path(__file__).resolve().parent
WORK = ROOT / ".data/processed" / HERE.name / "occ-certified"
RECIPE = ROOT / "data-recipes/general_seven_sources_2026_12_31_v4"
DOC = ROOT / "abra-tasks" / HERE.name
CHECKS = HERE / "checks/occ"
sys.path[:0] = [
    str(HERE.parent / name)
    for name in ("task-29-general-rollout", "task-28-next-data-integration")
]
import occ_report
import summary


def main():
    stat = read(RECIPE / "statistics.json")
    check(stat["data_id"] == RECIPE.name)
    check(sha(RECIPE / "recipe.yaml") == stat["recipe_sha256"])
    folder = WORK / "mixtures" / stat["version"]
    sample = folder / "sample.jsonl"
    check(stat == read(folder / "statistics.json"))
    check(sha(sample) == stat["sample_sha256"])
    data = read(WORK / "config.json")
    catalog = WORK / "catalog" / data["version"]
    parent = read(catalog / "summary.json")
    check(
        sha(catalog / "summary.json")
        == read(HERE / "balance/retention.json")["catalog_sha256"]
    )
    for fn, h in parent["hashes"].items():
        check(sha(catalog / fn) == h)
    with sample.open("rb") as f:
        tracks = list(map(json.loads, f))
    info = summarize(tracks)
    check(parent["after"] == info and info["totals"] == stat["totals"])
    check(len({t["id"] for t in tracks}) == len(tracks) == stat["unique_tracks"])
    check(len({t["question"] for t in tracks}) == len(tracks))
    check(all(not t["repeat"] and t["parent_sha256"] == t["sha256"] for t in tracks))
    cards, categories = {}, {}
    for t in tracks:
        k = t["item"]
        check(asset_name(t["version"], k) == t["asset"])
        cards[k] = (SOURCES[k]["name"], t["asset"])
        categories[k] = t["category"]
    parents = {card: info["sources"][k] for k, (_, card) in cards.items()}
    check(parents == stat["sources"] and info["categories"] == stat["categories"])
    check(len(parents) == parent["assets"])
    out = delivery(data)
    hashes = {}
    with registry(out, readonly=True) as reg:
        for name, totals in {**parents, RECIPE.name: info["totals"]}.items():
            entry = reg[name]
            check(entry["totals"] == totals)
            hashes[name] = fingerprint(out / entry["path"])
            check(hashes[name] == entry["sha256"])
    private(CHECKS)
    info["occ"] = stat["sample_sha256"]
    order = sorted(stat["categories"], key=lambda k: -stat["categories"][k][S])
    with (
        patch.object(occ_report, "OUT", CHECKS),
        patch.object(summary, "HERE", HERE),
        patch.object(summary, "TARGET", cards),
        patch.object(summary, "DOMAIN", categories),
        patch.object(summary, "CATEGORIES", order),
    ):
        occ_report.lengths(sample, tracks, info["totals"])
        html = summary.html(info, mixture_id=RECIPE.name, cards=cards)
    check(html.count('class="copy"') == len(cards) + 1)
    check(
        not any(s in html for s in ("oss://", "/SPX", "http://", "https://", ".data/"))
    )
    (DOC / "summary.html").write_text(html)
    save(
        CHECKS / "verified.json",
        dict(
            accepted=sha(WORK / "accepted.yaml"),
            summary=sha(catalog / "summary.json"),
            validation=sha(folder / "validation.json"),
            sample=sha(sample),
            page=sha(DOC / "summary.html"),
            assets=hashes,
            totals=stat["totals"],
        ),
    )
    print(RECIPE.name, stat["totals"])


if __name__ == "__main__":
    main()
