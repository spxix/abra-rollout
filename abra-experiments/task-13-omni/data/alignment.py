from pathlib import Path
"""Build restricted source indexes without copying solutions into candidate rows."""

import collections, fcntl, hashlib, json, os, re, sys, tomllib, traceback, zipfile
from blacklist import parquet, repo_name, require, rows
from dedup import Blacklist, CompactWindows, windows
from freeze import D, HERE, PRIVATE, RAW, digest, dump

OUT = PRIVATE / "pools/round3"
PINS = json.loads((HERE / "alignment-sources.json").read_text())


def files(repo, pattern):
    receipt = json.loads((HERE / "alignment-downloads.json").read_text())[repo]
    manifest = D / "manifests" / repo.replace("/", "__")
    require(
        receipt["revision"] == PINS[repo]
        and receipt.get("verified") == receipt["expected"]
    )
    require(digest(manifest) == receipt["manifest_sha256"])
    selected = []
    for name, record in sorted(json.loads(manifest.read_text()).items()):
        if re.fullmatch(pattern, name):
            path = RAW / repo / name
            require(digest(path) == record["sha256"])
            selected.append(path)
    require(selected)
    return selected


def swe(block, counts):
    repo = "ibragim-bad/SWE-rebench-V2.1"
    (manifest,) = files(repo + "-harbor", "manifest.parquet")
    index = {r["instance_id"]: r for r in parquet(manifest)}
    require(len(index) == 21272)
    columns = [
        "instance_id",
        "language",
        "quality_flags",
        "repo",
        "image_name",
        "problem_statement",
    ]
    for p in files(repo, r"data/train-.*\.parquet"):
        for i, r in enumerate(parquet(p, columns)):
            m = index.pop(r["instance_id"])
            require(all(m[k] == r[k] for k in columns[1:-1]))
            if r["language"] not in ("python", "go", "ts", "js", "rust"):
                counts["other_language"] += 1
            elif r["quality_flags"]:
                counts["quality_flags"] += 1
            elif repo_name(r["repo"]) in block.repos:
                counts["evaluation_repo"] += 1
            else:
                yield dict(
                    id=r["instance_id"],
                    split=r["language"],
                    prompt=r["problem_statement"],
                    repo=repo_name(r["repo"]),
                    image=r["image_name"],
                    source=str(Path("data/raw") / p.relative_to(RAW)),
                    row=i,
                )
    require(not index and counts["eligible"] == 18227)


def tmax(block, counts):
    prefix = "TMaxxx/tmax-13k-v1.1-"
    (tasks,) = files(prefix + "harbor", "tasks.zip")
    (table,) = files(prefix + "harbor", r"data/train-.*\.parquet")
    (audit,) = files(prefix + "metadata", r"data/audit-.*\.parquet")
    require(
        digest(tasks)
        == "37398f8cae62482f0cbdd2ff85015f8b4b86c7df8665311b2a704184ea5b03cd"
    )
    index = {
        r["task_id"]: r
        for r in parquet(
            audit, ["task_id", "in_filtered_subset", "known_verifier_defect"]
        )
    }
    require(len(index) == 13565)
    with zipfile.ZipFile(tasks) as z:
        for r in parquet(table):
            key = r["task_id"]
            a = index.pop(key)
            require(a["known_verifier_defect"] == r["known_verifier_defect"])
            if (
                a["in_filtered_subset"] is not True
                or a["known_verifier_defect"] is not False
            ):
                counts["upstream_excluded"] += 1
                continue
            folder = r["task_path"] + "/"
            meta = tomllib.loads(z.read(folder + "task.toml").decode())["metadata"]
            prompt = z.read(folder + "instruction.md").decode()
            require(
                meta["task_id"] == key and prompt.strip() == r["instruction"].strip()
            )
            origin = " ".join(
                str(x)
                for x in [
                    key,
                    folder,
                    meta["source"],
                    meta["source_dataset"],
                    meta["original_image"],
                ]
            ).lower()
            if re.search(r"terminal[-_ ]?bench|\btbench\b", origin) or any(
                name in block.tasks
                for name in (key, r["harbor_task_name"], r["task_path"])
            ):
                counts["terminal_origin"] += 1
                continue
            yield dict(
                id=key,
                split=r["domain"],
                prompt=prompt,
                image=meta["docker_image"],
                folder=folder,
            )
    require(not index and counts["eligible"] + counts["terminal_origin"] == 6926)


def vision(block, counts):
    import io
    from PIL import Image

    sources = [
        ("docvqa", "lmms-lab/DocVQA", "DocVQA/train-", 39463),
        ("infographicvqa", "lmms-lab/DocVQA", "InfographicVQA/train-", 23946),
        ("chartqa", "ahmed-masry/ChartQA", "data/train-", 28299),
        ("textvqa", "facebook/textvqa", "textvqa/train/", 34602),
    ]
    # Retain alternatives until semantic admission has been applied per question.
    seen = {}
    for kind, repo, prefix, expected in sources:
        chart = kind == "chartqa"
        cols = (
            ["image", "query", "label", "type"]
            if chart
            else ["image", "question", "answers"]
        )
        for p in files(repo, prefix + r".*\.parquet"):
            for i, r in enumerate(parquet(p, cols, batch=2)):
                counts[kind] += 1
                raw = r["image"] if chart else r["image"]["bytes"]
                h = hashlib.sha256(raw).hexdigest()
                if h not in seen:
                    with Image.open(io.BytesIO(raw)) as im:
                        im.verify()
                    with Image.open(io.BytesIO(raw)) as im:
                        im.load()
                        seen[h] = im.size
                if min(seen[h]) < 256:
                    counts["small"] += 1
                    continue
                question = r["query" if chart else "question"]
                answers = [r["label"]] if chart else r["answers"]
                if not (
                    isinstance(question, str)
                    and question.strip()
                    and isinstance(answers, list)
                    and answers
                    and all(isinstance(a, str) for a in answers)
                    and any(a.strip() for a in answers)
                    and (kind != "textvqa" or len(answers) == 10)
                ):
                    counts["invalid"] += 1
                    continue
                yield dict(
                    id=f"{kind}-{p.stem}-{i}",
                    split=kind,
                    variant=r.get("type"),
                    prompt=question,
                    reference=dict(kind=kind, answers=answers),
                    image_path=str(Path("data/raw") / p.relative_to(RAW)),
                    image_row=i,
                    image_column="image",
                    image_sha256=h,
                    size=seen[h],
                )
        require(counts[kind] == expected)
    counts["distinct_source_images"] = len(seen)


def select_images(candidates):
    # Input must already be screened and deduplicated. Order-independent tie break.
    selected = {}
    for row in candidates:
        key = row["image_sha256"]
        rank = (
            row.get("variant") != "human",
            hashlib.sha256(row["id"].encode()).digest(),
        )
        if key not in selected or rank < selected[key][0]:
            selected[key] = rank, row
    for key in sorted(selected):
        yield selected[key][1]


def overlap(block, text):
    return block.hits(text) or not block.documents.isdisjoint(windows(text))


def existing(name, block):
    import pools

    pools.BLOCK = block
    source = "science_open" if name == "science_python" else name
    extract = pools.Extract(source, indexing=True, round3=True)
    counts = collections.defaultdict(collections.Counter)
    dest = OUT / (name + "_candidates.jsonl")
    tmp = dest.with_suffix(".part")
    with tmp.open("w") as out:
        for split, p, i, r in pools.raw(source):
            c = counts[split]
            c["raw"] += 1
            if source == "science_open":
                tools = r["responses_create_params"].get("tools") or []
                if bool(tools) != (name == "science_python"):
                    c["other_pool"] += 1
                    continue
                if tools:
                    (tool,) = tools
                    require(
                        tool["name"] == "stateful_python_code_exec"
                        and tool["parameters"]["required"] == ["code"]
                    )
            try:
                row = extract(split, p, i, r)
                if isinstance(row, str):
                    c[row] += 1
                    continue
                if name == "science_python":
                    row["tools"] = tools
                if overlap(block, pools.exposed(row)):
                    c["overlap"] += 1
                    continue
                line = json.dumps(row, ensure_ascii=False, allow_nan=False)
                line.encode()
            except (KeyError, TypeError, ValueError, UnicodeError) as exc:
                c["pending_" + type(exc).__name__] += 1
                continue
            print(line, file=out)
            c["indexed"] += 1
    seen = set()
    for row in rows(tmp):
        require(row["id"] not in seen and not overlap(block, pools.exposed(row)))
        seen.add(row["id"])
    require(len(seen) == sum(c["indexed"] for c in counts.values()))
    if dest.exists():
        require(digest(dest) == digest(tmp))
        tmp.unlink()
    else:
        tmp.replace(dest)
    dump(
        HERE / "round3" / (name + ".json"),
        dict(
            stage="source_index",
            admission="pending",
            counts=counts,
            indexed=len(seen),
            sha256=digest(dest),
            rescan_hits=0,
            blacklist_sha256=digest(HERE / "blacklist.json"),
            aa_lcr=block.document_proof,
        ),
    )


def build(name, block):
    if name == "dr_tulu2":
        from active import inventory

        return inventory()
    if name in ("arena", "deepmath", "science_open", "science_python"):
        return existing(name, block)
    counts = collections.Counter()
    coverage = collections.Counter()
    dest = OUT / (name + ".jsonl")
    tmp = dest.with_suffix(".part")
    with tmp.open("w") as out:
        for row in {"swe_rebench": swe, "tmax": tmax, "vqa_candidates": vision}[name](
            block, counts
        ):
            counts["eligible"] += 1
            require(row["prompt"].strip())
            if overlap(block, row["prompt"]):
                counts["overlap"] += 1
                continue
            coverage[row["split"]] += 1
            print(json.dumps(row, ensure_ascii=False), file=out)
    seen = set()
    for row in rows(tmp):
        require(row["id"] not in seen and not overlap(block, row["prompt"]))
        if name == "swe_rebench":
            require(row["repo"] not in block.repos)
        seen.add(row["id"])
    require(len(seen) == sum(coverage.values()))
    if dest.exists():
        require(digest(tmp) == digest(dest))
        tmp.unlink()
    else:
        tmp.replace(dest)
    dump(
        HERE / "round3" / (name + ".json"),
        dict(
            stage="source_index",
            admission="pending",
            counts=counts,
            coverage=coverage,
            indexed=len(seen),
            sha256=digest(dest),
            rescan_hits=0,
            blacklist_sha256=digest(HERE / "blacklist.json"),
            aa_lcr=block.document_proof,
        ),
    )


def math_check():
    import contextlib, io, importlib.util

    path = HERE.parents[2] / "general-rollout/benchmarks/_validators.py"
    spec = importlib.util.spec_from_file_location("validators", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.setup("deepmath")
    src = OUT / "deepmath_candidates.jsonl"
    require(
        digest(src) == json.loads((HERE / "round3/deepmath.json").read_text())["sha256"]
    )
    dest = OUT / "deepmath-parseable.ids"
    tmp = dest.with_suffix(".part")
    counts = collections.Counter()
    with tmp.open("w") as out:
        for row in rows(src):
            try:
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    mod.math_reference(row["reference"])
                print(row["id"], file=out)
                counts["parsed"] += 1
            except Exception as exc:
                counts["pending_" + type(exc).__name__] += 1
    if dest.exists():
        require(digest(dest) == digest(tmp))
        tmp.unlink()
    else:
        tmp.replace(dest)
    dump(
        HERE / "round3/deepmath-parse.json",
        dict(source=digest(src), counts=counts, sha256=digest(dest)),
    )


def verify_pool(name, block):
    if name == "dr_tulu2":
        from active import inventory

        return inventory()
    import sqlite3, pools

    folder = HERE / "round3"
    index = json.loads(
        (
            folder / (("vqa_candidates" if name == "vqa" else name) + ".json")
        ).read_bytes()
    )
    proof = json.loads((folder / (name + "-accepted.json")).read_bytes())
    lock = json.loads(
        (
            HERE.parents[2] / "general-rollout/benchmarks" / name / "source.json"
        ).read_bytes()
    )
    src = OUT / (
        name + ("" if name in ("swe_rebench", "tmax") else "_candidates") + ".jsonl"
    )
    path = OUT / (name + "-accepted-" + proof["sha256"] + ".jsonl")
    require(digest(src) == proof["source"] == index["sha256"])
    require(digest(path) == proof["sha256"] == lock["accepted_sha256"])
    require(index["blacklist_sha256"] == digest(HERE / "blacklist.json"))
    dbpath = D / "round3-screen" / name / "labels.db"
    with sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True) as db:
        counts = dict(db.execute("select status,count(*) from labels group by status"))
        require(
            counts == proof["counts"]
            and set(counts)
            <= {
                "KEEP",
                "CHOICE",
                "LIVE_JUDGE",
                "REFUSAL_TEMPLATE",
                "INCOMPLETE",
                "NEEDS_TOOLS",
                "RESTRICTED",
                "UNRESOLVED",
            }
        )
        keep = {x for (x,) in db.execute("select id from labels where status='KEEP'")}
        reused = db.execute(
            "select count(*) from labels where batch like 'legacy:%'"
        ).fetchone()[0]
    expected = index["indexed"]
    if name == "deepmath":
        ids = OUT / "deepmath-parseable.ids"
        require(
            digest(ids)
            == json.loads((folder / "deepmath-parse.json").read_bytes())["sha256"]
        )
        valid = set(ids.read_text().splitlines())
        require(keep <= valid)
        expected = len(valid)
    require(sum(counts.values()) == expected)
    if name == "vqa":
        keep = {r["id"] for r in select_images(r for r in rows(src) if r["id"] in keep)}
    coverage = collections.Counter()
    variants = collections.Counter()
    zero_actions = 0
    images = set()
    with src.open("rb") as source, path.open("rb") as accepted:
        for line in source:
            r = json.loads(line)
            if r["id"] not in keep:
                continue
            keep.remove(r["id"])
            require(
                line == accepted.readline() and not overlap(block, pools.exposed(r))
            )
            if name == "swe_rebench":
                require(r["repo"] not in block.repos)
            if name == "tmax":
                require(
                    r["id"] not in block.tasks
                    and r["folder"].rstrip("/") not in block.tasks
                )
            if name == "workplace" and not r["reference"]["ground_truth"]:
                zero_actions += 1
            if name == "vqa":
                require(r["image_sha256"] not in images)
                images.add(r["image_sha256"])
            if name == "deepmath":
                require(float(r["difficulty"]) >= 7)
            if name in ("science_open", "science_python"):
                require(bool(r.get("tools")) == (name == "science_python"))
            if name == "vqa" and r["variant"]:
                variants[r["variant"]] += 1
            coverage[r["split"]] += 1
        require(not keep and not accepted.read(1) and coverage == proof["coverage"])
    if name == "workplace":
        require(sum(coverage.values()) == 1800 and zero_actions == 241)
    breakdown = dict(
        classification=counts,
        unresolved=counts.get("UNRESOLVED", 0),
        restricted=counts.get("RESTRICTED", 0),
    )
    if name == "workplace":
        breakdown["zero_actions"] = zero_actions
    if name == "ifevalg":
        excluded = sum(
            counts.get(k, 0)
            for k in (
                "CHOICE",
                "LIVE_JUDGE",
                "REFUSAL_TEMPLATE",
                "INCOMPLETE",
                "NEEDS_TOOLS",
            )
        )
        breakdown.update(
            excluded=excluded,
            excluded_fraction=excluded / expected,
            previous_excluded_fraction=12317 / 88057,
            fractions={k: v / expected for k, v in counts.items()},
        )
    dump(
        folder / (name + "-verified.json"),
        dict(
            sha256=proof["sha256"],
            accepted=sum(coverage.values()),
            coverage=dict(coverage),
            variants=dict(variants),
            **breakdown,
            legacy_reused=reused,
            reviewed=expected - reused,
            parse_excluded=index["indexed"] - expected,
            blacklist_sha256=index["blacklist_sha256"],
            rescan_hits=0,
            source_rows_unchanged=True,
        ),
    )


def reuse(name):
    if name == "dr_tulu2":
        from active import inventory

        return inventory()
    require(
        name
        in (
            "ifevalg",
            "nemotron_if",
            "deepcoder",
            "dr_tulu2",
            "workplace",
            "swe_rebench",
            "tmax",
            "vqa_candidates",
        )
    )
    proof = json.loads((HERE / "alignment" / (name + ".json")).read_bytes())
    suffix = "" if name in ("swe_rebench", "tmax", "vqa_candidates") else "_candidates"
    path = OUT.with_name("alignment") / (name + suffix + ".jsonl")
    require(
        digest(path) == proof["sha256"]
        and proof["rescan_hits"] == 0
        and proof["blacklist_sha256"] == digest(HERE / "blacklist.json")
    )
    dest = OUT / path.name
    if not dest.exists():
        os.link(path, dest)
    require(dest.samefile(path))
    dump(
        HERE / "round3" / (name + ".json"),
        dict(proof, reused_source="alignment", reused_labels=0),
    )


if __name__ == "__main__":
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1:2] == ["reuse"]:
        for name in sys.argv[2:]:
            reuse(name)
        raise SystemExit
    if sys.argv[1:] == ["math-check"]:
        math_check()
        raise SystemExit
    failed = False
    with (OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        block = Blacklist(CompactWindows)
        verify = "--verify" in sys.argv
        for name in [v for v in sys.argv[1:] if v != "--verify"]:
            try:
                if verify:
                    verify_pool(name, block)
                else:
                    build(name, block)
                print(name, "verified" if verify else "indexed", flush=True)
            except Exception as exc:
                failed = True
                print(
                    name,
                    type(exc).__name__,
                    [
                        (os.path.basename(x.filename), x.lineno)
                        for x in traceback.extract_tb(exc.__traceback__)[-5:]
                    ],
                    flush=True,
                )
    raise SystemExit(failed)
