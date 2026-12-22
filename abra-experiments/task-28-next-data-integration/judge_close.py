"""Aggregate verdict metadata. A three-attempt failure is never admitted or resampled."""

import os, sys, collections
from admit import digest, read, freeze, require
from full_pool import CHECK
from gateway import PRIVATE, JUDGE


def summarize(name):
    path = CHECK / (name + ".publisher.json")
    partial = list(CHECK.glob(name + ".partial-*.json"))
    if partial:
        (source,) = partial
        data = read(source)
    else:
        data = read(path)
    results = data["results"]
    require(len(results) == data["panel"]["passed" if name == "orbit" else "accepted"])
    seen = set()
    counts = collections.Counter()
    finishes = collections.Counter()

    def check(x):
        uid = x["identity"]
        require(uid not in seen)
        seen.add(uid)
        if x.get("reused"):
            counts["reused"] += 1
        else:
            base = PRIVATE / ("full-" + name) / ("publisher-" + uid)
            calls = []
            for p in base.glob("*.json"):
                r = read(p)
                if "transport" in r:
                    counts["transport"] += 1
                    continue
                require(r["model"] == JUDGE["model"])
                calls.append(r["finish"])
                finishes[r["finish"]] += 1
            require(calls)
            if "error" in x:
                require(
                    x["error"] == "JudgeExhausted"
                    and len(calls) == 3
                    and not x["passed"]
                )
                counts["attempts_exhausted"] += 1
        counts["accepted" if x["passed"] else "quarantine"] += 1

    for x in results:
        check(x)
    if name == "phys":
        for x in read(CHECK / "phys.extra.json")["results"]:
            check(x)
    if partial:
        data["quarantined_from"] = digest(source)
        freeze(path, data)
    freeze(
        CHECK / (name + ".verdicts.json"),
        dict(
            summary=counts, finishes=finishes, publisher=digest(path), total=len(seen)
        ),
    )
    if partial:
        # Only retire the staging copy after both final records have been frozen.
        require(read(path) == data and digest(source) == data["quarantined_from"])
        source.unlink()
    print(name, len(seen), counts, finishes, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    summarize(sys.argv[1])
