"""Measure release coverage and object kinds without exposing olympiad examples."""

import ast, io, zipfile, re, os, collections
from admit import (
    archive,
    guard,
    require,
    sha,
    digest,
    freeze,
    encoded,
    DATA,
    RAW,
    write,
)
from full_pool import CHECK, STORE
from construction import package
from probe import verify


def bundle():
    current = set(map(tuple, package()))
    summary = collections.Counter()
    configs = collections.Counter()
    entries = []
    files = {}
    with archive("mathconstruct") as t:
        for f in t:
            if not f.isfile():
                continue
            if f.name.endswith(".yaml") and "/configs/" in f.name:
                cfg = t.extractfile(f).read().decode()
                n = re.search(r"n_variations:\s*(\d+)", cfg)
                if n:
                    configs[
                        f.name.split("/configs/")[1].split("/")[0]
                        + ("_explicit" if "n_try_variations:" in cfg else "_default")
                        + ":"
                        + n[1]
                    ] += 1
            if (
                "/src/math_construct/problems/" not in f.name
                or not f.name.endswith(".py")
                or "/backups/" in f.name
            ):
                continue
            path = f.name.split("/src/")[1]
            z = t.extractfile(f).read()
            for k in ast.parse(z).body:
                if not isinstance(k, ast.ClassDef):
                    continue
                for a in ast.walk(k):
                    if (
                        not isinstance(a, ast.Call)
                        or not isinstance(a.func, ast.Name)
                        or a.func.id != "ProblemConfig"
                    ):
                        continue
                    summary["active"] += 1
                    params = {
                        v.arg: v.value.value
                        for v in a.keywords
                        if isinstance(v.value, ast.Constant)
                    }
                    years = re.findall(
                        r"(?<!\d)(?:19|20)\d\d(?!\d)", params.get("source") or ""
                    ) or re.findall(r"(?:19|20)\d\d", path.split("/")[-1])
                    if (
                        not years
                        or not all(1998 <= int(y) <= 2024 for y in years)
                        or not params.get("problem_url")
                        or guard.CODE.search(z.decode())
                    ):
                        summary["untraceable"] += 1
                        continue
                    entry = (path[:-3].replace("/", "."), k.name)
                    scipy = b"scipy" in z
                    if entry not in current:
                        files[path] = z
                    entries.append((entry, scipy))
                    summary[
                        "baseline"
                        if entry in current
                        else "scipy"
                        if scipy
                        else "additional"
                    ] += 1
    require(current <= {k for k, _ in entries})
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for k, v in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(k), v, compress_type=zipfile.ZIP_DEFLATED)
    dst = STORE / "construct-supplement.zip"
    write(dst, stream.getvalue())
    freeze(
        CHECK / "mathconstruct.scope.json",
        dict(counts=summary, configs=configs, bundle=digest(dst)),
    )
    return entries


DIAGNOSTIC = """
import json,signal,collections,sys,zipfile,importlib
from pathlib import Path
root=Path('/tmp/mathconstruct')
for f in ('checks.zip','extra.zip'):
    with zipfile.ZipFile('/tests/'+f) as z:z.extractall(root)
sys.path.insert(0,str(root))
def timeout(*_):raise TimeoutError()
signal.signal(signal.SIGALRM,timeout)
def kind(x):
    if isinstance(x,(list,tuple,set)):return type(x).__name__+'('+','.join(sorted({kind(y) for y in x}))+')'
    return type(x).__name__
counts=collections.Counter()
for entry,scipy in json.loads(Path('/tests/input.json').read_bytes()):
    signal.alarm(25)
    try:
        p=getattr(importlib.import_module(entry[0]),entry[1]).get_original()
        v=p.get_solution()
        counts[('scipy:' if scipy else '')+kind(v)]+=1
    except Exception as e:counts[type(e).__name__]+=1
    finally:signal.alarm(0)
Path('/logs/verifier/result.json').write_text(json.dumps(counts))
"""

if __name__ == "__main__":
    os.umask(0o077)
    files = {
        "input.json": encoded(bundle()),
        "runner.py": DIAGNOSTIC.encode(),
        "checks.zip": (DATA / "checks.zip").read_bytes(),
        "extra.zip": (STORE / "construct-supplement.zip").read_bytes(),
    }
    result = verify("construct-type", files, timeout=1200, lane=9)
    print(result, flush=True)
    freeze(CHECK / "mathconstruct.types.json", result)


def libraries():
    import tarfile

    target = STORE / "construct-scipy.tar.xz"
    if not target.exists():
        wheels = list((RAW / "bigcode").glob("*/scipy-*.whl"))
        require(len(wheels) == 1)
        output = io.BytesIO()
        with (
            tarfile.open(fileobj=output, mode="w:xz", preset=4) as tar,
            zipfile.ZipFile(wheels[0]) as wheel,
        ):
            for record in sorted(wheel.infolist(), key=lambda r: r.filename):
                name = record.filename
                if record.is_dir() or {
                    "test",
                    "tests",
                    "benchmarks",
                    "__pycache__",
                } & set(name.split("/")):
                    continue
                require(not name.startswith("/") and ".." not in name.split("/"))
                item = tarfile.TarInfo(name)
                item.size = record.file_size
                with wheel.open(record) as raw:
                    tar.addfile(item, raw)
        write(target, output.getvalue())
        freeze(
            CHECK / "mathconstruct.scipy.json",
            dict(
                wheel=digest(wheels[0]),
                sha256=digest(target),
                size=target.stat().st_size,
            ),
        )
    return target.read_bytes()


def parser_bundle():
    # sympy.latex checks the version via importlib.metadata even when antlr imports successfully.
    with archive("mathconstruct") as tar:
        names = {
            f.name.split("/src/")[1][:-3].replace("/", ".")
            for f in tar
            if f.isfile()
            and "/src/math_construct/problems/" in f.name
            and f.name.endswith(".py")
            and b"latex2sympy_fixed" in tar.extractfile(f).read()
        }
    root = RAW / "mathconstruct/wheels"
    (wheel,) = root.glob("antlr4*.whl")
    original = STORE / "construct-supplement.zip"
    stream = io.BytesIO(original.read_bytes())
    with zipfile.ZipFile(stream, "a") as z, zipfile.ZipFile(wheel) as dist:
        for entry in dist.namelist():
            if entry.endswith(".dist-info/METADATA"):
                z.writestr(
                    zipfile.ZipInfo(entry),
                    dist.read(entry),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
    write(STORE / "construct-parser.zip", stream.getvalue())
    return names, stream.getvalue()
