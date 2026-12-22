"""Select approved material, excluding only formal reservations. No model calls."""

import argparse
import json
import os
from pathlib import Path

from core import assets, pool, campaign
from core.files import read, encoded, sha, freeze
from backends.abra import require

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / ".data/processed" / HERE.name


def parent(name, row):
    if name == "mathconstruct":
        return tuple(row["reference"]["entry"])
    if name == "appworld":
        return row["family"]
    return row["id"]


def ready(specs, *, variants=False):
    # campaign.plan requires complete coverage of the supplied index.
    limits = {}
    for spec in specs:
        name, sep, count = spec.partition("=")
        require(name.isidentifier() and name not in limits)
        require(not sep or (count.isdecimal() and int(count) > 0))
        limits[name] = int(count) if sep else None
    names = list(limits)
    require(names)
    cat = read(assets.CATALOG)
    checks = HERE / "checks/full"
    eligible = read(checks / "catalog.json")["eligible"]
    coverage = read(checks / "coverage.json")
    reserved = campaign.reserved_ids(names)
    active = {"active": cat["audit_sha256"], "blacklist": cat["blacklist_sha256"]}
    rows = []
    counts = {}
    grouped = {}
    for name in names:
        path = checks / (name + ".json")
        if not path.is_file():
            path = checks.parent / (name + ".json")
        proof = encoded(coverage[name])
        if sha(proof) != cat["sources"][name]:
            proof = path.read_bytes()
        require(
            name in eligible and sha(proof) == eligible[name] == cat["sources"][name]
        )
        current = json.loads(proof)
        ref = assets.binding(name)
        require(ref["pool_index"]["sha256"] == current["sha256"])
        active[name] = cat["sources"][name]
        size = len(rows)
        seen = set()
        if not variants and current.get("variants"):
            seen.update(
                parent(name, json.loads(v))
                for v in pool.records(name, ref["pool_index"], reserved[name])
            )
        folded = 0
        # Prioritize multi-step tasks without imposing a quota on any stratum.
        ranks = (
            {"engineering": 1}
            if name == "lego"
            else {"medium_shard1": 1, "medium_shard2": 1, "easy": 2}
            if name == "nemotron"
            else {}
        )
        buckets = [[], [], []]
        for line in pool.records(name, ref["pool_index"]):
            x = json.loads(line)
            if x["id"] not in reserved[name]:
                if not variants and current.get("variants"):
                    if parent(name, x) in seen:
                        folded += 1
                        continue
                    seen.add(parent(name, x))
                buckets[ranks.get(x.get("stratum"), 0)].append(
                    dict(dataset=name, id=x["id"], item=name, material_sha256=sha(line))
                )
        for bucket in buckets:
            rows.extend(bucket)
        remaining = len(rows) - size
        require(remaining + folded + len(reserved[name]) == current["accepted"])
        if folded:
            grouped[name] = folded
        if limits[name] is not None:
            require(limits[name] <= remaining)
            del rows[size + limits[name] :]
        counts[name] = len(rows) - size
        if not counts[name]:
            active.pop(name)
    require(rows)
    index = dict(sources=active, rows=rows)
    assets.check_index(index)
    h = sha(encoded(index))
    path = DATA / "available" / (h + ".json")
    require(path.resolve() == path)
    freeze(path, index)
    require(
        path.stat().st_mode & 0o777 == 0o600
        and path.parent.stat().st_mode & 0o777 == 0o700
    )
    summary = dict(
        counts=counts,
        total=len(rows),
        index_sha256=h,
        purpose="collection",
        formal_reservations={n: len(reserved[n]) for n in names},
        relative_path=str(path.relative_to(HERE.parents[1])),
        catalog=sha(assets.CATALOG.read_bytes()),
    )
    if grouped:
        summary.update(grouped_variants=grouped)
    if variants:
        summary.update(includes_variants=True)
    receipt = HERE / "available" / (h + ".json")
    if receipt.exists():
        # Catalog additions leave a previously published subset byte-identical.
        # Keep the original catalog provenance after checking all current bindings.
        original = read(receipt)
        require(
            original["counts"] == counts
            and original["index_sha256"] == h
            and original["relative_path"] == summary["relative_path"]
        )
    else:
        freeze(receipt, summary)
    print(counts, h)
    return summary


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("names", nargs="+", help="dataset or dataset=positive_count")
    cli.add_argument(
        "--variants",
        action="store_true",
        help="Include all separately verified initial states and task variants",
    )
    args = cli.parse_args()
    ready(args.names, variants=args.variants)
