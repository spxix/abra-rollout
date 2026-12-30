"""Read complete publisher inventories after validating locked revisions and file hashes."""

import pyarrow.parquet as pq
from sources import RAW, secure, read, sha
from backends.abra import require

PINS = dict(
    mathv4="6ff59db36a066c3382c1febb8d0b4a87d14320c6",
    poly="22e85180acdc366c18df90701fac7f70c1307dfb",
    sci266="b4539b997dcbeb49cfcbcbdbf5148bedc1a05b04",
    spark="9cbf7513c53bdb8d0074906d7db92edeb97aa706",
    researcher="1edca18c5d7c9c105762da4f3c5c2b83855b3c6e",
    envfactory="963ec0607c016b7fafbd81570987daaf8d571153",
)
BUDGET = dict(
    mathv4=800, poly=800, sci266=600, spark=600, researcher=1000, envfactory=250
)


def files(name, mask, n):
    base = RAW / name
    secure(base)
    tree = read(base / "tree.json")
    require(tree["revision"] == PINS[name])
    paths = sorted(base.glob(mask))
    require(len(paths) == n)
    ref = {x["rfilename"]: x.get("lfs", {}).get("sha256") for x in tree["files"]}
    hashed = {}
    for path in paths:
        secure(path)
        rel = path.relative_to(base).as_posix()
        hashed[rel] = sha(path)
        require(hashed[rel] == ref[rel])
    return paths, dict(tree, files=hashed)


def scan(paths, cols=None, batch=64):
    for f in paths:
        i = 0
        for b in pq.ParquetFile(f).iter_batches(
            batch_size=batch, columns=cols, use_threads=False
        ):
            for row in b.to_pylist():
                yield f, i, row
                i += 1
