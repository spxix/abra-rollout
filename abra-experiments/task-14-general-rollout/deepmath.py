"""Build the expanded view. Only material preparation reads the historical source proofs."""

import collections
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys

from core.files import freeze, read, write
from core.pool import DATA

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "task-13-omni/data"
DEST = HERE / "pool"
WORK = DATA / "processed/task-14-general-rollout/deepmath"
SOURCE = WORK / "candidates.jsonl"
PARSED = WORK / "parsed.ids"
CATALOG = DATA.parent / "general-rollout/configs/pools.json"
PUBLISHER = "zwhe99/DeepMath-103K"
REVISION = "5cf055d1fe3d7a2eb19719ac020211469736ae44"
BLACKLIST = "50ffe7602d0b346e008e34067fb5188e6b9852ebe1e361dab1259dd7b469bc80"
JUDGE = dict(
    service="ds41_metagross_tmp_router",
    model="deepseek-v4.1-flash-1017",
    quota="suwen-metagross",
)
POLICY = "ff52dff4b467505ffdbcb03ecc6fcb67d293bdb4e31fce17fb11d9e0f48f9b40"
OLD_SOURCE = "feaa26064bbbf35f9b73e92a827fa41624a77b0d6cb41f083b93a9759dc4f8d2"
OLD_PARSED = "f1a3f9b52edde7077ab6d388f19997e06ed42349c5b5551a3bbd43846966ba54"
OLD_POOL = read(OLD / "indices.json")["deepmath"]


def check(ok, reason="evidence mismatch"):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def band(d):
    check(-1 <= d <= 10)
    return next(
        key
        for bound, key in [
            (3, "below"),
            (5, "3"),
            (6, "5"),
            (7, "6"),
            (8, "7"),
            (9, "8"),
            (11, "9"),
        ]
        if d < bound
    )


def candidate(split, stem, i, data, block):
    if data["difficulty"] < 3:
        return "difficulty"
    text = data["question"]
    ref = data["final_answer"]
    if ref is None or not str(ref).strip():
        return "no_reference"
    if not isinstance(text, str) or not text.strip():
        return "empty"
    if block.hits("\n" + text):
        return "blacklist"
    from dedup import windows

    if not block.documents.isdisjoint(windows("\n" + text)):
        return "document"
    return dict(
        id=f"{split}-{stem}-{i}",
        prompt=text,
        reference=dict(answer=str(ref).strip()),
        split=split,
        difficulty=data["difficulty"],
    )


def blacklist():
    sys.path.insert(0, str(OLD))
    from dedup import Blacklist, CompactWindows

    check(digest(OLD / "blacklist.json") == BLACKLIST)
    block = Blacklist(CompactWindows)
    check(
        block.document_proof["sha256"]
        == "6e6e38c61956539d207ea931085c46d0849275b211d762311834a8c48d4a5d4e"
    )
    return block


def source():
    block = blacklist()
    from pools import raw
    from freeze import D, metadata

    proof = read(OLD / "downloads.json")[PUBLISHER]
    check(
        metadata(PUBLISHER)["sha"] == proof["revision"] == REVISION
        and digest(D / "manifests" / PUBLISHER.replace("/", "__"))
        == proof["manifest_sha256"]
    )
    counts = collections.defaultdict(collections.Counter)
    levels = collections.Counter()
    prior = hashlib.sha256()
    seen = set()
    tmp = WORK / "index.part"
    with tmp.open("wb") as out:
        for split, p, i, data in raw("deepmath"):
            d = data["difficulty"]
            levels[str(d)] += 1
            c = counts[band(d)]
            c["raw"] += 1
            row = candidate(split, p.stem, i, data, block)
            if isinstance(row, str):
                c[row] += 1
                continue
            check(row["id"] not in seen and split == "train")
            seen.add(row["id"])
            line = (
                json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n"
            ).encode()
            if d >= 7:
                prior.update(line)
            out.write(line)
            c["indexed"] += 1
    check(
        sum(levels.values()) == 103022 and prior.hexdigest() == OLD_SOURCE,
        "source range changed",
    )
    check(all(c["raw"] * 2 == sum(c.values()) for c in counts.values()))
    write(SOURCE, tmp.read_bytes())
    tmp.unlink()
    proof = dict(
        revision=REVISION,
        manifest=proof["manifest_sha256"],
        blacklist=BLACKLIST,
        documents=block.document_proof,
        difficulty=levels,
        counts=counts,
        source=digest(SOURCE),
        prior_source=prior.hexdigest(),
    )
    freeze(DEST / "source.json", proof)
    print(counts, levels, flush=True)


def candidates():
    check(digest(SOURCE) == read(DEST / "source.json")["source"])
    with SOURCE.open("rb") as f:
        for line in f:
            yield json.loads(line), line


def parse():
    from benchmarks import _validators as v

    v.setup("deepmath")
    prior = hashlib.sha256()
    ids = bytearray()
    counts = collections.defaultdict(collections.Counter)
    for r, _ in candidates():
        c = counts[band(r["difficulty"])]
        try:
            with (
                contextlib.redirect_stderr(io.StringIO()),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                v.math_reference(r["reference"])
        except ValueError:
            c["unparseable"] += 1
            continue
        line = (r["id"] + "\n").encode()
        if r["difficulty"] >= 7:
            prior.update(line)
        ids.extend(line)
        c["parsed"] += 1
    check(prior.hexdigest() == OLD_PARSED, "parse drift")
    write(PARSED, bytes(ids))
    freeze(
        DEST / "parse.json",
        dict(
            source=digest(SOURCE),
            sha256=digest(PARSED),
            counts=counts,
            prior=prior.hexdigest(),
        ),
    )
    print(counts, flush=True)


if __name__ == "__main__":
    import fcntl

    os.umask(0o077)
    WORK.mkdir(parents=True, exist_ok=True)
    with (WORK / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            {"source": source, "parse": parse}[sys.argv[1]]()
        except Exception as exc:
            import traceback

            print(
                type(exc).__name__,
                [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)],
            )
            sys.exit(1)
