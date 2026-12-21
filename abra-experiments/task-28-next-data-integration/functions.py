"""Check official function signatures, tests and executable offline dependencies."""

import ast, collections, gzip, json, os, re, sys, warnings
from compatibility import records
from admit import (
    DATA,
    HERE,
    read,
    guard,
    require,
    build,
    encoded,
    sha,
    freeze,
    reject,
    write,
)
from filters import sensitive

warnings.simplefilter("ignore", SyntaxWarning)
STDLIB = set(
    "math itertools functools typing collections re statistics random decimal operator string datetime heapq bisect array fractions json copy numbers cmath enum dataclasses calendar time typing_extensions unittest solution pytest numpy pandas textwrap io csv base64 codecs string difflib pprint pathlib collections abc contextlib uuid ast sys".split()
)
BANNED = re.compile(
    r"\b(?:exec|eval|__import__|open|compile|globals|locals|input|breakpoint|getattr|setattr|exit|quit|subprocess|socket|requests|os|sys\.|pytest\.skip|skipUnless|skipIf|expectedFailure|xfail)\s*[.(]|__\w+__\s*\.|https?://"
)
NONTEST = re.compile(
    r"(?i)\b(?:password|encrypt|decrypt|cipher|authentication|security|attack|bypass|malicious|vulnerability|blockchain|genetic|dna|virus|vaccine|antibiotic|molecule|biological)\b"
)


def parsed(code):
    t = ast.parse(code)
    deps = {
        a.name.split(".")[0]
        for n in ast.walk(t)
        if isinstance(n, ast.Import)
        for a in n.names
    }
    deps.update(
        (n.module or "").split(".")[0]
        for n in ast.walk(t)
        if isinstance(n, ast.ImportFrom)
    )
    return t, deps


def collect(name):
    label = name
    extra = name.endswith("_extra")
    name = name.removesuffix("_extra")
    additional = (
        set(
            "matplotlib sklearn scipy seaborn faker pytz dateutil statsmodels regex nltk joblib".split()
        )
        if extra and name == "bigcode"
        else set()
    )
    kod = name == "kodcode"
    columns = (
        [
            "question_id",
            "version",
            "subset",
            "question",
            "solution",
            "test",
            "filter_reason",
            "benchmark_task_id",
            "benchmark_similarity",
        ]
        if kod
        else ["task_id", "complete_prompt", "canonical_solution", "test", "entry_point"]
    )
    counts = collections.Counter()
    pool = {}
    for row in records(name, columns):
        counts["total"] += 1
        if kod and row["subset"] not in ("Algorithm", "Data_Structure"):
            continue
        counts["source_scope"] += 1
        q = row["question" if kod else "complete_prompt"]
        sol = row["solution"] if kod else q + row["canonical_solution"]
        test = row["test"]
        if not q or not sol or not test:
            continue
        alltext = q + "\n" + sol + "\n" + test
        if (
            reject(q)
            or sensitive(alltext)
            or BANNED.search(alltext)
            or guard.CODE.search(alltext)
            or NONTEST.search(alltext)
        ):
            continue
        counts["content"] += 1
        try:
            stub, lib = parsed(sol)
            suite, requirements = parsed(test)
        except (SyntaxError, ValueError):
            continue
        if extra and not kod and not (lib | requirements) & additional:
            continue
        if not (lib | requirements) <= (
            additional
            | STDLIB
            | (
                set(sys.stdlib_module_names)
                - {
                    "ctypes",
                    "importlib",
                    "subprocess",
                    "socket",
                    "multiprocessing",
                    "shutil",
                    "os",
                    "pickle",
                    "signal",
                    "resource",
                    "marshal",
                    "runpy",
                    "pty",
                    "http",
                    "urllib",
                    "concurrent",
                    "ssl",
                    "secrets",
                    "smtplib",
                    "ftplib",
                    "telnetlib",
                    "webbrowser",
                }
            )
        ):
            continue
        counts["modules"] += 1
        if kod:
            if row["filter_reason"] or str(row["version"]).lower().lstrip("v") not in (
                "1.0",
                "1",
            ):
                continue
            entry = [n for n in stub.body if isinstance(n, ast.FunctionDef)]
            if extra:
                if len(entry) <= 1:
                    continue
                imports = {
                    a.name
                    for n in suite.body
                    if isinstance(n, ast.ImportFrom) and n.module == "solution"
                    for a in n.names
                }
                if len(imports) != 1:
                    continue
                fn = next(iter(imports))
                if sum(x.name == fn for x in entry) != 1:
                    continue
            else:
                if len(entry) != 1:
                    continue
                fn = entry[0].name
            if not any(
                isinstance(n, ast.ImportFrom)
                and n.module == "solution"
                and any(a.name == fn for a in n.names)
                for n in suite.body
            ):
                continue
            tests = [
                n
                for n in suite.body
                if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
            ]
            if not all(not n.decorator_list and not n.args.args for n in tests):
                continue
            stratum = row["subset"]
        else:
            fn = row["entry_point"]
            tests = [
                n
                for n in ast.walk(suite)
                if isinstance(n, ast.FunctionDef) and n.name.startswith("test")
            ]
            if not any(isinstance(n, ast.ClassDef) for n in suite.body):
                continue
            stratum = (
                "numpy" if "numpy" in lib else "pandas" if "pandas" in lib else "stdlib"
            )
        counts["structured"] += 1
        if not tests or len(set(n.name for n in tests)) != len(tests):
            continue
        if not any(
            any(
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id == fn
                for n in ast.walk(t)
            )
            for t in tests
        ):
            continue
        if kod and not any(
            any(isinstance(n, ast.Assert) for n in ast.walk(t)) for t in tests
        ):
            continue
        if not fn.isidentifier() or fn.startswith("_"):
            continue
        counts["explicit_calls"] += 1
        origin = row["question_id" if kod else "task_id"]
        key = sha(encoded([name, origin]))
        pool[key] = dict(
            prompt=q,
            reference=dict(test=test, count=len(tests), entry=fn),
            family=guard.normal(q)
            if not kod
            else sha(encoded([fn, guard.normal(test)])),
            stratum=stratum,
            origin=origin,
            oracle=sol,
        )
    name = label
    counts["unique"] = len(pool)
    topics = collections.Counter()
    path = DATA / "full" / (name + ".controls.gz")
    # Stream the candidates, preserving reproducible order and a single gzip member.
    import tempfile

    with tempfile.TemporaryFile(dir=path.parent) as tmp:
        with gzip.GzipFile(fileobj=tmp, mode="wb", mtime=0, compresslevel=3) as out:
            for key in sorted(pool, key=lambda k: sha(encoded([20261221, k]))):
                v = pool.pop(key)
                topics[v["stratum"]] += 1
                out.write(json.dumps(v, ensure_ascii=False).encode() + b"\n")
        tmp.seek(0)
        raw = tmp.read()
    write(path, raw)
    print(name, counts, topics, flush=True)
    freeze(
        HERE / "checks/full" / (name + ".scope.json"),
        dict(counts=counts, panel=topics, sha256=sha(raw)),
    )


def candidates(name):
    from admit import digest

    path = DATA / "full" / (name + ".controls.gz")
    require(
        digest(path) == read(HERE / "checks/full" / (name + ".scope.json"))["sha256"]
    )
    with gzip.open(path, "rb") as rows:
        for raw in rows:
            yield json.loads(raw)


def cases(name):
    raw = (DATA / (name + ".controls.gz")).read_bytes()
    require(sha(raw) == read(HERE / "checks" / (name + ".scope.json"))["sha256"])
    return json.loads(gzip.decompress(raw))


def loader(name):
    flags = read(HERE / "checks" / (name + ".publisher.json"))["valid"]
    for row, ok in zip(cases(name), flags, strict=True):
        if not ok:
            yield "failed_or_weak_tests"
            continue
        oracle = row.pop("oracle")
        yield row, [oracle, row["reference"]["test"]]


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[2:]:
        if sys.argv[1] == "scope":
            collect(name)
        else:
            build(name, lambda name=name: loader(name), name)
