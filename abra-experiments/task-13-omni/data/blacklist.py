"""Freeze full evaluation texts privately. Incomplete sources never unlock training."""

import ast
import csv
import json
import os
import random
import subprocess
import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from freeze import HERE, PRIVATE, RAW, ROOT, D, digest, dump, metadata

SRC = ROOT / ".data/raw/general-rollout"
BENCH = ROOT / "general-rollout/benchmarks"
SEED = 20261208
EXPECTED = dict(
    arxivmath=151,
    apex=12,
    hle_diamond=1000,
    aa=300,
    deepswe=113,
    office=133,
    automation=600,
    terminal=89,
    browsecomp=830,
    ifbench=300,
    aa_lcr=100,
    mmmu_pro=1730,
    gpqa=198,
    aime=30,
    hmmt=33,
    swe_pro=642,
    office_v2=90,
)


def require(ok, reason="identity"):
    if not ok:
        raise ValueError(reason)


def checked(p, h):
    require(digest(p) == h, "hash")
    return p


def locked(slug, glob="*.json"):
    return json.loads(next((BENCH / slug).glob(glob)).read_text())


def parquet(path, columns=None, batch=32):
    import pyarrow.parquet as pq

    for b in pq.ParquetFile(path).iter_batches(
        columns=columns, batch_size=batch, use_threads=False
    ):
        yield from b.to_pylist()


def hf(repo, prefix, suffix):
    files = [
        x
        for x in metadata(repo)["siblings"]
        if x["rfilename"].startswith(prefix) and x["rfilename"].endswith(suffix)
    ]
    require(files)
    manifest = json.loads((D / "manifests" / repo.replace("/", "__")).read_text())
    for x in sorted(files, key=lambda x: x["rfilename"]):
        n = x["rfilename"]
        yield checked(RAW / repo / n, manifest[n]["sha256"])


def rows(p):
    with p.open() as f:
        for line in f:
            yield json.loads(line)


def csvrows(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def sample(slug, groups, n, count):
    require(len(groups) == count, "strata")
    rng = random.Random(SEED)
    ids = [i for k in sorted(groups) for i in rng.sample(sorted(groups[k]), n)]
    require(len(set(ids)) == n * count)
    p = D / "samples" / f"{slug}.json"
    if p.exists():
        require(json.loads(p.read_text()) == ids, "sample drift")
    else:
        dump(p, ids)
    return dict(seed=SEED, count=len(ids), strata=count, sha256=digest(p))


def repo_name(name):
    name = name.strip().lower().removesuffix("/").removesuffix(".git")
    if "://" in name:
        name = urlsplit(name).path.strip("/")
    name = name.removeprefix("github.com/").removeprefix("git@github.com:")
    require(name.count("/") == 1, "repo")
    return name


def automation():
    sys.path.insert(0, str(ROOT / "general-rollout"))
    from benchmarks.automation import prepare

    for cid, (files, *_) in prepare(SRC, locked("automation", "automationbench*.json")):
        print(json.dumps([cid, files["instruction.md"].decode(), cid.split("-", 1)[0]]))


def historic(slug):
    if slug in ("arxivmath", "apex", "hle_diamond"):
        field = "question" if slug == "hle_diamond" else "problem"
        for n, m in locked(slug).items():
            if n.endswith(".parquet"):
                for i, r in enumerate(
                    parquet(checked(SRC / n, m["sha256"]), [field]), 1
                ):
                    yield f"{n}-{i}", r[field], None
    elif slug in ("aa", "office", "office_v2"):
        if slug == "aa":
            n = "AA-Omniscience_dataset_public.csv"
            p = checked(SRC / n, locked("aa")[n]["sha256"])
        elif slug == "office":
            p = checked(
                SRC / "office/table.csv", locked("office")["files"]["officeqa_pro.csv"]
            )
        else:
            p = ROOT / ".private/task-6-eval-calibration/officeqa_pro_v2.csv"
        for i, r in enumerate(csvrows(p), 1):
            yield str(i), r["question"], None
    elif slug == "deepswe":
        for cid, row in locked("deepswe")["cases"].items():
            base = SRC / "deep" / cid
            meta = tomllib.loads(
                checked(base / "task.toml", row["files"]["task.toml"]).read_text()
            )["metadata"]
            yield (
                cid,
                checked(
                    base / "instruction.md", row["files"]["instruction.md"]
                ).read_text(),
                repo_name(meta["repository_url"]),
            )
    elif slug == "automation":
        raw = subprocess.check_output(
            [SRC.parent / "automation-env/bin/python", __file__, "--automation"],
            env=dict(os.environ, HF_DATASETS_OFFLINE="1", HF_HUB_OFFLINE="1"),
        )
        yield from map(json.loads, raw.splitlines())
    elif slug in ("aime", "hmmt", "gpqa"):
        sys.path.insert(0, str(ROOT / "abra-experiments/task-2-math-knowledge"))
        import sources

        sources.verify()
        if slug == "gpqa":
            for i, r in enumerate(sources.gpqa_data()[1], 1):
                yield (
                    str(i),
                    "\n".join(
                        [r["Question"], r["Correct Answer"]]
                        + [r[f"Incorrect Answer {j}"] for j in range(1, 4)]
                    ),
                    None,
                )
        else:
            name = "aime_2026" if slug == "aime" else "hmmt_feb_2026"
            for i, r in enumerate(
                parquet(sources.SRC / (name + ".parquet"), ["problem"]), 1
            ):
                yield str(i), r["problem"], None
    elif slug == "swe_pro":
        git = [
            "git",
            "-C",
            str(Path.home() / ".cache/abra-coding-eval/swe-bench-pro-v2"),
        ]
        sha = "66f92766bba642462d4bbe5479e83f91f9211862"
        files = (
            subprocess.check_output(git + ["ls-tree", "-r", "--name-only", sha])
            .decode()
            .splitlines()
        )
        for n in files:
            if n.endswith("/instruction.md"):
                yield (
                    n,
                    subprocess.check_output(git + ["show", sha + ":" + n]).decode(),
                    None,
                )
    else:
        raise ValueError("unknown")


def decrypt():
    # Use upstream decryption unchanged. Feed local pinned shards instead of its unpinned Hub loader.
    script = ROOT / ".local/omni/upstream/BrowseComp-Plus/scripts_build_index/decrypt_dataset.py"
    checked(script, "d25c7565ee7c1d9c8ec37f610b1f67756db8f8924ac6b8175ffff6d261a0e32d")
    tree = ast.parse(script.read_text())
    tree.body = [
        node
        for node in tree.body
        if not isinstance(node, ast.ImportFrom) or node.module != "datasets"
    ]
    ns = {"__name__": "offline"}
    exec(compile(tree, str(script), "exec"), ns)
    dest = D / "browsecomp.jsonl"
    tmp = dest.with_suffix(".part")
    with tmp.open("w") as f:
        for p in hf("Tevatron/browsecomp-plus", "data/test-", ".parquet"):
            for row in parquet(p, batch=1):
                obj = ns["transform_decrypt"](row, ns["DEFAULT_CANARY"], {"query_id"})
                require(obj["query"] and obj["answer"], "decrypt")
                print(json.dumps(obj, ensure_ascii=False), file=f)
                yield str(obj["query_id"]), obj["query"], "all"
    if dest.exists():
        require(digest(tmp) == digest(dest), "decrypted data drift")
        tmp.unlink()
    else:
        tmp.replace(dest)


def current(slug):
    if slug == "terminal":
        for p in hf("harborframework/terminal-bench-2.1", "tasks/", "/instruction.md"):
            yield p.parent.name, p.read_text(), None
    elif slug == "aa_lcr":
        for r in csvrows(
            next(hf("ArtificialAnalysis/AA-LCR", "AA-LCR_Dataset", ".csv"))
        ):
            yield str(r["question_id"]), r["question"], None
    elif slug == "ifbench":
        for p in hf("allenai/IFBench_test", "data/", ".parquet"):
            for r in parquet(p, ["key", "prompt"]):
                yield str(r["key"]), r["prompt"], None
    elif slug == "browsecomp":
        yield from decrypt()
    elif slug == "mmmu_pro":
        vision = {}
        for p in hf("MMMU/MMMU_Pro", "vision/test-", ".parquet"):
            for r in parquet(p, ["id", "subject"]):
                cid = str(r["id"])
                require(cid not in vision)
                vision[cid] = r["subject"]
        require(len(vision) == 1730)
        for p in hf("MMMU/MMMU_Pro", "standard (10 options)/test-", ".parquet"):
            for r in parquet(p, ["id", "subject", "question", "options"]):
                cid = str(r["id"])
                require(vision.pop(cid) == r["subject"], "vision mapping")
                options = (
                    ast.literal_eval(r["options"])
                    if isinstance(r["options"], str)
                    else r["options"]
                )
                require(isinstance(options, list) and len(options) >= 2, "options")
                yield cid, "\n".join([r["question"], *options]), r["subject"]
        require(not vision)
    else:
        yield from historic(slug)


def supplements():
    base = PRIVATE / "internal_testsets"
    if not base.exists():
        return
    for p in sorted(base.rglob("*")):
        if p.is_dir():
            continue
        require(p.suffix == ".jsonl" and not p.is_symlink(), "internal format")
        for i, r in enumerate(rows(p)):
            yield f"{p.relative_to(base)}-{i}", r["prompt"], None


def build(slug):
    path = D / "blacklist" / f"{slug}.jsonl"
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".part")
    seen = set()
    groups = defaultdict(list)
    with tmp.open("w") as f:
        for cid, text, group in supplements() if slug == "internal" else current(slug):
            require(
                cid and cid not in seen and isinstance(text, str) and text.strip(),
                "invalid row",
            )
            seen.add(cid)
            groups[group].append(cid)
            print(
                json.dumps(dict(id=cid, prompt=text, group=group), ensure_ascii=False),
                file=f,
            )
    if slug != "internal":
        require(len(seen) == EXPECTED[slug], "count")
    if slug == "deepswe":
        require(len(groups) == 91, "repositories")
    info = dict(count=len(seen), sha256=digest(tmp))
    if slug in ("automation", "browsecomp", "mmmu_pro"):
        info["sample"] = sample(
            slug,
            groups,
            *dict(automation=(20, 6), browsecomp=(150, 1), mmmu_pro=(10, 30))[slug],
        )
    if slug == "browsecomp":
        info["decrypted_sha256"] = digest(D / "browsecomp.jsonl")
    if path.exists():
        require(digest(path) == info["sha256"], "source drift")
    tmp.replace(path)
    return info


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["--automation"]:
        automation()
        sys.exit()
    path = HERE / "blacklist.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    for slug in sys.argv[1:] or [*EXPECTED, "internal"]:
        try:
            result[slug] = build(slug)
        except Exception as exc:
            import traceback

            result[slug] = dict(
                error=type(exc).__name__,
                line=traceback.extract_tb(exc.__traceback__)[-1].lineno,
            )
        dump(path, result)
        print(slug, result[slug].get("count", result[slug].get("error")), flush=True)
    sys.exit(any("error" in x for x in result.values()))
