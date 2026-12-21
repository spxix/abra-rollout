"""SheetCopilot release, including all v2 references and the publisher's full Ubuntu scorer."""

import os, io, json, zipfile, collections, base64, sys, gzip
from pathlib import Path
from replacements import ZIP, SHEET
from admit import (
    HERE,
    RAW,
    DATA,
    SOURCE,
    read,
    digest,
    sha,
    require,
    encoded,
    write,
    freeze,
    guard,
)
from filters import sensitive


def contents():
    require(
        digest(ZIP)
        == read(SOURCE / "sheetcopilot/data.json")["files"][ZIP.name]["sha256"]
    )
    return zipfile.ZipFile(ZIP)


def engine(z):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as dst:
        for p in z.namelist():
            if p.endswith(".py") and (
                "/agent/ubuntu_eval/" in p or p.endswith("/agent/evaluation_ubuntu.py")
            ):
                dst.writestr(
                    zipfile.ZipInfo(p.split("/agent/")[1]),
                    z.read(p),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
    return raw.getvalue()


def candidates():
    import openpyxl, yaml

    with contents() as z:
        prefix = z.namelist()[0].split("/")[0] + "/dataset/"
        db = openpyxl.load_workbook(
            io.BytesIO(z.read(prefix + "dataset.xlsx")), read_only=True
        )
        records = list(db.active.values)
        require(len(records) == 222)
        total = 0
        seeds = {}
        for i, values in enumerate(records[1:]):
            r = dict(zip(records[0], values))
            name = r["Sheet Name"]
            folder = name + "/" + str(r["No."]) + "_" + name
            src = prefix + "task_sheets/" + name + ".xlsx"
            seed = z.read(src)
            if name not in seeds:
                with zipfile.ZipFile(io.BytesIO(seed)) as inner:
                    import xml.etree.ElementTree as et

                    seeds[name] = (
                        " ".join(
                            et.fromstring(inner.read("xl/sharedStrings.xml")).itertext()
                        )
                        if "xl/sharedStrings.xml" in inner.namelist()
                        else ""
                    )
            refs = {}
            categories = set()
            for leaf in sorted(z.namelist()):
                if (
                    not leaf.startswith(
                        prefix + "task_sheet_answers_v2/" + folder + "/"
                    )
                    or not leaf.endswith(".xlsx")
                    or "$" in leaf
                ):
                    continue
                board = leaf[:-5] + "_check.yaml"
                refs[leaf] = sha(z.read(leaf))
                refs[board] = sha(z.read(board))
                for config in yaml.safe_load(z.read(board))["check_board"].values():
                    if not isinstance(config, dict):
                        continue
                    for k in ("charts", "pivot_tables"):
                        if any((config.get(k) or {}).values()):
                            categories.add(k)
                total += 1
            require(refs)
            q = "\n\n".join(
                str(x).strip() for x in [r["Context"], r["Instructions"]] if x
            )
            if not r["Instructions"] or sensitive(q):
                yield "incomplete_or_sensitive"
                continue
            rel = sha(("dataset/task_sheet_answers_v2/" + folder).encode())
            group = (
                "pivot"
                if any("pivot" in x for x in categories)
                else "chart"
                if any("chart" in x for x in categories)
                else "cells"
            )
            family = (
                "seed-" + str(r["Seed task"])
                if r["Seed task"] is not None
                else "task-" + rel
            )
            yield (
                dict(
                    prompt=q,
                    origin=folder,
                    source_id=rel,
                    family="sheetcopilot-" + family,
                    stratum=group,
                    input_sha=sha(seed),
                    source=src,
                    reference=dict(folder=folder, files=refs),
                ),
                [seeds[name]],
            )
        require(len(seeds) == 28 and total == 390)
        freeze(
            HERE / "checks/sheetcopilot.inventory.json",
            dict(
                tasks=len(records) - 1,
                reference_pairs=total,
                workbooks=len(seeds),
                engine=sha(engine(z)),
            ),
        )


if __name__ == "__main__":
    from full_pool import screening

    os.umask(0o077)
    screening("sheetcopilot")


def controls():
    from probe import verify
    from benchmarks import deepcoder
    from backends.fc import api

    loader = HERE / "runtime/sheetcopilot/runner.py"
    if not loader.exists():
        loader = HERE.parents[1] / "general-rollout/benchmarks/sheetcopilot/runner.py"
    chosen = {}
    for row in map(json.loads, (DATA / "prepared/sheetcopilot/rows.bin").open("rb")):
        chosen.setdefault(row["stratum"], row)
    require(len(chosen) == 3)
    samples = []
    with contents() as z:
        data = {"runner.py": loader.read_bytes(), "engine.zip": engine(z)}
        write(RAW / "sheetcopilot/engine.zip", data["engine.zip"])
        hashes = {k: sha(v) for k, v in data.items()}
        for r in chosen.values():
            ref = r["reference"]
            require(all(sha(z.read(k)) == v for k, v in ref["files"].items()))
            samples.append(
                dict(
                    folder=ref["folder"],
                    files={
                        Path(k).name: base64.b64encode(z.read(k)).decode()
                        for k in ref["files"]
                    },
                    seed=base64.b64encode(z.read(r["source"])).decode(),
                    responses=[{"refined response": []}],
                    control=True,
                )
            )
    data["cases.gz"] = gzip.compress(encoded(samples), mtime=0)
    env = deepcoder.verification_env(None, "control", {})
    im = read(HERE / "checks/images/ubuntu.bound.json")["image"]
    env.update(image=api.REGISTRY + "/" + im["repo"] + "@" + im["digest"], cwd="/app")
    key = "calc-" + sha(encoded({k: sha(v) for k, v in data.items()}))[:10]
    results = verify(key, data, env=env, lane=10, timeout=900)
    print(list(chosen), results, flush=True)
    require(
        isinstance(results, list)
        and len(results) == 3
        and all(r["gold"]["score"] == 1 and r["empty"]["score"] == 0 for r in results)
    )
    freeze(
        HERE / "checks/sheetcopilot.controls.json",
        dict(
            sha256=read(HERE / "checks/sheetcopilot.json")["sha256"],
            image=im,
            files=hashes,
            controls=dict(zip(chosen, results)),
            probe=key,
        ),
    )
