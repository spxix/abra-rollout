"""Build new source views from complete streams. Keep release evidence separate from eligibility."""

from collections import Counter
import hashlib, json, os, sys, tempfile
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


def stream(name):
    if name == "swe_gym_extra":
        yield from screened("swe_gym")
    yield from screened(name)


def merge(name, previous, target=None):
    ids = set()
    groups = set(previous)
    owners = {}
    stats = Counter()
    strata = Counter()
    size = total = 0
    data = hashlib.sha256()
    index = hashlib.sha256()
    families = set()
    histories = set()
    for row in stream(name):
        require(row["id"] not in ids)
        ids.add(row["id"])
        terms = keys(row)
        if name in ("multi_if", "sheetcopilot", "nemotron", "lego"):
            state = sha(
                encoded([row["prompt"], row.get("turns", row.get("input_sha"))])
            )
            if state in histories:
                stats["duplicate_history"] += 1
                continue
            histories.add(state)
        if not terms.isdisjoint(groups) and not (
            name in ("multi_if", "sheetcopilot", "nemotron", "lego")
            and all(owners.get(k) == row["family"] for k in terms & groups)
        ):
            stats[
                "cross_source"
                if not terms.isdisjoint(previous)
                else "same_family_or_prompt"
            ] += 1
            continue
        groups.update(terms)
        owners.update(dict.fromkeys(terms, row["family"]))
        families.add(row["family"])
        strata[row["stratum"]] += 1
        raw = pack([row])[0]
        entry = pool.ENTRY.pack(
            size,
            len(raw),
            hashlib.sha256(raw).digest(),
            hashlib.sha256(row["id"].encode()).digest(),
        )
        if target:
            target[0].write(raw)
            target[1].write(entry)
        data.update(raw)
        index.update(entry)
        total += 1
        size += len(raw)
    return (
        data.hexdigest(),
        index.hexdigest(),
        dict(
            independent=len(families),
            bytes=size,
            variants=total - len(families),
            raw=len(ids),
            excluded=dict(stats),
            accepted=total,
            strata=dict(strata),
        ),
    )


def stage(name):
    previous = set()
    cat = read(assets.CATALOG)
    for other, binding in cat["pools"].items():
        if other not in guard.OLD and other != name.removesuffix("_extra"):
            for line in pool.records(other, binding):
                previous.update(keys(json.loads(line)))
    if name in ("nemotron", "swe_gym_extra"):
        for other in ("feature", "lego", "sheetcopilot"):
            if other not in cat["pools"]:
                with (DATA / "prepared" / other / "rows.bin").open("rb") as f:
                    for line in f:
                        previous.update(keys(json.loads(line)))
    more = name == "swe_gym_extra"
    from expand import STAGE

    folder = STAGE / "swe_gym" if more else DATA / "prepared" / name
    private(folder / "rows.bin")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as d:
        with open(d + "/rows.bin", "wb") as a, open(d + "/index.idx", "wb") as b:
            data, index, meta = merge(name, previous, (a, b))
        require((data, index, meta) == merge(name, previous))
        for path, h in [("rows.bin", data), ("index.idx", index)]:
            dest = folder / path
            private(dest)
            if not dest.exists():
                os.link(d + "/" + path, dest)
            private(dest)
            with dest.open("rb") as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == h)
    scan = CHECK / (name + ".screen.json")
    if more:
        name = "swe_gym"
        old = read(HERE / "checks/swe_gym.json")
        require(old["raw"] + read(scan)["passed"] == meta["raw"])
        require(old["screen"] == digest(CHECK / "swe_gym.screen.json"))
        with (folder / "rows.bin").open("rb") as f:
            require(sha(f.read(old["bytes"])) == old["sha256"])
        meta.update(
            prefix=digest(HERE / "checks/swe_gym.json"), prefix_count=old["accepted"]
        )
    else:
        require(meta["raw"] == read(scan)["passed"] and meta["accepted"] > 0)
    source = SOURCE / name / "data.json"
    if not source.exists():
        source = SOURCE / name / ("hub.json" if name == "contests" else "git.json")
    meta.update(
        screen=digest(scan),
        release=read(source)["revision"],
        source=digest(source),
        blacklist=cat["blacklist_sha256"],
        rescan_hits=0,
        rebuild_equal=True,
        sha256=data,
        index_sha256=index,
    )
    if more:
        freeze(CHECK / "swe_gym.json", meta)
        controls = HERE / "checks/swe_gym.controls.json"
        require(read(controls)["sha256"] == old["sha256"])
        freeze(
            CHECK / "swe_gym.controls.json",
            dict(
                sha256=meta["sha256"],
                proofs={str(controls.relative_to(HERE)): digest(controls)},
            ),
        )
        freeze(
            CHECK / "swe_gym.audit.json",
            dict(
                build=digest(CHECK / "swe_gym.json"),
                controls=digest(CHECK / "swe_gym.controls.json"),
                prior=digest(HERE / "checks/swe_gym.audit.json"),
                checked=meta["accepted"],
                cross_pool_hits=0,
            ),
        )
    else:
        freeze(HERE / "checks" / (name + ".json"), meta)
    print(name, meta["accepted"], meta["excluded"], flush=True)
    return meta


def append_gym():
    from release import install
    from readback import historical, one
    from core.files import write
    from core import campaign

    name = "swe_gym"
    pilot = HERE / "pilots/t28-swe-gym"
    base = historical(read(pilot / "runtime.json")["source_commit"])
    catalog = read(assets.CATALOG)
    require(not campaign.reserved_ids([name])[name])
    install(name, catalog, base)
    write(assets.CATALOG, encoded(catalog), replace=True)
    expected = read(HERE / "checks/swe_gym.prepared.json")
    freeze(
        CHECK / "swe_gym.prepared.json",
        dict(expected, count=catalog["pools"][name]["count"]),
    )
    one(name)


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
        if name == "--publish-gym":
            append_gym()
        elif name == "tatqa":
            finance()
        else:
            stage(name)
