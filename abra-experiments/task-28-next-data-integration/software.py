"""Check release-to-adapter compatibility without exposing code or task names."""

from admit import (
    HERE,
    DATA,
    RAW,
    guard,
    archive,
    read,
    hf,
    encoded,
    sha,
    freeze,
    digest,
    require,
)
from compatibility import records, repo_name, reject
from core import assets
from collections import Counter
from images import probes
import subprocess, os, json, re


def history(k, ref):
    mask = read(HERE / ("checks/images/" + k + ".json"))
    require(sha(ref.encode()) == mask["source"])
    pinned = (
        ref.split("@")[0].rsplit(":", 1)[0] + "@sha256:" + mask["manifest"]["sha256"]
    )
    out = subprocess.run(
        [
            "skopeo",
            "inspect",
            "--config",
            "--override-os",
            "linux",
            "--override-arch",
            "amd64",
            "docker://" + pinned,
        ],
        capture_output=True,
        timeout=75,
    )
    if out.returncode:
        return dict(code=out.returncode)
    cfg = json.loads(out.stdout)
    steps = "\n".join(x.get("created_by", "") for x in cfg.get("history", []))
    return dict(
        code=0,
        digest=sha(out.stdout),
        history=len(cfg.get("history", [])),
        mentions_git=bool(re.search(r"git (clone|reset|checkout)|\.git\b", steps)),
        mentions_cleanup=bool(re.search(r"rm.{1,35}\.git\b", steps)),
        architecture=cfg["architecture"],
        image_bytes=mask["compressed_bytes"],
    )


def compatibility(k):
    c = Counter()
    with archive(k) as t:
        for f in t:
            if f.isfile() and f.name.endswith(".py") and "/tests/" not in f.name:
                data = t.extractfile(f).read()
                for token in (
                    "docker",
                    "git apply --reverse",
                    "git reset",
                    "git checkout",
                    "git apply",
                    "test_patch",
                    "get_test_cmd",
                    "test_data_mounts",
                    "swebench",
                    "FAIL_TO_PASS",
                ):
                    c[token] += token.encode() in data
    return c


def check():
    excluded = set(read(guard.OUT / "repos.json"))
    urls = dict(probes())
    for k in ("swe_gym", "feature", "smith"):
        c = Counter()
        if k == "swe_gym":
            originals = {x["instance_id"]: x for x in records("swe_original")}
            paths = {f.name: f for f in hf(k)}
            for row in map(json.loads, paths["tasks.jsonl"].open("rb")):
                if not (
                    row["in_clean"]
                    and row["in_strict_subset"]
                    and 0 < row["base_resolved_of_8"] < 8
                ):
                    continue
                x = originals[row["instance_id"]]
                c["selected"] += 1
                c["extra_mount"] += bool(row["test_data_mounts"])
                c["test_override"] += bool(row["test_patch_override"])
                c["edited_question"] += bool(
                    row["statement_repaired"] or row["statement_appendix"]
                )
                c["dropped_regression"] += bool(row["p2p_dropped"])
                c["both_suites"] += bool(x["PASS_TO_PASS"] and x["FAIL_TO_PASS"])
                c["release_suite"] += bool(
                    row["test_patch_override"] or x["test_patch"]
                )
                c["deep_adapter_files"] += all(
                    field in x
                    for field in (
                        "task.toml",
                        "test.sh",
                        "test.patch",
                        "config.json",
                        "grader.py",
                    )
                )
        else:
            for row in records(k):
                if k == "smith" and not re.search(
                    r"\.(func_pm_|lm_rewrite_)", row["instance_id"]
                ):
                    continue
                c["selected"] += 1
                repo = repo_name(row["repo"])
                if repo in excluded or repo.endswith("/fastapi"):
                    c["excluded_repo"] += 1
                    continue
                if not (row["problem_statement"] or "").strip():
                    c["empty"] += 1
                    continue
                if reject(row["problem_statement"]) or guard.CODE.search(
                    row["problem_statement"]
                ):
                    c["quarantine"] += 1
                    continue
                c["remaining"] += 1
                c["both_suites"] += bool(row["PASS_TO_PASS"] and row["FAIL_TO_PASS"])
                c["patch"] += bool(row["patch"])
                c["too_large_even_before_setup"] += (
                    len(row["patch"].encode()) * 4 // 3 > 32768
                )
                if k == "feature":
                    settings = json.loads(row["repo_settings"])
                    c["instance_image_build"] += bool(
                        settings.get("custom_instance_image_build")
                    )
                    c["test_cmd"] += bool(settings.get("test_cmd"))
        check = history(k, urls[k])
        proof = dict(
            checks=dict(c),
            config=check,
            official_source_file_counts=compatibility(k),
            job_registered=k in assets.REPOS,
            contract=digest(HERE / "checks/patch_contract.json"),
        )
        freeze(HERE / ("checks/" + k + ".harness.json"), proof)
        print(k, c, check, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    check()
