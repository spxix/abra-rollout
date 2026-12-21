"""Pin Task-27 releases without printing tasks, answers, URLs with signatures, or HTTP bodies."""

import concurrent.futures as cf
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
from collections import Counter
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW = ROOT / ".data/raw" / HERE.name
DATA = ROOT / ".data/processed" / HERE.name
sys.path.insert(0, str(HERE.parent / "task-13-omni/data"))
import freeze as omni

HUB = {
    "office_rl": "baidu-frontier-research/OfficeRL-500",
    "spreadsheet": "Spreadsheet-RL/Spreadsheet-RL",
    "orbit": "orbit-ai/orbit-20k",
    "hotpot": "hotpotqa/hotpot_qa",
    "sand": "amd/SAND-MATH",
    "swe_gym": "Arist12/SWE-Gym-Verified",
    "feature": "LiberCoders/FeatureBench",
    "smith": "SWE-bench/SWE-smith",
    "endless": "laion/endless-terminals-rootless-apptainer",
    "openthoughts": "open-thoughts/OpenThoughts-Agent-v1-RL",
    "phys": "zhibei1204/PhysReason",
    "mechanics": "erads/ClassicalMechanicsV1",
    "multi_if": "facebook/Multi-IF",
    "contests": "ByteDance-Seed/Code-Contests-Plus",
    "bigcode": "bigcode/bigcodebench",
    "kodcode": "KodCode/KodCode-V1",
}
GIT = {
    "finqa": ("czyssrs/FinQA", "0f16e286"),
    "tatqa": ("NExTplusplus/TAT-QA", "870accc4"),
    "collie": ("princeton-nlp/Collie", "efce1c88"),
    "mathconstruct": ("eth-sri/mathconstruct", "17a60e01"),
    "geometry": ("lupantech/InterGPS", "99e6b529"),
    "sequor": ("deep-spin/SEQUOR", "6574f28a"),
    "termigen": ("ucsb-mlsec/terminal-bench-env", "03bddac7"),
    "appworld": ("StonyBrookNLP/appworld", "42b5bcf3"),
    "swe_gym": ("Arist12/SWE-Gym-Verified", "ecb39c8a"),
    "feature": ("LiberCoders/FeatureBench", "08b25d95"),
    "smith": ("SWE-bench/SWE-smith", "9b74ac08"),
    "phys": ("dxzxy12138/PhysReason", "54d28936"),
    "hotpot": ("hotpotqa/hotpot", "36358534"),
    "multi_if": ("facebookresearch/Multi-IF", "1cdb53ed"),
    "bigcode": ("bigcode-project/bigcodebench", "09dd993f"),
    "spreadsheet": ("Spreadsheet-RL/Spreadsheet-RL", "6e67a37c"),
    "office_rl": ("baidu-frontier-research/OfficeRL", "45c6a032"),
}
PIN = {}
survey = (ROOT / "abra-tasks/task-27-next-data-datasets/survey.md").read_text()
for repo, rev in re.findall(
    r"huggingface.co/datasets/([\w.-]+/[\w.-]+)/(?:tree|blob)/([a-f0-9]{40})", survey
):
    PIN.setdefault(repo, rev)


def check(condition):
    if not condition:
        raise ValueError("integrity")


def secure():
    os.umask(0o077)
    for d in (
        ROOT / ".private",
        ROOT / ".data",
        RAW.parent,
        DATA.parent,
        ROOT / ".data/pools",
        RAW,
        DATA,
    ):
        check(
            subprocess.run(
                ["git", "check-ignore", "-q", str(d / "test")], cwd=ROOT
            ).returncode
            == 0
        )
        d.mkdir(mode=0o700, exist_ok=True)
        check(d.resolve() == d and stat.S_IMODE(d.stat().st_mode) == 0o700)
    omni.RAW = RAW / "hf"
    omni.D = DATA / "metadata"
    omni.SOURCES = PIN


def hub(key):
    repo = HUB[key]
    lock = HERE / "sources" / key / "hub.json"
    if lock.is_file():
        saved = json.loads(lock.read_bytes())
        check(saved["repo"] == repo)
        PIN[repo] = saved["revision"]
    check(repo in PIN)
    meta = omni.metadata(repo)
    rows = meta["siblings"]
    groups = Counter()
    for row in rows:
        n = row["rfilename"]
        groups[
            (n.split("/")[0] if "/" in n and len(rows) < 200 else "*", Path(n).suffix)
        ] += row["size"]
    print(
        key,
        len(rows),
        [(d, x, round(y / 1e6, 2)) for (d, x), y in groups.most_common(12)],
        flush=True,
    )
    return dict(
        repo=repo,
        revision=meta["sha"],
        count=len(rows),
        bytes=sum(v["size"] for v in rows),
        manifest_sha256=omni.digest(omni.D / "meta" / repo.replace("/", "__")),
    )


def get(url, p, limit=3_000_000_000):
    if not p.exists():
        tmp = p.with_suffix(p.suffix + ".part")
        p.parent.mkdir(parents=True, exist_ok=True)
        with requests.get(url, stream=True, timeout=(15, 90)) as r:
            r.raise_for_status()
            with tmp.open("wb") as out:
                for b in r.iter_content(1024**2):
                    out.write(b)
                    check(out.tell() <= limit)
        tmp.replace(p)
    check(
        p.is_file() and not p.is_symlink() and stat.S_IMODE(p.stat().st_mode) == 0o600
    )
    return dict(bytes=p.stat().st_size, sha256=omni.digest(p))


def git(key):
    repo, rev = GIT[key]
    p = RAW / key / (rev + ".tar.gz")
    lock = HERE / "sources" / key / "git.json"
    revision = json.loads(lock.read_bytes())["revision"] if lock.exists() else rev
    check(revision.startswith(rev))
    result = get(f"https://codeload.github.com/{repo}/tar.gz/{revision}", p)
    with tarfile.open(p, "r:gz") as tar:
        sha = tar.pax_headers.get("comment", "")
        check(re.fullmatch("[0-9a-f]{40}", sha) and sha.startswith(revision))
        count = sum(1 for x in tar if x.isfile())
    print(key, count, result["bytes"], flush=True)
    return dict(repo=repo, revision=sha, files=count, **result)


def scienceworld(key):
    r = requests.get("https://pypi.org/pypi/scienceworld/1.2.3/json", timeout=30)
    r.raise_for_status()
    row = min(r.json()["urls"], key=lambda x: x["size"])
    result = get(row["url"], RAW / key / row["filename"])
    check(row["digests"]["sha256"] == result["sha256"])
    return dict(revision="1.2.3", file=row["filename"], **result)


def run(name, keys, func):
    def one(key):
        try:
            result = func(key)
        except Exception as e:
            result = dict(
                error=type(e).__name__,
                http=getattr(getattr(e, "response", None), "status_code", None),
            )
            print(key, result, flush=True)
        p = HERE / "sources" / key / (name + ".json")
        if "error" in result:
            return False
        if p.exists():
            check(result == json.loads(p.read_bytes()))
        else:
            omni.dump(p, result)
        return True

    with cf.ThreadPoolExecutor(4) as pool:
        check(all(list(pool.map(one, keys))))


CHOOSE = {
    "office_rl": r"officerl_500.parquet",
    "spreadsheet": r"train_hermes.parquet|spreadsheets.zip",
    "orbit": r"data/train-.*parquet",
    "hotpot": r"distractor/train-.*parquet",
    "sand": r"sand_math_500.json",
    "swe_gym": r"data/(tasks|fp_tests).jsonl",
    "feature": r"data/full-.*parquet",
    "smith": r"data/train-.*parquet",
    "endless": r"tasks.parquet",
    "openthoughts": r"tasks.parquet",
    "phys": r"PhysReason-full.zip",
    "mechanics": r"final_dataset.jsonl",
    "multi_if": r".*csv",
    "bigcode": r"data/v0.1.0_hf-.*parquet",
    "kodcode": r"data/train-.*parquet",
}


def selected(key):
    repo = HUB[key]
    index = json.loads((HERE / "sources" / key / "hub.json").read_bytes())
    path = omni.D / "meta" / repo.replace("/", "__")
    check(index["manifest_sha256"] == omni.digest(path))
    meta = json.loads(path.read_bytes())
    check(meta["sha"] == index["revision"])
    return [
        (repo, meta["sha"], r)
        for r in meta["siblings"]
        if re.fullmatch(CHOOSE[key], r["rfilename"])
    ]


def acquire(key):
    jobs = selected(key)
    check(jobs)
    files = {}
    for job in jobs:
        row = job[2]
        result = omni.fetch(job)
        if "failure" in result:
            raise OSError("download")
        files[row["rfilename"]] = {k: result[k] for k in ("sha256", "bytes")}
    print(
        key, "verified", len(files), sum(x["bytes"] for x in files.values()), flush=True
    )
    return dict(revision=jobs[0][1], files=files)


if __name__ == "__main__":
    secure()
    mode = sys.argv[1]
    if mode == "hub":
        run(mode, sys.argv[2:] or HUB, hub)
    if mode == "git":
        run(mode, sys.argv[2:] or GIT, git)
    if mode == "pypi":
        run(mode, ["scienceworld"], scienceworld)
    if mode == "data":
        run(
            mode,
            sys.argv[2:]
            or sorted(CHOOSE, key=lambda k: sum(j[2]["size"] for j in selected(k))),
            acquire,
        )
