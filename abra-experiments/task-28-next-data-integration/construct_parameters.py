"""Publisher main/ablation and explicit length-study settings. No teacher requests."""

import os, sys, json, re, base64, gzip, collections
from admit import HERE, DATA, guard, require, sha, digest, read, freeze, encoded
from full_pool import CHECK, STORE, screened
from construct_scope import bundle, libraries
from probe import verify

LANES = (0, 1, 3, 5, 6, 8, 9)


def target():
    return [
        (k, s) for k, s in bundle() if re.search(r"(?:19|20)\d\d", k[0].split(".")[-1])
    ]


def run(part):
    all_entries = target()
    require(len(all_entries) == 119)
    supplement = (STORE / "construct-supplement.zip").read_bytes()
    if part == "parser":
        from construct_scope import parser_bundle

        names, supplement = parser_bundle()
        entries = [x for x in all_entries if x[0][0] in names]
        require(len(entries) == 4)
        scientific = False
    else:
        scientific = part == len(LANES) - 1
        entries = [x for x in all_entries if x[1] == scientific]
        if not scientific:
            entries = entries[part :: len(LANES) - 1]
    files = {
        "input.json": encoded(dict(entries=entries)),
        "runner.py": (
            HERE.parents[1] / "general-rollout/benchmarks/mathconstruct/parameters.py"
        ).read_bytes(),
        "checks.zip": (DATA / "checks.zip").read_bytes(),
        "extra.zip": supplement,
    }
    if scientific:
        files["scipy.tar.xz"] = libraries()
    result = verify(
        "construct-parameters-" + str(part),
        files,
        timeout=5400,
        lane=9 if part == "parser" else LANES[part],
    )
    print(
        "parameters",
        part,
        len(entries),
        result.get("counts"),
        result.get("error"),
        flush=True,
    )
    require("packed" in result)
    data = STORE / f"parameters-{part}.json"
    freeze(data, json.loads(gzip.decompress(base64.b64decode(result["packed"]))))
    freeze(
        CHECK / f"parameters/{part}.json",
        dict(
            entries=len(entries),
            counts=result["counts"],
            sha256=digest(data),
            files={k: sha(v) for k, v in files.items()},
        ),
    )


def loader():
    existing = {
        tuple(x["reference"]["entry"]) for x in screened("mathconstruct_objects")
    }
    entries = set()
    cases = set()
    counts = collections.Counter()
    proofs = {}
    assets = {}
    scope = read(CHECK / "mathconstruct.scope.json")
    match = guard.mapped()
    parent_flags = {}
    recovered = {}
    for part in [*range(len(LANES)), "parser"]:
        rec = CHECK / f"parameters/{part}.json"
        meta = read(rec)
        data = STORE / f"parameters-{part}.json"
        require(digest(data) == meta["sha256"])
        proofs[str(rec.relative_to(HERE))] = digest(rec)
        for k, v in meta["files"].items():
            if part == "parser" and k == "extra.zip":
                k = "parser.zip"
            if k != "input.json":
                require(assets.setdefault(k, v) == v)
        if part == "parser":
            recovered = meta["counts"]
        else:
            counts.update(meta["counts"])
            counts["classes"] += meta["entries"]
        rows = read(data)
        require(
            len(rows)
            == sum(meta["counts"].get(m + "_pass", 0) for m in ("original", "variant"))
        )
        for x in rows:
            entry = tuple(x["entry"])
            prompt = x["prompt"]
            parent = x["parent"]
            require(sha(prompt.encode()) == x["stamp"])
            if (entry, prompt) in cases:
                require(part == "parser")
                yield "already_validated"
                continue
            cases.add((entry, prompt))
            entries.add(entry)
            if prompt == parent and entry in existing:
                yield "already_validated"
                continue
            if parent not in parent_flags:
                parent_flags[parent] = any(match([(parent, [])])[0])
            if parent_flags[parent]:
                yield "protected_parent"
                continue
            if not prompt or re.search(
                r"(?i)\b(?:prove|proof|show that|why|justify|find all|smallest|largest|minimum|maximum)\b",
                prompt,
            ):
                yield "open_requirement"
                continue
            ref = {k: x[k] for k in ("entry", "scipy", "parameters", "stamp", "form")}
            if part == "parser":
                ref["parser"] = True
            origin = x["entry"] if parent == prompt else [x["entry"], x["stamp"]]
            yield (
                dict(
                    origin=origin,
                    family=guard.normal(parent),
                    prompt=prompt,
                    stratum="json_" + x["form"],
                    reference=ref,
                ),
                [parent, json.dumps(x["gold"]), json.dumps(x["parameters"])],
            )
    require(
        counts["classes"] == 119
        and assets["extra.zip"] == scope["bundle"]
        and assets["scipy.tar.xz"] == read(CHECK / "mathconstruct.scipy.json")["sha256"]
    )
    freeze(
        CHECK / "mathconstruct_parameters.publisher.json",
        dict(
            counts=counts,
            recovered=recovered,
            control_families=len(entries),
            files=assets,
            inputs=proofs,
        ),
    )


def replay():
    """Independently prepare a solve package and score a sealed official object per verifier bundle."""
    from benchmarks import adapter
    from core import assets, pool, prepare
    from concurrent.futures import ThreadPoolExecutor

    binding = assets.binding("mathconstruct")
    mod, lock, backend = adapter("mathconstruct", binding)
    cases = {}
    for raw in pool.records("mathconstruct", binding["pool_index"]):
        x = json.loads(raw)
        ref = x["reference"]
        if "parameters" not in ref:
            continue
        key = "parser" if ref.get("parser") else "scipy" if ref["scipy"] else "basic"
        cases.setdefault(key, x)
    require(cases)

    def check(k):
        x = cases[k]
        ref = x["reference"]
        cid = x["id"]
        prepared = prepare.prepare_one(
            "mathconstruct",
            None,
            [cid],
            backend,
            solve_timeout_sec=10800,
            binding=binding,
        )[cid]
        require("reference.json" not in prepared["files"])
        for part in [*range(len(LANES)), "parser"]:
            for candidate in read(STORE / f"parameters-{part}.json"):
                if (
                    candidate["entry"] == ref["entry"]
                    and candidate["stamp"] == ref["stamp"]
                ):
                    files, spec, timeout = mod.verify_input(
                        None, cid, ref, dict(answer=json.dumps(candidate["gold"])), {}
                    )
                    require(len(files) + 2 <= 10)
                    result = verify(
                        "construct-bound-" + k,
                        files,
                        timeout=timeout,
                        lane={"basic": 3, "scipy": 5, "parser": 6}[k],
                    )
                    score = mod.verified_with_reference(
                        {"result.json": encoded(result)}, {}, [], ref
                    )
                    require(score["score"] == 1)
                    return dict(
                        case=sha(cid.encode()),
                        reference=sha(encoded(ref)),
                        attachments=len(files) + 2,
                        check=score,
                        protocol=sha(encoded(spec)),
                    )
        raise ValueError("unbound control")

    with ThreadPoolExecutor(3) as workers:
        result = dict(zip(cases, workers.map(check, cases), strict=True))
    freeze(CHECK / "mathconstruct.bound.json", result)
    print("bound", len(result), flush=True)


def audit():
    """Differentiate a hit in a numeric solution from a shared protected problem statement."""
    match = guard.mapped()
    good = {
        r["family"]
        for stream in ["mathconstruct_parameters", "mathconstruct_objects"]
        for r in screened(stream)
    }
    counts = collections.Counter()
    bad = set()
    parents = set()
    for item in loader():
        if isinstance(item, str):
            continue
        row, materials = item
        family = sha(row["family"].encode())
        parents.add(family)
        if any(match([(row["prompt"], materials)])[0]):
            parent, gold, params = materials
            require(
                not any(match([(row["prompt"], [parent, params])])[0])
                and any(match([(row["prompt"], [gold])])[0])
            )
            require(re.fullmatch(r'[0-9.,\[\] /"+-]+', gold))
            bad.add(family)
            counts["numeric_reference_only"] += 1
    for raw in (STORE / "pools/mathconstruct/rows.bin").open("rb"):
        x = json.loads(raw)
        require(x["family"] in good)
        counts[
            "original"
            if sha(guard.normal(x["prompt"]).encode()) == x["family"]
            else "generated"
        ] += 1
        counts[
            "parser"
            if x["reference"].get("parser")
            else "scipy"
            if x["reference"].get("scipy")
            else "core"
        ] += 1
    freeze(
        CHECK / "mathconstruct.families.json",
        dict(
            counts=counts,
            post_open_families=len(parents | good),
            accepted_families=len(good),
            families_with_hit=len(bad),
            families_kept_other_parameters=len(bad & good),
            pool=digest(CHECK / "mathconstruct.json"),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "audit":
        audit()
    elif sys.argv[1] == "replay":
        replay()
    else:
        run(sys.argv[1] if sys.argv[1] == "parser" else int(sys.argv[1]))
