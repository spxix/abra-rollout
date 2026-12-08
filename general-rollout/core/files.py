"""Small durable records. Immutable writes must also agree after restart."""

import hashlib
import json
import os
import tempfile
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode()


def read(path):
    return json.loads(path.read_bytes())


def write(path, data, *, replace=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            if replace:
                os.replace(tmp, path)
            else:
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    if path.is_symlink() or path.read_bytes() != data:
                        raise ValueError("immutable record changed") from None
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def freeze(path, obj):
    write(path, encoded(obj))


def declared(folder, hashes):
    """Read exactly the regular files bound to a verification request."""
    if folder.resolve() != folder or {p.name for p in folder.iterdir()} != set(hashes):
        raise ValueError("unexpected verification inputs")
    result = {}
    for name, digest in hashes.items():
        path = folder / name
        if path.parent != folder or path.resolve() != path or not path.is_file():
            raise ValueError("invalid verification path")
        result[name] = path.read_bytes()
        if sha(result[name]) != digest:
            raise ValueError("verification input changed")
    return result
