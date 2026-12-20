"""Count observable checkpoint information, subsequent actions and blind paired judgments."""

from collections import Counter
from statistics import median, mean
import sys
from effects import DATA, OUT, read, require, freeze, ci


NAMES = ("kd", "gen", "bio")
FIELDS = ("goal", "state", "verification", "next", "commit", "error")


def ratio(a, b):
    require(0 <= a <= b)
    return [a, b]


def metrics(cuts):
    def n(k):
        return sum(c[k] for c in cuts)

    return dict(
        n=len(cuts),
        length=median(c["chars"] for c in cuts) if cuts else None,
        explicit=n("needs_commit"),
        cue=n("cue"),
        literal=n("literal"),
        next_step=n("next_step"),
        named=ratio(n("named"), n("edits")),
        counts=ratio(n("count_kept"), n("counts")),
        errors=ratio(n("error_kept"), n("errors")),
        latest=ratio(n("last_kept"), n("last_count")),
        tests=n("test_calls"),
        clipped=n("count_clipped"),
        completed=n("done_claim"),
    )


def natural(rows):
    require(len(rows) == len({r["key"] for r in rows}))
    cases = [r for r in rows if r["cuts"]]
    cuts = [c for r in cases for c in r["cuts"]]
    require(sum(r["compact"] for r in rows) == len(cuts))
    require(all(bool(c.get("complete_context")) == bool(c.get("next")) for c in cuts))
    last = [
        (r, r["cuts"][-1])
        for r in cases
        if r["cuts"][-1].get("next") and not r["cuts"][-1].get("already")
    ]

    def group(sub):
        return dict(
            n=len(sub),
            wins=sum(r["score"] for r in sub),
            commit=sum(bool(r["marks"]["commit"]) for r in sub),
            local_green=sum(bool(r["marks"]["local_green"]) for r in sub),
            edit=sum(bool(r["marks"]["impl"]) for r in sub),
        )

    delivery = {}
    for present in (True, False):
        subset = [(r, c) for r, c in last if bool(c["in_context"]) == present]
        delivery[str(present).lower()] = dict(
            n=len(subset),
            post=sum(bool(c["post_commit"]) for r, c in subset),
            wins=sum(r["score"] for r, c in subset),
        )
    repeats = {}
    for kind in ("read", "bash"):
        ws = [v for r in cases for v in r["windows"] if v["kind"] == kind]
        repeats[kind] = dict(
            windows=len(ws),
            base=len(ws) * 5,
            **{side: sum(sum(w[side]) for w in ws) for side in ("left", "right")},
        )
    return dict(
        total=group(rows),
        with_cut=group(cases),
        no_cut=group([r for r in rows if not r["cuts"]]),
        installed=sum(bool(c.get("next")) for c in cuts),
        before=median(c["before"] for c in cuts) if cuts else None,
        all=metrics(cuts),
        first=metrics([c for c in cuts if c["seq"] == 1]),
        updates=metrics([c for c in cuts if c["seq"] > 1]),
        retained=ratio(sum(c["kept"] for c in cuts), sum(c["carried"] for c in cuts)),
        filelist=ratio(sum(c["filelist"] for c in cuts), sum(c["known"] for c in cuts)),
        missing=sum(not c.get("in_context", False) for c in cuts if c.get("next")),
        new_user=sum(bool(c.get("new_user")) for c in cuts),
        repeated=repeats,
        last_not_yet_committed=delivery,
    )


def pairs():
    items = read(DATA / "paired-features.json")
    require(len(items) == len({v["key"] for v in items}) == 50)
    triples = [read(OUT / "pairs" / f"{i:02}.json") for i in range(len(items))]
    for item, rec in zip(items, triples, strict=True):
        require(rec["key"] == item["key"] and rec["cut"] == item["seq"])
        require(len({t["messages"] for t in rec["results"].values()}) == 1)
        for name, r in rec["results"].items():
            require(r["stop"] in ("stop", "length") and r["match"] and r["valid"])
            require(bool(item[name]["chars"]) == (r["stop"] == "stop"))
    group = {
        "all": items,
        "complete": [r for r in items if all(r[k]["chars"] for k in NAMES)],
        "first": [r for r in items if r["seq"] == 1],
        "update": [r for r in items if r["seq"] > 1],
    }
    out = {}
    for k, subset in group.items():
        out[k] = {}
        for name in NAMES:
            d = [v[name] for v in subset]
            out[k][name] = dict(**metrics(d), usable=sum(bool(v["chars"]) for v in d))
    return out


def blind(partial):
    orders = []
    double = []
    single = []
    observed = []
    for i in range(50):
        p = OUT / "reviews/kd" / f"{i:02}.json"
        if partial and not p.is_file():
            continue
        r = read(p)
        source = read(OUT / "pairs" / p.name)
        require(r["key"] == source["key"] and r["cut"] == source["cut"])
        a, b = r["ratings"]
        require(a["order"] == b["order"][::-1] and set(a["order"]) == set(NAMES))
        valid = []
        for report in [a, b]:
            record = report["record"]
            require(record["valid"] and record["match"])
            ratings = report["ratings"]
            orders.append(
                "valid"
                if ratings
                else "length"
                if record["stop"] == "length"
                else "format"
            )
            if ratings:
                require(set(ratings) == set(NAMES) and record["stop"] == "stop")
                valid.append(ratings)
        if valid:
            observed.append(valid)
        if len(valid) == 2:
            double.append(valid)
        if len(valid) == 1:
            single.append(valid)

    def aggregate(cases):
        out = {}
        for k in FIELDS:
            use = [
                pair
                for pair in cases
                if all(v[name][k] >= 0 for v in pair for name in NAMES)
            ]
            means = [
                {name: mean(v[name][k] for v in pair) for name in NAMES} for pair in use
            ]
            result = {
                name: round(mean(v[name] for v in means), 4) if means else None
                for name in NAMES
            }
            same = sum(
                all(v[name][k] == pair[0][name][k] for name in NAMES for v in pair)
                for pair in use
                if len(pair) == 2
            )
            out[k] = dict(
                n=len(use),
                scores=result,
                exact=ratio(same, sum(len(p) == 2 for p in use)),
            )
            for name in ("kd", "gen"):
                dif = [v["bio"] - v[name] for v in means]
                out[k][name] = dict(
                    above=sum(x > 0 for x in dif),
                    below=sum(x < 0 for x in dif),
                    ci=ci(dif, 1),
                )
        return out

    return dict(
        orders=Counter(orders),
        tasks=len(orders) // 2,
        single=len(single),
        double=len(double),
        missing=len(orders) // 2 - len(observed),
        both=aggregate(double),
        available=aggregate(observed),
    )


if __name__ == "__main__":
    partial = "--partial" in sys.argv
    out = dict(same_history=pairs(), judge=blind(partial), natural={})
    for name in ("kd", "genv1", "t23", "bio"):
        f = DATA / (
            "pi-checkpoints.json" if name == "bio" else "checkpoints-" + name + ".json"
        )
        if partial and not f.exists():
            rows = [
                read(p)
                for p in (
                    OUT / "checks" / ("pi" if name == "bio" else "prior-" + name)
                ).glob("*.json")
            ]
        else:
            rows = read(f)
            require(len(rows) == 113)
        out["natural"][name] = natural(rows)
        print(
            name,
            len(rows),
            out["natural"][name]["with_cut"],
            out["natural"][name]["all"]["n"],
        )
    print(out["judge"]["orders"])
    if not partial:
        require(out["judge"]["tasks"] == 50)
        freeze(DATA / "compact-impact.json", out)
