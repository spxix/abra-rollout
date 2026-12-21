"""Recheck every BigCodeBench control with explicit read-only third-party packages."""

import os
from admit import HERE, RAW, digest, require, freeze, sha, read
from test_all import controls, RUNNER
from full_pool import CHECK, screened
from probe import verify


def check():
    rows = list(screened("bigcode"))
    wheels = {
        p.name: p.read_bytes() for p in sorted((RAW / "bigcode/wheels").glob("*.whl"))
    }
    require(len(wheels) == 6)
    files = {
        "runner.py": RUNNER.read_bytes(),
        "input.gz": controls("bigcode", rows),
        **wheels,
    }
    result = verify("bigcode-offline", files, timeout=3600, lane=3)
    flags = []
    for row, (gold, nop, wrong) in zip(rows, result, strict=True):
        n = row["reference"]["count"]
        flags.append(gold == [n, 0] and nop[1] > 0 and wrong[1] > 0 and wrong[0] == n)
    old = read(CHECK / "bigcode.publisher.json")
    proof = dict(
        screen=old["screen"],
        valid=flags,
        passed=sum(flags),
        results=result,
        previous=digest(CHECK / "bigcode.publisher.json"),
        verifier_files={k: sha(v) for k, v in files.items() if k != "input.gz"},
    )
    freeze(CHECK / "bigcode.offline.json", proof)
    print(
        "bigcode",
        len(flags),
        sum(flags),
        sum(a and not b for a, b in zip(old["valid"], flags)),
        flush=True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    check()
