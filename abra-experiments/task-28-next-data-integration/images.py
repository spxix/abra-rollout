"""Inspect immutable manifests only, without downloading or building layers."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json, os, re
from compatibility import records, hf, HERE, guard, read, repo_name
from backends import mirror
from core.files import freeze, sha


def probes():
    excluded = set(read(guard.OUT / "repos.json"))
    p = next(x for x in hf("swe_gym") if x.name == "tasks.jsonl")
    for x in map(json.loads, p.open("rb")):
        if (
            x["in_strict_subset"]
            and x["in_clean"]
            and 0 < x["base_resolved_of_8"] < 8
            and x["image_digest"]
        ):
            yield "swe_gym", "docker.io/" + x["image"] + "@" + x["image_digest"]
            break
    for k in ("feature", "smith"):
        for x in records(
            k, ["instance_id", "repo", "image_name", "PASS_TO_PASS", "FAIL_TO_PASS"]
        ):
            if (
                repo_name(x["repo"]) in excluded
                or not x["PASS_TO_PASS"]
                or not x["FAIL_TO_PASS"]
            ):
                continue
            if k == "smith" and not re.search(
                r"\.(func_pm_|lm_rewrite_)", x["instance_id"]
            ):
                continue
            name = x["image_name"]
            if k == "smith":
                name = "swebench/" + name.replace("__", "_1776_")
            yield k, "docker.io/" + name + ":latest"
            break
    yield "office", "docker.io/linuxserver/libreoffice:latest"
    yield "scienceworld", "docker.io/library/eclipse-temurin:17-jre"
    yield "contests", "docker.io/library/gcc:14"
    yield "openthoughts", "docker.io/library/ubuntu:24.04"
    yield "endless", "docker.io/library/ubuntu:22.04"
    yield "appworld", "docker.io/appworld/appworld:latest"


def run(job):
    key, url = job
    result = mirror.probe(url, False)
    proof = dict(
        source=sha(url.encode()),
        manifest=result.get("manifest"),
        platform=result.get("platform"),
        compressed_bytes=result.get("compressed_bytes"),
        config=result.get("config"),
    )
    print(
        key,
        proof["platform"],
        (proof["manifest"] or {}).get("flags"),
        proof["compressed_bytes"],
        flush=True,
    )
    freeze(HERE / "checks/images" / (key + ".json"), proof)


if __name__ == "__main__":
    os.umask(0o077)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(run, probes()))


def runtimes(software=False):
    """Pin general compiler and renderer by digest. Keep ownership evidence for each tag."""
    from admit import DATA, require, encoded
    from gateway import CHECK, COMMIT
    from backends import abra, platform
    from core import build
    from core.dispatch import TERMINAL

    config = read(CHECK / "t28-affinity-tool/config.json")
    clear = abra.preflight(config)
    require(build.verified(CHECK, COMMIT) == config["image"])
    active = [x for x in platform.get("runs")["runs"] if x["status"] not in TERMINAL]
    require(
        len(active) < 60
        and all(
            list(HERE.glob("**/runs/" + x["runId"] + "/receipt.json")) for x in active
        )
    )
    folder = DATA / ("software-runtime" if software else "runtime")
    mirror.D = folder
    mirror.DEST = folder / "bindings"
    targets = {"contests": "t28-gcc", "office": "t28-office"}
    jobs = []
    if software:
        targets = {
            "swe_gym": "t28-swe-gym",
            "feature": "t28-feature",
            "smith": "t28-smith",
        }
        for key, repo in {
            "swe_gym": "pydantic/pydantic",
            "feature": "sphinx-doc/sphinx",
            "smith": "seperman/deepdiff",
        }.items():
            meta = read(HERE / f"checks/{key}.json")
            path = DATA / "prepared" / key / "rows.bin"
            from admit import digest

            require(digest(path) == meta["sha256"])
            with path.open("rb") as f:
                row = next(
                    r
                    for r in map(json.loads, f)
                    if r["reference"]["repo"] == repo
                    and not r["reference"].get("mounts")
                    and (key != "swe_gym" or r["reference"].get("fp"))
                )
            jobs.append(
                dict(
                    group=key,
                    repo=targets[key],
                    image=row["image"],
                    case_sha256=sha(row["id"].encode()),
                    manifest_sha256=meta["sha256"],
                )
            )
    for key, url in [] if software else probes():
        if key not in targets:
            continue
        proof = read(HERE / f"checks/images/{key}.json")
        require(
            proof["source"] == sha(url.encode()) and proof["platform"] == "linux/amd64"
        )
        h = proof["manifest"]["sha256"]
        jobs.append(
            dict(
                group=key,
                repo=targets[key],
                image=url.split(":")[0] + "@sha256:" + h,
                case_sha256=h,
                manifest_sha256=sha(encoded(proof)),
            )
        )
    with mirror.locked(folder):
        if not (folder / "before.json").exists():
            before = mirror.snapshot([])
            require(not before["sandboxes"])
            for name in targets.values():
                result = mirror.api.ACR().call(
                    "get_repository", repo_namespace_name="spx-sandbox", repo_name=name
                )
                if result.code == "success":
                    before["repos"][name] = mirror.snapshot([name])["repos"][name]
                else:
                    require(result.code == "REPO_NOT_EXIST")
                    before["repos"][name] = dict(rid=None, tags={})
            freeze(
                folder / "before.json",
                dict(
                    before,
                    jobs_sha256=sha(encoded(jobs)),
                    commit=COMMIT,
                    clear={k: len(v) for k, v in clear.items()},
                ),
            )
    before = read(folder / "before.json")
    require(before["jobs_sha256"] == sha(encoded(jobs)))

    def bind(job):
        if not mirror.sync(job):
            return False
        name = job["repo"]
        bound = read(mirror.DEST / job["group"] / job["case_sha256"] / "bound.json")
        h = bound["image"]["digest"].split(":")[1]
        current = mirror.snapshot([name])["repos"][name]
        tag = "sha-" + h[:24]
        require(current["tags"][tag] == "sha256:" + h)
        path = folder / "mirror" / name / tag
        proof = {
            p.stem: read(p)
            for p in path.glob("*.json")
            if p.stem in ("receipt", "reused", "publishing", "published")
        }
        freeze(
            HERE / f"checks/images/{job['group']}.bound.json",
            dict(
                job={k: v for k, v in job.items() if k != "image"} if software else job,
                before=sha(encoded(before)),
                after=sha(encoded(current)),
                ownership=proof,
                image=bound["image"],
            ),
        )
        return True

    with ThreadPoolExecutor() as pool:
        require(all(list(pool.map(bind, jobs))))
