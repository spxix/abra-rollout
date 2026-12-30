"""Keep evaluation isolation separate from exact Carbon input matching."""

import hashlib, json, re, sys, unicodedata
from functools import lru_cache
import numpy as np
from sources import HERE, OUT, sha, read

sys.path.insert(0, str(HERE.parent / "task-28-next-data-integration"))
import isolation as iso
from dedup import windows


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _evaluation_shape(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"\\(?:left|right|mathrm|text|displaystyle|dfrac|frac)\b", " ", text)
    return re.sub(r"\d+", "#", "".join(re.findall(r"\w+", text)))


def keys(text):
    return (*iso.keys(text), iso.identity(_evaluation_shape(text)))


@lru_cache(None)
def evalkeys():
    path = OUT / "eval.keys"
    if sha(path) != read(OUT / "history.json")["evaluation"]:
        raise ValueError("evaluation index changed")
    raw = path.read_bytes()
    return {raw[i:i+16] for i in range(0, len(raw), 16)}


@lru_cache(None)
def match():
    return iso.mapped()


def evaluation(prompt, materials=(), originals=(), ids=()):
    tokens = {k for t in (prompt, *originals) for k in keys(t)}
    if (tokens | {iso.identity(i) for i in ids}) & evalkeys():
        return "eval_key"
    _, blocked, docs = match()([(prompt, [*materials, *originals])])[0]
    return "eval_prompt" if blocked else "eval_doc" if docs else None


def input_key(question, files):
    """Match full questions plus attached inputs, ignoring runtime limits and file paths."""
    extra = {k: h for k, h in files.items() if k not in ("instruction.md", "task_spec.json")}
    return digest(question.strip()), digest(
        json.dumps(extra, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    )


@lru_cache(None)
def retired_inputs():
    """Only completed Carbon calls. Use the entire question AND the extra input digest."""
    folder = OUT / "retired"
    path = folder / "carbon-inputs.json"
    if sha(path) != read(folder / "checksums.json")["inputs"]:
        raise ValueError("Carbon history changed")
    return {(x["question_sha256"], x["extras_sha256"]) for x in read(path)["rows"]}


class Gate:
    """Read-only historical comparison used by Task-40, independent of new pools."""

    def __init__(self):
        ref = read(HERE / "history.json")
        if sha(OUT / "history.sorted") != ref["sorted"] or sha(OUT / "history.json") != ref["snapshot"]:
            raise ValueError("stale")
        self.history = np.memmap(OUT / "history.sorted", dtype="V16", mode="r")
        self.match = match()
        self.seen = set()


def file_key(files):
    return files["instruction.md"], input_key("", files)[1]


CARBON = "google/gemini-4-carbon"


def snapshot():
    """Index manifests by rendered input. Only check actual calls when a key matches."""
    from core import campaign
    from pathlib import Path
    from concurrent.futures import ThreadPoolExecutor
    from sources import save, ROOT
    from collections import defaultdict
    from backends.abra import require

    def scan(path):
        root = Path(read(path.parent / "owner.json")["path"])
        exp = root / "experiment.json"
        if not exp.is_file() or root.parent == HERE:
            return []
        cfg = read(exp)
        output = []
        for name, shard in cfg["shards"].items():
            if cfg["config"]["teachers"][shard["teacher"]]["provider"]["model"] != CARBON:
                continue
            folder = root / name
            m = folder / "manifest.json"
            if not m.exists():
                require(not any(folder.glob("runs/*/receipt.json")))
                continue
            require(sha(m) == read(folder / "manifest.sha256"))
            manifest = read(m)
            require(manifest["config"]["model"] == CARBON)
            for r in manifest["cases"]:
                dest = folder / r["dataset"] / r["case"]
                output.append(("".join(file_key(r["inputs"]["files"])), str(dest.relative_to(ROOT))))
        return output

    matches = defaultdict(list)
    with ThreadPoolExecutor(6) as workers:
        for cases in workers.map(scan, campaign.indexes()):
            for k, location in cases:
                matches[k].append(location)
    save(OUT / "carbon-history.json", matches)
    print(len(matches), sha(OUT / "carbon-history.json"))


if __name__ == "__main__":
    snapshot()


@lru_cache(None)
def history():
    path = OUT / "carbon-history.json"
    if sha(path) != "b28ec61372f2294e1940e73d073f7195e0fe857ee4e8101046312e1251389ccc":
        raise ValueError("Carbon manifest history changed")
    return read(path)


@lru_cache(None)
def collected(key):
    from sources import ROOT
    return key in retired_inputs() or any(
        next((ROOT / p).glob("sample_*/answer.json"), None) is not None
        for p in history().get("".join(key), ())
    )


def check_training(root, cfg, index):
    """Called under the common reservation lock, before writing the new index."""
    from core import campaign
    from backends.abra import require

    require(root.parent == HERE and root.name.startswith("t39-"))
    require([t["provider"]["model"] for t in cfg["teachers"].values()] == [CARBON])
    seen = set()
    total = len(index["rows"])
    for path in campaign.indexes(exclude=campaign.private(root)):
        if not path.parent.name.startswith("t39-"):
            continue
        prior = read(path)["rows"]
        total += len(prior)
        seen.update(tuple(r["input_key"]) for r in prior)
    require(total <= 5000)
    for row in index["rows"]:
        key = tuple(row["input_key"])
        require(len(key) == 2 and key not in seen and not collected(key))
        seen.add(key)
