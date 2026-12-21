"""Verify publisher solve() in a model-free guest. Never execute any publisher code on the host."""

import ast
import gzip
import json
import math
import os
import re
import sys
from admit import (
    DATA,
    HERE,
    hf,
    require,
    sha,
    encoded,
    freeze,
    read,
    build,
    guard,
    reject,
)
from probe import verify

UNITS = {
    "m",
    "m/s",
    "N",
    "m/s^2",
    "kg",
    "J",
    "rad/s",
    "degrees",
    "s",
    "W",
    "rad/s^2",
    "N/m",
}
RUNNER = b"""import json,gzip,contextlib,io,math,pathlib,builtins
rows=json.loads(gzip.decompress(pathlib.Path("/tests/refs.gz").read_bytes()))
output=[]
for code,expect in rows:
    g={}
    try:
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            exec(compile(code,"reference","exec"),g)
            a=float(g["solve"]())
            b=float(g["solve"]())
        ok=math.isfinite(a) and a==b and math.isclose(a,expect,rel_tol=1e-10,abs_tol=1e-12)
    except Exception:
        ok=False
    output.append(ok)
path=pathlib.Path("/logs/verifier/result.json")
path.parent.mkdir(parents=True,exist_ok=True)
path.write_text(json.dumps(output))
"""


def allowed(code):
    tree = ast.parse(code)
    functions = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    if "solve" not in functions or not all(
        isinstance(n, (ast.FunctionDef, ast.Import)) for n in tree.body
    ):
        return False
    for n in ast.walk(tree):
        if isinstance(n, ast.alias) and n.name != "math":
            return False
        if isinstance(n, ast.Name) and n.id.startswith("__"):
            return False
        if isinstance(n, ast.Attribute) and (
            n.attr.startswith("_")
            or not isinstance(n.value, ast.Name)
            or n.value.id != "math"
        ):
            return False
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Attribute):
                continue
            if not isinstance(n.func, ast.Name) or n.func.id not in functions | {
                "abs",
                "float",
                "int",
                "ValueError",
                "sum",
                "len",
                "round",
                "min",
                "max",
                "print",
                "Exception",
            }:
                return False
    return True


def raw():
    for i, line in enumerate(next(hf("mechanics")).open("rb")):
        row = json.loads(line)
        if len(row["formula_ids"]) not in (2, 3):
            yield "outside_2_3"
            continue
        unit = row["variables"][row["unknown_var"]]["unit"]
        if unit not in UNITS:
            yield "outside_units"
            continue
        if (
            not allowed(row["code"])
            or reject(row["word_problem"])
            or guard.CODE.search(row["word_problem"])
        ):
            yield "unsupported_reference_or_content"
            continue
        n = float(row["execution_result"])
        if not (1e-7 < abs(n) < 1e10):
            yield "unstable_scale"
            continue
        yield i, row, n, unit


def verify_reference():
    items = [[r[1]["code"], r[2]] for r in raw() if not isinstance(r, str)]
    data = gzip.compress(encoded(items), mtime=0)
    flags = verify("mechanics-solve", {"runner.py": RUNNER, "refs.gz": data})
    require(len(flags) == len(items) and all(type(x) is bool for x in flags))
    freeze(DATA / "mechanics.flags", flags)
    summary = dict(
        programs=len(flags),
        both_pass=sum(flags),
        sha256=sha(data),
        flags=sha(encoded(flags)),
    )
    freeze(HERE / "checks/mechanics.publisher.json", summary)
    print(summary)


def loader():
    flags = read(DATA / "mechanics.flags")
    require(
        sha(encoded(flags)) == read(HERE / "checks/mechanics.publisher.json")["flags"]
    )
    it = iter(flags)
    for r in raw():
        if isinstance(r, str):
            yield r
            continue
        i, x, n, unit = r
        if not next(it):
            yield "reference_failed"
            continue
        ids = sorted(x["formula_ids"])
        yield (
            dict(
                origin=str(i),
                prompt=x["word_problem"],
                reference=dict(answer=n, unit=unit),
                family=json.dumps(ids),
                stratum=str(len(ids)) + "-formula",
            ),
            [x["code"], x["signature"]],
        )
    require(next(it, None) is None)


if __name__ == "__main__":
    os.umask(0o077)
    if not (HERE / "checks/mechanics.publisher.json").exists():
        verify_reference()
    build("mechanics", loader, "mechanics")
