"""Build new source views from complete streams. Keep release evidence separate from eligibility."""

from collections import Counter
import json, os, sys
from admit import (
    DATA,
    HERE,
    SOURCE,
    guard,
    pack,
    require,
    digest,
    read,
    freeze,
    sha,
    encoded,
    write,
    pool,
)
from full_pool import CHECK, screened
from publish import BASE, private, publish
from expand import keys, ORDER
from core import assets


def merge(name, previous):
    ids = set()
    groups = set(previous)
    stats = Counter()
    strata = Counter()
    rows = []
    for row in screened(name):
        require(row["id"] not in ids)
        ids.add(row["id"])
        terms = keys(row)
        if not terms.isdisjoint(groups):
            stats[
                "cross_source"
                if not terms.isdisjoint(previous)
                else "same_family_or_prompt"
            ] += 1
            continue
        groups.update(terms)
        strata[row["stratum"]] += 1
        rows.append(row)
    data, index = pack(rows)
    return (
        data,
        index,
        dict(
            raw=len(ids), excluded=dict(stats), accepted=len(rows), strata=dict(strata)
        ),
    )


def stage(name):
    previous = set()
    cat = read(assets.CATALOG)
    for other, binding in cat["pools"].items():
        if other not in guard.OLD and other != name:
            for line in pool.records(other, binding):
                previous.update(keys(json.loads(line)))
    data, index, meta = merge(name, previous)
    require((data, index, meta) == merge(name, previous))
    scan = CHECK / (name + ".screen.json")
    require(meta["raw"] == read(scan)["passed"] and meta["accepted"] > 0)
    source = SOURCE / name / "data.json"
    if not source.exists():
        source = SOURCE / name / "git.json"
    meta.update(
        independent=meta["accepted"],
        variants=0,
        screen=digest(scan),
        release=read(source)["revision"],
        source=digest(source),
        blacklist=cat["blacklist_sha256"],
        rescan_hits=0,
        rebuild_equal=True,
        bytes=len(data),
        sha256=sha(data),
        index_sha256=sha(index),
    )
    for path, raw in [("rows.bin", data), ("index.idx", index)]:
        dest = DATA / "prepared" / name / path
        private(dest)
        write(dest, raw)
        private(dest)
    freeze(HERE / "checks" / (name + ".json"), meta)
    print(name, meta["accepted"], meta["excluded"], flush=True)
    return meta


def finance():
    from benchmarks import tatqa

    name = "tatqa"
    meta = stage(name)
    info = read(SOURCE / name / "git.json")
    lock = dict(revision=info["revision"], archive_sha256=info["sha256"])
    metric = tatqa.official(*lock.values())
    checked = set()
    controls = Counter()
    for row in screened(name):
        ref = row["reference"]
        kind, spans, scale = metric.extract_gold_answers(ref)
        if (kind, scale) in checked:
            continue
        checked.add((kind, scale))
        for label, ans, expected in [
            ("gold", spans, 1),
            ("negative", ["abracadabra invalid"], 0),
            ("empty", [], 0),
        ]:
            value = json.dumps(dict(answer=ans, scale=scale))
            result = tatqa.grade(ref, dict(answer=value), {}, src=None, lock=lock)
            require(result["score"] == expected and tatqa.valid_metric("f1", result))
            controls[label] += 1
    require({kind for kind, scale in checked} == set(meta["strata"]))
    freeze(
        HERE / "checks/tatqa.controls.json",
        dict(
            sha256=meta["sha256"],
            checks=dict(controls),
            adapter=digest(BASE / "benchmarks/tatqa/__init__.py"),
            **lock,
        ),
    )
    publish(name, image="finqa")


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        if name == "tatqa":
            finance()
        else:
            stage(name)
