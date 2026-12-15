"""Offline controls and verification of the immutable Task-14 replay."""

import os
import shutil
import sys
import tempfile
from pathlib import Path
from series import HERE, OLD, WORK, digest, fail, need, read, sha, encoded, freeze
import offline


def regression():
    result = {}
    for key, path in [
        ("task14", str(OLD)),
        ("framework", "tests"),
        ("task15", str(HERE)),
    ]:
        result[key] = offline.test(
            key, [sys.executable, "-B", "-m", "unittest", "discover", "-s", path]
        )
        print(key, result[key], flush=True)
    result["cloud"] = offline.test(
        "cloud",
        [offline.CLOUD, "-B", "-m", "unittest", "fc_contracts"],
        PYTHONPATH=".:tests",
    )
    print("cloud", result["cloud"], flush=True)
    with tempfile.TemporaryDirectory() as d:
        tree = Path(d) / "framework"
        shutil.copytree(offline.G, tree, ignore=shutil.ignore_patterns("__pycache__"))
        result["standalone"] = offline.test(
            "standalone",
            [offline.CLOUD, "-B", "tests/standalone.py"],
            tree,
            PYTHONPATH=".:" + str(WORK / ".local/general-rollout/k3-check"),
            K3_WHEELS_DIR=str(WORK / ".local/omni/tokenizer-wheels"),
        )
    need(result["standalone"]["deleted"] == 0 and result["standalone"]["readback"] == 4)
    print(result["standalone"], flush=True)
    result["sha256"] = {
        str(p.relative_to(WORK)): digest(p)
        for p in sorted(
            [
                *offline.G.glob("core/*.py"),
                offline.G / "benchmarks/arena/__init__.py",
                offline.G / "benchmarks/_gym.py",
                *offline.G.glob("benchmarks/tmax/*.py"),
                *offline.G.glob("benchmarks/deepcoder/*.py"),
                offline.G / "tests/test_harbor.py",
                offline.G / "training/post_rollout.py",
                offline.G / "training/post_scan.py",
                *HERE.glob("*.py"),
                OLD / "sample.py",
                OLD / "operate.py",
                OLD / "quality.py",
            ]
        )
    }
    result["historical"] = read(OLD / "checks/whole-v1/delivery.json")
    need(result["historical"]["screen"]["new_judge_requests"] == 0)
    freeze(
        HERE / "checks" / ("regression-" + sha(encoded(result))[:12] + ".json"), result
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        regression()
    except Exception as exc:
        fail(exc)
