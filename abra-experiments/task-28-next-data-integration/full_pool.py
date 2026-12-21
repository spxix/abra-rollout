"""Stream all candidates through the original exclusions. Preserve legacy material offsets."""

from collections import Counter
from itertools import batched
import gzip
import json
import os
import sys
import tempfile
from admit import (
    HERE,
    DATA,
    filter_rows,
    digest,
    require,
    read,
    freeze,
    guard,
)

CHECK = HERE / "checks/full"
STORE = DATA / "full"


def items(name):
    if name in ("lego", "nemotron"):
        import terminals

        yield from terminals.candidates(name)
    elif name == "sheetcopilot":
        import sheets

        yield from sheets.candidates()
    elif name.removesuffix("_extra") in ("bigcode", "kodcode"):
        from functions import candidates

        for row in candidates(name):
            yield row, [row["oracle"], row["reference"]["test"]]
    elif name in ("smith", "swe_gym", "feature", "swe_gym_extra"):
        from candidates import software

        yield from software(
            name.removesuffix("_extra"), supplemental=name == "swe_gym_extra"
        )
    elif name in ("multi_if", "sequor"):
        from candidates import dialogs

        yield from dialogs(name)
    elif name in ("office_rl", "contests"):
        import candidates

        yield from (
            candidates.office() if name == "office_rl" else candidates.contests()
        )
    elif name == "mathconstruct_parameters":
        from construct_parameters import loader

        yield from loader()
    elif name == "mathconstruct_objects":
        from construction import loader

        yield from loader()
    elif name == "hotpot_literal":
        from retrieval import hotpot

        yield from hotpot(literal=True)
    elif name in ("finqa", "hotpot", "tatqa"):
        import retrieval

        yield from getattr(retrieval, name)()
    elif name == "sand_math":
        from admit import sand

        yield from sand()
    elif name in ("scienceworld", "mechanics", "mathconstruct", "openthoughts"):
        module = {
            "scienceworld": "world",
            "mechanics": "mechanics",
            "mathconstruct": "construction",
            "openthoughts": "commands",
        }[name]
        yield from __import__(module).loader()
    elif name == "collie":
        from collie import loader

        yield from loader()
    elif name == "geometry":
        from geometry import loader

        yield from loader()
    elif name == "orbit":
        from evidence import web

        yield from web()
    elif name == "appworld":
        panel = STORE / "appworld.json"
        require(digest(panel) == read(CHECK / "appworld.scope.json")["panel_sha256"])
        for row in read(panel):
            yield row, row.pop("extra")
    else:
        raise ValueError("unknown stream")


def path(name):
    return STORE / (name + ".screen.gz")


def screening(name):
    match = guard.mapped()
    counts = Counter()
    exclusions = Counter()
    dest = path(name)
    seen = set()
    with tempfile.NamedTemporaryFile(dir=STORE, delete=False) as tmp:
        with gzip.GzipFile(
            fileobj=tmp, filename="", mode="wb", mtime=0, compresslevel=2
        ) as stream:
            for group in batched(
                items(name), 8 if name in ("orbit", "nemotron", "sheetcopilot") else 128
            ):
                rows, stat = filter_rows(
                    name.removesuffix("_extra")
                    .removesuffix("_literal")
                    .removesuffix("_objects")
                    .removesuffix("_parameters"),
                    group,
                    matcher=match,
                    defer_dedup=True,
                    allow_empty=True,
                )
                counts["raw"] += stat["raw"]
                exclusions.update(stat["excluded"])
                for r in rows:
                    require(r["id"] not in seen)
                    seen.add(r["id"])
                    stream.write(
                        json.dumps(
                            r, ensure_ascii=False, separators=(",", ":")
                        ).encode()
                        + b"\n"
                    )
                if counts["raw"] % 8192 == 0:
                    print(name, counts["raw"], len(seen), flush=True)
    if dest.exists():
        require(digest(dest) == digest(__import__("pathlib").Path(tmp.name)))
        os.unlink(tmp.name)
    else:
        os.replace(tmp.name, dest)
    require(counts["raw"] == sum(exclusions.values()) + len(seen))
    freeze(
        CHECK / (name + ".screen.json"),
        dict(
            total=counts["raw"],
            passed=len(seen),
            excluded=dict(exclusions),
            sha256=digest(dest),
            matches=digest(HERE / "checks/matching.json"),
        ),
    )
    print(name, counts["raw"], len(seen), exclusions, flush=True)


def screened(name):
    require(digest(path(name)) == read(CHECK / (name + ".screen.json"))["sha256"])
    with gzip.open(path(name), "rb") as file:
        for line in file:
            yield json.loads(line)


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        screening(name)
