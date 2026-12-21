"""All screened Python problems. Verification files and execution tests are sealed per shard."""

import gzip, os, sys, json
from itertools import batched
from admit import HERE, RAW, digest, require, freeze, read, sha, encoded
from full_pool import CHECK, screened
from probe import verify
from benchmarks import deepcoder

BASE = HERE.parents[1] / "general-rollout/benchmarks/_function_tests"
RUNNER = BASE / "runner.py"


def controls(name, rows):
    programs = []
    for row in rows:
        ref = row["reference"]
        fn = ref["entry"]
        wrong = f"def {fn}(*args,**kwargs):\n    return None\n"
        programs.append(
            dict(kind=name, test=ref["test"], programs=[row["oracle"], "", wrong])
        )
    return gzip.compress(encoded(programs), mtime=0)


def suite(name, rows, key, lane=1):
    env = deepcoder.verification_env(None, "control", {})
    env["limits"] = dict(cpu=4, memory_mib=6144)
    files = {"runner.py": RUNNER.read_bytes(), "input.gz": controls(name, rows)}
    if name == "kodcode":
        for path in sorted((RAW / "pytest").glob("*.whl")):
            files[path.name] = path.read_bytes()
    src = read(BASE.parent / name / "source.json")["verifier_files"]
    require({k: sha(v) for k, v in files.items() if k != "input.gz"} == src)
    if name == "kodcode":
        files["verifier.py"] = files.pop("runner.py")
        files["runner.py"] = (HERE / "pytest_batch.py").read_bytes()
    sub = CHECK / "tests" / (key + ".json")
    if sub.exists():
        receipt = read(sub)
        require(receipt["inputs"] == {k: sha(v) for k, v in files.items()})
        return receipt["valid"]
    result = verify("all-" + key, files, timeout=3600, env=env, lane=lane)
    flags = []
    for row, resp in zip(rows, result, strict=True):
        gold, nop, wrong = resp
        count = row["reference"]["count"]
        flags.append(
            gold == [count, 0] and nop[1] > 0 and wrong[1] > 0 and wrong[0] == count
        )
    freeze(
        sub,
        dict(inputs={k: sha(v) for k, v in files.items()}, valid=flags, actual=result),
    )
    print(key, len(flags), sum(flags), flush=True)
    return flags


def sweep(name, worker=None, parts=1):
    if name == "kodcode":
        from functions import cases

        baseline = read(HERE / "checks/kodcode.publisher.json")
        require(suite(name, cases(name), "kod-reference") == baseline["valid"])
        require(
            read(CHECK / "tests/kod-reference.json")["actual"] == baseline["actual"]
        )
    valid = []
    for i, rows in enumerate(
        batched(screened(name), 1200 if name == "kodcode" else 500)
    ):
        if worker is not None and i % parts != worker:
            continue
        valid.extend(
            suite(name, rows, name + "-" + str(i), lane=1 if not worker else 4 + worker)
        )
    if worker is not None:
        return
    require(len(valid) == read(CHECK / (name + ".screen.json"))["passed"])
    freeze(
        CHECK / (name + ".publisher.json"),
        dict(
            screen=digest(CHECK / (name + ".screen.json")),
            valid=valid,
            passed=sum(valid),
            runner=digest(RUNNER),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    sweep(sys.argv[1], *map(int, sys.argv[2:]))


def helper_functions():
    flags = []
    for i, group in enumerate(batched(screened("kodcode_extra"), 1200)):
        flags.extend(suite("kodcode", group, "helpers-" + str(i), lane=0))
    require(len(flags) == read(CHECK / "kodcode_extra.screen.json")["passed"])
    freeze(
        CHECK / "kodcode_extra.publisher.json",
        dict(
            screen=digest(CHECK / "kodcode_extra.screen.json"),
            passed=sum(flags),
            valid=flags,
            runner=digest(RUNNER),
        ),
    )
