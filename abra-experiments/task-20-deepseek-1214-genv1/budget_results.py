"""Audit paired 256K samples, then replace every selected row without best-of selection."""

import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import median

import results as baseline
from budget import (
    BASE,
    BEFORE,
    CHECKS,
    HERE,
    MAIN,
    ORIGINAL,
    ROOT,
    SIZES,
    WORK,
    archive,
    campaign,
    decisions,
    encoded,
    freeze,
    ledger,
    original,
    read,
    require,
    sha,
)
from budget_check import paired_request
from core import timing

prior = baseline.prior
LANES = ("simulated", *baseline.LANES)


def reference():
    rows, eff = original()
    history = baseline.history(rows)
    with ThreadPoolExecutor(6) as pool:
        inspected = pool.map(baseline.inspect_sample, eff.items())
        old = dict(zip(eff, (v[0] for v in inspected), strict=True))
    data = dict(genv1=old, **history)
    require(baseline.comparison(rows, data) == read(HERE / "comparison.json"))
    require(
        len({x["identity"]["session"] for lane in data.values() for x in lane.values()})
        == 4 * len(rows)
    )
    selected = {
        s: m
        for s, m in rows.items()
        if eff[s]["result"]["label"] == "length" and eff[s]["trace"]["turns"] == 1
    }
    require(
        list(selected.items())
        == list(ledger.manifest(MAIN, campaign.BASE, archived=True).items())
    )
    require(sum(old[s]["output"] for s in selected) == 543 * BEFORE)
    return rows, selected, data


def inspect(pair):
    s, r = pair
    proof = paired_request(s)
    require(r["trace"]["turns"] == 1 and r["usage"]["calls"] == 1)
    require(r["identity"] == proof["identity"] and r["case_sha256"] == proof["case"])
    require(
        r["archive_verified"]
        and r["replay_verified"]
        and r["archive_sha256"] == proof["archive_sha256"]
    )
    require(r["state"] == "scored" and r["score"] == r["recorded_score"])
    require(
        r["teacher"]
        == {
            k: ORIGINAL["teachers"]["genv1"]["provider"][k]
            for k in ("model", "service")
        }
    )
    require(proof["output"] == r["usage"]["outputTokens"] == prior.count((MAIN, s, r)))
    label = r["result"].get("label")
    require((proof["finish"] == "length") == (label == "length"))
    require(label in ("length", "empty") or r["complete"])
    require(not r["complete"] or proof["finish"] == "stop")
    judge = r["http"]["judge"]
    identity = ORIGINAL["judge"]
    require(all(j["service"] == identity["service"] for j in judge))
    usage = Counter()
    if judge:
        folder = archive.material(MAIN, s) / s.path.name / "judge"
        replies = [read(p) for p in folder.glob("*.json")]
        require(
            any(
                d.get("finish") == "stop" and d["model"] == identity["model"]
                for d in replies
            )
        )
        for d in replies:
            require(d.get("model") in (None, identity["model"]))
            if d.get("usage"):
                usage.update(
                    calls=1,
                    input=d["usage"]["prompt_tokens"],
                    output=d["usage"]["completion_tokens"],
                )
    item = dict(
        result=r["result"],
        judge=bool(judge),
        output=proof["output"],
        sample=s.index,
        case=r["case_sha256"],
        identity=r["identity"],
        archive=r["archive_sha256"],
        issue=r["review"].get("issue"),
    )
    return item, dict(**proof, judge_usage=usage)


def recovery(samples, fresh, data, proofs):
    old = data["genv1"]
    require(
        all(
            old[s]["result"]["score"] == 0 and old[s]["output"] == BEFORE
            for s in samples
        )
    )

    def count(criterion):
        return sum(criterion(s) for s in samples)

    score = lambda s: fresh[s]["result"]["score"]
    truncated = lambda s: proofs[s]["finish"] == "length"
    empty = lambda s: fresh[s]["result"].get("label") == "empty"
    correct = lambda s: score(s) == 1
    normal = lambda s: not truncated(s) and not empty(s)
    beyond = lambda s: fresh[s]["output"] > BEFORE
    output = sum(fresh[s]["output"] for s in samples)
    old_output = sum(old[s]["output"] for s in samples)
    require(all(not correct(s) or normal(s) for s in samples))
    return dict(
        n=len(samples),
        correct=count(correct),
        length=count(truncated),
        empty=count(empty),
        normal=count(normal),
        net=sum(score(s) for s in samples),
        normal_above_128k=count(lambda s: normal(s) and beyond(s)),
        correct_above_128k=count(lambda s: correct(s) and beyond(s)),
        normal_within_128k=count(lambda s: normal(s) and not beyond(s)),
        correct_within_128k=count(lambda s: correct(s) and not beyond(s)),
        kd_correct=count(lambda s: data["kd"][s]["result"]["score"] == 1),
        kd_recovered=count(
            lambda s: correct(s) and data["kd"][s]["result"]["score"] == 1
        ),
        input=sum(proofs[s]["input"] for s in samples),
        output=output,
        old_output=old_output,
        delta=output - old_output,
        judge=sum((proofs[s]["judge_usage"] for s in samples), Counter()),
        retruncated_output=sum(fresh[s]["output"] for s in samples if truncated(s)),
    )


def simulate(rows, data, fresh, proofs):
    require(len(fresh) == 543 and fresh.keys() == proofs.keys())
    simulated = {s: fresh[s] if s in fresh else data["genv1"][s] for s in rows}
    require(sum(simulated[s] is data["genv1"][s] for s in rows) == 2136)
    combined = {"simulated": simulated, **data}
    table = {}
    spots = {}
    subset = {}
    gap = {}
    for unit in ORIGINAL["order"]:
        group = [s for s in rows if s.dataset == unit]
        selected = [s for s in group if s in fresh]
        cols = {l: prior.summary([combined[l][s] for s in group], unit) for l in LANES}
        table[unit] = cols
        sim, orig = cols["simulated"], cols["genv1"]
        if selected:
            subset[unit] = recovery(selected, fresh, data, proofs)
            require(sim["score"] == orig["score"] + subset[unit]["net"])
            require(
                sim["lengths"]["total"]
                == orig["lengths"]["total"] + subset[unit]["delta"]
            )
            require(sim["failures"].get("length", 0) == subset[unit]["length"])
        else:
            require(sim == orig)
        gap[unit] = {}
        for lane in prior.LANES:

            def pair(x):
                return prior.paired(
                    *[
                        [prior.key(combined[l][s]["result"]) for s in group]
                        for l in (x, lane)
                    ]
                )

            gap[unit][lane] = dict(original=pair("genv1"), simulated=pair("simulated"))
        candidates = [
            s
            for s in selected or group
            if all(
                v[s]["result"] and v[s]["output"] is not None for v in combined.values()
            )
        ]
        chosen = max(
            candidates,
            key=lambda s: (simulated[s]["judge"], simulated[s]["result"]["score"] == 1),
        )
        spots[unit] = {l: v[chosen] for l, v in combined.items()}
    totals = {
        l: prior.distribution(v[s]["output"] for s in rows) for l, v in combined.items()
    }
    full = recovery(list(fresh), fresh, data, proofs)
    require(totals["simulated"]["total"] == totals["genv1"]["total"] + full["delta"])
    require(full["normal"] + full["empty"] + full["length"] == 543)
    require(
        full["length"] + 19
        == sum(tab["simulated"]["failures"].get("length", 0) for tab in table.values())
    )
    return dict(
        results=table,
        total=totals,
        recovery=subset,
        all_selected=full,
        paired=gap,
        spot_checks=spots,
    )


def operations(eff):
    with (MAIN / "events.jsonl").open("rb") as f:
        ticks = list(timing.snapshots(f, os.fstat(f.fileno()).st_size))
    gate = read(CHECKS / "pilot.json")["accepted"]
    full = [t for t in ticks if t["at"] >= gate and t["limits"][0]]
    intervals = [
        (a, timing.seconds(b["at"]) - timing.seconds(a["at"]))
        for a, b in zip(full, full[1:])
    ]
    require(all(dt >= 0 for _, dt in intervals))
    dispatch = timing.integrate(intervals, 3 * median(dt for _, dt in intervals))
    judges = ROOT / "judge-slots/usage.jsonl"
    periods = [json.loads(line) for line in judges.open()] if judges.exists() else []
    observed = baseline.peak(
        [
            (
                min(h["started_ms"] for h in r["http"]["answer"]),
                read(MAIN / s.path / "answer.json")["artifacts"]["observation"][
                    "receipt"
                ]["answer_finished_ms"],
            )
            for s, r in eff.items()
        ]
    )
    peaks = dict(
        answer=max(x["reserved"].get("answer", 0) for x in ticks),
        active=observed,
        judge=baseline.peak([(p[2], p[3]) for p in periods])["peak"],
        physical=max(sum(x["reserved"].values()) for x in ticks),
        queued=max(x["states"].get("queued", 0) for x in ticks),
        visible=max((x.get("trace") or {}).get("visible", 0) for x in ticks),
        dispatchable=max(x["dispatchable"] for x in ticks),
    )
    require(peaks["answer"] <= 128 and peaks["physical"] <= 136 and peaks["judge"] <= 8)
    receipts = [read(p) for p in MAIN.glob("runs/*/receipt.json")]
    require(
        all(
            x["kind"] == "answer"
            and x["endpoint_sha256"] == read(BASE / "answer-endpoint.sha256")
            for x in receipts
        )
    )
    require(
        Counter(
            ledger.Sample(**m["sample"]) for x in receipts for m in x["inputs"].values()
        )
        == Counter(list(eff))
    )
    require(len({r["identity"]["session"] for r in eff.values()}) == 543)
    minute = [
        json.loads(line) for line in (CHECKS / "minutes.jsonl").open() if line.strip()
    ]
    minutes = [m for m in minute if m["at"] <= ticks[-1]["at"]]
    return dict(
        first=ticks[0]["at"],
        last=ticks[-1]["at"],
        gate=gate,
        runs=len(receipts),
        samples=len(eff),
        peaks=peaks,
        dispatch_time_after_pilot=dispatch,
        minutes=len(minutes),
        minutes_max_gap=max(
            b["epoch"] - a["epoch"] for a, b in zip(minutes, minutes[1:])
        ),
        allocations=sorted(
            {
                json.loads(l)["batches"][MAIN.name]["target"]["slots"]
                for l in (ROOT / "allocations.jsonl").open()
            }
        ),
    )


def main():
    rows, selected, data = reference()
    eff = decisions.effective(MAIN, selected)
    with ThreadPoolExecutor(6) as pool:
        inspected = dict(zip(eff, pool.map(inspect, eff.items()), strict=True))
    fresh = {s: p[0] for s, p in inspected.items()}
    proofs = {s: p[1] for s, p in inspected.items()}
    require(
        not {v["identity"]["session"] for v in fresh.values()}
        & {v["identity"]["session"] for col in data.values() for v in col.values()}
    )
    deliver = simulate(rows, data, fresh, proofs)
    ops = operations(eff)
    report = dict(
        rows=len(eff),
        counts=Counter(s.dataset for s in eff),
        original=read(BASE / "decisions.sha256"),
        decisions=read(MAIN / "decisions.sha256"),
        matched_requests_except_limit=len(proofs),
        evidence_sha256=sha(encoded(list(proofs.values()))),
        discrepancies=sum(r["score"] != r["recorded_score"] for r in eff.values()),
        baseline_sha256=sha((HERE / "comparison.json").read_bytes()),
        judge=ORIGINAL["judge"],
        http={
            k: Counter(str(h.get("status")) for r in eff.values() for h in r["http"][k])
            for k in ["answer", "judge"]
        },
        incidents=Counter(
            read(f)["stage"] + "/" + read(f)["error"]
            for f in MAIN.glob("incidents/*.json")
        ),
    )
    require(report["counts"] == SIZES and report["discrepancies"] == 0)
    require(read(MAIN / "evaluation.json")["exported"] == 543)
    freeze(CHECKS / "audit.json", report)
    freeze(CHECKS / "operations.json", ops)
    freeze(WORK / "comparison.json", dict(date=ops["last"][:10], **deliver))
    print(deliver["all_selected"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    main()
