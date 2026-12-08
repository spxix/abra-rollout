"""Run the pinned scheduler with a smaller admission limit. Keep original receipts and config."""
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "task9-infron"
ENTRY = ROOT.parents[1] / "general-eval/evaluate"
VERSION = "8e11ac64b41f9e80c27fa66b00434b4411de2d6449df5cdf67c3356b5960a62c"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def capacity(reserved):
    cap = json.loads((OUT / "admission.json").read_bytes())["slots"]
    if type(cap) is not int or not 0 <= cap <= 64:
        raise ValueError("invalid admission limit")
    return cap, max(0, cap - reserved)


def program():
    manifest = (OUT / "versions" / (VERSION + ".json")).read_bytes()
    if digest(manifest) != VERSION:
        raise ValueError("manifest mismatch")
    files = json.loads(manifest)["files"]
    for path in (ENTRY, OUT/"config.json", OUT/"models.json", OUT/"schedule.json"):
        if digest(path.read_bytes()) != files[path.name]:
            raise ValueError("frozen input mismatch")
    source = ENTRY.read_text()
    for old,new in [
        ('free = max(0, c["slots"] - len(busy))', 'admission_limit, free = capacity(len(busy))'),
        ('        reserved=len(busy),','        admission_limit=admission_limit,\n        reserved=len(busy),'),
    ]:
        if source.count(old) != 1:
            raise ValueError("scheduler mismatch")
        source = source.replace(old,new)
    return compile(source,str(ENTRY),"exec")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] != ["run"]:
        raise SystemExit("expected run")
    sys.path.insert(0,str(ENTRY.parent))
    sys.argv = [str(ENTRY),"run",str(OUT)]
    exec(program(),dict(__name__="__main__",__file__=str(ENTRY),capacity=capacity))
