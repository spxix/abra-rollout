"""Count identifier matches independently of full content isolation, without showing raw IDs."""

from collections import Counter
import json
from rank import files, scan
from isolate import evalkeys, iso, evaluation
from selection import DATASETS
from core import pool, assets
from sources import OUT, POOL, HERE, read, save
from backends.abra import require


def audit():
    checks = {}
    for key, pattern, col, n in [
        ("mathv4", "data/*.parquet", "uuid", 12),
        ("poly", "normal/*.parquet", "id", 1),
        ("sci266", "rl-reasoning/*.parquet", "id", 1),
        ("spark", "*.parquet", None, 1),
        ("researcher", "seed_42/*.parquet", "qid", 3),
        ("envfactory", "env_factory_rl.json", None, 1),
    ]:
        fields = Counter(
            total=0, bare_numbers=0, bare_numeric_matches=0, source_key_matches=0
        )
        paths, src = files(key, pattern, n)
        if key == "envfactory":
            ids = map(str, range(read(HERE / "envfactory.json")["summary"]["raw"]))
        elif key == "spark":
            ids = (
                "spark-train-" + str(i)
                for _, i, _ in scan(paths, ["category"], batch=2048)
            )
        else:
            ids = (str(r[col]) for _, _, r in scan(paths, [col], batch=2048))
        name = DATASETS[key]
        for original in ids:
            fields["total"] += 1
            normalized = original
            if original.isdecimal():
                fields["bare_numbers"] += 1
                fields["bare_numeric_matches"] += int(
                    iso.identity(original) in evalkeys()
                )
                normalized = name + ":" + original
            fields["source_key_matches"] += int(iso.identity(normalized) in evalkeys())
        details = dict(revision=src["revision"], inventory=fields)
        if key in ("poly", "envfactory"):
            batch = "t39-03-poly" if key == "poly" else "t39-06-envfactory"
            prior = OUT / ("superseded-" + key)
            old = read(prior / ".data/pools" / HERE.name / (batch + ".index"))["rows"]
            current = read(POOL / (batch + ".index"))["rows"]
            before = {tuple(r["input_key"]) for r in old}
            after = {tuple(r["input_key"]) for r in current}
            records = pool.records(name, assets.binding(name)["pool_index"])
            nr = 0
            hits = 0
            for raw in records:
                r = json.loads(raw)
                prefix, num = r["source_id"].split(":")
                require(prefix == name and num.isdecimal())
                nr += 1
                hits += int(iso.identity(num) in evalkeys())
                materials = (
                    ()
                    if key == "poly"
                    else (json.dumps(r["scenario"]["initial"]), json.dumps(r["tools"]))
                )
                require(
                    not evaluation(
                        r["prompt"], materials=materials, ids=[r["source_id"], r["id"]]
                    )
                )
            require(nr == len(before) == len(after))
            details.update(
                old_key_rejections=read(
                    prior / HERE.relative_to(HERE.parents[1]) / (key + ".json")
                )["checks"]["eval_key"],
                selected=nr,
                new_numeric_matches=hits,
                unchanged_inputs=len(before & after),
                changed_inputs=len(after - before),
            )
        checks[name] = details
        print(name, details, flush=True)
    save(HERE / "identifier-current.json", checks)


if __name__ == "__main__":
    audit()
