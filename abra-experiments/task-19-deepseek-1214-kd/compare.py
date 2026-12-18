"""Offline comparison of the three selected deliveries, under one judge."""

import json, sys, os
from math import ceil
from statistics import median
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from records import (
    read,
    sha,
    freeze,
    encoded,
    require,
    history,
    decisions,
    campaign,
    ledger,
    HERE,
    CFG,
    JUDGE,
    MAIN,
    ROOT,
    CHECKS,
    OLD,
    EXPECTED,
)
from core import archive, timing

LANES = ("genbio", "kd", "suwen")
ORDER = CFG["order"]


def distribution(values):
    v = sorted(x for x in values if x is not None)
    if not v:
        return dict(n=0, total=0, maximum=None, p50=None, p95=None)
    return dict(
        n=len(v),
        total=sum(v),
        maximum=v[-1],
        p50=median(v),
        p95=v[ceil(0.95 * len(v)) - 1],
    )


def count(data):
    folder, s, row = data
    if row["score"] is None:
        return None
    raw = (
        archive.packet(folder, s, "answer") / row["identity"]["run"] / "archive.json"
    ).read_bytes()
    require(sha(raw) == row["archive_sha256"])
    info = json.loads(raw)
    responses = [v for k, v in info["wire"] if k == "abra.response"]
    out = []
    for m, w in zip(info["assistants"], responses):
        require(m["model"] == row["teacher"]["model"] and m["thinkingLevel"] == "max")
        u = m.get("usage") or {}
        prompt = [u.get(k) for k in ("input", "cacheRead", "cacheWrite")]
        ip = w.get("prompt_tokens")
        if ip is None and all(type(n) is int and n >= 0 for n in prompt):
            ip = sum(prompt)
        op = w.get("completion_tokens")
        if op is None:
            op = u.get("output")
        if type(ip) is int and type(op) is int and ip + op > 0 and min(ip, op) >= 0:
            out.append(op)
    return sum(out) if out else None


def lengths(lane, found):
    dest = CHECKS / (lane + "-lengths.json")
    identity = sha(encoded([r["archive_sha256"] for f, r in found.values()]))
    if dest.exists():
        saved = read(dest)
        require(saved["identity"] == identity)
        return dict(zip(found, saved["output"], strict=True))
    with ThreadPoolExecutor(8) as pool:
        result = dict(
            zip(
                found,
                pool.map(count, [(f, s, r) for s, (f, r) in found.items()]),
                strict=True,
            )
        )
    if lane != "genbio":
        existing = read(OLD / "output-lengths.json")
        require(
            sha((OLD / "comparison-after-retry.json").read_bytes())
            == existing["comparison_sha256"]
        )
        for name in ORDER + ["all"]:
            baseline = (existing["all"] if name == "all" else existing["items"][name])[
                lane
            ]
            observed = distribution(
                [n for s, n in result.items() if name == "all" or s.dataset == name]
            )
            if baseline != observed:
                print(lane, name, baseline, observed, flush=True)
                raise ValueError("output length mismatch")
    freeze(dest, dict(identity=identity, output=list(result.values())))
    return result


def load(lane, rows, only_lengths=False):
    current = lane == "genbio"
    if current:
        found = {s: (MAIN, r) for s, r in decisions.effective(MAIN, rows).items()}
        require(
            all(
                r["teacher"]
                == dict(
                    service="ds41_1214_genbio_kdv1_tmp_router",
                    model="deepseek-v4.1-flash-1214-genbio-kdv1",
                )
                for f, r in found.values()
            )
        )
    else:
        found = history(lane, rows)
    counts = lengths(lane, found)
    if only_lengths:
        print(lane, distribution(counts.values()), flush=True)
        return
    selected = {}
    for s, (folder, r) in found.items():
        result = r["result"]
        if current:
            require(
                not r["http"]["judge"]
                or all(a["service"] == JUDGE["service"] for a in r["http"]["judge"])
            )
        elif r["http"]["judge"]:
            path = ROOT / "rejudge" / lane / (r["sample_sha256"] + ".json")
            result = None
            if path.exists():
                d = read(path)
                require(
                    d["origin"]["original"] == sha(encoded(r))
                    and d["origin"]["judge"] == JUDGE
                    and d["replayed"]
                )
                result = d["result"]
            else:
                pending = read(ROOT / "rejudge/pending" / lane / path.name)
                require(
                    pending["replayed"]
                    and pending["original"] == sha(encoded(r))
                    and pending["judge"] == JUDGE
                    and pending["reason"] in ("TransportExhausted", "JudgeExhausted")
                )
        selected[s] = dict(
            result=result,
            old=r["result"],
            judge=bool(r["http"]["judge"]),
            output=counts[s] if result else None,
            sample=s.index,
            case=r["case_sha256"],
            identity=r["identity"],
            archive=r["archive_sha256"],
            issue=r["review"].get("issue"),
        )
    return selected


def key(r):
    return r["score"] if r else None


def paired(a, b):
    pairs = [
        (x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None
    ]
    return dict(
        n=len(pairs),
        win=sum(x > y for x, y in pairs),
        tie=sum(x == y for x, y in pairs),
        loss=sum(x < y for x, y in pairs),
        delta=sum(x - y for x, y in pairs),
    )


def summary(group, unit):
    valid = [r["result"] for r in group if r["result"] is not None]
    failures = Counter(
        x.get("label")
        if x.get("label")
        in (
            "timeout",
            "length",
            "step_limit",
            "empty",
            "content_filter",
            "tests_failed",
            "tests_timeout",
            "empty_patch",
            "patch_apply_failed",
        )
        or unit == "aa"
        else "incorrect"
        for x in valid
        if x["score"] != 1
    )
    col = dict(
        n=len(group),
        scored=len(valid),
        score=sum(x["score"] for x in valid),
        pending=len(group) - len(valid),
        failures=failures,
        unresolved=Counter(
            r["issue"] or "rejudge" for r in group if r["result"] is None
        ),
        lengths=distribution(r["output"] for r in group),
        judge=sum(r["judge"] for r in group),
    )
    require(sum(failures.values()) + sum(x["score"] == 1 for x in valid) == len(valid))
    if unit in ("office", "ifbench"):
        col["strict"] = sum(x["exact" if unit == "office" else "strict"] for x in valid)
    return col


def build():
    rows = ledger.manifest(MAIN, campaign.BASE)
    require(read(CHECKS / "history-replay.json")["total"] == 2983)
    data = {lane: load(lane, rows) for lane in LANES}
    require(all(len(dataset) == 2679 for dataset in data.values()))
    require(
        len(
            {
                x["identity"]["session"]
                for group in data.values()
                for x in group.values()
            }
        )
        == 3 * 2679
    )
    comparison = {}
    spot = {}
    for unit in ORDER:
        samples = [s for s in rows if s.dataset == unit]
        group = {l: [data[l][s] for s in samples] for l in LANES}
        results = {l: summary(g, unit) for l, g in group.items()}
        idx = next(
            i
            for i in range(len(samples))
            if all(
                g[i]["result"]
                and (g[i]["judge"] or unit not in EXPECTED["kd"])
                and g[i]["output"] is not None
                for g in group.values()
            )
        )
        spot[unit] = {l: g[idx] for l, g in group.items()}
        for l, g in group.items():
            if l == "genbio":
                continue
            results[l]["paired"] = paired(
                [key(x["result"]) for x in group["genbio"]],
                [key(x["result"]) for x in g],
            )
            for source, other, field in (
                (group["genbio"], g, "loss_labels"),
                (g, group["genbio"], "win_labels"),
            ):
                labels = Counter(
                    x["result"]["label"]
                    for x, y in zip(source, other, strict=True)
                    if x["result"]
                    and y["result"]
                    and key(x["result"]) < key(y["result"])
                )
                require(
                    sum(labels.values()) == results[l]["paired"][field.split("_")[0]]
                )
                results[l]["paired"][field] = labels
            paired_output = [
                (x["output"], y["output"])
                for x, y in zip(group["genbio"], g, strict=True)
                if x["output"] is not None and y["output"] is not None
            ]
            results[l]["paired_length"] = dict(
                n=len(paired_output),
                delta=sum(x - y for x, y in paired_output),
                baseline=sum(y for x, y in paired_output),
            )
            if unit in EXPECTED[l]:
                history_g = [x for x in g if x["judge"]]
                require(len(history_g) == EXPECTED[l][unit])
                both = [x for x in history_g if x["result"]]
                results[l]["change"] = dict(
                    paired(
                        [key(x["result"]) for x in history_g],
                        [key(x["old"]) for x in history_g],
                    ),
                    old=sum(key(x["old"]) for x in both),
                    new=sum(key(x["result"]) for x in both),
                    disagreements=sum(
                        x["result"].get("label") != x["old"].get("label") for x in both
                    ),
                    pending=len(history_g) - len(both),
                    original_pending=sum(not x["old"] for x in g),
                    rule_zero=sum(bool(x["old"]) and not x["judge"] for x in g),
                )
        comparison[unit] = results
    out = dict(
        results=comparison,
        total={
            l: distribution(r["output"] for r in group.values())
            for l, group in data.items()
        },
        slots=timing.timeline(MAIN),
        judge=JUDGE,
        spot_checks=spot,
    )
    freeze(HERE / "comparison.json", out)
    return out


def decline_details():
    """Recompute paired aggregates without exporting cases, prompts or answers."""
    import csv, io
    from benchmarks import adapter
    from benchmarks.material import checked
    from core.prepare import SOURCES

    rows = ledger.manifest(MAIN, campaign.BASE, archived=True)
    require(
        sha(encoded(list(rows.values())))
        == read(CHECKS / "alignment.json")["materials"]
    )
    data = {lane: load(lane, rows) for lane in LANES}
    scores = read(HERE / "comparison.json")["results"]
    src = "AA-Omniscience_dataset_public.csv"
    raw = checked(SOURCES / src, adapter("aa")[1][src]["sha256"])
    topics = {}
    for i, r in enumerate(
        csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")), 1
    ):
        tag = r["subtopic"]
        if r["domain"] == "Health" or tag == "Biology":
            group = "bio"
        elif tag in {"Psychology", "Chemistry", "Geography environmental science"}:
            group = "border"
        else:
            group = "rest"
        topics[ledger.Sample("aa", f"aa-{i:04}", 1)] = group
    require(set(topics) == {s for s in rows if s.dataset == "aa"})
    out = {}
    for name, tags in (
        ("bio", {"bio"}),
        ("other", {"border", "rest"}),
        ("border", {"border"}),
    ):
        samples = [s for s, t in topics.items() if t in tags]
        labels = {l: [data[l][s]["result"]["label"] for s in samples] for l in LANES}
        out[name] = dict(
            counts={l: Counter(v) for l, v in labels.items()},
            transitions=Counter(
                a + ">" + b
                for a, b in zip(labels["kd"], labels["genbio"], strict=True)
                if a != b
            ),
        )
    for unit in ("deepswe", "browsecomp", "hle_diamond", "aa"):
        samples = [s for s in rows if s.dataset == unit]
        for lane in LANES:
            actual = summary([data[lane][s] for s in samples], unit)
            require(all(scores[unit][lane][k] == v for k, v in actual.items()))
        if unit == "aa":
            continue
        pairs = [(data["genbio"][s], data["kd"][s]) for s in samples]
        losses = [(x, y) for x, y in pairs if key(x["result"]) < key(y["result"])]
        require(len(losses) == scores[unit]["kd"]["paired"]["loss"])
        out[unit] = dict(
            loss_medians=[median(pair[i]["output"] for pair in losses) for i in (0, 1)]
        )
        if unit == "browsecomp":
            out[unit]["after_step_limit"] = Counter(
                "correct" if key(x["result"]) == 1 else x["result"]["label"]
                for x, y in pairs
                if y["result"]["label"] == "step_limit"
            )
    freeze(CHECKS / "declines.json", out)


if __name__ == "__main__":
    os.umask(0o077)
    if "--declines" in sys.argv:
        decline_details()
    elif "--lengths" in sys.argv:
        rows = ledger.manifest(MAIN, campaign.BASE)
        for lane in EXPECTED:
            load(lane, rows, True)
    else:
        build()
