"""Recreate one reserve case and pass the exact attachment set to pinned AbraNext."""

import sys
import json
import os
import subprocess
import tempfile
from pathlib import Path

from benchmarks import adapter
from core import assets, campaign, pool, prepare
from gateway import ROOT, HERE, HARNESS, COMMIT, read, freeze, sha, require


def one(name, extra=None):
    checks = HERE / "checks"
    if name == "appworld" and (checks / "expanded/appworld.prepared.json").exists():
        checks = checks / "expanded"
    if (
        name == "openthoughts"
        and (checks / "recovered/openthoughts.prepared.json").exists()
    ):
        checks = checks / "recovered"
    if (HERE / "checks/full" / (name + ".prepared.json")).exists():
        checks = HERE / "checks/full"
    expected = read(checks / (name + ".prepared.json"))
    ref = assets.binding(name)
    _, _, backend = adapter(name, ref)
    if extra is not None:
        n, chosen = extra
        require(name == "phys")
        cases = prepare.prepare_one(
            name, None, [chosen], backend, solve_timeout_sec=10800, binding=ref
        )
        expected = dict(expected, reserve=sha(chosen.encode()), case=cases[chosen])
    identity = next(
        row["id"]
        for row in map(json.loads, pool.records(name, ref["pool_index"]))
        if sha(row["id"].encode()) == expected["reserve"]
    )
    require(sha(identity.encode()) == expected["reserve"])
    dirpath = ROOT / ".data/processed" / HERE.name
    software = name in ("smith", "swe_gym", "feature")
    if software:
        ref = assets.attached(
            name,
            [identity],
            read(HERE / f"checks/images/{name}.bound.json")["job"]["manifest_sha256"],
            dirpath / "software-runtime/bindings",
        )
    with tempfile.TemporaryDirectory(dir=dirpath) as work:
        material = prepare.prepare_one(
            name, Path(work), [identity], backend, solve_timeout_sec=10800, binding=ref
        )
        require(material[identity] == expected["case"])
        files = Path(work) / name / identity / "inputs"
        spec = read(files / "task_spec.json")
        require(
            spec["mode"] == "solve"
            and "reference.json" not in material[identity]["files"]
        )
        if backend == "dind":
            require(spec["allow_internet"] is False)
            mounts = set(spec.get("guest", {}).get("mounts", {}))
            require(mounts.isdisjoint(spec.get("post_verify", {}).get("files", {})))
        code = """import {readInput} from "./packages/pi/abra-core/general/sandbox.ts";
try {await readInput(process.argv[1])} catch {process.exitCode=3}"""
        proc = subprocess.run(
            [
                "node",
                "--experimental-transform-types",
                "--input-type=module",
                "-e",
                code,
                str(files),
            ],
            cwd=HARNESS,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        if proc.returncode:
            raise RuntimeError(name + " input rejected")
        size = sum(p.stat().st_size for p in files.iterdir())
    root = HERE / "pilots" / ("t28-" + name.replace("_", "-"))
    if name in ("multi_if", "sequor"):
        root = root.with_name(root.name + "-recovery")
    index = campaign.private(root) / "index.json"
    reserved = (
        identity in {x["id"] for x in read(index)["rows"]} if index.exists() else None
    )
    if reserved is not None:
        if checks.name == "full" and not software:
            require(reserved == (expected["count"] == len(read(index)["rows"])))
        else:
            require(reserved == (software or expected["count"] <= 3))
        freeze(
            checks
            / (
                (name if extra is None else name + "-images-" + str(n))
                + ".readback.json"
            ),
            dict(
                commit=read(root / "pilot.json")["commit"],
                case=expected["reserve"],
                attachments=len(expected["case"]["files"]),
                bytes=size,
                backend=backend,
                inputs_match=True,
                accepted=True,
                also_in_pilot=reserved,
            ),
        )
    print(name, backend, size, reserved, flush=True)


def historical(commit):
    return json.loads(
        subprocess.check_output(
            ["git", "show", commit + ":general-rollout/configs/pools.json"], cwd=ROOT
        )
    )


def verify_catalog():
    """Check the final published view and the material frozen in every pilot."""
    from core.files import encoded
    from admit import digest
    from results import results

    cat = read(assets.CATALOG)
    base = "2c4be89be3e790b529c7d041856083fb575e583a"
    old = historical(base)
    for k in old:
        if k in ("pools", "sources"):
            require(all(cat[k][d] == v for d, v in old[k].items()))
        else:
            require(old[k] == cat[k])
    added = set(cat["pools"]) - set(old["pools"])
    require(len(added) == 25)
    tot = 0
    leftovers = 0
    families = 0
    unique_available = 0
    eligible = {}
    validation = {f.parent for f in campaign.indexes("validation")}
    for name in sorted(added):
        view = cat["pools"][name]
        _, lock, _ = adapter(name, assets.binding(name))
        check = HERE / "checks"
        if name == "appworld":
            check = check / "expanded"
        if (HERE / "checks/full" / (name + ".audit.json")).exists():
            check = HERE / "checks/full"
        audit = check / (name + ".audit.json")
        profile = read(HERE / "checks/full/coverage.json")[name]
        require(lock["audit_sha256"] == view["audit_sha256"])
        if sha(encoded(profile)) == cat["sources"][name]:
            require(sha(encoded(profile)) == lock["audit_sha256"])
        else:
            require(digest(audit) == lock["audit_sha256"])
            require(
                digest(check / (name + ".json"))
                == cat["sources"][name]
                == read(audit)["build"]
            )
            require(
                digest(check / (name + ".controls.json")) == read(audit)["controls"]
            )
            profile = read(check / (name + ".json"))
        root = (
            HERE
            / "pilots"
            / (
                "t28-"
                + name.replace("_", "-")
                + (
                    "-recovery"
                    if name in ("openthoughts", "multi_if", "sequor")
                    else ""
                )
            )
        )
        stat = read(HERE / "checks" / (name + ".outcomes.json"))
        require(
            stat["unresolved"] == 0
            and results(root) == stat
            and (root / "resources.json").is_file()
        )
        require(campaign.private(root) in validation)
        idx = campaign.private(root) / "index.json"
        require(digest(idx) == read(root / "pilot.json")["index_sha256"])
        bound = read(idx)
        require(len(bound["rows"]) == stat["planned"])
        exp = {x["id"]: x["material_sha256"] for x in bound["rows"]}
        mat = {
            row["id"]: sha(line)
            for line in pool.records(name, view)
            if (row := json.loads(line))
        }
        require(exp.items() <= mat.items())
        require(len(mat) == view["count"])
        if name == "openthoughts":
            require(
                read(HERE / "checks/openthoughts.startup.json")["index_sha256"]
                == sha(encoded(bound))
            )
        tot += len(mat)
        require(
            stat["tool_calls"]
            == sum(
                sum(r["tools"].values())
                for r in read(HERE / "checks" / (name + ".trace.json"))["rows"]
            )
        )
        check_readback = check / (
            (name + ".readback.json")
            if name != "openthoughts" or check.name == "full"
            else "recovered/openthoughts.readback.json"
        )
        rb = read(check_readback)
        require(
            rb["accepted"]
            and rb["inputs_match"]
            and rb["commit"] == read(root / "pilot.json")["commit"]
        )
        require(
            rb["also_in_pilot"]
            == (name in ("smith", "swe_gym", "feature") or len(mat) == len(exp))
        )
        require(profile["accepted"] == len(mat) and profile["sha256"] == view["sha256"])
        families += profile.get("independent", len(mat))
        if stat["planned"] == stat["scored"] and 1 <= stat["planned"] <= 3:
            # Source qualification does not reserve any particular validation question.
            eligible[name] = cat["sources"][name]
            leftovers += len(mat)
            unique_available += profile["independent"]
    previous = historical("8419181763dd3231ce02a2ee0ef862e5f65e51fa")["pools"][
        "appworld"
    ]
    require(len(list(pool.records("appworld", previous))) == 2)
    print(
        "old pools unchanged",
        len(old["pools"]),
        "new",
        len(added),
        "net",
        tot,
        "left",
        leftovers,
    )
    freeze(
        HERE / "checks/full/catalog.json",
        dict(
            base=base,
            old_unchanged=len(old["pools"]),
            new=len(added),
            total=tot,
            available=unique_available,
            independent=families,
            with_variants=leftovers,
            previous_appworld=2,
            eligible=eligible,
            sha256=digest(assets.CATALOG),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["--catalog"]:
        verify_catalog()
        sys.exit(0)
    require(len(sys.argv) == 1)
    require(
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=HARNESS, text=True
        ).strip()
        == read(HERE / "gateway/history.json")["local"]
    )
    require(
        not subprocess.check_output(
            ["git", "status", "--porcelain", "--", "packages/pi/abra-core/general"],
            cwd=HARNESS,
        )
    )
    for f in sorted((HERE / "checks").glob("*.prepared.json")):
        one(f.name.split(".")[0])
