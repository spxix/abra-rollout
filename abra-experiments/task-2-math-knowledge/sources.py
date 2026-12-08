"""Fetch revision-addressed leaderboard inputs and check their content lock."""
import csv
import hashlib
import io
import json
import os
import re
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIVATE = HERE.parents[1] / ".private" / HERE.name
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "abra-leaderboard-official"
SRC = CACHE / "sources"
MATH = "d98156fa67822629b7554faabeeea5682f4ad0ca"
SIMPLE = "652c89d0ca9df547706735883097e9537d40dc47"
GPQA = "56686c06f5e19865c153de0fdb11be3890014df7"
SETS = {"aime_2026": "d61f486805306e6e6b5913504c07763a99e1b112",
        "hmmt_feb_2026": "589a53fe152febc0f4f99f3e561007bf8da8e664"}
RAW = "https://raw.githubusercontent.com"
urls = {f"{k}.parquet": f"https://huggingface.co/datasets/MathArena/{k}/resolve/{v}/data/train-00000-of-00001.parquet" for k, v in SETS.items()}
for name, sub in [("aime_2026", "aime"), ("hmmt_feb_2026", "hmmt")]:
    urls[name + ".yaml"] = f"{RAW}/eth-sri/matharena/{MATH}/configs/competitions/{sub}/{name}.yaml"
for name in ["grader", "parser", "parse_manual", "utils", "runner"]:
    urls[f"matharena/{name}.py"] = f"{RAW}/eth-sri/matharena/{MATH}/src/matharena/{name}.py"
for name in ["common.py", "gpqa_eval.py"]:
    urls[name] = f"{RAW}/openai/simple-evals/{SIMPLE}/{name}"
for name in ["dataset.zip", "README.md"]:
    urls[name] = f"{RAW}/idavidrein/gpqa/{GPQA}/{name}"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def freeze(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Frozen content mismatch: {path.name}")
    else:
        path.write_bytes(data)


def source_path(name):
    return (PRIVATE if name == "dataset.zip" else SRC) / name


def verify():
    for name, item in json.loads((HERE / "sources.json").read_text()).items():
        if urls[name] != item["url"] or sha(source_path(name).read_bytes()) != item["sha256"]:
            raise ValueError(f"Source mismatch: {name}")


def fetch(name):
    path = source_path(name)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.is_file():
        with urllib.request.urlopen(urls[name], timeout=60) as res:
            data = res.read()
        freeze(path, data)
    return {"url": urls[name], "sha256": sha(path.read_bytes())}


def gpqa_data():
    doc = (SRC / "README.md").read_text()
    password = re.search(r"(?i)password[^\n]*?`([^`]+)`", doc)[1]
    with zipfile.ZipFile(source_path("dataset.zip")) as z:
        data = z.read("dataset/gpqa_diamond.csv", pwd=password.encode())
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert len(rows) == 198
    return data, rows


if __name__ == "__main__":
    os.umask(0o077)
    with ThreadPoolExecutor(max_workers=8) as pool:
        manifest = dict(zip(urls, pool.map(fetch, urls)))
    freeze(HERE / "sources.json", encode(manifest))
    verify()
    data, rows = gpqa_data()
    print("GPQA", len(rows), sha(data), list(rows[0])[:18])
