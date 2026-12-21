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
