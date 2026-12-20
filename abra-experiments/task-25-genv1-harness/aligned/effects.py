"""Account for matched outcomes, delivery and uncertainty. The unit of resampling is a task."""

from collections import Counter
from math import comb
from statistics import median
import sys

import numpy as np
from study import OUT, freeze, read, require

DATA = OUT / "results"
PROGRAMS = ("pi", "dsh", "mini", "agy")
N = 113
SEED = 251220
B = 20000


def ci(values, scale=100):
    if not values:
        return None
    x = np.array(values, dtype=float)
    rng = np.random.default_rng(SEED)
    idx = rng.integers(len(values), size=(B, len(values)), dtype=np.int32)
    return [
        round(float(v) * scale, 4) for v in np.quantile(x[idx].mean(1), [0.025, 0.975])
    ]


def paired(a, b):
    require([r["key"] for r in a] == [r["key"] for r in b])
    delta = [r["score"] - s["score"] for r, s in zip(a, b, strict=True)]
    w = delta.count(1)
    l = delta.count(-1)
    p = min(1, 2 * sum(comb(w + l, i) for i in range(min(w, l) + 1)) / 2 ** (w + l))
    return dict(
        n=len(delta),
        win=w,
        loss=l,
        same_pass=sum(x["score"] * y["score"] for x, y in zip(a, b, strict=True)),
        delta=w - l,
        ci=ci(delta),
        p=p,
    )


def med(v):
    a = [x for x in v if x is not None]
    return round(median(a), 3) if a else None


def delivered(r):
    p = r["patch"]
    return bool(
        p.get("patch_bytes")
        and p.get("verify")
        and r["label"] not in ("timeout", "length", "empty_patch")
    )


def split(r):
    if r["score"]:
        return "correct"
    if r["label"] != "tests_failed":
        return r["label"]
    p = r["patch"]
    if p.get("f2p") and p.get("p2p"):
        fail, regress = (v[0] < v[1] for v in (p["f2p"], p["p2p"]))
        if fail and regress:
            return "both"
        if fail:
            return "fix"
        if regress:
            return "regress"
    return "unclassified_tests"


def subset(a, b, test):
    x = [(u, v) for u, v in zip(a, b, strict=True) if test(u, v)]
    return dict(
        n=len(x),
        score=[sum(r[k]["score"] for r in x) for k in (0, 1)],
        wins=[sum(r[k]["score"] > r[1 - k]["score"] for r in x) for k in (0, 1)],
    )


def describe(rows):
    length = len(rows)
    score = sum(x["score"] for x in rows)
    submitted = [x for x in rows if delivered(x)]
    require(score == sum(x["score"] for x in submitted))
    v = [x["timing"] for x in rows]
    heads = [t for x in rows for t in x["headers_ms"]]
    return dict(
        n=length,
        score=score,
        labels=Counter(x["label"] for x in rows),
        timeout=sum(x["label"] == "timeout" for x in rows),
        failure=Counter(map(split, rows)),
        stopped=Counter(x["term"] for x in rows),
        submitted=len(submitted),
        empty_dirty=sum(
            r["label"] == "empty_patch" and bool(r["patch"].get("worktree_bytes"))
            for r in rows
        ),
        compact=sum(x["compact"] for x in rows),
        touched=sum(x["compact"] > 0 for x in rows),
        touched_pass=sum(x["score"] for x in rows if x["compact"]),
        repeat=sum(x["compact"] >= 2 for x in rows),
        minutes=med(x["solve_ms"] / 60000 for x in rows),
        ordinary_minutes=med(
            x["solve_ms"] / 60000 for x in rows if x["label"] != "timeout"
        ),
        generation_minutes=med(x["elapsed"] / 60000 for x in v),
        calls=med(x["calls"] for x in rows),
        turns=med(x["turns"] for x in rows),
        output=med(x["output"] for x in rows),
        output_total=sum(x["output"] for x in rows),
        rate=med(x["long_rate"][0] for x in v if x["long_rate"]),
        speed_n=sum(bool(x["long_rate"]) for x in v),
        wait=med(t / 1000 for t in heads),
        p95=round(float(np.quantile(heads, 0.95)) / 1000, 3) if heads else None,
        first_s=med(x["first_ms"][0] / 1000 for x in v if x.get("first_ms")),
        slow=sum(t > 10000 for t in heads),
        observed_headers=len(heads),
        missing_usage=sum(x.get("missing_usage", 0) for x in rows),
        first=min(x["begin"] for x in v),
        last=max(x["end"] or 0 for x in v),
    )


def load():
    data = {
        "pi-kd": read(DATA / "baseline-kd.json"),
        "gen": read(DATA / "baseline-genv1.json"),
        "t23": read(DATA / "baseline-t23.json"),
    }
    for h in PROGRAMS:
        for m in ("kd", "bio"):
            k = f"{h}-{m}"
            if k not in data:
                data[k] = read(DATA / (k + ".json"))
    ids = set()
    keys = [r["key"] for r in data["pi-kd"]]
    require(len(set(keys)) == N)
    for key, rows in data.items():
        require(len(rows) == N and {r["key"] for r in rows} == set(keys))
        d = {r["key"]: r for r in rows}
        data[key] = [d[k] for k in keys]
        for r, ref in zip(data[key], data["pi-kd"], strict=True):
            require(all(r[k] == ref[k] for k in ("sample", "case", "protocol")))
            require(
                r["score"] in (0, 1)
                and r["sample"] == 1
                and (r["label"] == "correct") == bool(r["score"])
            )
            for f in ["run", "session", "task"]:
                ident = (f, r["identity"][f])
                require(ident not in ids or (f == "run" and key == "pi-kd"))
                ids.add(ident)
    return data


def analyze(data):
    stats = {k: describe(rows) for k, rows in data.items()}
    summary = {}
    p0 = data["pi-kd"]
    p1 = data["pi-bio"]
    for h in PROGRAMS:
        a = data[h + "-kd"]
        b = data[h + "-bio"]
        all4 = list(zip(p0, p1, a, b, strict=True))
        contribution = [
            x["score"] - y["score"] - v["score"] + w["score"] for x, y, v, w in all4
        ]
        net = Counter(
            f"{int(w['score'] - y['score']):+}/{int(v['score'] - x['score']):+}"
            for x, y, v, w in all4
        )
        useful = [t for t in all4 if all(v["label"] != "timeout" for v in t)]
        summary[h] = dict(
            gap=paired(a, b),
            bio=paired(b, p1),
            kd=paired(a, p0),
            gain=sum(contribution),
            gain_ci=ci(contribution),
            joint=net,
            no_timeout=subset(
                a, b, lambda u, v: u["label"] != "timeout" and v["label"] != "timeout"
            ),
            both_sent=subset(a, b, lambda u, v: delivered(u) and delivered(v)),
            all_four=dict(
                n=len(useful),
                score=[sum(t[k]["score"] for t in useful) for k in range(4)],
            ),
            bio_both_sent=subset(b, p1, lambda u, v: delivered(u) and delivered(v)),
            bio_no_timeout=subset(
                b, p1, lambda u, v: u["label"] != "timeout" and v["label"] != "timeout"
            ),
            lower=sum(r["score"] for r in a)
            - sum(r["score"] + (r["label"] == "timeout") for r in b),
            upper=sum(r["score"] + (r["label"] == "timeout") for r in a)
            - sum(r["score"] for r in b),
        )
        require(
            summary[h]["gain"] == summary[h]["bio"]["delta"] - summary[h]["kd"]["delta"]
        )
    history = {}
    for n in ["gen", "t23"]:
        prior = data[n]
        history[n] = dict(
            total=paired(p1, prior),
            previous_timeout=subset(p1, prior, lambda u, v: v["label"] == "timeout"),
            both_delivered=subset(
                p1, prior, lambda u, v: delivered(u) and delivered(v)
            ),
            no_timeout=subset(
                p1,
                prior,
                lambda u, v: u["label"] != "timeout" and v["label"] != "timeout",
            ),
            retained=Counter(
                f"{int(x['score'])}/{int(y['score'])}/{int(z['score'])}"
                for x, y, z in zip(p0, prior, p1, strict=True)
            ),
        )
    return dict(
        cases=N, repeats=B, seed=SEED, columns=stats, matched=summary, history=history
    )


if __name__ == "__main__":
    if "--test" in sys.argv:
        a, b = [read(DATA / f"baseline-{n}.json") for n in ("kd", "t23")]
        assert describe(a)["score"] == 92 and describe(b)["score"] == 43
        assert paired(a, b)["delta"] == 49
        assert paired(a, a)["ci"] == [0, 0] and paired(a, a)["p"] == 1
        assert len(set(r["case"] for r in a + b)) == 113
        print("paired checks passed")
    else:
        data = load()
        x = analyze(data)
        freeze(DATA / "effects.json", x)
        for k, d in x["columns"].items():
            print(k, d["score"], d["labels"])
