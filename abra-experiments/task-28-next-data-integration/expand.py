"""Append screened, calibrated material to immutable pilot views. No rollout or dispatch."""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from admit import (
    HERE,
    sha,
    encoded,
    digest,
    guard,
    read,
    require,
    freeze,
    pack,
    filter_rows,
)
from full_pool import CHECK, STORE, screened
from publish import private, earlier
from readback import historical
from benchmarks import adapter
from core import pool
from overlap import norm

BASELINE = "7ca0868e9986c78797f8937450736b37e2e18e84"
OLD = historical(BASELINE)
ORDER = (
    "sand_math",
    "collie",
    "openthoughts",
    "mathconstruct",
    "geometry",
    "finqa",
    "hotpot",
    "mechanics",
    "appworld",
    "bigcode",
    "orbit",
    "phys",
    "kodcode",
    "scienceworld",
)
EXTENDED = {"geometry", "mathconstruct", "collie", "openthoughts", "hotpot"}
VARIANTS = EXTENDED | {"appworld", "scienceworld", "geometry", "mechanics"}
STAGE = STORE / "pools"


def prior(name):
    return (
        HERE / "checks" / ("expanded" if name == "appworld" else "") / (name + ".json")
    )


def identity(name, origin):
    return name + "-" + sha(encoded([name, origin]))[:24]


def calibrated(name, proofs):
    def evidence(kind, n=name):
        path = CHECK / (n + "." + kind + ".json")
        if not path.exists() and n == "collie" and kind == "publisher":
            path = HERE / "checks/collie.publisher.json"
        proofs[str(path.relative_to(HERE))] = digest(path)
        return read(path)

    if name in ("orbit", "phys"):
        require(
            evidence("verdicts")["publisher"]
            == digest(CHECK / (name + ".publisher.json"))
        )
    if name == "phys":
        proof = evidence("publisher")
        panel = STORE / "phys-panel.json"
        require(digest(panel) == proof["scope"])
        rows, stat = filter_rows(name, read(panel), matcher=guard.mapped())
        require(proof["panel"] == stat)
        more = evidence("extra")
        require(digest(STORE / "phys-extra.json") == more["scope"])
        require(digest(Path(adapter(name)[0].__file__)) == more["adapter"])
        for candidates, result in (
            (rows, proof),
            (read(STORE / "phys-extra.json"), more),
        ):
            for row, x in zip(candidates, result["results"], strict=True):
                require(
                    sha(row["id"].encode()) == x["identity"]
                    and (
                        not x.get("error")
                        or (x["error"] == "JudgeExhausted" and not x["passed"])
                    )
                )
                yield row if x["passed"] else None
        return
    if name == "mathconstruct":
        evidence("screen", "mathconstruct_objects")
        pub = evidence("publisher", "mathconstruct_objects")
        require(
            digest(Path(adapter(name)[0].__file__).with_name("runner.py"))
            == pub["verifier"]
        )
        rows = {r["id"]: r for r in screened("mathconstruct_objects")}
        # Keep the first published integer-sequence order, after rechecking all of them.
        for row in screened(name):
            require(rows.pop(row["id"]) == row)
            yield row
        yield from rows.values()
        evidence("scope")
        evidence("scipy")
        proof = evidence("publisher", "mathconstruct_parameters")
        require(
            digest(Path(adapter(name)[0].__file__).with_name("parameters.py"))
            == proof["files"]["runner.py"]
        )
        for k, h in proof["inputs"].items():
            require(digest(HERE / k) == h)
            proofs[k] = h
        extra = evidence("screen", "mathconstruct_parameters")
        require(digest(STORE / "mathconstruct_parameters.screen.gz") == extra["sha256"])
        # A verified original is preferred to a generated parameterization.
        candidates = list(screened("mathconstruct_parameters"))
        require(len(candidates) == extra["passed"])
        yield from sorted(
            candidates,
            key=lambda x: sha(guard.normal(x["prompt"]).encode()) != x["family"],
        )
        return
    scan = evidence("screen")
    stream = screened(name)
    if name == "geometry":
        tests = evidence("certificates")
        require(
            tests["gold"] == tests["equivalent"] == scan["passed"]
            and tests["sha256"] == scan["sha256"]
            and tests["adapter"] == digest(Path(adapter(name)[0].__file__))
        )
        yield from stream
        return
    pub = evidence("publisher")
    if name == "appworld":
        for suffix in ("", ".payments"):
            src = name + suffix
            panel = STORE / (src + ".json")
            require(digest(panel) == evidence("scope", src)["panel_sha256"])
            p = evidence("publisher", src)
            arr = read(panel)
            labels = {
                identity(name, r["origin"]): (flag, x)
                for r, flag, x in zip(arr, p["valid"], p["controls"], strict=True)
            }
            if suffix:
                rows, stat = filter_rows(
                    name,
                    ((r, r.pop("extra")) for r in arr),
                    matcher=guard.mapped(),
                    defer_dedup=True,
                )
                require(stat["raw"] == stat["accepted"] == len(arr))
            else:
                rows = stream
            for row in rows:
                ok, x = labels.pop(row["id"])
                if ok:
                    row["reference"] = dict(tests=x["gold"]["tests"])
                yield row if ok else None
            require(not labels)
        return
    if name == "scienceworld":
        require(evidence("replay")["double_replay"] == pub["accepted"])
    if name == "orbit":
        require(pub["scope"] == scan["sha256"])
        for row, x in zip(stream, pub["results"], strict=True):
            require(
                sha(row["id"].encode()) == x["identity"]
                and (
                    not x.get("error")
                    or (x["error"] == "JudgeExhausted" and not x["passed"])
                )
            )
            yield row if x["passed"] else None
        return
    if name in ("finqa", "hotpot"):
        local = evidence("pages")
        require(
            local["sha256"] == scan["sha256"]
            and local["gold"] == local["readback"] == scan["passed"]
        )
    if name == "bigcode":
        offline = evidence("offline")
        require(
            all(not a or b for a, b in zip(pub["valid"], offline["valid"], strict=True))
        )
        pub = offline
    if name in ("finqa", "hotpot", "bigcode", "kodcode", "sand_math"):
        require(
            pub["screen"]
            == (
                scan["sha256"]
                if name == "sand_math"
                else digest(CHECK / (name + ".screen.json"))
            )
        )
        for row, valid in zip(stream, pub["valid"], strict=True):
            if name in ("bigcode", "kodcode"):
                del row["oracle"]
            yield row if valid else None
        if name == "hotpot":
            extra = "hotpot_literal"
            screen = evidence("screen", extra)
            require(evidence("pages", extra)["gold"] == screen["passed"])
            proof = evidence("publisher", extra)
            require(proof["screen"] == digest(CHECK / (extra + ".screen.json")))
            for row, valid in zip(screened(extra), proof["valid"], strict=True):
                yield row if valid else None
        if name in ("bigcode", "kodcode"):
            extra = name + "_extra"
            evidence("screen", extra)
            proof = evidence("publisher", extra)
            require(proof["screen"] == digest(CHECK / (extra + ".screen.json")))
            for row, valid in zip(screened(extra), proof["valid"], strict=True):
                del row["oracle"]
                if name == "bigcode":
                    row["reference"]["scientific"] = True
                yield row if valid else None
    else:
        if name == "mechanics":
            require(evidence("units")["gold"] == scan["passed"])
        yield from stream


def keys(row):
    if row["id"].startswith("geometry-"):
        # The text can be just an unknown variable. The original diagram binds the task.
        return {row["family"], row["image_sha256"]}
    out = {row["family"], *guard.keys(row["prompt"])}
    if "image_sha256" in row:
        out.add(row["image_sha256"])
    out.update(d for b, d in row.get("pictures", []))
    return out


def seen_before(name):
    groups = set()
    titles = set()
    urls = set()
    for other in ORDER:
        # Live records in this source are indexed by emit. Retired records do not own a family.
        if other == name and name == "scienceworld":
            continue
        for line in pool.records(other, OLD["pools"][other]):
            row = json.loads(line)
            groups.update(keys(row))
            if other == "orbit":
                urls.update(v[0] for v in row["pages"].values())
                titles.add(row["family"])
    for other in ORDER[: ORDER.index(name)]:
        p = STAGE / other / "rows.bin"
        if not p.exists():
            continue
        require(digest(p) == read(CHECK / (other + ".json"))["sha256"])
        for line in p.open("rb"):
            row = json.loads(line)
            groups.update(keys(row))
            if other == "hotpot" and name == "orbit":
                titles.update(
                    sha(norm(t).encode()) for t, i in row["reference"]["support"]
                )
    return groups, titles, urls


def stage(name):
    metadata = prior(name)
    previous = read(metadata)
    require(digest(metadata) == OLD["sources"][name])
    before = OLD["pools"][name]
    proofs = {}
    if name in EXTENDED:
        snapshot = CHECK / "independent" / (name + ".json")
        first = read(snapshot)
        require(first["prefix"] == digest(metadata))
        proofs[str(snapshot.relative_to(HERE))] = digest(snapshot)
        before = dict(first, count=first["accepted"])
    stats = Counter()
    strata = Counter()
    families = set()
    ids = {}
    aliases = {}
    state = set()
    texts = set()
    groups, titles, urls = seen_before(name)
    earlier_ids, past = earlier()
    if name == "finqa":
        before = historical("75cd0dbaf3df094c625094b65b4e380ef7c6b924")["pools"][name]
        for other in ORDER[ORDER.index(name) + 1 :]:
            for line in pool.records(other, guard.CATALOG["pools"][other]):
                groups.update(keys(json.loads(line)))
    dest = STAGE / ("finqa-by-question" if name == "finqa" else name)
    dest.mkdir(exist_ok=True, parents=True, mode=0o700)
    data, index = dest / "rows.bin", dest / "index.idx"
    private(data)
    private(index)

    # The original index must still resolve even when a repeated control retires an initial state.
    surviving = {x["id"] for x in screened(name)} if name == "scienceworld" else None
    retired = set()
    live_digest = hashlib.sha256()

    def emit(r, line):
        key = r["id"]
        h = sha(key.encode())
        require(
            key not in ids and h not in earlier_ids and sha(line) not in earlier_ids
        )
        ix.write(
            pool.ENTRY.pack(
                out.tell(), len(line), bytes.fromhex(sha(line)), bytes.fromhex(h)
            )
        )
        out.write(line)
        live_digest.update(line)
        ids[key] = sha(line)
        strata[r["stratum"]] += 1
        families.add(r["family"])
        for k in keys(r):
            groups.add(k)
            aliases[k] = r["family"]
        if name in VARIANTS:
            state.add(state_id(r))
            if name in ("hotpot", "collie"):
                texts.add(sha(guard.normal(r["prompt"]).encode()))

    def state_id(r):
        if name == "hotpot":
            return sha(encoded(sorted(r["reference"]["support"])))
        if name == "openthoughts":
            return sha(encoded(r["seeds"]))
        if name == "collie":
            return sha(encoded(r["reference"]))
        if name == "appworld":
            return sha(r["seed"].encode())
        if name == "scienceworld":
            return sha(encoded(r["case"]))
        if name == "geometry":
            return r["image_sha256"]
        if name == "mathconstruct":
            return sha(guard.normal(r["prompt"]).encode())
        return sha(encoded([r["prompt"], r["reference"]]))

    with (
        tempfile.NamedTemporaryFile(dir=dest, delete=False) as out,
        tempfile.NamedTemporaryFile(dir=dest, delete=False) as ix,
    ):
        for line in pool.records(name, before):
            previous_row = json.loads(line)
            if surviving is not None and previous_row["id"] not in surviving:
                retired.add(sha(line))
                out.write(line)
                continue
            emit(previous_row, line)
        require(
            len(ids) + len(retired) == before["count"] and out.tell() == before["bytes"]
        )
        prefix = set(ids)
        if name == "kodcode":
            meta = CHECK / "kodcode.origins.json"
            proofs[str(meta.relative_to(HERE))] = digest(meta)
            path = STORE / "kodcode.origins.json"
            require(digest(path) == read(meta)["sha256"])
            sources = read(path)
        for r in calibrated(name, proofs):
            stats["screened"] += 1
            if r is None:
                stats["failed_control"] += 1
                continue
            if name == "kodcode":
                link = sources[r["id"]]
                if link["blocked"]:
                    stats["source_family_quarantine"] += 1
                    continue
                r["family"] = link["family"]
            if r["id"] in prefix:
                require(ids[r["id"]] == sha(pack([r])[0]))
                prefix.remove(r["id"])
                stats["confirmed"] += 1
                continue
            if name == "finqa":
                r["family"] = sha(guard.normal(r["prompt"]).encode())
            if name == "hotpot" and any(
                sha(norm(t).encode()) in titles for t, i in r["reference"]["support"]
            ):
                stats["cross_source_entity"] += 1
                continue
            if name == "orbit":
                linkset = {v[0] for v in r["pages"].values()}
                if r["family"] in titles or not urls.isdisjoint(linkset):
                    stats["shared_seed_or_page"] += 1
                    continue
                urls.update(linkset)
            row_keys = keys(r)
            if not groups.isdisjoint(row_keys):
                if name == "collie":
                    # Numeric constraints may change while the normalized template is identical.
                    owners = {aliases.get(k) for k in row_keys & groups}
                    if len(owners) == 1 and None not in owners:
                        r["family"] = next(iter(owners))
                        row_keys = keys(r)
                if (
                    name not in VARIANTS
                    or r["family"] not in families
                    or state_id(r) in state
                    or (texts and sha(guard.normal(r["prompt"]).encode()) in texts)
                    or any(aliases.get(k) != r["family"] for k in row_keys & groups)
                ):
                    stats["same_family_or_prompt"] += 1
                    continue
            groups.update(row_keys)
            emit(r, pack([r])[0])
            stats["appended"] += 1
        print(
            name,
            "screened",
            stats["screened"],
            "prefix_missing",
            len(prefix),
            "total",
            len(ids),
            "independent",
            len(families),
            dict(stats),
            flush=True,
        )
        require(not prefix)
    for src, target in ((Path(out.name), data), (Path(ix.name), index)):
        if target.exists():
            require(digest(src) == digest(target))
            src.unlink()
        else:
            os.replace(src, target)
        private(target)
    with data.open("rb") as content, index.open("rb") as pos:
        for line in pool.records(name, before):
            require(content.readline() == line)
        for offset, size, h, identity_hash in pool.ENTRY.iter_unpack(
            index.read_bytes()
        ):
            content.seek(offset)
            line = content.read(size)
            row = json.loads(line)
            require(
                sha(line) == h.hex() == ids[row["id"]]
                and sha(row["id"].encode()) == identity_hash.hex()
                and pack([row])[0] == line
            )
        require(content.tell() == data.stat().st_size and not content.read(1))
    require(len(ids) * pool.ENTRY.size == index.stat().st_size)
    meta = dict(
        previous,
        raw=stats["screened"],
        accepted=len(ids),
        independent=len(families),
        variants=len(ids) - len(families),
        excluded={
            k: v
            for k, v in stats.items()
            if k not in ("screened", "confirmed", "appended")
        },
        strata=dict(strata),
        prefix=digest(metadata),
        prefix_count=before["count"],
        bytes=data.stat().st_size,
        sha256=live_digest.hexdigest(),
        index_sha256=digest(index),
    )
    if retired:
        require(name == "scienceworld")
        meta.update(retired_records=sorted(retired), storage_sha256=digest(data))
    else:
        require(meta["sha256"] == digest(data))
    require(meta["raw"] == meta["accepted"] + sum(meta["excluded"].values()))
    path = CHECK / (name + ".json")
    freeze(path, meta)
    control = CHECK / (name + ".controls.json")
    freeze(
        control,
        dict(
            sha256=meta["sha256"],
            proofs=proofs,
            confirmed=stats["confirmed"],
            appended=stats["appended"],
        ),
    )
    freeze(
        CHECK / (name + ".audit.json"),
        dict(
            build=digest(path),
            controls=digest(control),
            historical=past,
            injections=digest(HERE / "checks/injections.json"),
            checked=len(ids),
            cross_pool_hits=0,
            historical_identity_hits=0,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        require(name in ORDER)
        stage(name)
