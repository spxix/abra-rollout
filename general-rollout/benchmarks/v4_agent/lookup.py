"""Index a frozen relation by its returned data fields. Accept case and spacing variants."""

import json, re, sys, unicodedata
from pathlib import Path


def norm(v):
    if type(v) not in (str, int):
        return None
    return " ".join(unicodedata.normalize("NFKC", str(v)).casefold().split())


def value(row, path):
    for part in path:
        row = row[part]
    return norm(row)


def select(tables, name, args):
    if name in tables and isinstance(args, dict):
        t = tables[name]
        fields = t["fields"]
        if fields.keys() == args.keys():
            rows = [
                r
                for r in t["rows"]
                if all(value(r, path) == norm(args[k]) for k, path in fields.items())
            ]
            if len(rows) == 1:
                return rows[0]
    return dict(error="No unique matching record in this snapshot.")


def render(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    tables = json.loads(Path(__file__).with_name("pages.json").read_bytes())
    if sys.argv[1] == "init":
        if not tables or not all(v["fields"] and v["rows"] for v in tables.values()):
            raise ValueError
    else:
        print(render(select(tables, sys.argv[1], json.load(sys.stdin))))
