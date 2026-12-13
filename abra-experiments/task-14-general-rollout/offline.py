"""Run the framework's synthetic campaign isolated from historical experiments."""

import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
from core.files import freeze, sha, encoded

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
G = ROOT / "general-rollout"
CLOUD = Path.home() / ".cache/abra-coding-eval/venv/bin/python"


def test(name, cmd, cwd=G, **env):
    r = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, **env), capture_output=True)
    data = r.stdout + r.stderr
    if r.returncode:
        print(name, r.returncode, re.findall(rb'File "[^"]+", line [0-9]+', data)[-6:])
        sys.exit(1)
    if name == "standalone":
        return json.loads(data.splitlines()[0])
    assert re.search(rb"^OK$", data, re.M)
    return int(re.search(rb"Ran (\d+) tests", data)[1])


if __name__ == "__main__":
    os.umask(0o077)
    result = {}
    for key, path in [("task", str(HERE)), ("framework", "tests")]:
        result[key] = test(
            key, [sys.executable, "-B", "-m", "unittest", "discover", "-s", path]
        )
    result["cloud"] = test(
        "cloud", [CLOUD, "-B", "-m", "unittest", "fc_contracts"], PYTHONPATH=".:tests"
    )
    with tempfile.TemporaryDirectory() as d:
        tree = Path(d) / "framework"
        shutil.copytree(G, tree, ignore=shutil.ignore_patterns("__pycache__"))
        result["standalone"] = test(
            "standalone",
            [CLOUD, "-B", "tests/standalone.py"],
            tree,
            PYTHONPATH=".:" + str(ROOT / ".local/general-rollout/k3-check"),
            K3_WHEELS_DIR=str(ROOT / ".local/omni/tokenizer-wheels"),
        )
    result["sha256"] = {
        str(p.relative_to(ROOT)): sha(p.read_bytes())
        for p in sorted(
            [
                *HERE.glob("*.py"),
                G / "configs/pools.json",
                G / "core/campaign.py",
                G / "backends/collect.py",
                G / "core/decisions.py",
                G / "core/reconcile.py",
                G / "benchmarks/_validators.py",
                G / "tests/test_ifevalg.py",
            ]
        )
    }
    freeze(HERE / "checks" / ("offline-" + sha(encoded(result))[:12] + ".json"), result)
    print({k: v for k, v in result.items() if k != "sha256"})
