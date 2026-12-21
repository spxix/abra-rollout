"""Validate remaining rows and splitting in memory. No campaign, reservation or model call."""

import os, json, collections
from admit import HERE, read, freeze, sha, require, digest
from core import assets, campaign, pool
from expand import EXTENDED, OLD, ORDER, CHECK, keys
from available import ready
from gateway import TEACHER


def inventory():
    catalog = read(assets.CATALOG)
    previous = {}
    by_name = {}
    counts = collections.Counter()
    for name in ORDER:
        meta = read(CHECK / (name + ".json"))
        groups = set()
        n = 0
        for line in pool.records(name, catalog["pools"][name]):
            row = json.loads(line)
            for key in keys(row):
                require(
                    previous.setdefault(key, (name, row["family"]))
                    == (name, row["family"])
                )
            n += 1
            groups.add(row["family"])
        require(n == meta["accepted"] and len(groups) == meta["independent"])
        pilot = OLD["pools"][name]
        require(sum(1 for _ in pool.records(name, pilot)) == pilot["count"])
        if name in EXTENDED:
            snapshot = read(CHECK / "independent" / (name + ".json"))
            prefix = dict(snapshot, count=snapshot["accepted"])
        else:
            prefix = pilot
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
        by_name[name] = dict(
            retained=n,
            independent=len(groups),
            variants=n - len(groups),
            reserved=run["planned"],
            training_rows=run["rows"],
            supervised_tokens=run["supervision_tokens"],
        )
        counts.update(by_name[name])
    freeze(
        CHECK / "inventory.json",
        dict(by_dataset=by_name, totals=counts, catalog=digest(assets.CATALOG)),
    )
    print("inventory", dict(counts), flush=True)
    return by_name


def validate(names, variants):
    info = ready(names, variants=variants)
    path = HERE.parents[1] / info["relative_path"]
    require(digest(path) == info["index_sha256"])
    index = read(path)
    sizes = info["counts"]
    names = [n for n in names if sizes[n]]
    batches = []
    for n in names:
        base = "verify-" + n.replace("_", "-")
        batches.append(dict(name=base, units=[n], take=1))
        if sizes[n] > 1:
            batches.append(dict(name=base + "-rest", units=[n], pilot=base))
    cfg = dict(
        order=names,
        training=names,
        teachers=dict(flash=dict(provider=TEACHER, batches=batches)),
    )
    shards = campaign.plan(cfg, index)
    require(
        sum(len(v["ids"]) for s in shards.values() for v in s["units"].values())
        == info["total"]
    )
    return dict(
        index=info["index_sha256"],
        count=info["total"],
        shards=len(shards),
        sources=len(names),
    )


if __name__ == "__main__":
    os.umask(0o077)
    observed = inventory()
    eligible = [n for n, v in observed.items() if v["training_rows"]]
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
