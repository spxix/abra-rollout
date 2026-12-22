"""Offline Task-28 pool rebuild. Use the locked splits, material gates and publisher tasks."""

import ast
import base64
from collections import Counter
import gzip
from itertools import batched
import json
import math
import os
from pathlib import Path, PurePosixPath
import sys
import tempfile

from admit import (
    DATA,
    guard,
    encoded,
    read,
    freeze,
    digest,
    sha,
    require,
    hf,
    filter_rows,
)
from filters import sensitive
from full_pool import CHECK, items, screened
from publish import private

CACHE = DATA / "rebuild"


def functions(name):
    from compatibility import records
    from functions import NONTEST

    kod = name == "kodcode"
    keys = (
        [
            "question_id",
            "version",
            "subset",
            "question",
            "solution",
            "test",
            "filter_reason",
        ]
        if kod
        else ["task_id", "complete_prompt", "canonical_solution", "test", "entry_point"]
    )
    for r in records(name, keys):
        if kod and (
            r["subset"] not in ("Algorithm", "Data_Structure")
            or str(r["version"]).lower().lstrip("v") not in ("1.0", "1")
            or r["filter_reason"]
        ):
            yield "outside_release"
            continue
        prompt = r["question" if kod else "complete_prompt"]
        test = r["test"]
        solution = r["solution" if kod else "canonical_solution"] or ""
        if not (prompt and test):
            yield "incomplete"
            continue
        text = "\n".join([prompt, test, solution])
        if sensitive(text) or NONTEST.search(text):
            yield "sensitive"
            continue
        try:
            suite = ast.parse(test)
        except (SyntaxError, ValueError):
            yield "invalid_suite"
            continue
        tests = [
            n
            for n in ast.walk(suite)
            if isinstance(n, ast.FunctionDef) and n.name.startswith("test")
        ]
        if kod:
            imports = [
                a.name
                for n in ast.walk(suite)
                if isinstance(n, ast.ImportFrom) and n.module == "solution"
                for a in n.names
                if a.name.isidentifier()
            ]
            if not imports:
                try:
                    imports = [
                        n.name
                        for n in ast.parse(solution).body
                        if isinstance(n, ast.FunctionDef)
                    ]
                except (SyntaxError, ValueError):
                    pass
            entry = next(iter(imports), "")
        else:
            entry = r["entry_point"]
        if not tests or not entry or not entry.isidentifier():
            yield "missing_function_or_test"
            continue
        ref = dict(test=test, entry=entry, count=len(tests), collected=True)
        if not kod:
            ref["scientific"] = True
        yield (
            dict(
                origin=r["question_id" if kod else "task_id"],
                prompt=prompt,
                family=prompt,
                stratum=r["subset"] if kod else "complete",
                reference=ref,
            ),
            [test, solution],
        )


def commands():
    from terminal_audit import source

    for files in source("openthoughts"):
        m = json.loads(
            next(b for n, b in files.items() if n.endswith("task_manifest.json"))
        )
        expected = files.get("tests/expected_output.txt")
        test = files.get("tests/test.sh", b"")
        if (
            not expected
            or m["target_output_file"] != "command_capture.txt"
            or b"cmp -s" not in test
        ):
            yield "missing_output_contract"
            continue
        q = files["instruction.md"].decode()
        seeds = {
            k.removeprefix("environment/seeds/"): v
            for k, v in files.items()
            if k.startswith("environment/seeds/")
        }
        if any(
            not k or PurePosixPath(k).is_absolute() or ".." in PurePosixPath(k).parts
            for k in seeds
        ):
            yield "invalid_seed"
            continue
        extra = [v.decode(errors="replace") for v in seeds.values()] + [
            expected.decode(errors="replace"),
            m["mutated_bash"],
            m["original_nl"],
        ]
        if sensitive("\n".join(extra)):
            yield "sensitive"
            continue
        yield (
            dict(
                origin=sha(encoded(m)),
                family=q,
                stratum="shell",
                prompt=q,
                seeds={k: base64.b64encode(v).decode() for k, v in seeds.items()},
                reference=dict(output=base64.b64encode(expected).decode()),
            ),
            extra,
        )


def geometry():
    from figures import base, fingerprint, originals

    block = base()
    hashes = {h for group in block.values() for h, _ in group}
    bits = [b for group in block.values() for _, b in group if b is not None]
    for n, r, raw in originals("geometry"):
        h, b = fingerprint(raw)
        if h in hashes or any((b ^ v).bit_count() <= 24 for v in bits):
            yield "protected_image"
            continue
        value = r["precise_value"][ord(r["answer"]) - 65]
        if isinstance(value, str):
            ref = dict(operation="text", value=value)
        else:
            require(math.isfinite(value))
            ref = dict(operation="numeric", value=value)
        yield (
            dict(
                origin=n,
                prompt=r["problem_text"],
                family=h,
                stratum="diagram",
                image=base64.b64encode(raw).decode(),
                image_sha256=h,
                reference=ref,
            ),
            [json.dumps(r["logic"]), json.dumps(r["choices"]), r["detailed_solution"]],
        )


def raw(name):
    if name in ("bigcode", "kodcode"):
        yield from functions(name)
    elif name == "openthoughts":
        yield from commands()
    elif name == "geometry":
        yield from geometry()
    elif name == "phys":
        import physics_extra

        yield from physics_extra.additional(full=True)
    elif name == "mechanics":
        for i, line in enumerate(next(hf(name)).open("rb")):
            x = json.loads(line)
            n = len(x["formula_ids"])
            if n not in (2, 3):
                yield "outside_2_3"
                continue
            unit = x["variables"][x["unknown_var"]]["unit"]
            answer = float(x["execution_result"])
            require(isinstance(unit, str) and math.isfinite(answer))
            yield (
                dict(
                    origin=str(i),
                    prompt=x["word_problem"],
                    family=x["word_problem"],
                    stratum=f"{n}-formula",
                    reference=dict(answer=answer, unit=unit),
                ),
                [x["code"], x["signature"]],
            )
    elif name == "scienceworld":
        from world import initial_rows, missing_initial_states

        yield from initial_rows(missing_initial_states(CACHE / "world.json"))
    elif name == "collie":
        from collie import collie, state

        for k, v in sorted(collie().items()):
            if k.startswith("english"):
                continue
            for i, x in enumerate(v):
                p = x["prompt"]
                ref = dict(constraint=state(x["constraint"]), targets=x["targets"])
                yield (
                    dict(
                        origin=[k, i],
                        prompt=p,
                        family=p,
                        stratum=k.split("_")[-1],
                        reference=ref,
                    ),
                    [x["example"]],
                )
    elif name == "mathconstruct":
        from construct_parameters import LANES, STORE

        # Reuse released answer material for the contamination scan when present.
        # No per-instance checker or reference solution is needed to form a task.
        gold = {}
        previous = sys.get_int_max_str_digits()
        sys.set_int_max_str_digits(0)
        try:
            for part in [*range(len(LANES)), "parser"]:
                path = STORE / f"parameters-{part}.json"
                require(
                    digest(path) == read(CHECK / f"parameters/{part}.json")["sha256"]
                )
                for r in read(path):
                    gold[r["stamp"]] = json.dumps(r["gold"])
        finally:
            sys.set_int_max_str_digits(previous)
        for x in published_parameters():
            stamp = x["stamp"]
            require(stamp == sha(x["prompt"].encode()))
            origin = x["entry"] if x["prompt"] == x["parent"] else [x["entry"], stamp]
            ref = {
                k: x[k]
                for k in ("entry", "scipy", "parameters", "stamp", "form", "parser")
                if k in x
            }
            extra = [x["parent"], json.dumps(x["parameters"])]
            if stamp in gold:
                extra.append(gold.pop(stamp))
            yield (
                dict(
                    origin=origin,
                    family=x["parent"],
                    prompt=x["prompt"],
                    stratum="json_" + x["form"],
                    reference=ref,
                ),
                extra,
            )
        require(not gold)
    elif name == "sand_math":
        from admit import sand

        yield from sand(full=True)
    elif name in ("hotpot", "finqa"):
        import retrieval

        yield from getattr(retrieval, name)(full=True)
    elif name == "orbit":
        import evidence

        yield from evidence.web(full=True)
    else:
        yield from items(name)


def scan(name):
    if name == "kodcode":
        kod_origins()
    if name in ("lego", "nemotron"):
        from terminals import supplement

        supplement(name, CACHE)
        return
    match = guard.mapped(exact=True)
    path = CACHE / (name + ".rows.gz")
    private(path)
    counts = Counter()
    seen = set()

    def remaining():
        # Reuse the full safety and contamination scan for unchanged large payloads.
        if name in ("hotpot", "orbit"):
            for key in ["hotpot", "hotpot_literal"] if name == "hotpot" else [name]:
                for x in screened(key):
                    seen.add(x["id"])
        for item in raw(name):
            counts["raw"] += 1
            if (
                not isinstance(item, str)
                and name + "-" + sha(encoded([name, item[0]["origin"]]))[:24] in seen
            ):
                counts["reused"] += 1
                continue
            yield item

    with (
        tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as tmp,
        gzip.GzipFile(
            filename="", fileobj=tmp, mode="wb", mtime=0, compresslevel=2
        ) as stream,
    ):
        for batch in batched(remaining(), 8 if name == "orbit" else 96):
            rows, stat = filter_rows(
                name, batch, matcher=match, defer_dedup=True, allow_empty=True
            )
            counts.update(stat["excluded"])
            for row in rows:
                stream.write(
                    json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
                    + b"\n"
                )
                counts["passed"] += 1
    if path.exists():
        require(digest(Path(tmp.name)) == digest(path))
        Path(tmp.name).unlink()
    else:
        os.replace(tmp.name, path)
    require(counts["raw"] == sum(v for k, v in counts.items() if k != "raw"))
    freeze(CACHE / (name + ".summary.json"), dict(counts=counts, rows=digest(path)))
    print(name, dict(counts), flush=True)


# This is the last complete, immutable 25-source release, including the pilot cases.
BASE = "bfca74ed229c0e39253f7dba5e251fd3ef1473fd"
REUSE = {"appworld", "office_rl", "swe_gym", "smith", "feature", "multi_if", "sequor"}


def candidates(name, meta):
    if name in REUSE:
        for key in [name, "swe_gym_extra"] if name == "swe_gym" else [name]:
            meta.setdefault("screens", {})[key] = digest(CHECK / (key + ".screen.json"))
            if name != "appworld":
                yield from screened(key)
        return
    if name == "hotpot":
        yield from screened(name)
        yield from screened("hotpot_literal")
    elif name in ("orbit", "scienceworld"):
        yield from screened(name)
    path = CACHE / (name + ".rows.gz")
    proof = read(CACHE / (name + ".summary.json"))
    require(digest(path) == proof["rows"])
    if "fixtures" in proof:
        require(digest(CACHE / (name + ".fixtures.bin")) == proof["fixtures"])
    meta["scan"] = proof
    blocked = kod_origins() if name == "kodcode" else set()
    if name == "kodcode":
        meta["original_instructions"] = digest(CACHE / "kodcode.origins.json")
    with gzip.open(path, "rb") as f:
        for row in map(json.loads, f):
            if row["id"] in blocked:
                meta["excluded_origin"] = meta.get("excluded_origin", 0) + 1
            else:
                yield row


def identity(name, x):
    # Keep numbers, case, symbols, turn order and all task-specific inputs.
    q = x["prompt"].strip()
    if name == "scienceworld":
        return sha(encoded([x["case"]["name"], x["case"]["variant"]]))
    if name == "hotpot":
        context = sorted(
            {(t, i, x["pages"][t][i]) for t, i in x["reference"]["support"]}
        )
    elif "pages" in x:
        context = sorted(x["pages"].items())
    elif name in ("smith", "feature", "swe_gym"):
        context = [x["reference"]["repo"], x["reference"]["base_commit"]]
    elif name in ("office_rl", "appworld"):
        context = x["id"]
    elif name == "phys":
        context = (
            [x["image_sha256"]]
            if "image_sha256" in x
            else [h for b, h in x.get("pictures", [])]
        )
    elif name == "openthoughts":
        context = sorted(x["seeds"].items())
    else:
        context = x.get("image_sha256") or x.get("turns") or x.get("input_sha")
    return sha(encoded([q, context]))


def stage(name, old):
    from core import pool
    from core.files import write
    from admit import pack
    from available import parent
    import hashlib

    path = pool.DATA / "processed/records" / (name + ".bin")
    private(path)
    folder = pool.DATA / "pools" / name
    index = bytearray((folder / (old["sha256"] + ".idx")).read_bytes())
    h = hashlib.sha256()
    ids = set()
    tasks = set()
    parents = set()
    meta = dict(prefix=old["sha256"], prefix_count=old["count"])
    for line in pool.records(name, old):
        x = json.loads(line)
        ids.add(x["id"])
        tasks.add(identity(name, x))
        parents.add(parent(name, x))
        h.update(line)
    require(len(ids) == len(tasks) == old["count"] and h.hexdigest() == old["sha256"])
    size = old["bytes"]
    duplicates = 0
    with tempfile.TemporaryFile(dir=CACHE) as extra:
        for x in candidates(name, meta):
            if x["id"] in ids:
                continue
            key = identity(name, x)
            if key in tasks:
                duplicates += 1
                continue
            ids.add(x["id"])
            tasks.add(key)
            parents.add(parent(name, x))
            line = pack([x])[0]
            index.extend(
                pool.ENTRY.pack(
                    size,
                    len(line),
                    hashlib.sha256(line).digest(),
                    hashlib.sha256(x["id"].encode()).digest(),
                )
            )
            extra.write(line)
            h.update(line)
            size += len(line)
        view = dict(
            sha256=h.hexdigest(), index_sha256=sha(index), count=len(ids), bytes=size
        )
        # Never replace earlier material or its views. A rerun checks the same suffix.
        if size != old["bytes"]:
            if path.stat().st_size == old["bytes"]:
                storage = (
                    read(CHECK / "scienceworld.json")["storage_sha256"]
                    if name == "scienceworld"
                    else old["sha256"]
                )
                require(digest(path) == storage)
                extra.seek(0)
                import shutil

                with path.open("ab") as out:
                    shutil.copyfileobj(extra, out)
                    out.flush()
                    os.fsync(out.fileno())
            require(path.stat().st_size == size)
            if name == "scienceworld":
                meta["storage_sha256"] = digest(path)
            else:
                require(digest(path) == view["sha256"])
            idx = folder / (view["sha256"] + ".idx")
            private(idx)
            write(idx, index)
            require(sum(1 for _ in pool.records(name, view)) == len(ids))
    meta.update(
        duplicate_inputs=duplicates,
        accepted=len(ids),
        independent=len(parents),
        variants=len(ids) - len(parents),
        sha256=view["sha256"],
        index_sha256=view["index_sha256"],
        bytes=size,
    )
    print(name, len(parents), len(ids), duplicates, flush=True)
    return meta


def previous_check(name):
    import subprocess

    path = (CHECK / (name + ".json")).relative_to(guard.ROOT)
    return json.loads(
        subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=guard.ROOT)
    )


def publish():
    from readback import historical
    from core import assets
    from core.files import write
    from qualify import ORDER
    from copy import deepcopy

    baseline = historical(BASE)
    cat = deepcopy(baseline)
    coverage = {}
    previous = previous_check("inventory")["by_dataset"]
    require(set(ORDER) == set(previous) and len(ORDER) == 25)
    sources = {}
    for name in ORDER:
        old = baseline["pools"][name]
        meta = stage(name, old)
        coverage[name] = meta
        path = guard.BASE / "benchmarks" / name / "source.json"
        source = read(path)
        if (
            meta["accepted"] == old["count"]
            and meta["independent"] == previous[name]["independent"]
        ):
            require(digest(path) == old["source_sha256"])
            continue
        source["audit_sha256"] = cat["sources"][name] = sha(encoded(meta))
        if name in ("lego", "nemotron"):
            source["supplement_sha256"] = meta["scan"]["fixtures"]
        view = cat["pools"][name]
        view.update({k: meta[k] for k in ("sha256", "index_sha256", "bytes")})
        view.update(
            count=meta["accepted"],
            audit_sha256=source["audit_sha256"],
            source_sha256=sha(encoded(source)),
        )
        require(digest(path) in (old["source_sha256"], view["source_sha256"]))
        sources[path] = source
    require(read(assets.CATALOG) in (baseline, cat))
    for path, source in sources.items():
        write(path, encoded(source), replace=True)
    write(CHECK / "coverage.json", encoded(coverage), replace=True)
    write(assets.CATALOG, encoded(cat), replace=True)
    report = read(CHECK / "catalog.json")
    total = sum(m["accepted"] for m in coverage.values())
    independent = sum(m["independent"] for m in coverage.values())
    report.update(
        total=total,
        available=independent,
        independent=independent,
        with_variants=total,
        eligible={n: cat["sources"][n] for n in sorted(ORDER)},
        sha256=digest(assets.CATALOG),
    )
    write(CHECK / "catalog.json", encoded(report), replace=True)
    print("published", independent, total, flush=True)


def kod_origins():
    """Check each publisher instruction separately, without inheriting another task's flags."""
    from compatibility import records

    path = CACHE / "kodcode.origins.json"
    private(path)
    if path.exists():
        return set(read(path))
    match = guard.mapped(exact=True)

    def original():
        for r in records("kodcode", ["question_id", "metadata", "version", "subset"]):
            if r["subset"] not in ("Algorithm", "Data_Structure") or str(
                r["version"]
            ).lower().lstrip("v") not in ("1.0", "1"):
                continue
            text = r["metadata"]["original_instruction"]
            if text.strip():
                yield (
                    "kodcode-" + sha(encoded(["kodcode", r["question_id"]]))[:24],
                    text,
                )

    blocked = set()
    for part in batched(original(), 128):
        for (k, text), bits in zip(
            part, match([(text, []) for k, text in part]), strict=True
        ):
            if any(bits) or sensitive(text) or guard.CODE.search(text):
                blocked.add(k)
    freeze(path, sorted(blocked))
    return blocked


def published_parameters():
    """Materialize publisher parameter sets. No solver, checker or alternate-answer search."""
    from construct_parameters import target
    from construct_scope import parser_bundle
    from benchmarks.mathconstruct import parameters as params
    import signal, zipfile, io, contextlib, random
    from unittest.mock import patch

    path = CACHE / "mathconstruct.release.json"
    private(path)
    if path.exists():
        return read(path)
    files = read(guard.BASE / "benchmarks/mathconstruct/source.json")[
        "parameters_files"
    ]
    entries = target()
    parsers, extra = parser_bundle()
    require(len(entries) == 119 and sha(extra) == files["parser.zip"])
    require(digest(DATA / "checks.zip") == files["checks.zip"])
    require(digest(Path(params.__file__)) == files["runner.py"])

    def bind(cls, case):
        prompt = str(case)
        obj = {k: getattr(case, k) for k in case.config.parameters}
        row = dict(
            parameters=json.loads(params.encode(obj)),
            prompt=prompt,
            stamp=sha(prompt.encode()),
            form=params.kind(case.config.original_solution),
        )
        return row

    with (
        tempfile.TemporaryDirectory(dir=CACHE) as d,
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        for src in [DATA / "checks.zip", io.BytesIO(extra)]:
            with zipfile.ZipFile(src) as z:
                for f in z.infolist():
                    require(
                        not f.filename.startswith("/")
                        and ".." not in f.filename.split("/")
                    )
                z.extractall(d)
        sys.path.insert(0, d)
        current = signal.signal(signal.SIGALRM, params.timeout)
        try:
            random.seed(20261221)
            with patch.object(params, "calibrate", bind):
                panel = params.panel(entries)
        finally:
            signal.signal(signal.SIGALRM, current)
            sys.path.remove(d)
    rows = json.loads(gzip.decompress(base64.b64decode(panel["packed"])))
    for r in rows:
        if r["entry"][0] in parsers:
            r["parser"] = True
    require(
        len(rows) == panel["counts"]["original_seen"] + panel["counts"]["variant_seen"]
    )
    require(len({tuple(r["entry"]) for r in rows}) == len(entries))
    freeze(path, rows)
    return rows


if __name__ == "__main__":
    os.umask(0o077)
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if sys.argv[1:] == ["publish"]:
        publish()
    else:
        from qualify import ORDER

        for name in sys.argv[1:] or ORDER:
            require(name in ORDER)
            if name not in REUSE:
                scan(name)
