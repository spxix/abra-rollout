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
