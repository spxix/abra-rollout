"""Reconcile source eligibility and test collection initialization in a disposable ledger."""

import os, json, collections, tempfile
from pathlib import Path
from unittest.mock import patch
from admit import HERE, read, freeze, sha, require, digest
from core import assets, campaign, pool, allocation
from core.files import encoded, write
from expand import EXTENDED, OLD, ORDER as PRIOR, CHECK, STORE, keys, calibrated
from available import ready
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
    previous = {}
    report = read(CHECK / "catalog.json")
    require(digest(assets.CATALOG) == report["sha256"])
    formal = campaign.reserved_ids(ORDER)
    validation = campaign.reserved_ids(ORDER, purpose="validation")
    coverage = {}
    require(len(set(ORDER)) == 25)
    by_name = {}
    counts = collections.Counter()
    for name in ORDER:
        added = name == "swe_gym" and (CHECK / "swe_gym.json").exists()
        proof_dir = CHECK if (CHECK / (name + ".json")).is_file() else HERE / "checks"
        meta = read(proof_dir / (name + ".json"))
        if name in EXTRA:
            screen = name + "_extra" if added else name
            require(meta["screen"] == digest(CHECK / (screen + ".screen.json")))
            require(
                read(proof_dir / (name + ".controls.json"))["sha256"] == meta["sha256"]
            )
        proofs = {}
        passed = set()
        attempted = 0
        from extend import stream as screened

        for x in calibrated(name, proofs) if name in PRIOR else screened(screen):
            attempted += 1
            if x is not None:
                require(x["id"] not in passed)
                passed.add(x["id"])
        for path, h in proofs.items():
            require(digest(HERE / path) == h)
        require(
            attempted
            == meta["raw"]
            == meta["accepted"] + sum(meta["excluded"].values())
        )
        require(attempted - len(passed) == meta["excluded"].get("failed_control", 0))
        groups = set()
        ids = set()
        n = 0
        for line in pool.records(name, catalog["pools"][name]):
            row = json.loads(line)
            require(row["id"] in passed)
            ids.add(row["id"])
            for key in keys(row):
                require(
                    previous.setdefault(key, (name, row["family"]))
                    == (name, row["family"])
                )
            n += 1
            groups.add(row["family"])
        require(n == meta["accepted"] and len(groups) == meta["independent"])
        if name in PRIOR:
            pilot = OLD["pools"][name]
            require(sum(1 for _ in pool.records(name, pilot)) == pilot["count"])
            if name in EXTENDED:
                snapshot = read(CHECK / "independent" / (name + ".json"))
                prefix = dict(snapshot, count=snapshot["accepted"])
            else:
                prefix = pilot
            if name == "finqa":
                snapshot = read(CHECK / "prior-release/finqa.json")
                prefix = dict(snapshot, count=snapshot["accepted"])
            require(
                sum(1 for _ in pool.records(name, prefix))
                == meta["prefix_count"]
                == prefix["count"]
            )
        if name == "scienceworld":
            from full_pool import screened

            expected = {r["id"] for r in screened(name)}
            actual = {
                json.loads(line)["id"]
                for line in pool.records(name, catalog["pools"][name])
            }
            require(actual == expected and len(actual) == n)
            retired = {
                sha(line)
                for line in pool.records(name, pilot)
                if json.loads(line)["id"] not in actual
            }
            require(retired == set(meta.get("retired_records", [])))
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
        coverage[name] = dict(
            check=digest(proof_dir / (name + ".json")),
            screened=attempted,
            control_scope="representative" if name in EXTRA else "prior_release",
            passed_screen_or_control=len(passed),
            excluded=meta["excluded"],
            retained=n,
            reason="eligible" if name in report["eligible"] else "no_training_delivery",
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
    freeze(CHECK / "coverage.json", coverage)
    freeze(
        CHECK / "inventory.json",
        dict(by_dataset=by_name, totals=counts, catalog=digest(assets.CATALOG)),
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


def validate(names, variants):
    info = ready(names, variants=variants)
    path = HERE.parents[1] / info["relative_path"]
    require(digest(path) == info["index_sha256"])
    selected = identities(read(path))
    prior = read(CHECK / "prior-release/selection.json")[
        "variants" if variants else "primary"
    ]
    old_info = read(HERE / "available" / (prior["index"] + ".json"))
    old_path = HERE.parents[1] / old_info["relative_path"]
    require(digest(old_path) == prior["index"])
    old = identities(read(old_path))
    require(old.items() <= selected.items())
    restored = len(selected) - len(old)
    del old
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
    freeze(
        CHECK / "selection.json",
        dict(primary=primary, variants=variants, new_reservations=0, model_calls=0),
    )
    print(primary, variants)
