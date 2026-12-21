"""Replay the same per-program checker with extra offline Python wheels."""

import gzip
import json
import multiprocessing
import os
from pathlib import Path
import tarfile
import verifier

LIBS = Path("/tmp/offline-libs")


def check(row):
    return [verifier.check(row, program, LIBS) for program in row["programs"]]


def main():
    src = Path("/tests")
    os.umask(0o022)
    LIBS.mkdir(mode=0o755)
    with (LIBS / "libraries.tar.xz").open("wb") as out:
        for part in ("libraries-a.bin", "libraries-b.bin"):
            out.write((src / part).read_bytes())
    with tarfile.open(LIBS / "libraries.tar.xz") as archive:
        archive.extractall(LIBS, filter="data")
    data = json.loads(gzip.decompress((src / "input.gz").read_bytes()))
    if len(data) > 1:
        with multiprocessing.get_context("fork").Pool(3) as workers:
            result = workers.map(check, data, chunksize=1)
    else:
        result = [check(data[0])]
    out = Path("/logs/verifier/result.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result))


if __name__ == "__main__":
    main()
