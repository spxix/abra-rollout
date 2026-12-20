"""Matched DeepSWE effects. A missing observation never contributes a zero."""

import os
import sys
from collections import Counter
from statistics import median

from core.files import encoded, freeze, read, sha

from synthesis import HERE, interval, paired

OUT = HERE / "results"
HARNESSES = ["pi", "dsh", "mini", "agy"]
MODELS = ["kd", "gen"]


CONTEXTS = r"""
root,rec=json.load(sys.stdin)
out=[]
def encode(v):
 return json.dumps(v,ensure_ascii=False,separators=(',',':'))
def ctx(q):
 path=Path(root)/q["session"]/"state"
 need(path.resolve()==path)
 rows=[]
 for p in path.glob("*.jsonl"):
    with p.open() as f:
        for line in f:
            r=json.loads(line)
            if r.get('customType')=='abra.context':
                d=r["data"]
                if d["hash"]==q["initial"]:rows.append(d)
                break
 d,=rows
 c={k:d[k] for k in ("messages","tools")}
 need(digest(encode(c).encode())==q["initial"])
 return c
for pair in rec:
 a,b=map(ctx,pair)
 def norm(v):
    return re.sub(r"/tmp/tmp[\w-]{8}","/tmp/<run>",encode(v))
 def run_metadata(v):
    x=re.sub(r'/tmp/agy-[a-f0-9]{32}',"<home>",norm(v))
    return re.sub(r'\b[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\b',"<uuid>",x)
 def dated(v):
    x=re.sub(r"\b\d{4}-\d\d-\d\d","<date>",run_metadata(v))
    return re.sub(r"\d\d:\d\d(:\d\d)?(\.\d+)?","<time>",x)
 def feature(u,v):
    for name,transform in [("exact",encode),("temp_path",norm),("path_uuid",run_metadata),("time_or_run_metadata",dated)]:
        if transform(u)==transform(v):return name
    return "other"
 out.append(dict(context=feature(a,b),tools=feature(a["tools"],b["tools"]),messages=[[u["role"],v["role"],feature(u,v)] for u,v in zip(a["messages"],b["messages"])],sizes=[len(t["messages"])for t in [a,b]]))
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""


def contexts(data, h):
    """Check the first request in both arms without exporting native prompts."""
    from history import remote

    keys = [u for u in data[h + "-kd"] if u in data[h + "-gen"]]
    x = [
        [
            dict(
                session=data[f"{h}-{m}"][u]["identity"]["session"],
                initial=data[f"{h}-{m}"][u]["native_initial"],
            )
            for m in MODELS
        ]
        for u in keys
    ]
    observed = remote(CONTEXTS, x)
    result = dict(zip(keys, observed, strict=True))
    for u, p in result.items():
        assert (p["context"] == "exact") == (
            data[h + "-kd"][u]["native_initial"]
            == data[h + "-gen"][u]["native_initial"]
        )
    return result


def historical(model):
    from history import T21, cases

    kd = model == "kd"
    rows = (
        [r for r in read(T21 / "derived/kd.json")["rows"] if r["unit"] == "deepswe"]
        if kd
        else cases("genv1")
    )
    assert len(rows) == 113 and sum(r["score"] for r in rows) == (92 if kd else 51)
    fields = [
        "key",
        "case",
        "sample",
        "identity",
        "archive",
        "score",
        "label",
        "term",
        "patch",
        "output",
        "turns",
        "calls",
    ]
    return [
        dict(
            **{k: r[k] for k in fields},
            wall_ms=r["elapsed_ms" if kd else "duration_ms"],
            compact=r["compactions" if kd else "compact"],
            header_total=r["headers_ms" if kd else "header_ms"],
            checked=True,
            requests=r["nreq" if kd else "requests"],
            usage=r["http"],
        )
        for r in rows
    ]


def outcome(r):
    if r["score"] == 1:
        return "pass"
    if not r["patch"]["patch_bytes"]:
        return "unsubmitted"
    return "tested_or_rejected"


def align(data):
    ref = data["pi-gen"]
    ordered = list(ref)
    assert len(ordered) == 113
    bindings = set()
    prior_runs = set()
    for key, column in data.items():
        assert column.keys() <= ref.keys()
        runs = {r["identity"]["run"] for r in column.values()}
        assert not runs.intersection(prior_runs) and (
            key == "pi-kd" or len(runs) == len(column)
        )
        prior_runs.update(runs)
        for u, r in column.items():
            assert r["case"] == ref[u]["case"] and r["sample"] == ref[u]["sample"] == 1
            assert r["score"] in (0, 1) and r["checked"]
            assert not r["score"] or (
                r["patch"]["verify"] and r["patch"]["patch_bytes"]
            )
            for x in ("session", "task"):
                val = r["identity"][x]
                assert val and (x, val) not in bindings
                bindings.add((x, val))
    return ordered


def figures(rows):
    observed = len(rows)
    if not observed:
        return {"n": 0, "pending": 113}
    patch = [r["patch"] for r in rows]

    def red(kind):
        return sum(bool(p.get(kind)) and p[kind][0] < p[kind][1] for p in patch)

    headers = [
        r["header_total"] if "header_total" in r else sum(r["headers_ms"]) for r in rows
    ]
    assert all(t >= 0 and r["wall_ms"] > 0 for t, r in zip(headers, rows, strict=True))
    info = {
        "n": observed,
        "pending": 113 - observed,
        "passed": sum(r["score"] for r in rows),
        "verified": sum(bool(p.get("verify")) for p in patch),
        "export_absent": sum(p["patch_bytes"] is None for p in patch),
        "incomplete_usage": sum(r.get("missing_usage", 0) for r in rows),
        "timed_out_with_patch": sum(
            r["label"] == "timeout" and bool(r["patch"]["patch_bytes"]) for r in rows
        ),
        "interrupted": sum(
            r["term"] == "error" and r["label"] != "timeout" for r in rows
        ),
        "reasons": Counter(r["label"] for r in rows),
        "term": Counter(r["term"] for r in rows),
        "outcome": Counter(map(outcome, rows)),
        "dirty_unsubmitted": sum(
            not p["patch_bytes"] and bool(p["worktree_bytes"]) for p in patch
        ),
        "f2p_failed": red("f2p"),
        "p2p_failed": red("p2p"),
        "service": {
            "header_total_ms": median(headers),
            "share": round(100 * sum(headers) / sum(r["wall_ms"] for r in rows), 2),
            "effective_output_per_s": round(
                median(1000 * r["output"] / r["wall_ms"] for r in rows), 2
            ),
            "ge_3h": sum(r["wall_ms"] >= 10800000 for r in rows),
            "hours": round(sum(r["wall_ms"] for r in rows) / 3600000, 2),
        },
        "medians": {
            k: median(r[k] for r in rows)
            for k in ("turns", "calls", "wall_ms", "output")
        },
    }
    if "compact" in rows[0]:
        info.update(
            compact=sum(r["compact"] for r in rows),
            with_compact=sum(bool(r["compact"]) for r in rows),
        )
        if "journal" in rows[0]:
            info.update(
                summary_calls=sum(len(r["journal"]["uses"]) for r in rows),
                atypical=sum(not r["one_per_cut"] for r in rows),
            )
    else:
        info.update(
            termination=Counter(r["native"]["reason"] for r in rows),
            prompt_drop=sum(r["prompt_drops"] for r in rows),
            with_drop=sum(bool(r["prompt_drops"]) for r in rows),
            with_commit_command=sum(
                bool(r["journal"]["commit_commands"]) for r in rows
            ),
        )
    return info


def compare(data, a, b, keys):
    selected = [u for u in keys if u in data[a] and u in data[b]]
    rows = [(data[a][u], data[b][u]) for u in selected]

    def diff(fn):
        return paired([fn(x) for x, y in rows], [fn(y) for x, y in rows])

    return {
        "score": diff(lambda x: x["score"]),
        "submitted": diff(lambda x: int(bool(x["patch"]["patch_bytes"]))),
        "transitions": Counter(outcome(y) + "_to_" + outcome(x) for x, y in rows),
        "both": sum(x["score"] and y["score"] for x, y in rows),
        "neither": sum(not (x["score"] or y["score"]) for x, y in rows),
    }


def interaction(data, h, order):
    a, b = h + "-kd", h + "-gen"
    keys = [u for u in order if u in data[a] and u in data[b]]

    def effect(fn):
        delta = [
            fn(data[a][u])
            - fn(data[b][u])
            - (fn(data["pi-kd"][u]) - fn(data["pi-gen"][u]))
            for u in keys
        ]
        return {
            "cases": Counter(delta),
            "difference": sum(delta),
            "ci": interval([(d, 1) for d in delta]),
        }

    def times(label):
        return sum(data[label][u]["label"] == "timeout" for u in keys)

    gap = effect(lambda x: x["score"])
    ok = [
        u
        for u in keys
        if all(
            data[k][u]["term"] != "error" or data[k][u]["label"] == "timeout"
            for k in (a, b)
        )
    ]
    calibrated = [
        u
        for u in ok
        if all(data[k][u]["label"] != "timeout" for k in (a, b, "pi-gen", "pi-kd"))
    ]

    def trimmed(subset):
        pi = compare(data, "pi-kd", "pi-gen", subset)["score"]
        here = compare(data, a, b, subset)["score"]
        return dict(
            n=len(subset),
            pi=pi,
            native=here,
            difference=(here["greater"] - here["lower"])
            - (pi["greater"] - pi["lower"]),
        )

    raw = gap["difference"]
    # Each missing score ranges independently over 0/1. The observed scores
    # and both complete Pi baselines remain fixed.
    recorded = sum(data[a][u]["score"] for u in order if u in data[a]) - sum(
        data[b][u]["score"] for u in order if u in data[b]
    )
    pi_all = sum(data["pi-kd"][u]["score"] - data["pi-gen"][u]["score"] for u in order)
    bounds = [
        recorded - (len(order) - sum(u in data[b] for u in order)),
        recorded + (len(order) - sum(u in data[a] for u in order)),
    ]
    assert len(keys) < len(order) or bounds == [raw + pi_all] * 2
    return {
        "full_gap_range": bounds,
        "full_change_range": [z - pi_all for z in bounds],
        "n": len(keys),
        "native": compare(data, a, b, keys),
        "four_deliveries": compare(
            data,
            a,
            b,
            [
                u
                for u in keys
                if all(
                    data[k][u]["patch"]["patch_bytes"]
                    for k in [a, b, "pi-kd", "pi-gen"]
                )
            ],
        ),
        "pi_four_deliveries": compare(
            data,
            "pi-kd",
            "pi-gen",
            [
                u
                for u in keys
                if all(
                    data[k][u]["patch"]["patch_bytes"]
                    for k in [a, b, "pi-kd", "pi-gen"]
                )
            ],
        ),
        "pi": compare(data, "pi-kd", "pi-gen", keys),
        "gap": gap,
        "no_incidents": trimmed(ok),
        "no_timeouts": trimmed(calibrated),
        "timeout_bounds": [
            raw - times(b) - times("pi-kd"),
            raw + times(a) + times("pi-gen"),
        ],
        "delivery_gap": effect(lambda x: int(bool(x["patch"]["patch_bytes"]))),
        "failed_after_delivery": effect(
            lambda x: int(outcome(x) == "tested_or_rejected")
        ),
        "kd": compare(data, a, "pi-kd", keys),
        "gen": compare(data, b, "pi-gen", keys),
        "same_context": sum(
            data[a][u]["native_initial"] == data[b][u]["native_initial"] for u in keys
        ),
    }


def failure_overlap(data):
    """Compare only the specific discordant cases with four measured test failures."""
    import json

    from core import archive, campaign, ledger

    from experiment import BASE
    from fleet import cohort

    roots = {
        "pi-gen": BASE / "t20-main",
        "dsh-gen": cohort("terminal-gen")[0],
        "mini-gen": cohort("mini-gen")[0],
        "agy-gen": cohort("agy-gen")[0],
    }
    index = {
        k: {
            sha(s.case.encode()): s
            for s in ledger.manifest(b, campaign.BASE, archived=True)
            if s.dataset == "deepswe"
        }
        for k, b in roots.items()
    }
    result = []
    for u, base in data["pi-kd"].items():
        if not base["score"] or not all(
            data[k][u]["label"] == "tests_failed" and data[k][u]["patch"]["patch_bytes"]
            for k in roots
        ):
            continue
        all_tests = None
        sets = []
        hashes = {}
        for k, b in roots.items():
            r = data[k][u]
            s = index[k][r["case"]]
            proof = read(b / s.path / "verification.json")
            assert proof["identity"] == r["patch"]["verify"]
            folder = archive.packet(b, s, "verify") / proof["identity"]["run"] / "files"
            raw = (folder / "ctrf.json").read_bytes()
            assert sha(raw) == proof["files"]["ctrf.json"]
            records = json.loads(raw)["results"]["tests"]
            tests = {t["name"] for t in records}
            assert all(t["status"] in ("passed", "failed") for t in records)
            if all_tests is None:
                all_tests = tests
            assert all_tests == tests and len(records) == len(tests)
            failed = {t["name"] for t in records if t["status"] == "failed"}
            metrics = [r["patch"][field] for field in ("f2p", "p2p")]
            assert len(failed) == sum(n - m for m, n in metrics) and len(tests) == sum(
                n for m, n in metrics
            )
            sets.append(failed)
            hashes[k] = dict(
                report=sha(raw), count=len(failed), failed=sha(encoded(sorted(failed)))
            )
        common = set.intersection(*sets)
        result.append(
            dict(
                case=base["case"],
                sample=base["sample"],
                n=len(all_tests),
                tests=sha(encoded(sorted(all_tests))),
                reports=hashes,
                common=len(common),
                intersection=sha(encoded(sorted(common))),
                union=len(set.union(*sets)),
            )
        )
    return result


def portability(data):
    """Describe which cases moved across programs, without scoring an oracle chooser."""
    keys = list(data["pi-gen"])
    labels = [h + "-gen" for h in HARNESSES]
    assert all(set(data[k]) == set(keys) for k in labels)

    def points(k, u):
        return data[k][u]["score"]

    def passed(u):
        return sum(points(k, u) for k in labels)

    def only_tests(u):
        return all(
            data[k][u]["label"] == "tests_failed" and data[k][u]["patch"]["patch_bytes"]
            for k in labels
        )

    def always(k, u):
        return all(points(h + "-" + k, u) for h in HARNESSES if u in data[h + "-" + k])

    zero = [u for u in keys if not passed(u)]
    both = [u for u in keys if points("mini-gen", u) and points("agy-gen", u)]
    equal = [u for u in keys if u in data["agy-kd"]]
    return dict(
        unique={
            h: sum(points(h + "-gen", u) and passed(u) == 1 for u in keys)
            for h in HARNESSES
        },
        distribution=[sum(passed(u) == n for u in keys) for n in range(5)],
        pi_misses=sum(not points("pi-gen", u) for u in keys),
        recovered=sum(not points("pi-gen", u) and passed(u) > 0 for u in keys),
        always_failed=len(zero),
        kd_pi_only=sum(points("pi-kd", u) for u in zero),
        all_test_fail=sum(bool(only_tests(u)) for u in zero),
        kd_pi_after_four=sum(points("pi-kd", u) for u in zero if only_tests(u)),
        mini_agy_both=len(both),
        mini_only=sum(points("mini-gen", u) and not points("agy-gen", u) for u in keys),
        agy_only=sum(points("agy-gen", u) and not points("mini-gen", u) for u in keys),
        eight=dict(
            n=len(equal),
            scores={
                h: [sum(points(h + "-" + k, u) for u in equal) for k in MODELS]
                for h in HARNESSES
            },
            always_kd_no_gen=sum(always("kd", u) and not passed(u) for u in equal),
            always_gen_no_kd=sum(
                always("gen", u) and not any(points(h + "-kd", u) for h in HARNESSES)
                for u in equal
            ),
        ),
    )


def report(data, checkpoints=None):
    order = align(data)
    pi = data["pi-gen"]
    counts = {k: figures(list(c.values())) for k, c in data.items()}
    ret = {
        "order": sha(encoded(order)),
        "columns": counts,
        "pi": compare(data, "pi-kd", "pi-gen", order),
        "harness": {},
    }
    for h in HARNESSES[1:]:
        if all(h + "-" + m in data for m in MODELS):
            ret["harness"][h] = interaction(data, h, order)
            if h == "dsh":
                ret["dsh_sensitivity"] = interaction(data, h, order[1:])
    if all(h + "-" + m in data for h in HARNESSES for m in MODELS):
        ret["portability"] = portability(data)
    if len(data.get("agy-kd", {})) == 113:
        prior = read(OUT / "initial/agy-kd.json")
        first = [r["key"] for r in prior]
        assert len(set(first)) == len(first) == 76
        assert [data["agy-kd"][u] for u in first] == prior
        rest = [u for u in order if u not in first]
        assert len(rest) == 37
        ret["agy_batches"] = {}
        for group, keys in (("initial", first), ("supplemental", rest)):
            rows = [data["agy-kd"][u] for u in keys]
            summary = figures(rows)
            ret["agy_batches"][group] = {
                "n": len(keys),
                "original": summary["passed"],
                "genv1": sum(data["agy-gen"][u]["score"] for u in keys),
                "original_timeouts": summary["reasons"]["timeout"],
                "original_minutes": round(summary["medians"]["wall_ms"] / 60000, 1),
                "original_wait_pct": summary["service"]["share"],
                "keys_sha256": sha(encoded(keys)),
            }
    if checkpoints is None:
        from synthesis import stream

        checkpoints = stream()
    parts = {
        "all": order,
        "ever": [u for u in order if pi[u]["compact"]],
        "never": [u for u in order if not pi[u]["compact"]],
        "one": [u for u in order if pi[u]["compact"] == 1],
        "repeat": [u for u in order if pi[u]["compact"] >= 2],
        "both_never": [
            u for u in order if not pi[u]["compact"] and not data["pi-kd"][u]["compact"]
        ],
        "original_blank": [
            r["key"]
            for r in checkpoints
            if r["arm"] == "genv1" and any(not q["chars"] for q in r["cuts"])
        ],
    }
    if "swap" in data:
        # A pathwise diagnostic. The recorded HTTP attempts are completely
        # accounted for by main-model responses in both trajectories.
        test = data["swap"]
        parts["no_summary_requests"] = [
            u
            for u in order
            if u in test
            and not pi[u]["compact"]
            and not test[u]["compact"]
            and not test[u]["journal"]["uses"]
            and pi[u]["turns"] == pi[u]["requests"]
            and all(r["usage"] == {"200": r["turns"]} for r in (pi[u], test[u]))
        ]
        parts["both_compressed"] = [
            u for u in order if u in test and pi[u]["compact"] and test[u]["compact"]
        ]
    ret["cohorts"] = {}
    for name, keys in parts.items():
        ret["cohorts"][name] = {
            "n": len(keys),
            "pi": compare(data, "pi-kd", "pi-gen", keys),
        }
        if "swap" in data:
            ret["cohorts"][name]["swap"] = compare(data, "swap", "pi-gen", keys)
    return ret


def columns():
    lanes = {"pi-" + m: historical(m) for m in MODELS}
    for k in ["swap"] + [h + "-" + m for h in HARNESSES[1:] for m in MODELS]:
        p = OUT / (k + ".json")
        if p.exists():
            lanes[k] = read(p)
    result = {k: {r["key"]: r for r in rows} for k, rows in lanes.items()}
    assert all(len(result[k]) == len(rows) for k, rows in lanes.items())
    return result


if __name__ == "__main__":
    os.umask(0o077)
    data = columns()
    if "--overlap" in sys.argv:
        freeze(OUT / "test-overlap.json", failure_overlap(data))
        sys.exit(0)
    summary = report(data)
    if "--seal" in sys.argv:
        for m in MODELS:
            freeze(OUT / ("pi-" + m + ".json"), list(data["pi-" + m].values()))
        assert set(summary["harness"]) == set(HARNESSES[1:])
        freeze(OUT / "contexts.json", {h: contexts(data, h) for h in HARNESSES[1:]})
        freeze(OUT / "comparisons.json", summary)
    for k, v in summary["columns"].items():
        print(k, v["n"], v.get("passed"), v.get("reasons"))
    print(summary["pi"]["score"], summary["cohorts"]["both_never"]["pi"]["score"])
