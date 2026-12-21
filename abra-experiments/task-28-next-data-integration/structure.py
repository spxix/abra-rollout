"""Read only structural metadata from the pinned official original bundles."""

import ast
import collections
import io
import json
import os
import pickle
import re
import sys

from compatibility import finish
from admit import (
    RAW,
    HERE,
    DATA,
    SOURCE,
    archive,
    read,
    digest,
    require,
    sha,
    encoded,
    freeze,
)


def codefile(name, suffix):
    with archive(name) as t:
        found = [x for x in t if x.name.endswith("/" + suffix)]
        require(len(found) == 1)
        return t.extractfile(found[0]).read()


def distribution():
    key = "appworld"
    bundle = RAW / key / "data-0.2.0.bundle"
    require(digest(bundle) == read(SOURCE / key / "bundle.json")["sha256"])
    require(read(SOURCE / key / "git.json")["revision"].startswith("42b5bcf3"))
    # Use only the publisher's standard bundle list/read entrypoints and distributed defaults.
    constants = ast.parse(codefile(key, "src/appworld/common/constants.py"))
    opts = {
        n.targets[0].id: ast.literal_eval(n.value)
        for n in constants.body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id in {"PASSWORD", "SALT"}
    }
    src = ast.parse(codefile(key, "src/appworld/common/crypto.py"))
    src.body = [
        n
        for n in src.body
        if isinstance(n, ast.FunctionDef)
        and n.name
        in {
            "bundle_file_list",
            "bundle_file_path_to_content",
            "encryption_key",
            "decrypt_bytes",
        }
    ]
    scope = dict(
        os=os,
        ensure_file=lambda file: require(file == str(bundle) and bundle.is_file()),
    )
    exec(compile(src, "publisher_bundle_loader", "exec"), scope)
    args = (str(bundle), opts["PASSWORD"], opts["SALT"])
    return scope, args


def appworld():
    key = "appworld"
    scope, args = distribution()
    files = scope["bundle_file_list"](*args)
    parts = [
        f
        for f in files
        if f.endswith("/datasets/train.txt") or f == "datasets/train.txt"
    ]
    require(len(parts) == 1)
    items = scope["bundle_file_path_to_content"](*args, include_file_paths=parts)[
        parts[0]
    ].splitlines()
    groups = collections.Counter(x.split("_")[0] for x in items)
    c = collections.Counter()
    for item in items:
        fields = [x for x in files if f"tasks/{item}/" in x]
        c["with_task"] += any(x.endswith("specs.json") for x in fields)
        c["with_gold"] += any(x.endswith("solution.py") for x in fields)
        c["with_tests"] += any(x.endswith("evaluation.py") for x in fields)
        c["with_db"] += any("/dbs/" in x for x in fields)
    c.update(
        dict(
            files=len(files),
            train=len(items),
            scenarios=len(groups),
            triplets=sum(v == 3 for v in groups.values()),
        )
    )
    c["train_digest"] = sha(encoded(items))
    finish(key, c)


class Node:
    pass


class Passive(pickle.Unpickler):
    """Never load globals or run methods from the archive."""

    def find_class(self, module, name):
        if (
            module == "collie.constraints"
            and name
            in "InputLevel TargetLevel Count Position Constraint ForEach Relation Reduction All And".split()
        ):
            return type(name, (Node,), {})
        if module == "dill._dill" and name == "_eval_repr":
            return lambda value: None
        if module == "dill._dill" and name == "_load_type":

            def scalar_type(x):
                require(x in ("set", "SetType"))
                return set

            return scalar_type
        raise ValueError("unsupported serialized object")


def collie():
    raw = codefile("collie", "data/all_data.dill")
    return Passive(io.BytesIO(raw)).load()


def construction():
    stats = collections.Counter()
    with archive("mathconstruct") as t:
        for f in t:
            if (
                not f.isfile()
                or "/problems/" not in f.name
                or not f.name.endswith(".py")
            ):
                continue
            source = t.extractfile(f).read()
            tree = ast.parse(source)
            for call in ast.walk(tree):
                if not (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Name)
                    and call.func.id == "ProblemConfig"
                ):
                    continue
                stats["configs"] += 1
                params = {k.arg: k.value for k in call.keywords}
                src = params.get("source")
                if not isinstance(src, ast.Constant) or not isinstance(src.value, str):
                    continue
                years = re.findall(r"\b(?:19|20)\d\d\b", src.value)
                if not years or not all(1998 <= int(y) <= 2024 for y in years):
                    continue
                stats["dated"] += 1
                stats["both_links"] += all(
                    isinstance(params.get(k), ast.Constant) and bool(params[k].value)
                    for k in ("problem_url", "solution_url")
                )
                stats["checker"] += any(
                    isinstance(fn, ast.FunctionDef) and fn.name == "check"
                    for fn in ast.walk(tree)
                )
                stats["gold_generator"] += any(
                    isinstance(fn, ast.FunctionDef) and fn.name == "get_solution"
                    for fn in ast.walk(tree)
                )
    finish("mathconstruct", stats)


if __name__ == "__main__":
    os.umask(0o077)
    for fn in sys.argv[1:]:
        try:
            r = globals()[fn]()
            if r is not None:
                print(type(r).__name__, len(r))
        except Exception as exc:
            import traceback

            print(
                fn,
                type(exc).__name__,
                [
                    (os.path.basename(f.filename), f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-3:]
                ],
            )
