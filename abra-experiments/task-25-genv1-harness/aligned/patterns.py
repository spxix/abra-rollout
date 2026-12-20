"""Paired transitions and event-to-task projections. Never infer a score for missing work."""

import sys
from collections import Counter

import effects as fx
from study import LABELS, OUT, cohort, freeze, read, require

DATA = fx.DATA
ARMS = ("pi-kd", "gen", "t23", "pi-bio")


def index(rows):
    d = {x["key"]: x for x in rows}
    require(len(d) == len(rows))
    return d


def snapshot():
    data = {
        k: read(DATA / f"baseline-{name}.json")
        for k, name in zip(ARMS, ("kd", "genv1", "t23"))
    }
    for k in LABELS:
        _, c = cohort(k)
        data[k] = read(
            c / ("kept.json" if (c / "kept.json").is_file() else "pilot.json")
        )
    require(sum(len(data[k]) for k in LABELS) == 149)
    return data


def projections(data, preview):
    base = index(data["pi-kd"])
    scores = {k: index(rows) for k, rows in data.items()}
    require(len(base) == 113)
    for name, rows in scores.items():
        for key, v in rows.items():
            require(
                (name == "t23" or v["checked"])
                and v["sample"] == 1
                and v["score"] in (0, 1)
            )
            require(all(v[k] == base[key][k] for k in ("protocol", "case", "sample")))
    events = {
        k: index(read(DATA / f"checkpoints-{name}.json"))
        for k, name in zip(ARMS, ("kd", "genv1", "t23"))
    }
    if preview:
        a = [read(p) for p in (OUT / "checks/pi").glob("*.json")]
        events["pi-bio"] = index([r for r in a if r["key"] in scores["pi-bio"]])
    else:
        events["pi-bio"] = index(read(DATA / "pi-checkpoints.json"))
    for name, rows in events.items():
        require(set(rows) == set(scores[name]))
        for key, v in rows.items():
            r = scores[name][key]
            require(
                all(
                    v[k] == r[k]
                    for k in ("case", "score", "sample", "compact", "label", "identity")
                )
            )
    return scores, events


def change(r):
    steps = [w for w in r["windows"] if w["kind"] == "read"]
    counts = [sum(sum(w[side]) for w in steps) for side in ("left", "right")]
    return [*counts, 5 * len(steps)]


def repeated(rows):
    eligible = [change(v) for v in rows if change(v)[2]]
    diffs = [(b - a) / count for a, b, count in eligible]
    return {
        "n": len(diffs),
        "more": sum(t > 0 for t in diffs),
        "less": sum(t < 0 for t in diffs),
        "counts": [sum(v[i] for v in eligible) for i in range(3)],
        "pp": round(100 * sum(diffs) / len(diffs), 3) if diffs else None,
        "ci": fx.ci(diffs),
    }


def handoff(row):
    if not row["cuts"]:
        return "none"
    c = row["cuts"][-1]
    if not c.get("next"):
        return "end"
    if c["already"]:
        return "prior"
    if not c["in_context"]:
        return "missing"
    return "acted" if c["post_commit"] else "idle"


def partition(rows):
    tag = Counter()
    for r in rows:
        category = handoff(r)
        tag[category] += 1
        if category == "acted":
            tag[category + "_" + r["label"]] += 1
    return tag


def compare(scores, events):
    selected = list(scores["pi-bio"])

    def paired(k, l, keys):
        a, b = [[scores[n][t] for t in keys] for n in (k, l)]
        return {
            "n": len(keys),
            "score": [sum(v["score"] for v in z) for z in (a, b)],
            "together": fx.subset(
                a, b, lambda x, y: fx.delivered(x) and fx.delivered(y)
            ),
            "one": fx.subset(
                a, b, lambda x, y: fx.delivered(x) and not fx.delivered(y)
            ),
            "other": fx.subset(
                a, b, lambda x, y: fx.delivered(y) and not fx.delivered(x)
            ),
            "none": fx.subset(
                a, b, lambda x, y: not fx.delivered(y) and not fx.delivered(x)
            ),
            "timeout_old": fx.subset(a, b, lambda x, y: y["label"] == "timeout"),
            "change": fx.paired(a, b),
            "lost": Counter(
                x["label"] for x, y in zip(a, b) if x["score"] < y["score"]
            ),
            "recovered": Counter(
                y["label"] for x, y in zip(a, b) if x["score"] > y["score"]
            ),
        }

    out = {}
    for k in ARMS[:-1]:
        row = paired("pi-bio", k, selected)
        require(
            row["change"]["delta"]
            == sum(v["score"] for v in scores["pi-bio"].values()) - row["score"][1]
        )
        changes = [
            row[t]["score"][0] - row[t]["score"][1]
            for t in ("together", "one", "other", "none")
        ]
        require(sum(changes) == row["change"]["delta"] and changes[-1] == 0)
        out[k] = row
    moved = {}
    for key in ("gen", "t23"):
        pairs = []
        for t in selected:
            (a, b) = [change(events[n][t]) for n in ("pi-bio", key)]
            if a[2] and b[2]:
                pairs.append((a[1] - a[0]) / a[2] - (b[1] - b[0]) / b[2])
        moved[key] = {
            "n": len(pairs),
            "pp": round(100 * sum(pairs) / len(pairs), 3) if pairs else None,
            "ci": fx.ci(pairs),
        }
    return {
        "matched": out,
        "repeat": {k: repeated(v.values()) for k, v in events.items()},
        "paired_repeat": moved,
        "commit": {k: partition(v.values()) for k, v in events.items()},
    }


if __name__ == "__main__":
    preview = "--preview" in sys.argv
    data = snapshot() if preview else fx.load()
    x = compare(*projections(data, preview))
    for k, v in x["matched"].items():
        print(
            k,
            v["score"],
            v["change"]["win"],
            v["change"]["loss"],
            v["together"],
            v["one"]["score"],
            v["other"]["score"],
            v["timeout_old"]["score"],
        )
    print(x["repeat"], x["paired_repeat"])
    print(x["commit"])
    if not preview:
        freeze(DATA / "pi-transitions.json", x)
