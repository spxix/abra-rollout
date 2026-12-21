"""Select original olympiad problems with a checkable alternative integer construction."""

from admit import (
    DATA,
    HERE,
    RAW,
    archive,
    guard,
    read,
    build,
    require,
    freeze,
    write,
    sha,
    digest,
    encoded,
)
from probe import verify
import ast, sys, os, json, re, io, zipfile


def package():
    root = RAW / "mathconstruct"
    entries = []
    files = {}
    with archive("mathconstruct") as tar:
        for f in tar:
            if (
                not f.isfile()
                or "/src/math_construct/" not in f.name
                or not f.name.endswith(".py")
                or "/llm/" in f.name
            ):
                continue
            path = f.name.split("/src/", 1)[1]
            data = tar.extractfile(f).read()
            if path == "math_construct/problems/__init__.py":
                # Do not auto-import unrelated, backup or unsupported modules.
                files[path] = b""
                continue
            if not "/problems/" in path or path.endswith(
                ("/problem.py", "/templates.py")
            ):
                files[path] = data
                continue
            if (
                "/backups/" in path
                or guard.CODE.search(data.decode())
                or b"scipy" in data
            ):
                continue
            tree = ast.parse(data)
            for klass in tree.body:
                if not isinstance(klass, ast.ClassDef):
                    continue
                for call in ast.walk(klass):
                    if (
                        not isinstance(call, ast.Call)
                        or not isinstance(call.func, ast.Name)
                        or call.func.id != "ProblemConfig"
                    ):
                        continue
                    params = {
                        k.arg: k.value.value
                        for k in call.keywords
                        if isinstance(k.value, ast.Constant)
                    }
                    years = re.findall(r"\b(?:19|20)\d\d\b", params.get("source") or "")
                    if (
                        not all(params.get(k) for k in ("problem_url", "solution_url"))
                        or not years
                        or not all(1998 <= int(y) <= 2024 for y in years)
                    ):
                        continue
                    entries.append([path[:-3].replace("/", "."), klass.name])
                    files[path] = data
    for wheel in sorted((root / "wheels").glob("*.whl")):
        with zipfile.ZipFile(wheel) as z:
            for entry in z.namelist():
                if entry.endswith("/") or ".dist-info/" in entry:
                    continue
                require(not entry.startswith("/") and ".." not in entry.split("/"))
                files[entry] = z.read(entry)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for key, data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(key), data, compress_type=zipfile.ZIP_DEFLATED)
    write(DATA / "checks.zip", stream.getvalue())
    return entries


def panel():
    entries = package()
    runner = HERE.parents[1] / "general-rollout/benchmarks/mathconstruct/runner.py"
    if not runner.exists():
        runner = DATA / "staging/mathconstruct/runner.py"
    files = {
        "input.json": encoded(dict(entries=entries)),
        "checks.zip": (DATA / "checks.zip").read_bytes(),
        "runner.py": runner.read_bytes(),
    }
    result = verify("construct-templates", files, timeout=1000)
    print(len(entries), result.get("counts"), result.get("error"), flush=True)
    freeze(DATA / "construction.json", result)
    freeze(
        HERE / "checks/mathconstruct.publisher.json",
        dict(
            count=len(entries),
            counts=result.get("counts"),
            error=result.get("error"),
            sha256=digest(DATA / "construction.json"),
            files={k: sha(v) for k, v in files.items()},
            wheels={
                w.name: digest(w)
                for w in sorted((RAW / "mathconstruct/wheels").glob("*.whl"))
            },
        ),
    )


def loader():
    for x in read(DATA / "construction.json")["examples"]:
        prompt = x["prompt"]
        if not prompt or re.search(
            r"(?i)\b(?:prove|proof|show that|why|justify|find all|smallest|largest|minimum|maximum)\b",
            prompt,
        ):
            yield "open_requirement"
            continue
        yield (
            dict(
                origin=x["entry"],
                family=guard.normal(prompt),
                prompt=prompt,
                stratum="integer_list",
                reference=dict(entry=x["entry"]),
            ),
            [json.dumps(x["gold"])],
        )


if __name__ == "__main__":
    os.umask(0o077)
    panel()
    if read(DATA / "construction.json").get("examples"):
        build("mathconstruct", loader, "mathconstruct")
        freeze(
            HERE / "checks/mathconstruct.controls.json",
            dict(
                sha256=read(HERE / "checks/mathconstruct.json")["sha256"],
                evidence=digest(HERE / "checks/mathconstruct.publisher.json"),
            ),
        )
