"""Re-read locked releases in full and check availability of the original execution contracts."""

import collections
import os
from admit import HERE, read, freeze, require, digest, encoded, sha, SOURCE, RAW
import compatibility as source
from terminal_audit import audit
import overlap
import checkers
import structure

DIR = HERE / "checks/full/recheck"


def review():
    source.OUT = DIR
    steps = {
        "instructions": source.instructions,
        "financial_origin": source.finance,
        "financial_second_release": overlap.tatqa,
        "office_native": source.spreadsheets,
        "office_documents": source.office,
        "software": source.swe,
        "terminal": source.terminals,
        "termigen": lambda: audit("termigen"),
        "endless": lambda: audit("endless", DIR),
        "openthoughts": lambda: audit("openthoughts", DIR),
        "appworld": structure.appworld,
        "mathematics": structure.construction,
        "science": source.science,
        "contests": checkers.scan,
    }
    for label, task in steps.items():
        try:
            task()
            print("ok", label, flush=True)
        except Exception as err:
            print("unresolved", label, type(err).__name__, flush=True)
    for f in sorted(DIR.glob("*.json")):
        if f.name == "contests.json":
            continue
        if f.name.endswith(".harbor.json"):
            initial = read(HERE / "checks" / f.name)
            require(initial["input"] == read(f)["input"])
            require(initial["counts"].items() <= read(f)["counts"].items())
            continue
        previous = HERE / "checks/compatibility" / f.name
        require(read(previous)["checks"] == read(f)["checks"])
    manifest = sorted((SOURCE / "contests").glob("part-*.json"))
    require(len(manifest) == 39)
    count = collections.Counter()
    for f in manifest:
        record = read(f)
        folder = RAW / "contests" / record["revision"] / f.stem
        for k, h in record["ranges"].items():
            require(digest(folder / k) == h)
            count["verified_ranges"] += 1
        for k in ("rows", "enough", "hq"):
            count[k] += record[k]
    freeze(
        DIR / "contests.json",
        dict(
            checks=dict(count),
            checkers=digest(HERE / "checks/contests.checkers.json"),
            shards=len(manifest),
            release=sha(encoded([digest(p) for p in manifest])),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    review()
