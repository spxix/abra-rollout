"""Official COLLIE checking over a restricted, data-only constraint representation."""

import json
from pathlib import Path
import subprocess

from .._closed import ENV, clean_answer
from .._pool import prepare_pool as prepare

dependencies = ("_pool.py", "_closed.py", "collie/validate.py")


def score_answer(src, lock, ref, answer):
    proc = subprocess.run(
        [ENV / "py312/bin/python", "-I", "-B", Path(__file__).with_name("validate.py")],
        input=encoded_line([ref, answer]),
        capture_output=True,
        timeout=90,
    )
    if proc.returncode:
        raise RuntimeError("constraint checker failed")
    return json.loads(proc.stdout)


def encoded_line(row):
    return json.dumps(row, ensure_ascii=False).encode() + b"\n"
