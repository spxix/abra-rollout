"""Stream both complete Harbor distributions. Keep workload files private."""

import base64, collections, io, json, os, re, sys, tarfile, tomllib, ast, gzip
from pathlib import Path, PurePosixPath
from replacements import HUB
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


def files(name):
    for leaf, h in read(SOURCE / name / "data.json")["files"].items():
        p = RAW / "hf" / HUB[name] / leaf
        require(digest(p) == h["sha256"])
        yield p


def tasks(path):
    key = None
    parts = {}
    with tarfile.open(path, "r|gz") as t:
        for m in t:
            t.members.clear()
            if not m.isfile():
                continue
            n = m.name.removeprefix("./")
            hit = re.match(
                r"^(.*?)/((?:environment|solution|tests)/.*|task\.toml|instruction\.md)$",
                n,
            )
            if not hit:
                continue
            task, part = hit.groups()
            if key != task:
                if key:
                    yield key, parts
                key = task
                parts = {}
            if path.name == "security.tar.gz":
                parts[part] = b""
                continue
            require(part not in parts)
            parts[part] = t.extractfile(m).read()
    if key:
        yield key, parts


def inspect(name):
    total = collections.Counter()
    imports = collections.Counter()
    bases = collections.Counter()
    commands = collections.Counter()
    paths = collections.Counter()
    copies = collections.Counter()
    scripts = collections.Counter()
    seen = set()
    if name == "lego":
        manifest = read(next(p for p in files(name) if p.name.endswith(".json")))
        ids = {r["task_id"] for r in manifest}
        excluded = [json.loads(x) for x in next(files("prime")).open("rb")]
        match = {r["task_id"] for r in excluded}
        print(
            "exclude",
            len(match),
            len(ids & match),
            sum(r["source_path"] in match for r in manifest),
            sum(r["source_path"].rstrip("/").split("/")[-1] in match for r in manifest),
            flush=True,
        )
    for p in files(name):
        if not p.name.endswith(".tar.gz"):
            continue
        counts = collections.Counter()
        for key, d in tasks(p):
            counts["total"] += 1
            if key in seen:
                counts["repeated_key"] += 1
            seen.add(key)
            if name == "lego":
                counts["manifest"] += key in ids
            if p.name == "security.tar.gz":
                continue
            counts["instruction"] += bool(d.get("instruction.md"))
            counts["docker"] += bool(d.get("environment/Dockerfile"))
            counts["test"] += bool(d.get("tests/test_outputs.py"))
            counts["oracle"] += bool(d.get("solution/solve.sh"))
            scripts[sha(d.get("tests/test.sh", b""))] += 1
            raw = (
                d.get("environment/Dockerfile", b"")
                .decode(errors="ignore")
                .replace("\\\n", " ")
            )
            for line in raw.splitlines():
                term = line.strip().split()
                if len(term) < 2 or term[0].startswith("#"):
                    continue
                if term[0].upper() == "FROM":
                    bases[
                        next(
                            (
                                v
                                for v in [
                                    "ubuntu:22.04",
                                    "ubuntu:24.04",
                                    "python:",
                                    "debian",
                                    "nvidia",
                                    "alpine",
                                    "ubuntu:20.04",
                                    "t-bench",
                                    "node:",
                                ]
                                if v in term[1]
                            ),
                            "other",
                        )
                    ] += 1
                if term[0].upper() == "RUN":
                    commands[
                        next(
                            (
                                v
                                for v in [
                                    "apt",
                                    "pip",
                                    "mkdir",
                                    "chmod",
                                    "git",
                                    "curl",
                                    "wget",
                                    "useradd",
                                    "echo",
                                ]
                                if v in line.lower()
                            ),
                            "other",
                        )
                    ] += 1
                if term[0].upper() == "WORKDIR":
                    paths[
                        term[1]
                        if term[1]
                        in (
                            "/app",
                            "/app/task_file",
                            "/workspace",
                            "/root",
                            "/work",
                            "/task",
                            "/home/user",
                        )
                        else "other"
                    ] += 1
                if term[0].upper() == "COPY":
                    copies[
                        next(
                            (
                                v
                                for v in [
                                    "files",
                                    "task_file",
                                    "requirements",
                                    "COPY . ",
                                ]
                                if v in line
                            ),
                            "other",
                        )
                    ] += 1
            try:
                tree = ast.parse(d.get("tests/test_outputs.py", b""))
            except Exception:
                counts["bad_ast"] += 1
                continue
            imports.update(
                {
                    item
                    for n in ast.walk(tree)
                    for item in (
                        [n.module.split(".")[0]]
                        if isinstance(n, ast.ImportFrom) and n.module
                        else [k.name.split(".")[0] for k in n.names]
                        if isinstance(n, ast.Import)
                        else []
                    )
                    if item not in sys.stdlib_module_names
                }
            )
        total.update(counts)
        print(p.name, counts, flush=True)
    print(
        name,
        total,
        "bases",
        bases,
        "commands",
        commands,
        "cwd",
        paths,
        "copies",
        copies,
        "scripts",
        len(scripts),
        "libs",
        [(k, v) for k, v in imports.most_common(22) if v > 20],
        flush=True,
    )


if __name__ == "__main__":
    from concurrent.futures import ThreadPoolExecutor

    os.umask(0o077)
    with ThreadPoolExecutor() as p:
        list(p.map(inspect, sys.argv[1:]))

# Map publisher installation to the shared offline packages. No command from
# the recipe is evaluated on the controller.
from filters import sensitive

RISK = re.compile(
    r"(?i)\b(?:exploit(?:ation|s)?|pentest|malware|phishing|backdoors?|cryptanalysis|cryptoanalytic|ransomware|payload injection|sql injection|privilege escalation|cve-\d+|key recovery|password crack\w*|port scan\w*|vulnerability|vulnerabilities|brute.force|discrete logarithm|RSA|ECDLP|cipher attack|biosecurity|pathogen|viral vector|cloning plasmids?)\b"
)


def invalid_lego():
    # Only a broken task or an already satisfied target invalidates the task itself.
    return {
        r["task_id"]
        for r in map(json.loads, next(files("prime")).open("rb"))
        if r["reason"] in {"malformed_harbor_task", "no_op_pass"}
    }


def candidates(name):
    from publish import private
    from core.files import freeze
    import tempfile

    paths = list(files(name))
    if name == "lego":
        manifest = {
            x["task_id"]: x for x in read(next(p for p in paths if p.suffix == ".json"))
        }
        excludes = invalid_lego()
    dest = DATA / "prepared" / name / "fixtures.bin"
    private(dest)
    dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    summary = {}
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as buf:
        for p in paths:
            if p.suffix != ".gz":
                continue
            count = collections.Counter()
            seen = set()
            yield from _batch(
                name,
                p,
                tasks(p),
                manifest if name == "lego" else {},
                excludes if name == "lego" else set(),
                buf,
                count,
                seen,
            )
            summary[p.name] = dict(count, unique=len(seen))
            print(name, p.name, summary[p.name], flush=True)
        tmp = Path(buf.name)
    if dest.exists():
        require(digest(dest) == digest(tmp))
        tmp.unlink()
    else:
        os.replace(tmp, dest)
    freeze(
        HERE / f"checks/{name}.inventory.json",
        dict(archives=summary, sha256=digest(dest), bytes=dest.stat().st_size),
    )


def _batch(name, p, rows, manifest, excludes, buf, count, seen):
    for key, d in rows:
        count["raw"] += 1
        if key in seen:
            count["repeated"] += 1
        seen.add(key)
        if p.name == "security.tar.gz":
            yield "security_domain"
            continue
        if name == "lego" and manifest[key]["source_path"] in excludes:
            yield "prime_excluded"
            continue
        if any(
            not d.get(k)
            for k in (
                "instruction.md",
                "task.toml",
                "environment/Dockerfile",
                "tests/test.sh",
                "tests/test_outputs.py",
            )
        ):
            yield "missing_required_file"
            continue
        try:
            q = d["instruction.md"].decode().strip()
            cfg = tomllib.loads(d["task.toml"].decode())
            script = d["tests/test.sh"].decode()
            check = d["tests/test_outputs.py"].decode()
            docker = d["environment/Dockerfile"].decode().replace("\\\n", " ")
        except (UnicodeDecodeError, tomllib.TOMLDecodeError):
            yield "malformed_artifact"
            continue
        if not q or not all(
            x in script for x in ("pytest", "test_outputs.py", "reward", "--ctrf")
        ):
            yield "unsupported_verifier"
            continue
        if RISK.search(q) or sensitive(q):
            yield "safety_quarantine"
            continue
        try:
            ast.parse(check)
        except (SyntaxError, ValueError, RecursionError):
            yield "invalid_publisher_test"
            continue
        seed = "environment/task_file/" if name == "lego" else "environment/files/"
        initial = {k[len(seed) :]: v for k, v in d.items() if k.startswith(seed)}
        tests = {
            k[6:]: v
            for k, v in d.items()
            if k.startswith("tests/") and k != "tests/test.sh"
        }
        if any(
            PurePosixPath(k).is_absolute()
            or ".." in PurePosixPath(k).parts
            or not k
            or "\0" in k
            for k in [*initial, *tests]
        ):
            yield "unsafe_path"
            continue
        if name == "lego":
            cwd = re.findall(r"(?im)^\s*WORKDIR\s+([^\s]+)", docker)
            if not cwd or cwd[-1] not in (
                "/app",
                "/app/",
                "/app/task_file",
                "/app/task_file/",
            ):
                yield "custom_workdir"
                continue
            cwd = cwd[-1].rstrip("/")
            base = "/app/task_file"
            meta = cfg.get("metadata", {})
            source = meta.get("source_url") or key
            group = re.search(r"/(?:questions|q)/(\d+)", source)
            family = "lego:" + group[1] if group else guard.normal(q)
            category = next(
                (
                    k
                    for k, v in [
                        (
                            "compile",
                            r"\b(?:gcc|g\+\+|cmake|makefile|compiler|linker|compilation)\b",
                        ),
                        ("git", r"\bgit\b"),
                        ("sqlite", r"\bsqlite3?\b"),
                    ]
                    if re.search(v, q + "\n" + check, re.I)
                ),
                "engineering",
            )
        else:
            cwd = base = "/app"
            family = guard.normal(q)
            category = p.name.split(".")[0]
        extras = [check, script, docker] + [
            v.decode("utf-8", errors="ignore")
            for k, v in d.items()
            if k.startswith(seed)
            or k.startswith("solution/")
            or k.startswith("tests/")
            and k not in ("tests/test_outputs.py", "tests/test.sh")
        ]
        if any(sensitive(x) or RISK.search(x) for x in extras):
            yield "sensitive_material"
            continue
        # Preserve the byte content of the inputs and tests. Source completions never enter a solve archive.
        package = {
            k: {f: base64.b64encode(v).decode() for f, v in sorted(xs.items())}
            for k, xs in [("seeds", initial), ("tests", tests)]
        }
        packed = gzip.compress(encoded(package), mtime=0, compresslevel=2)
        offset = buf.tell()
        buf.write(packed)
        count["candidates"] += 1
        uid = sha(key.encode())
        yield (
            dict(
                prompt=q,
                origin=[p.name, key],
                family=family,
                stratum=category,
                cwd=cwd,
                base=base,
                mkdir_output=bool(re.search(r"mkdir[^\n]*/output\b", docker)),
                input_sha=sha(encoded(package["seeds"])),
                source_id=uid,
                reference=dict(
                    offset=offset,
                    size=len(packed),
                    sha256=sha(packed),
                    script=sha(script.encode()),
                    timeout=cfg["verifier"]["timeout_sec"],
                ),
            ),
            extras,
        )


def _filter_job(job):
    from admit import filter_rows

    p, task_rows = job
    buf = io.BytesIO()
    stats = collections.Counter()
    rows, checks = filter_rows(
        "nemotron",
        _batch("nemotron", p, task_rows, {}, set(), buf, stats, set()),
        matcher=MATCH,
        defer_dedup=True,
        allow_empty=True,
    )
    return buf.getvalue(), rows, stats, checks


def parallel():
    """Bound memory by streaming tasks to workers and consuming results in release order."""
    import multiprocessing, tempfile
    from concurrent.futures import ProcessPoolExecutor
    from itertools import batched
    from full_pool import STORE, CHECK, path
    from publish import private

    global MATCH
    MATCH = guard.mapped()
    name = "nemotron"
    dest = DATA / "prepared" / name / "fixtures.bin"
    screen = path(name)
    private(dest)
    private(screen)
    dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    seen = set()
    summary = {}
    excluded = collections.Counter()
    with (
        tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as buf,
        tempfile.NamedTemporaryFile(dir=STORE, delete=False) as temp,
        gzip.GzipFile(
            fileobj=temp, filename="", mode="wb", mtime=0, compresslevel=2
        ) as stream,
        ProcessPoolExecutor(
            max_workers=12, mp_context=multiprocessing.get_context("fork")
        ) as workers,
    ):
        for p in files(name):
            if p.suffix != ".gz":
                continue
            order = collections.deque()
            count = collections.Counter()
            local = set()

            def emit():
                data, rows, stat, checks = order.popleft().result()
                off = buf.tell()
                buf.write(data)
                count.update(stat)
                excluded.update(checks["excluded"])
                for r in rows:
                    require(r["id"] not in seen)
                    seen.add(r["id"])
                    r["reference"]["offset"] += off
                    stream.write(
                        json.dumps(
                            r, ensure_ascii=False, separators=(",", ":")
                        ).encode()
                        + bytes([10])
                    )

            for chunk in batched(tasks(p), 8):
                local.update(k for k, d in chunk)
                order.append(workers.submit(_filter_job, (p, chunk)))
                if len(order) >= 24:
                    emit()
            while order:
                emit()
            summary[p.name] = dict(count, unique=len(local))
            print(p.name, summary[p.name], len(seen), flush=True)
    for source, target in [(Path(buf.name), dest), (Path(temp.name), screen)]:
        if target.exists():
            require(digest(target) == digest(source))
            source.unlink()
        else:
            os.replace(source, target)
    total = sum(v["raw"] for v in summary.values())
    require(total == len(seen) + sum(excluded.values()))
    freeze(
        HERE / f"checks/{name}.inventory.json",
        dict(archives=summary, sha256=digest(dest), bytes=dest.stat().st_size),
    )
    freeze(
        CHECK / (name + ".screen.json"),
        dict(
            total=total,
            passed=len(seen),
            excluded=dict(excluded),
            sha256=digest(screen),
            matches=digest(HERE / "checks/matching.json"),
        ),
    )
    print(name, total, len(seen), excluded)


def wrappers():
    """Index the original shell wrappers by the digest stored with each hidden test."""
    import gzip
    from publish import private

    dest = DATA / "prepared/lego/wrappers.gz"
    private(dest)
    wanted = {
        r["reference"]["script"]
        for r in map(json.loads, (dest.parent / "rows.bin").open("rb"))
    }
    by_hash = {}
    for k, fileset in tasks(
        next(p for p in files("lego") if p.name.endswith(".tar.gz"))
    ):
        script = fileset["tests/test.sh"]
        h = sha(script)
        if h in wanted:
            by_hash[h] = script.decode()
    require(wanted == set(by_hash))
    data = gzip.compress(encoded(by_hash), mtime=0)
    write(dest, data)
    print("wrappers", len(by_hash), sha(data))


def supplement(name, dest):
    """Restore excluded rows without changing a byte or offset of previous fixtures."""
    from concurrent.futures import ProcessPoolExecutor
    from itertools import batched
    import multiprocessing, tempfile
    from full_pool import screened
    from publish import private
    from admit import filter_rows

    global MATCH
    MATCH = guard.mapped()
    kept = {r["source_id"] for r in screened(name)}
    counts = collections.Counter()
    exclude = collections.Counter()
    paths = list(files(name))
    manifest, invalid = {}, set()
    if name == "lego":
        manifest = {
            r["task_id"]: r for r in read(next(p for p in paths if p.suffix == ".json"))
        }
        invalid = invalid_lego()
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = dest / (name + ".fixtures.bin")
    table = dest / (name + ".rows.gz")
    private(target)
    private(table)
    scripts = {}

    def remaining(p):
        for k, d in tasks(p):
            counts["raw"] += 1
            if sha(k.encode()) in kept:
                counts["prior"] += 1
                continue
            if name == "lego" and "tests/test.sh" in d:
                b = d["tests/test.sh"]
                scripts[sha(b)] = b
            yield k, d

    with (
        tempfile.NamedTemporaryFile(dir=dest, delete=False) as buf,
        tempfile.NamedTemporaryFile(dir=dest, delete=False) as rows,
        gzip.GzipFile(
            filename="", fileobj=rows, mtime=0, mode="wb", compresslevel=2
        ) as f,
        ProcessPoolExecutor(
            max_workers=12, mp_context=multiprocessing.get_context("fork")
        ) as workers,
    ):

        def append(result):
            block, batch, _, report = result
            exclude.update(report["excluded"])
            for row in batch:
                ref = row["reference"]
                pos = ref["offset"]
                value = block[pos : pos + ref["size"]]
                require(sha(value) == ref["sha256"])
                ref["offset"] = buf.tell()
                ref["supplement"] = True
                if name == "lego":
                    prep = json.loads(gzip.decompress(value))
                    prep["script"] = scripts[ref["script"]].decode()
                    value = gzip.compress(encoded(prep), mtime=0, compresslevel=2)
                    ref.update(size=len(value), sha256=sha(value))
                buf.write(value)
                f.write(
                    json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
                    + b"\n"
                )
                counts["added"] += 1

        for p in paths:
            if p.suffix != ".gz":
                continue
            queue = collections.deque()
            for part in batched(remaining(p), 16):
                if name == "lego":
                    block = io.BytesIO()
                    batch, report = filter_rows(
                        name,
                        _batch(
                            name,
                            p,
                            part,
                            manifest,
                            invalid,
                            block,
                            collections.Counter(),
                            set(),
                        ),
                        matcher=MATCH,
                        defer_dedup=True,
                        allow_empty=True,
                    )
                    append((block.getvalue(), batch, {}, report))
                else:
                    queue.append(workers.submit(_filter_job, (p, part)))
                    if len(queue) >= 24:
                        append(queue.popleft().result())
            while queue:
                append(queue.popleft().result())
            print(name, dict(counts), flush=True)
    require(
        counts["prior"] == len(kept)
        and counts["raw"] == counts["prior"] + counts["added"] + sum(exclude.values())
    )
    for src, path in [(buf.name, target), (rows.name, table)]:
        if path.exists():
            require(digest(Path(src)) == digest(path))
            Path(src).unlink()
        else:
            os.replace(src, path)
    freeze(
        dest / (name + ".summary.json"),
        dict(
            counts=counts, excluded=exclude, fixtures=digest(target), rows=digest(table)
        ),
    )
