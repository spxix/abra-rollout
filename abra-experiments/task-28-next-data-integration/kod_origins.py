"""Bind rewritten questions to the publisher's original instruction and testing interface."""

import ast, os, collections, json
from itertools import batched
from admit import read, digest, encoded, freeze, guard, sha, require, pool, HERE
from filters import sensitive
from full_pool import screened, STORE, CHECK
from expand import identity, OLD
from compatibility import records


def check():
    before = {
        r["id"]: r["family"]
        for r in map(json.loads, pool.records("kodcode", OLD["pools"]["kodcode"]))
    }
    parent = {}
    links = {}

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def combine(k, labels):
        for label in labels:
            found = links.setdefault(label, k)
            a, b = root(found), root(k)
            if a != b:
                parent[max(a, b)] = min(a, b)

    def implementation(text):
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
                and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                del node.body[0]
        return sha(ast.dump(tree).encode())

    for name in ("kodcode", "kodcode_extra"):
        for r in screened(name):
            k = r["id"]
            require(k not in parent)
            parent[k] = k
            combine(
                k,
                [
                    ("oracle", implementation(r["oracle"])),
                    ("suite", r["family"]),
                    *(("prompt", x) for x in guard.keys(r["prompt"])),
                ],
            )
    counts = collections.Counter(
        panel=len(parent), before_origin=len({root(i) for i in parent})
    )
    origins = {}
    blocked = set()
    match = guard.mapped()

    def cases():
        for r in records("kodcode", ["question_id", "metadata", "subset", "version"]):
            if r["subset"] not in ("Algorithm", "Data_Structure") or str(
                r["version"]
            ).lower().lstrip("v") not in ("1.0", "1"):
                continue
            counts["scope"] += 1
            k = identity("kodcode", r["question_id"])
            if k not in parent:
                continue
            m = r["metadata"]
            original = m["original_instruction"]
            require(isinstance(original, str))
            names = (
                [("original", x) for x in guard.keys(original)]
                if original.strip()
                else []
            )
            if m["prompt_id"]:
                names.append(("publisher", m["prompt_id"]))
            combine(k, names)
            require(k not in origins)
            origins[k] = sha(
                encoded([m["prompt_id"], m["seed_ids"], m["row_id"], original])
            )
            if original.strip():
                yield k, original
            else:
                counts["no_original_text"] += 1

    for part in batched(cases(), 128):
        for (key, original), flags in zip(
            part, match([(s, []) for k, s in part]), strict=True
        ):
            if any(flags) or guard.CODE.search(original) or sensitive(original):
                blocked.add(key)
                counts[
                    ("old", "blacklist", "documents")[flags.index(1)]
                    if any(flags)
                    else "sensitive"
                ] += 1
    require(origins.keys() == parent.keys())
    exclude = {root(k) for k in blocked}
    anchors = {root(k): v for k, v in before.items()}
    counts.update(
        blocked_families=len(exclude),
        pilot_pool_overlap=len(set(anchors) & exclude),
        distinct_pilot_origins=len(anchors),
        families=len({root(k) for k in parent}),
    )
    print("kodcode", dict(counts), flush=True)
    require(len(anchors) == len(before) and not set(anchors) & exclude)
    table = {
        k: dict(
            origin=origins[k],
            family=anchors.get(root(k), sha(root(k).encode())),
            blocked=root(k) in exclude,
        )
        for k in sorted(parent)
    }
    dest = STORE / "kodcode.origins.json"
    freeze(dest, table)
    freeze(
        CHECK / "kodcode.origins.json",
        dict(
            counts=counts,
            sha256=digest(dest),
            screen=[
                digest(CHECK / (k + ".screen.json"))
                for k in ("kodcode", "kodcode_extra")
            ],
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    check()
