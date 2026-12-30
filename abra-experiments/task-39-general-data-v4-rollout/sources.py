"""Private material paths and immutable digests for Task-39."""

import hashlib, json, os, stat, subprocess
from pathlib import Path

os.umask(0o077)
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW, OUT, POOL = [ROOT / ".data" / d / HERE.name for d in ("raw", "processed", "pools")]


def secure(p):
    if (
        p.is_symlink()
        or stat.S_IMODE(p.stat().st_mode) != (0o700 if p.is_dir() else 0o600)
        or p.stat().st_uid != os.getuid()
    ):
        raise ValueError("permissions")


for d in (RAW, OUT, POOL):
    for p in (d, d.parent, d.parent.parent):
        secure(p)
    subprocess.run(["git", "check-ignore", "-q", str(d / "test")], cwd=ROOT, check=True)


def save(path, data):
    b = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False).encode() + b"\n"
    if path.exists():
        secure(path)
        if b != path.read_bytes():
            raise ValueError("drift")
    else:
        tmp = path.with_suffix(".part")
        tmp.write_bytes(b)
        tmp.rename(path)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
