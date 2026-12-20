"""Compute paired objective recall on the exact same edited files and visible test output."""

from statistics import median
from summaries import (
    OLD,
    OUT,
    PRIVATE,
    ROWS,
    history,
    setup,
    read,
    freeze,
    require,
    saved,
    sha,
)


def project():
    setup()
    code = (OLD / "audit.py").read_text().split("def collect():")[0]
    code += "\n" + (OLD / "transfer.py").read_text().split("def run(paired=False):")[0]
    code += """
root,rows=json.load(sys.stdin)
out=[annotate(root,r,choices) for r,choices in rows]
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    out = {}
    for arm in history.ARMS:
        rows = {v["key"]: v for v in history.cases(arm)}
        orig = read(OLD / "transfer/paired" / f"{arm}.json")
        items = []
        for i, row in enumerate(ROWS):
            if row["arm"] != arm:
                continue
            r = read(OUT / "pairs" / f"{i:02}.json")
            require(
                r["key"] == row["key"] and r["cut"] == row["cut"] and r["arm"] == arm
            )
            values = {}
            for name, rec in r["results"].items():
                if name == "bio":
                    p = PRIVATE / "pairs" / f"{i:02}-bio.json"
                    require(p.resolve() == p and p.stat().st_mode & 0o777 == 0o600)
                    body = read(p)["text"]
                    require(sha(body.encode()) == rec["hash"])
                    values[name] = body if rec["stop"] == "stop" else ""
                else:
                    values[name] = saved(i, name, rec)
            items.append((rows[row["key"]], {str(row["cut"]): values}))
        require(len(items) == 10)
        for (row, _), cuts in zip(items, history.remote(code, items), strict=True):
            (old,) = orig[row["key"]]
            (v,) = [c for c in cuts if "bio" in c]
            require({k: t for k, t in v.items() if k != "bio"} == old)
            out[row["key"]] = v
    require(len(out) == 50)
    ordered = [dict(key=r["key"], arm=r["arm"], **out[r["key"]]) for r in ROWS]
    freeze(OUT / "results/paired-features.json", ordered)
    return ordered


if __name__ == "__main__":
    items = project()
    complete = [
        r for r in items if all(r[k]["chars"] > 0 for k in ("bio", "gen", "kd"))
    ]
    for rows in (items, complete):
        for k in ("bio", "gen", "kd"):
            data = [r[k] for r in rows]

            def n(v, data=data):
                return sum(a[v] for a in data)

            print(
                len(rows),
                k,
                median(a["chars"] for a in data),
                n("needs_commit"),
                n("named"),
                n("edits"),
                n("count_kept"),
                n("counts"),
                n("error_kept"),
                n("errors"),
            )
