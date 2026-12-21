"""Use the same verifier and wheels for gold, empty, and wrong submissions and later pilots."""

import os, sys, gzip
from functions import DATA, HERE, require, sha, read, freeze, encoded, cases
from admit import RAW
from probe import verify


def check(name):
    programs = []
    for row in cases(name):
        tests = row["reference"]
        wrong = "def " + tests["entry"] + "(*args,**kwargs):\n    return None\n"
        programs.append(
            dict(kind=name, test=tests["test"], programs=[row["oracle"], "", wrong])
        )
    require(programs)
    runner = DATA / "staging/_function_tests/runner.py"
    if not runner.exists():
        runner = (
            HERE.parents[1] / "general-rollout/benchmarks/_function_tests/runner.py"
        )
    files = {
        "runner.py": runner.read_bytes(),
        "input.gz": gzip.compress(encoded(programs), mtime=0),
    }
    if name == "kodcode":
        for p in sorted((RAW / "pytest").glob("*.whl")):
            files[p.name] = p.read_bytes()
    result = verify(name + "-tests", files, timeout=1500)
    flags = []
    for row, resp in zip(cases(name), result, strict=True):
        gold, nop, wrong = resp
        count = row["reference"]["count"]
        flags.append(
            gold == [count, 0] and nop[1] > 0 and wrong[1] > 0 and wrong[0] == count
        )
    print(name, len(flags), sum(flags), flush=True)
    freeze(
        HERE / "checks" / (name + ".publisher.json"),
        dict(
            valid=flags,
            actual=result,
            passed=sum(flags),
            panel=len(flags),
            files={k: sha(v) for k, v in files.items()},
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    for task in sys.argv[1:]:
        check(task)
