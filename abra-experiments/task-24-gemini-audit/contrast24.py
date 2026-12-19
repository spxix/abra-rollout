"""Fixed-exposure contrasts and negative controls. Keep original denominators."""

import csv
from collections import Counter
from statistics import median

from measure import CACHE, HERE, dump, read, sha
from paired import by_lane, delivered, feature, probe
from verdicts import decisions

LANES = ("kd", "genbio", "genv1")
UNITS = {"math": ("arxivmath", "apex"), "hle": ("hle_diamond",), "if": ("ifbench",)}


def score_check():
    data = by_lane(LANES)
    for line in (HERE / "results.sha256").read_text().splitlines():
        digest, name = line.split()
        assert sha((HERE / name).read_bytes()) == digest
    table = list(csv.DictReader((HERE / "scores.csv").read_text().splitlines()))
    assert (
        set(data["kd"]) == set(data["genv1"]) == set(data["genbio"])
        and len(data["kd"]) == 2679
    )
    for s in table:
        keys = [k for k, r in data["kd"].items() if r["unit"] == s["unit"]]
        assert len(keys) == int(s["n"])
        for lane in LANES:
            assert all(
                data[lane][k]["case"] == data["kd"][k]["case"]
                and data[lane][k]["sample"] == data["kd"][k]["sample"]
                for k in keys
            )
            assert sum(data[lane][k]["score"] for k in keys) == int(s[lane])
    return data


def prefixes(data, rows):
    out = {}
    for unit, teacher in [("deepswe", "swe_rebench"), ("office", "tmax")]:
        group = [k for k, r in data["kd"].items() if r["unit"] == unit]
        traces = {l: {k: feature(data[l][k], l) for k in group} for l in LANES}

        def summarize(seq, n):
            return {
                "n": len(seq),
                "read": sum("read" in flags for s in seq for _, flags in s[:n]),
                "read_rows": sum(
                    any("read" in flags for _, flags in s[:n]) for s in seq
                ),
                "errors": sum("error" in flags for s in seq for _, flags in s[:n]),
                "repeats": sum("repeat" in flags for s in seq for _, flags in s[:n]),
                "turn": median(s[n - 1][0] for s in seq) if seq else None,
            }

        for n in (10, 20, 40):
            # The three eval lanes use matched cases before any compression. Different teacher tasks use the same tool definitions.
            def before(t, n=n):
                return len(t.get("seq", [])) >= n and not any(
                    a < t["seq"][n - 1][0] for a in t.get("compact_at", [])
                )

            eligible = [k for k in group if all(before(traces[l][k]) for l in LANES)]

            def stats(keys, traces=traces, n=n):
                v = {
                    l: summarize([traces[l][k]["seq"] for k in keys], n) for l in LANES
                }
                for l in LANES:
                    v[l]["pass"] = sum(data[l][k]["score"] for k in keys)
                    if keys:
                        v[l]["thought"] = median(
                            sum(
                                q[0]
                                for q in traces[l][k]["turn_sizes"][
                                    : traces[l][k]["seq"][n - 1][0]
                                ]
                            )
                            for k in keys
                        )
                return v

            seq = [
                [
                    (
                        c["at"],
                        [c["kind"]]
                        + (["error"] if e else [])
                        + (["repeat"] if c.get("dup") else []),
                    )
                    for c, e in zip(r["calls"], r["error"], strict=True)
                ]
                for r in rows
                if r["domain"] == teacher
                and len(r["calls"]) >= n
                and not r["turns"][r["calls"][n - 1]["at"] - 1][6]
            ]
            w = {"teacher": summarize(seq, n), "matched": stats(eligible)}
            if n == 20:
                w["both_pass"] = stats(
                    [
                        k
                        for k in eligible
                        if data["kd"][k]["score"] == data["genv1"][k]["score"] == 1
                    ]
                )
                w["loss"] = stats(
                    [
                        k
                        for k in eligible
                        if data["kd"][k]["score"] > data["genv1"][k]["score"]
                    ]
                )
            out[unit + str(n)] = w
    return out


def profile(items, window):
    return {
        "n": len(items),
        "any": [sum(d[window][i] > 0 for d in items) for i in range(5)],
        "median": [median(d[window][i] for d in items) for i in range(5)]
        if items
        else [],
    }


def writer(data):
    raw = {l: read(CACHE / (l + ".json")) for l in (*LANES, "retry")}
    follow = probe("retry")
    assert all(len(raw[l]) == 1463 and raw[l].keys() == raw["kd"].keys() for l in LANES)
    for l, s in raw.items():
        for k, r in s.items():
            assert r["archive"] == (data[l] if l in LANES else follow)[k]["archive"]
    result = {}
    for label, units in UNITS.items():
        group = [k for k in raw["kd"] if data["kd"][k]["unit"] in units]
        for n in (4096, 16384):
            head, tail = "head" + str(n), "tail" + str(n)

            first = [
                k
                for k in group
                if min(raw[l][k]["chars"] for l in ("kd", "genv1")) >= n
            ]
            result[label + str(n) + "_opening"] = {
                "n": len(first),
                "hits": Counter(
                    "".join(str(int(raw[l][k][head][0] > 0)) for l in ("kd", "genv1"))
                    for k in first
                ),
                "outcomes_if_genv1_hit": Counter(
                    "".join(str(int(data[l][k]["score"])) for l in ("kd", "genv1"))
                    for k in first
                    if raw["genv1"][k][head][0]
                ),
            }

            def matched(keys, lanes, n=n, head=head, tail=tail):
                good = [
                    k for k in keys if all(raw[l][k]["chars"] >= 2 * n for l in lanes)
                ]
                return {
                    l: {
                        "first": profile([raw[l][k] for k in good], head),
                        "last": profile([raw[l][k] for k in good], tail),
                    }
                    for l in lanes
                }

            win = lambda k: data["kd"][k]["score"] == 1
            groups = {
                "all": group,
                "loss_length": [
                    k for k in group if win(k) and data["genv1"][k]["label"] == "length"
                ],
                "loss_both_deliver": [
                    k
                    for k in group
                    if win(k)
                    and not data["genv1"][k]["score"]
                    and all(delivered(data[l][k]) for l in ("kd", "genv1"))
                ],
                "both_pass": [
                    k for k in group if win(k) and data["genv1"][k]["score"] == 1
                ],
            }
            cohorts = {name: matched(keys, LANES) for name, keys in groups.items()}
            for end in ("correct", "length", "wrong"):
                keys = [
                    k
                    for k in group
                    if k in follow
                    and (
                        (
                            "correct"
                            if follow[k]["score"] == 1
                            else "length"
                            if follow[k]["label"] == "length"
                            else "wrong"
                        )
                        == end
                    )
                ]
                cohorts["retry_" + end] = matched(keys, ["genv1", "retry"])
            result[label + str(n)] = cohorts

        def whole(keys):
            return {
                l: {
                    "n": len(keys),
                    "predict": sum(raw[l][k]["predict"] > 0 for k in keys),
                    "chars": sum(raw[l][k]["chars"] for k in keys),
                    "events": sum(raw[l][k]["predict"] for k in keys),
                    "reset": sum(raw[l][k]["reset"] > 0 for k in keys),
                }
                for l in LANES
            }

        result[label] = {k: whole(a) for k, a in groups.items()}
    return result


def calibration():
    votes = decisions()
    teach = read(CACHE / "teacher.json")
    stage = read(CACHE / "control.json")
    lookup = {
        r["projection"]: r
        for r in probe("phases_prescreen")
        if r["item"] in ("science_open", "deepmath")
    }
    assert all(lookup[r["key"]]["stage"] == r["stage"] for r in stage)
    assert (
        len(stage)
        == len({r["key"] for r in stage})
        == sum(
            r["stage"] == "zero"
            or (r["stage"] == "screen_exclusion" and votes[k]["cause"] == "GAME")
            for k, r in lookup.items()
        )
    )
    out = {}
    for domain in ["science_open", "deepmath", "ifevalg", "nemotron_if"]:
        groups = {
            "keep": [
                dict(t, key=k) for k, t in teach.items() if votes[k]["item"] == domain
            ]
        }
        groups["local"] = [r for r in groups["keep"] if votes[r["key"]]["bins"]]
        groups["unrouted"] = [r for r in groups["keep"] if not votes[r["key"]]["vote"]]
        if domain in ("science_open", "deepmath"):
            for g in ("screen_exclusion", "zero"):
                groups[g] = [
                    r for r in stage if r["item"] == domain and r["stage"] == g
                ]

        def counts(rs):
            return {
                "n": len(rs),
                "predict": sum(t["predict"] > 0 for t in rs),
                "two": sum(t["predict"] >= 2 for t in rs),
                "chars": sum(t["chars"] for t in rs),
                "events": sum(t["predict"] for t in rs),
            }

        def compare(rs):
            z = counts(rs)
            for n in (4096, 16384):
                selected = [t for t in rs if t["chars"] >= n * 2]
                for side in ("head", "tail"):
                    w = side + str(n)
                    z[w] = profile(selected, w)
            z["by_chars"] = [
                counts([t for t in rs if t["chars"] >= a and t["chars"] < b])
                for a, b in [(0, 8192), (8192, 32768), (32768, 131072), (131072, 10**8)]
            ]
            return z

        out[domain] = {g: compare(rs) for g, rs in groups.items()}
    return out


if __name__ == "__main__":
    from measure import join

    data = score_check()
    dump(
        "contrasts.json",
        {
            "actions": prefixes(data, join()["rows"]),
            "teacher": calibration(),
            "paired": writer(data),
        },
    )
