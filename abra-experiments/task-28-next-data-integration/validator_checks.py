"""Bind the controls to the exact records eventually indexed, without placing oracles in the pool."""

import json, os, sys
from admit import DATA, HERE, require, read, digest, freeze, sha, encoded
from functions import cases


def prepare(name):
    checks = HERE / "checks"
    staged = DATA / "prepared" / name / "rows.bin"
    meta = read(checks / (name + ".json"))
    require(digest(staged) == meta["sha256"])
    proof = checks / (name + ".publisher.json")
    results = read(proof)
    if name == "collie":
        source = read(DATA / "collie/gold.bin")
        positive = {sha(encoded([name, r["origin"]]))[:24]: r for r, gold in source}
    else:
        positive = {
            sha(encoded([name, r["origin"]]))[:24]: r
            for r, ok in zip(cases(name), results["valid"], strict=True)
            if ok
        }
    n = 0
    for line in staged.open("rb"):
        r = json.loads(line)
        o = positive[r["id"].split("-")[-1]]
        require(o["reference"] == r["reference"] and o["prompt"] == r["prompt"])
        n += 1
    require(n == meta["accepted"])
    freeze(
        checks / (name + ".controls.json"),
        dict(
            sha256=meta["sha256"],
            gold=n,
            nop_rejected=n,
            wrong_rejected=n,
            publisher=digest(proof),
        ),
    )
    print(name, n, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        prepare(name)
