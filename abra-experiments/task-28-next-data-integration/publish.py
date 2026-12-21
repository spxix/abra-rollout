"""Bind an already calibrated subset. Store raw rows privately, bind its audit in the catalog."""

import collections
import json
import os
from pathlib import Path
import subprocess
import sys

import isolation as scan
from admit import DATA, HERE, digest, require
from benchmarks import adapter
from core import assets, pool, prepare, campaign
from core.files import encoded, freeze, read, sha, write

BASE = prepare.BASE
ROOT = BASE.parent


def private(path):
    require(path.resolve() == path and path.is_relative_to(ROOT / ".data"))
    subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=ROOT, check=True)
    for folder in path.parents:
        if folder == ROOT:
            break
        if folder.exists():
            require((folder.stat().st_mode & 0o777) == 0o700)
    if path.exists():
        require((path.stat().st_mode & 0o777) == 0o600 and path.is_file())


def earlier():
    previous = set()
    counts = collections.Counter()
    files = []
    for path in campaign.indexes():
        files.append(digest(path))
        for row in read(path)["rows"]:
            counts[row["dataset"]] += 1
            previous.add(row["material_sha256"])
            previous.add(sha(row["id"].encode()))
    return previous, dict(
        campaigns=len(files), index_sha256=sha(encoded(files)), counts=dict(counts)
    )


def controls():
    from dedup import D, rows, windows
    from benchmarks.aa_lcr import rows as lcr

    test = next(
        x["prompt"]
        for x in rows(D / "blacklist/apex.jsonl")
        if len(list(windows(x["prompt"]))) > 16
    )
    document = next(iter(lcr(read(BASE / "benchmarks/aa_lcr/source.json"))))[3].decode()
    old = json.loads(next(pool.records("deepmath", scan.CATALOG["pools"]["deepmath"])))[
        "prompt"
    ]
    checks = scan.matches(
        [
            ("new", ["alternative solution: " + test]),
            ("new", [document[:3000]]),
            (old, []),
        ]
    )
    require(checks[0][1] and checks[1][2] and checks[2][0])
    seed = "Find the area of a square with side length 12"
    variant = "With side length 9 find the area of a square"
    require(scan.keys(seed)[2] == scan.keys(variant)[2])
    freeze(
        HERE / "checks/injections.json",
        dict(
            reverse_reference=checks[0][1],
            document=checks[1][2],
            old=checks[2][0],
            reordered_numeric=1,
        ),
    )


def publish(name, kind=None, image=None, expanded=False):
    os.umask(0o077)
    require(name.isidentifier())
    require(not expanded or name == "appworld")
    checks = HERE / "checks" / ("expanded" if expanded else "")
    stage = DATA / "prepared" / ("expanded" if expanded else "") / name
    data = stage / "rows.bin"
    index = stage / "index.idx"
    proof = checks / (name + ".json")
    controls = checks / (name + ".controls.json")
    meta = read(proof)
    require(
        meta["sha256"] == digest(data) == read(controls)["sha256"]
        and meta["index_sha256"] == digest(index)
    )
    require(meta["rescan_hits"] == 0 and meta["rebuild_equal"] and meta["accepted"] > 0)
    catalog = read(assets.CATALOG)
    if expanded:
        from core import campaign

        require(
            all(
                (root / "resources.json").is_file()
                for root in (HERE / "pilots").glob("t28-*")
                if root.name != "t28-openthoughts"
            )
        )
        startup = read(HERE / "checks/openthoughts.startup.json")
        require(startup["cleanup"] == "completed" and not startup["model_calls"])
        prior = HERE / "checks/appworld.json"
        require(meta["prefix"] == digest(prior))
        require(
            read(controls)["publisher"] == digest(HERE / "checks/appworld.persist.json")
        )
        require(catalog["sources"][name] in (digest(prior), digest(proof)))
        source = BASE / "benchmarks/appworld/source.json"
        require(digest(source) == catalog["pools"][name]["source_sha256"])
        old = catalog["pools"][name]
        # Each prior campaign line must still match, including material hash and offset.
        earlier_rows = list(pool.records(name, old))
        require(data.read_bytes().startswith(b"".join(earlier_rows)))
        used = read(campaign.private(HERE / "pilots/t28-appworld") / "index.json")[
            "rows"
        ]
        require(
            all(r["material_sha256"] in {sha(x) for x in earlier_rows} for r in used)
        )
    previous, past = earlier()
    groups = set()
    for dataset in catalog["pools"]:
        if dataset not in scan.OLD and dataset != name:
            for line in pool.records(dataset, catalog["pools"][dataset]):
                row = json.loads(line)
                groups.update([row["family"], *scan.keys(row["prompt"])])
    total = 0
    owned = {}
    histories = set()
    with data.open("rb") as f:
        for line in f:
            row = json.loads(line)
            require(
                sha(row["id"].encode()) not in previous and sha(line) not in previous
            )
            keys = {row["family"], *scan.keys(row["prompt"])}
            if name in ("multi_if", "sheetcopilot", "lego", "nemotron"):
                state = sha(
                    encoded([row["prompt"], row.get("turns", row.get("input_sha"))])
                )
                require(
                    state not in histories
                    and all(owned.get(k) == row["family"] for k in keys & groups)
                )
                histories.add(state)
                owned.update(dict.fromkeys(keys, row["family"]))
            else:
                require(groups.isdisjoint(keys))
            groups.update(keys)
            total += 1
    require(total == meta["accepted"])
    audit = checks / (name + ".audit.json")
    freeze(
        audit,
        dict(
            build=digest(proof),
            controls=digest(controls),
            injections=digest(HERE / "checks/injections.json"),
            historical=past,
            cross_pool_hits=0,
            historical_identity_hits=0,
            checked=total,
        ),
    )
    for source, target in (
        (data, pool.DATA / "processed/records" / (name + ".bin")),
        (index, pool.DATA / "pools" / name / (meta["sha256"] + ".idx")),
    ):
        private(target)
        if expanded and source == data:
            raw = target.read_bytes()
            require(data.read_bytes().startswith(raw))
            write(target, data.read_bytes(), replace=True)
        elif name == "nemotron":
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not target.exists():
                os.link(source, target)
            require(digest(source) == digest(target))
        else:
            write(target, source.read_bytes())
        private(target)
    source = BASE / "benchmarks" / name / "source.json"
    lock = dict(pool=name, revision=meta["release"], audit_sha256=digest(audit))
    if kind:
        lock.update(kind=kind)
    if image:
        lock.update(image=read(BASE / "benchmarks" / image / "source.json")["image"])
    if name in ("multi_if", "sequor"):
        lock.update(read(controls)["binding"])
    if name in ("swe_gym", "smith", "feature"):
        checker = read(controls)
        require(
            checker["case"]
            == read(HERE / f"checks/images/{name}.bound.json")["job"]["case_sha256"]
        )
        lock.update(verifier_files=checker["files"])
        if name == "feature":
            compact = read(HERE / "checks/images/feature.cpu.json")
            base = read(HERE / "checks/images/feature.bound.json")["image"]
            require(
                compact["image"] == checker["image"]
                and compact["receipt"]["base"] == base["digest"]
            )
            lock["compact"] = {checker["case"]: dict(base=base, image=compact["image"])}
    if name in ("sheetcopilot", "lego", "nemotron"):
        checker = read(controls)
        lock.update(image=checker["image"], verifier_files=checker["files"])
        if name == "sheetcopilot":
            lock["archive"] = read(HERE / "sources/sheetcopilot/data.json")["files"][
                meta["release"] + ".zip"
            ]["sha256"]
        else:
            lock["fixtures_sha256"] = read(checks / (name + ".inventory.json"))[
                "sha256"
            ]
            require(digest(stage / "fixtures.bin") == lock["fixtures_sha256"])
    if name == "contests":
        checker = read(controls)
        lock.update(
            verifier_files=checker["files"],
            image=checker["image"],
            extractor=digest(HERE / "contests.py"),
        )
    if name == "office_rl":
        checker = read(controls)
        lock.update(
            image=checker["image"],
            verifier_files=checker["files"],
            data_sha256=read(HERE / "sources/office_rl/data.json")["files"][
                "officerl_500.parquet"
            ]["sha256"],
        )
    if name == "tatqa":
        checker = read(controls)
        require(checker["adapter"] == digest(source.with_name("__init__.py")))
        lock["archive_sha256"] = checker["archive_sha256"]
    if name in ("phys", "orbit"):
        require(
            digest(source.with_name("__init__.py"))
            == read(HERE / ("checks/" + name + ".publisher.json"))["adapter"]
        )
    if name == "appworld":
        lock["packages"] = read(HERE / "checks/appworld.scope.json")["assets"]
    if name in ("appworld", "openthoughts", "scienceworld"):
        require(
            digest(source.with_name("bridge.py"))
            == read(HERE / ("checks/" + name + ".publisher.json"))["bridge"]
        )
    if name == "scienceworld":
        lock["packages"] = read(HERE / "sources/scienceworld/runtime.json")
    if name in ("bigcode", "kodcode", "mathconstruct"):
        checker = read(HERE / "checks" / (name + ".publisher.json"))
        lock["verifier_files"] = {
            k: v
            for k, v in checker["files"].items()
            if k not in ("input.gz", "input.json")
        }
    if (
        name == "sequor"
        and source.exists()
        and read(source) == dict(pool=name, revision=meta["release"])
    ):
        write(source, encoded(lock), replace=True)
    if expanded:
        require(read(source) == dict(lock, audit_sha256=read(source)["audit_sha256"]))
        write(source, encoded(lock), replace=True)
        del catalog["pools"][name], catalog["sources"][name]
    else:
        freeze(source, lock)
    view = dict(
        sha256=meta["sha256"],
        index_sha256=meta["index_sha256"],
        count=total,
        bytes=meta["bytes"],
        source_sha256=digest(source),
        audit_sha256=digest(audit),
    )
    require(catalog["pools"].setdefault(name, view) == view)
    require(catalog["sources"].setdefault(name, digest(proof)) == digest(proof))
    write(assets.CATALOG, encoded(catalog), replace=True)
    ref = assets.binding(name)
    mod, lock, backend = adapter(name, ref)
    require(sum(1 for _ in pool.records(name, ref["pool_index"])) == total)
    reserve = next(
        json.loads(line)["id"]
        for line in pool.records(name, ref["pool_index"])
        if not expanded or sha(line) not in {r["material_sha256"] for r in used}
    )
    if name in ("smith", "swe_gym", "feature"):
        h = read(controls)["case"]
        reserve = next(
            x["id"]
            for x in map(json.loads, pool.records(name, ref["pool_index"]))
            if sha(x["id"].encode()) == h
        )
        ref = assets.attached(
            name, [reserve], meta["sha256"], DATA / "software-runtime/bindings"
        )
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
        checks / (name + ".prepared.json"),
        dict(
            count=total,
            reserve=sha(reserve.encode()),
            case=cases[reserve],
            drift_blocked=2,
            backend=backend,
        ),
    )
    print(name, total, backend)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "controls":
        controls()
    else:
        publish(sys.argv[1], **json.loads(sys.argv[2] if len(sys.argv) > 2 else "{}"))
