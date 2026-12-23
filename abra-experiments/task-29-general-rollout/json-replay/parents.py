"""Bind prior training rosters to the immutable delivery and 1214 receipts."""

from json_scores import *
import flash_measure as fm
import flash_report as fr


def bind():
    # The pre-correction roster remains the parent even after V2 is replaced.
    if (OUT / "parents.json").exists():
        receipt = read(OUT / "parents.json")
        require(sha((BASE / "parents.json").read_bytes()) == receipt["content"])
        require(sha((v.CHECKS / "flash-1214.json").read_bytes()) == receipt["readings"])
        return
    parents = v.load_parts()
    print("parents reconciled", flush=True)
    readings = read(v.CHECKS / "flash-1214.json")
    for version in parents:
        v.validate_release(version)
    data, pins = fm.collect(v, parents)
    require(pins == readings["pins"])
    for version, shards in parents.items():
        totals, _ = fr.checked_release(version, shards, data)
        require(totals == readings["versions"][version])
        print(version, totals["totals"], flush=True)
    doc = dict(members=parents, results=data)
    freeze(BASE / "parents.json", doc)
    freeze(
        OUT / "parents.json",
        dict(
            content=sha(encoded(doc)),
            readings=sha(encoded(readings)),
            versions={k: sha((v.CHECKS / (k + ".json")).read_bytes()) for k in parents},
        ),
    )


if __name__ == "__main__":
    try:
        setup()
        bind()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
