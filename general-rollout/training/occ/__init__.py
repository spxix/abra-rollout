"""OCC asset production. Only the review stage uses the configured Judge."""

import hashlib
import json
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from training.reader import check
from training.reader import digest as digest
from training.reader import fingerprint as fingerprint

ROOT = Path(__file__).resolve().parents[3]
SKILLS = ROOT / "third_party/train-data-skills"
PIN = "68b0da5cd9fcd488d65aabf39b34880812ae8f24"
MODEL = "deepseek-v4.1-flash-1214"


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def line(value):
    return (compact(value) + "\n").encode()


def private(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    check(folder.resolve() == folder and folder.stat().st_mode & 0o777 == 0o700)
    return folder


def save(path, data):
    raw = (
        data
        if isinstance(data, bytes)
        else (
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode()
    )
    if path.exists():
        check(not path.is_symlink() and path.read_bytes() == raw)
        return
    tmp = path.with_name("." + path.name + f".{os.getpid()}.tmp")
    with tmp.open("xb") as f:
        f.write(raw)
    tmp.rename(path)


@lru_cache
def upstream():
    def git(*args):
        return (
            subprocess.check_output(["git", "-C", str(SKILLS), *args]).decode().strip()
        )

    check(git("rev-parse", "HEAD") == PIN and not git("status", "--porcelain"))
    base = SKILLS / ".agents/skills"
    scripts = ("traj-filter/examples", "convert-to-occ/scripts", "release-data/scripts")
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(base / part) for part in scripts]
    import check_release_dir
    import load_traj_example
    import spot_check_example
    import validate_occ

    modules = (load_traj_example, spot_check_example, validate_occ, check_release_dir)
    for module in modules:
        check(Path(module.__file__).resolve().is_relative_to(base))
    return modules
