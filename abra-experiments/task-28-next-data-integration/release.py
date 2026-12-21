"""Publish expanded views only after rechecking source, index, controls and pilot reservations."""

import hashlib, json, os, shutil, sys, tempfile
from pathlib import Path
from admit import HERE, read, require, write, freeze, digest, encoded, sha
from expand import EXTENDED, OLD, ORDER, STAGE, CHECK, prior
from publish import private, BASE
from benchmarks import adapter
from core import assets, campaign, prepare, pool
import readback


def install(name, catalog, baseline=OLD):
    directory = STAGE / ("finqa-by-question" if name == "finqa" else name)
    path = CHECK / (name + ".json")
    control = CHECK / (name + ".controls.json")
    audit = CHECK / (name + ".audit.json")
    m = read(path)
    old = baseline["pools"][name]
    require(m["prefix"] == digest(prior(name)) == baseline["sources"][name])
    require(
        read(audit)["build"] == digest(path)
        and read(audit)["controls"] == digest(control)
    )
    storage = m.get("storage_sha256", m["sha256"])
    require(
        read(control)["sha256"] == m["sha256"]
        and storage == digest(directory / "rows.bin")
    )
    require(
        m["rescan_hits"] == 0
        and m["rebuild_equal"]
        and m["accepted"] == m["independent"] + m["variants"]
    )
    for k, h in read(control)["proofs"].items():
        require(digest(HERE / k) == h)
    target = pool.DATA / "processed/records" / (name + ".bin")
    index = pool.DATA / "pools" / name / (m["sha256"] + ".idx")
    private(target)
    private(index)
    raw = (directory / "index.idx").read_bytes()
    require(sha(raw) == m["index_sha256"])
    retired = set(m.get("retired_records", []))
    if retired:
        require(name == "scienceworld")
        prior_index = index.with_name(old["sha256"] + ".idx").read_bytes()
        require(sha(prior_index) == old["index_sha256"])
        prefix = b"".join(
            pool.ENTRY.pack(*entry)
            for entry in pool.ENTRY.iter_unpack(prior_index)
            if entry[2].hex() not in retired
        )
        require(
            len(prefix) == (old["count"] - len(retired)) * pool.ENTRY.size
            and raw.startswith(prefix)
        )
        active = hashlib.sha256()
        with (directory / "rows.bin").open("rb") as f:
            for pos, size, h, _ in pool.ENTRY.iter_unpack(raw):
                f.seek(pos)
                line = f.read(size)
                require(sha(line) == h.hex() and h.hex() not in retired)
                active.update(line)
        require(active.hexdigest() == m["sha256"])
    else:
        require(sha(raw[: old["count"] * pool.ENTRY.size]) == old["index_sha256"])
    with (directory / "rows.bin").open("rb") as f:
        for line in pool.records(name, old):
            require(f.readline() == line)
        require(f.tell() == old["bytes"])
    source = BASE / "benchmarks" / name / "source.json"
    lock = read(source)
    require(lock["pool"] == name and lock["revision"] == m["release"])
    current = catalog["pools"][name]
    allowed = {m["prefix"], digest(path)}
    if name == "finqa":
        prior_release = CHECK / "prior-release/finqa.json"
        allowed.add(digest(prior_release))
        prefix = read(prior_release)
        require(
            sha(raw[: prefix["accepted"] * pool.ENTRY.size]) == prefix["index_sha256"]
        )
        with (directory / "rows.bin").open("rb") as stream:
            require(sha(stream.read(prefix["bytes"])) == prefix["sha256"])
    if name == "mathconstruct":
        allowed.add(digest(CHECK / "sequences/mathconstruct.json"))
        lock["parameters_files"] = read(
            CHECK / "mathconstruct_parameters.publisher.json"
        )["files"]
    if name in EXTENDED:
        earlier = CHECK / "independent" / (name + ".json")
        allowed.add(digest(earlier))
        previous = read(earlier)
        require(
            sha(raw[: previous["accepted"] * pool.ENTRY.size])
            == previous["index_sha256"]
        )
        with (directory / "rows.bin").open("rb") as f:
            require(sha(f.read(previous["bytes"])) == previous["sha256"])
    if name == "mathconstruct":
        lock["verifier_files"]["runner.py"] = read(
            CHECK / "mathconstruct_objects.publisher.json"
        )["verifier"]
    require(catalog["sources"][name] in allowed)
    require(
        digest(source) == catalog["pools"][name]["source_sha256"]
        or lock["audit_sha256"] == digest(audit)
    )
    lock["audit_sha256"] = digest(audit)
    if name == "bigcode":
        lock["verifier_files"] = read(CHECK / "bigcode.offline.json")["verifier_files"]
        lock["scientific_verifier_files"] = read(
            CHECK / "bigcode_extra.publisher.json"
        )["verifier_files"]
    if name in ("openthoughts", "scienceworld", "appworld"):
        require(
            digest(source.with_name("bridge.py"))
            == read(CHECK / (name + ".publisher.json"))["bridge"]
        )
    if digest(target) != storage:
        require(digest(target) == current["sha256"])
        with (
            tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as dest,
            (directory / "rows.bin").open("rb") as src,
        ):
            shutil.copyfileobj(src, dest)
            dest.flush()
            os.fsync(dest.fileno())
        require(digest(Path(dest.name)) == storage)
        os.replace(dest.name, target)
    write(index, raw)
    private(target)
    private(index)
    write(source, encoded(lock), replace=True)
    catalog["sources"][name] = digest(path)
    catalog["pools"][name] = dict(
        sha256=m["sha256"],
        index_sha256=m["index_sha256"],
        count=m["accepted"],
        bytes=m["bytes"],
        source_sha256=digest(source),
        audit_sha256=digest(audit),
    )


def check(name):
    ref = assets.binding(name)
    mod, lock, backend = adapter(name, ref)
    p = read(CHECK / (name + ".json"))
    size = p["accepted"]
    reservations = {}
    # The release must preserve material in both historical views. This is not a draw.
    for f in (*campaign.indexes("validation"), *campaign.indexes()):
        for entry in read(f)["rows"]:
            if entry["dataset"] == name:
                reservations[entry["id"]] = entry["material_sha256"]
    ids = set()
    total = 0
    reserve = None
    additional = None
    for i, line in enumerate(pool.records(name, ref["pool_index"])):
        row = json.loads(line)
        key = row["id"]
        if key in reservations:
            require(sha(line) == reservations[key])
            ids.add(key)
        elif reserve is None or i == p["prefix_count"]:
            reserve = key
        if name == "phys" and "pictures" in row:
            if additional is None:
                additional = {}
            additional.setdefault(len(row["pictures"]), key)
        total += 1
    require(total == size and ids == reservations.keys())
    if reserve is None:
        reserve = next(iter(ids))
    cases = prepare.prepare_one(
        name, None, [reserve], backend, solve_timeout_sec=10800, binding=ref
    )
    require(len(cases) == 1 and "reference.json" not in cases[reserve]["files"])
    for wrong in [
        dict(ref, source_sha256="0" * 64),
        dict(ref, pool_index=dict(ref["pool_index"], index_sha256="0" * 64)),
    ]:
        try:
            prepare.prepare_one(name, None, [reserve], backend, binding=wrong)
        except ValueError:
            pass
        else:
            raise AssertionError("mismatched source allowed")
    freeze(
        CHECK / (name + ".prepared.json"),
        dict(
            count=size,
            reserve=sha(reserve.encode()),
            case=cases[reserve],
            drift_blocked=2,
            backend=backend,
        ),
    )
    readback.one(name)
    if additional:
        for n, key in additional.items():
            readback.one(name, extra=(n, key))
    if name == "bigcode":
        extra = next(
            r
            for r in map(json.loads, pool.records(name, ref["pool_index"]))
            if r["reference"].get("scientific")
        )
        data, spec, _ = mod.verify_input(
            None, extra["id"], dict(extra["reference"], kind=name), dict(answer=""), {}
        )
        require(
            len(data) + 2 <= 10
            and {k: sha(v) for k, v in data.items() if k != "input.gz"}
            == lock["scientific_verifier_files"]
        )
        freeze(
            CHECK / "bigcode.scientific-verifier.json",
            dict(attachments=len(data) + 2, assets=lock["scientific_verifier_files"]),
        )
    if name in ("kodcode", "bigcode", "mathconstruct"):
        row = json.loads(next(pool.records(name, ref["pool_index"], [reserve])))
        reference = row["reference"]
        if name != "mathconstruct":
            reference = dict(reference, kind=name)
        data, spec, _ = mod.verify_input(None, reserve, reference, dict(answer=""), {})
        expected = lock["verifier_files"]
        if name == "mathconstruct" and "parameters" in reference:
            expected = dict(lock["parameters_files"])
            parser = expected.pop("parser.zip")
            if reference.get("parser"):
                expected["extra.zip"] = parser
            if not reference["scipy"]:
                del expected["scipy.tar.xz"]
        require(
            len(data) + 2 <= 10
            and {
                k: sha(v)
                for k, v in data.items()
                if k not in ("input.gz", "input.json")
            }
            == expected
        )
        freeze(
            CHECK / (name + ".verifier.json"),
            dict(attachments=len(data) + 2, assets=expected),
        )


if __name__ == "__main__":
    os.umask(0o077)
    catalog = read(assets.CATALOG)
    names = sys.argv[1:] or ORDER
    for name in names:
        require(name in ORDER)
        install(name, catalog)
    write(assets.CATALOG, encoded(catalog), replace=True)
    for name in names:
        check(name)
