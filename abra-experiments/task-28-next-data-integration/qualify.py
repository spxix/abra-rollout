"""Reconcile source eligibility and test collection initialization in a disposable ledger."""

import os, json, collections, tempfile
from pathlib import Path
from unittest.mock import patch
from admit import HERE, read, freeze, sha, require, digest
from core import assets, campaign, pool, allocation
from core.files import encoded, write
from expand import ORDER as PRIOR, CHECK, STORE
from available import ready, parent
from gateway import TEACHER, JUDGE
from pilot import LIMITS


EXTRA = (
    "tatqa",
    "multi_if",
    "sequor",
    "office_rl",
    "contests",
    "swe_gym",
    "smith",
    "feature",
    "lego",
    "nemotron",
    "sheetcopilot",
)
ORDER = PRIOR + EXTRA


def inventory():
    catalog = read(assets.CATALOG)
    from readback import historical
    from rebuild import BASE, identity

    prior = historical(BASE)
    report = read(CHECK / "catalog.json")
    require(digest(assets.CATALOG) == report["sha256"])
    formal = campaign.reserved_ids(ORDER)
    validation = campaign.reserved_ids(ORDER, purpose="validation")
    coverage = read(CHECK / "coverage.json")
    require(len(set(ORDER)) == 25 and set(ORDER) == set(coverage))
    by_name = {}
    counts = collections.Counter()
    all_inputs = set()
    for name in ORDER:
        meta = coverage[name]
        view = catalog["pools"][name]
        prefix = prior["pools"][name]
        require(
            meta["prefix_count"] == prefix["count"]
            and meta["prefix"] == prefix["sha256"]
        )
        require(all(view[k] == meta[k] for k in ("sha256", "index_sha256", "bytes")))
        if meta["accepted"] != prefix["count"]:
            require(
                sha(encoded(meta)) == catalog["sources"][name] == view["audit_sha256"]
            )
        if "fixtures" in meta.get("scan", {}):
            from rebuild import CACHE

            require(
                digest(CACHE / (name + ".fixtures.bin")) == meta["scan"]["fixtures"]
            )
        old = iter(pool.records(name, prefix))
        groups, ids, inputs = set(), set(), set()
        for i, line in enumerate(pool.records(name, view)):
            if i < prefix["count"]:
                require(next(old) == line)
            row = json.loads(line)
            ids.add(row["id"])
            groups.add(parent(name, row))
            inputs.add(identity(name, row))
        require(next(old, None) is None and all_inputs.isdisjoint(inputs))
        all_inputs.update(inputs)
        n = view["count"]
        require(
            n == len(ids) == len(inputs) == meta["accepted"]
            and len(groups) == meta["independent"]
        )
        run = read(HERE / "checks" / (name + ".outcomes.json"))
        require(
            len(ids) == n
            and len(validation[name]) == run["planned"]
            and validation[name] <= ids
        )
        require(
            not formal[name]
            and name in report["eligible"]
            and run["scored"] == run["planned"]
        )
        by_name[name] = dict(
            retained=n,
            independent=len(groups),
            variants=n - len(groups),
            validation=run["planned"],
            reserved=len(formal[name]),
            training_rows=run["rows"],
            supervised_tokens=run["supervision_tokens"],
        )
        counts.update(by_name[name])
    write(
        CHECK / "inventory.json",
        encoded(
            dict(by_dataset=by_name, totals=counts, catalog=digest(assets.CATALOG))
        ),
        replace=True,
    )
    print("inventory", dict(counts), flush=True)
    return by_name


def identities(index):
    rows = index["rows"]
    keys = {(r["dataset"], r["id"]): r["material_sha256"] for r in rows}
    require(len(keys) == len(rows))
    return keys


def initialize(index_path, names, batches, expected):
    """Use the real init path with a local copy of the reservation metadata, never the live ledger."""
    history = campaign.PRIVATE / "campaigns"
    snapshot = {p.parent.name: digest(p) for p in history.glob("*/index.json")}
    with (
        tempfile.TemporaryDirectory(dir=STORE) as folder,
        patch.object(campaign, "PRIVATE", Path(folder)),
    ):
        base = Path(folder)
        for name in snapshot:
            src = history / name
            for leaf in ("owner.json", "index.json", "purpose.json"):
                if (src / leaf).exists():
                    write(base / "campaigns" / name / leaf, (src / leaf).read_bytes())
        root = base / "collection-test"
        cfg = dict(
            name=root.name,
            commit=read(HERE / "gateway/history.json")["commit"],
            index_sha256=digest(index_path),
            order=names,
            training=names,
            teachers=dict(flash=dict(provider=TEACHER, batches=batches)),
            control="flash",
            judge=JUDGE,
            limits=LIMITS,
            scoring=dict(require_complete=True),
            solve_timeout_sec=10800,
        )
        config = base / "config.json"
        freeze(config, cfg)
        result = campaign.initialize(root, index_path, config)
        require(result["rows"] == sum(result["shards"].values()) == len(expected))
        require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
        actual = campaign.experiment(root)["shards"]
        dispatched = {
            (v["dataset"], cid)
            for shard in actual.values()
            for v in shard["units"].values()
            for cid in v["ids"]
        }
        reserved = campaign.reserved_ids(names)
        require(
            dispatched
            == expected.keys()
            == {(name, cid) for name, ids in reserved.items() for cid in ids}
        )
        # A second collection built before the first initialization cannot claim the same rows.
        duplicate = base / "t28-formal-second"
        sample_index = read(index_path)
        sample_index["rows"] = sample_index["rows"][:1]
        sample_path = base / "overlap.json"
        freeze(sample_path, sample_index)
        item = sample_index["rows"][0]["item"]
        duplicate_cfg = dict(
            cfg,
            name=duplicate.name,
            index_sha256=digest(sample_path),
            order=[item],
            training=[item],
            teachers=dict(flash=dict(provider=TEACHER, batches=[dict(name="first")])),
        )
        freeze(base / "duplicate.json", duplicate_cfg)
        try:
            campaign.initialize(duplicate, sample_path, base / "duplicate.json")
        except ValueError as exc:
            require(str(exc) == "training index overlaps a prior collection")
        else:
            raise ValueError("overlapping collection admitted")
        require(not (campaign.private(duplicate) / "index.json").exists())
    require(
        snapshot == {p.parent.name: digest(p) for p in history.glob("*/index.json")}
    )
    return len(actual)


def compare_previous(selected, variants):
    from rebuild import previous_check

    prior = previous_check("selection")["variants" if variants else "primary"]
    old_info = read(HERE / "available" / (prior["index"] + ".json"))
    old_path = HERE.parents[1] / old_info["relative_path"]
    require(digest(old_path) == prior["index"])
    old = identities(read(old_path))
    require(old.items() <= selected.items())
    return len(selected) - len(old)


def validate(names, variants):
    info = ready(names, variants=variants)
    path = HERE.parents[1] / info["relative_path"]
    require(digest(path) == info["index_sha256"])
    selected = identities(read(path))
    restored = compare_previous(selected, variants)
    sizes = info["counts"]
    observed = read(CHECK / "inventory.json")["by_dataset"]
    require(
        sizes
        == {
            name: observed[name]["retained" if variants else "independent"]
            for name in names
        }
    )
    batches = []
    for name in names:
        base = "verify-" + name.replace("_", "-")
        batches.append(dict(name=base, units=[name], take=1))
        if sizes[name] > 1:
            batches.append(dict(name=base + "-rest", units=[name], pilot=base))
    shards = initialize(path, names, batches, selected)
    return dict(
        index=info["index_sha256"],
        count=len(selected),
        shards=shards,
        sources=len(names),
        restored=restored,
        removed=0,
        isolated_init=True,
        duplicate_collection_blocked=True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    observed = inventory()
    eligible = [n for n, v in observed.items() if v["validation"]]
    report = read(CHECK / "catalog.json")
    primary = validate(eligible, False)
    variants = validate(eligible, True)
    require(
        primary["count"] == report["available"]
        and variants["count"] == report["with_variants"]
    )
    write(
        CHECK / "selection.json",
        encoded(
            dict(primary=primary, variants=variants, new_reservations=0, model_calls=0)
        ),
        replace=True,
    )
    print(primary, variants)
