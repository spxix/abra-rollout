import subprocess, os, json, re, sys
from structure import Node, collie, codefile
from admit import (
    build,
    guard,
    HERE,
    DATA,
    require,
    write,
    read,
    freeze,
    sha,
    digest,
    encoded,
)
from collections import Counter


def state(value):
    if isinstance(value, Node):
        return dict(
            kind=type(value).__name__,
            values={k: state(v) for k, v in vars(value).items()},
        )
    if isinstance(value, (tuple, list)):
        return [state(x) for x in value]
    require(value is None or type(value) in (int, str))
    return value


def controls():
    rows = []
    cases = []
    skipped = 0
    for k, v in sorted(collie().items()):
        if k.startswith("english"):
            skipped += len(v)
            continue
        for i, x in enumerate(v):
            p = x["prompt"]
            gold = x["example"]
            rule = dict(constraint=state(x["constraint"]), targets=x["targets"])
            rows.append((k, i, p, gold, rule))
            words = gold.split()
            variants = [
                gold,
                "",
                " ".join(words[1:] + words[:1]),
                "bad.\n\nbad.\n\n" + gold + " bad.\n\nbad.",
                gold + " extra",
            ]
            cases.extend([json.dumps([rule, txt]) for txt in variants])
    write(DATA / "collie/constraints.py", codefile("collie", "collie/constraints.py"))
    checker = DATA / "staging/collie/validate.py"
    if not checker.exists():
        checker = guard.BASE / "benchmarks/collie/validate.py"
    cp = subprocess.run(
        [
            guard.ROOT / ".local/general-rollout/omni/py312/bin/python",
            "-I",
            "-B",
            checker,
        ],
        capture_output=True,
        input=("\n".join(cases) + "\n").encode(),
        timeout=360,
    )
    if cp.returncode:
        print("validator error", cp.stderr.splitlines()[-1].split(b":")[0][:24])
        raise RuntimeError("validator")
    results = [json.loads(line) for line in cp.stdout.splitlines()]
    require(len(results) == len(cases))
    report = Counter()
    data = []
    for i, (k, j, p, gold, rule) in enumerate(rows):
        trial = results[i * 5 : (i + 1) * 5]
        ok = trial[0]["score"] == 1
        report["gold"] += ok
        if not ok or trial[1]["score"]:
            continue
        report["empty_rejected"] += 1
        if not any(not v["score"] for v in trial[2:]):
            continue
        report["edit_rejected"] += 1
        report["multiple_violations"] += int(
            any(v["criteria"].count(False) > 1 for v in trial[2:])
        )
        data.append(
            [
                dict(
                    origin=[k, j],
                    prompt=p,
                    family=guard.normal(p),
                    reference=rule,
                    stratum=k.split("_")[-1],
                ),
                [gold],
            ]
        )
    print(len(rows), report, flush=True)
    write(DATA / "collie/gold.bin", encoded(data))
    freeze(
        HERE / "checks/collie.publisher.json",
        dict(
            eligible=len(rows),
            excluded_words=skipped,
            sha256=sha(encoded(data)),
            **report,
        ),
    )


def loader():
    data = DATA / "collie/gold.bin"
    require(digest(data) == read(HERE / "checks/collie.publisher.json")["sha256"])
    yield from read(data)


if __name__ == "__main__":
    os.umask(0o077)
    controls()
    build("collie", loader, "collie")
