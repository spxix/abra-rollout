"""Generate an ordered, private remainder index only. No dispatch, no model choice."""

import argparse
import json
import os
from pathlib import Path

from core import assets, pool, campaign
from core.files import read, encoded, sha, freeze
from backends.abra import require

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / ".data/processed" / HERE.name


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
    # Include later campaigns, too. Reservation starts at initialization, even before a run.
    reserved = {name: set() for name in names}
    for seen in sorted((campaign.PRIVATE / "campaigns").glob("*/index.json")):
        for row in read(seen)["rows"]:
            if row["dataset"] in reserved:
                reserved[row["dataset"]].add(row["id"])
    active = {"active": cat["audit_sha256"], "blacklist": cat["blacklist_sha256"]}
    rows = []
    counts = {}
    batch_roots = []
    grouped = {}
    for name in names:
        root = HERE / "pilots" / ("t28-" + name.replace("_", "-"))
        if name == "openthoughts":
            root = root.with_name(root.name + "-recovery")
        cfg = read(root / "pilot.json")
        outcomes = [
            read(root / b["name"] / "decisions.json")[0]
            for b in cfg["teachers"]["flash"]["batches"]
        ]
        require(
            all(
                x["archive_verified"]
                and x["replay_verified"]
                and x["score"] is not None
                for x in outcomes
            )
        )
        require(read(root / "training.json")["rows"] >= 1)
        checks = HERE / "checks"
        if name == "appworld" and (checks / "expanded/appworld.audit.json").exists():
            checks = checks / "expanded"
        expanded = HERE / "checks/full" / (name + ".json")
        if expanded.exists() and sha(expanded.read_bytes()) == cat["sources"][name]:
            checks = expanded.parent
        proof = checks / (name + ".json")
        require(sha(proof.read_bytes()) == cat["sources"][name])
        current = read(proof)
        ref = assets.binding(name)
        require(ref["pool_index"]["sha256"] == current["sha256"])
        idx = campaign.private(root) / "index.json"
        require(sha(idx.read_bytes()) == cfg["index_sha256"])
        used = {r["id"] for r in read(idx)["rows"]}
        require(len(used) == len(outcomes) and used <= reserved[name])
        require((root / "resources.json").is_file())
        batch_roots.append(root.name)
        active[name] = cat["sources"][name]
        size = len(rows)
        seen = set()
        if not variants and current.get("variants"):
            seen.update(
                json.loads(v)["family"]
                for v in pool.records(name, ref["pool_index"], reserved[name])
            )
        folded = 0
        for line in pool.records(name, ref["pool_index"]):
            x = json.loads(line)
            if x["id"] not in reserved[name]:
                if not variants and current.get("variants"):
                    if x["family"] in seen:
                        folded += 1
                        continue
                    seen.add(x["family"])
                rows.append(
                    dict(dataset=name, id=x["id"], item=name, material_sha256=sha(line))
                )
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
        excluded_campaigns=batch_roots,
        relative_path=str(path.relative_to(HERE.parents[1])),
        catalog=sha(assets.CATALOG.read_bytes()),
    )
    if grouped:
        summary.update(grouped_variants=grouped)
    if variants:
        summary.update(includes_variants=True)
    extra = {
        name: len(reserved[name])
        - len(
            read(HERE / "pilots" / batch / "pilot.json")["teachers"]["flash"]["batches"]
        )
        for name, batch in zip(names, batch_roots, strict=True)
    }
    if any(extra.values()):
        summary.update(other_reservations=extra)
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
