"""Immutable ordered views into a dataset's deduplicated material store."""

import hashlib
import struct
from pathlib import Path

from .files import sha

ENTRY = struct.Struct(">QQ32s32s")
DATA = Path(__file__).resolve().parents[2] / ".data"


def records(name, binding, wanted=None):
    if not name.isidentifier():
        raise ValueError("invalid dataset")
    index = DATA / "pools" / name / (binding["sha256"] + ".idx")
    if index.parent != DATA / "pools" / name or index.is_symlink():
        raise ValueError("invalid pool index")
    raw = index.read_bytes()
    if sha(raw) != binding["index_sha256"] or len(raw) != ENTRY.size * binding["count"]:
        raise ValueError("pool index drift")
    target = (
        None
        if wanted is None
        else {hashlib.sha256(str(cid).encode()).digest() for cid in wanted}
    )
    found = set()
    digest = hashlib.sha256()
    with (DATA / "processed/records" / (name + ".bin")).open("rb") as f:
        for start, size, expected, identity in ENTRY.iter_unpack(raw):
            if target is not None and identity not in target:
                continue
            f.seek(start)
            line = f.read(size)
            if hashlib.sha256(line).digest() != expected:
                raise ValueError("material digest drift")
            if target is None:
                digest.update(line)
            else:
                if identity in found:
                    raise ValueError("duplicate material")
                found.add(identity)
            yield line
    if target is None and digest.hexdigest() != binding["sha256"]:
        raise ValueError("material order drift")
    if target is not None and target != found:
        raise ValueError("missing material")
