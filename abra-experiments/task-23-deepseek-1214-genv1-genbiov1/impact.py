"""Reconcile the full 2,679 rows by identity, with one replacement for every timeout."""

import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import median

import conclude as report
from backends import abra
from backends.abra import require
from benchmarks import adapter
from core import (
    allocation,
    archive,
    campaign,
    decisions,
    dispatch,
    grade,
    ledger,
    replay,
    timing,
)
from core.files import encoded, freeze, read, sha, write
from supplement import BASE, CFG, LOCAL, SUP, groups, targets

NEW = CFG["control"]
ADJUSTED = "timeout_replaced"
LABELS = {NEW: "首轮", ADJUSTED: "超时替换后", **report.web.LABELS}
PRIOR = report.prior


def checked(batch, original_rows):
    rows = ledger.manifest(batch, campaign.BASE, archived=True)
    require(
        list(rows.items()) == [(s, m) for s, m in original_rows.items() if s in rows]
    )
    eff = decisions.effective(batch, rows)
    require(eff and len(eff) == len(rows))
    evaluated = read(batch / "evaluation.json")
    require(evaluated["planned"] == evaluated["exported"] == len(rows))
    require(read(batch / "retirement.json")["readback"])
    require(
        allocation.totals(read(batch.parent / "allocation.json")) == allocation.ZERO
    )
    require(read(batch.parent / "resources.json")["cloud_delete_calls"] == 0)
    report.original.MAIN = batch
    report.original.CFG = dict(CFG, teachers={"genv1": CFG["teachers"][NEW]})
    with ThreadPoolExecutor(6) as pool:
        inspected = dict(
            zip(eff, pool.map(report.original.inspect_sample, eff.items()), strict=True)
        )
    if batch != BASE:
        runs = Counter(read(p)["kind"] for p in batch.glob("runs/*/receipt.json"))
        stats = [i[1] for i in inspected.values()]
        ticks = snapshots(batch)
        ops = {
            "runs": runs,
            "first": ticks[0]["at"],
            "last": ticks[-1]["at"],
            "rows": len(eff),
            "decisions": read(batch / "decisions.sha256"),
            "discrepancies": sum(
                v["score"] != v["recorded_score"] for v in eff.values()
            ),
            "http": {
                lane: Counter(
                    str(h.get("status")) for v in eff.values() for h in v["http"][lane]
                )
                for lane in ("answer", "judge")
            },
            "dispatch_time": timing.timeline(batch),
            "active": report.original.peak([(i["start"], i["end"]) for i in stats]),
            "latency_ms": PRIOR.distribution(w for i in stats for w in i["waits"]),
            "incidents": Counter(
                read(p)["stage"] + "/" + read(p)["error"]
                for p in batch.glob("incidents/*.json")
            ),
        }
        freeze(batch.parent / "checks/operations.json", ops)
    return {s: i[0] for s, i in inspected.items()}, eff


def snapshots(batch):
    with (batch / "events.jsonl").open("rb") as f:
        return list(timing.snapshots(f, os.fstat(f.fileno()).st_size))


def overlap(batches):
    events = []
    for b in batches:
        for row in snapshots(b):
            events.append((row["at"], b.name, row))
    current = {}
    peak = Counter()
    for _, name, row in sorted(events, key=lambda ev: ev[0]):
        current[name] = row
        used = Counter()
        for v in current.values():
            used.update(v["reserved"])
            used["queue"] += v["states"].get("queued", 0)
            used["dispatchable"] += v["dispatchable"]
        used["sandboxes"] = used["answer"] + used["verify"]
        peak |= used
    judges = []
    for b in batches:
        path = b.parent / "judge-slots/usage.jsonl"
        if path.exists():
            with path.open() as f:
                judges.extend((x[2], x[3]) for x in map(json.loads, f))
    peak["judge"] = report.original.peak(judges)["peak"]
    require(
        peak["answer"] <= 128
        and peak["verify"] <= 8
        and peak["sandboxes"] <= 136
        and peak["judge"] <= 8
    )
    return peak


def settle(changes):
    """Independent readback, including the probe and any verification-only runs."""
    from backends import mirror

    batches = [BASE, *(p.parent for p in groups())]
    rids = {}
    cfg = read(BASE / "config.json")
    abra.preflight(cfg)
    expected = {r["test"]["verification"]["run"] for r in changes if "test" in r}
    (probe,) = LOCAL.glob("probes/runs/*/verified.json")
    x = read(probe)
    require(x["verified"] and x["cleanup"] == "completed")
    extra = expected | {x["run"]}
    counts = Counter()
    for p in LOCAL.glob("**/runs/*/receipt.json"):
        r = read(p)
        rid = p.parent.name
        require(rid == r["run_id"] and rid not in rids)
        require(all(cfg[k] == r[k] for k in ("image", "commit", "tenant", "owner")))
        name = p.parents[2].name
        if rid in extra:
            state = abra.cli("status", rid, "--json")
            require(
                state["runId"] == rid
                and state["status"] == "COMPLETED"
                and state["cleanup"]["state"] == "completed"
            )
            name = "recheck" if rid in expected else "probe"
        else:
            require(p.parents[2] in batches and p.with_name("settled.json").exists())
        counts[name + "/" + r["kind"]] += 1
        rids[rid] = sha(p.read_bytes())
    require(extra <= rids.keys() and counts["recheck/verify"] == len(expected))
    builds = {read(b.parent / "build.json")["run"] for b in batches}
    require(len(builds) == 1 and not builds.intersection(rids))
    owned = builds | rids.keys()
    runs = abra.cli("list", "--all")
    states = {r["runId"]: r["status"] for r in runs}
    require(
        len(runs) == len(states)
        and all(states.get(k) in dispatch.TERMINAL for k in owned)
    )
    current = mirror.snapshot([])
    for b in batches:
        root = b.parent
        before = read(campaign.private(root) / "images/before.json")
        audit = read(root / "resources.json")
        require(
            read(b / "retirement.json")["cloud_delete_calls"]
            == audit["cloud_delete_calls"]
            == 0
        )
        require(
            sha(encoded(before)) == audit["before"]
            and not before["repos"]
            and not audit["repos"]
        )
        require(before["templates"] == current["templates"] and not before["sandboxes"])
        require(not campaign.job_list(root))
    summary = {
        "verified": True,
        "at": abra.now(),
        "changes_sha256": sha(encoded(changes)),
        "receipts_sha256": sha(encoded(sorted(rids.items()))),
        "runs": counts,
        "submitted": len(rids),
        "reused_build": len(builds),
        "states": Counter(states[k] for k in rids),
        "outside_active": sum(
            v not in dispatch.TERMINAL for k, v in states.items() if k not in owned
        ),
        "fc_at": current["at"],
        "templates_unchanged": len(current["templates"]),
        "fc_live": len(current["sandboxes"]),
        "own_fc_created": 0,
        "cloud_delete_calls": 0,
        "snapshot_sha256": sha(encoded(current)),
        "controller_peaks": overlap(batches),
    }
    freeze(SUP / "settlement.json", summary)
    return summary


def test_results(batches):
    available = {}
    for p in SUP.glob("verification/*/result.json"):
        v = read(p)
        k = (v["batch"], v["case"], v["sample"])
        require(
            k not in available and v["cleanup"] == "completed" and v["model_calls"] == 0
        )
        available[k] = (p.parent, v)
    tested = {}
    for batch in batches:
        for sample, data in targets(batch, "tests_timeout").items():
            key = (batch.name, data["case_sha256"], sample.index)
            folder, v = available.pop(key)
            before = batch / sample.path
            old = read(before / "verification.json")
            proof = read(folder / sample.path / "verification.json")
            answer = read(before / "answer.json")
            require(
                answer["identity"] == v["original_answer"]
                and old["identity"] == v["original_verification"]
            )
            require(
                proof["identity"] == v["verification"]
                and proof["archive_sha256"] == v["archive"]
            )
            require(proof["identity"]["run"] != old["identity"]["run"])
            require(sha(encoded(read(before / "verify-ready.json"))) == v["inputs"])
            require(
                v["original_patch"]
                == v["replayed_patch"]
                == answer["artifacts"]["files"]["model.patch"]
            )
            raw, _ = grade.original(folder, sample, proof, "verify")
            require(
                raw["receipt"]["kill_ok"]
                and raw["receipt"]["verification"]["files"]["model.patch"]["sha256"]
                == v["original_patch"]
            )
            require(proof["files"].get("exit-code"))
            original, files = grade.original(
                batch, sample, answer["artifacts"], "answer"
            )
            ref = archive.material(batch, sample) / "reference.json"
            require(sha(ref.read_bytes()) == batches[batch][sample]["reference"])
            result = replay.recorded_verification(
                folder,
                sample,
                batches[batch][sample],
                adapter(sample.dataset)[0],
                read(ref),
                original,
                files,
            )
            require(
                result == v["result"]
                and not result.get("reward_conflict")
                and sample not in tested
            )
            tested[sample] = v
    require(not available)
    return tested


def measures(batch, s, item):
    raw = archive.packet(batch, s, "answer") / item["identity"]["run"] / "archive.json"
    require(sha(raw.read_bytes()) == item["archive"])
    a = read(raw)
    h = a["http_attempts"]
    seconds = (a["receipt"]["answer_finished_ms"] - h[0]["started_ms"]) / 1000
    require(seconds > 0)
    waits = [p[1] / 1000 for p in a["waits_ms"] if not p[2]]
    return {
        "seconds": round(seconds, 3),
        "output": item["output"],
        "tps": round(item["output"] / seconds, 3),
        "header_p50": median(waits) if waits else None,
        "http": len(h),
    }


def join(rows, orig, fresh, tested, first_eff, new_eff):
    expected = {s for s, v in orig.items() if v["result"]["label"] == "timeout"}
    require(set(fresh) == expected == set(targets(BASE, "timeout")))
    output = {}
    detail = []
    for s in rows:
        old = orig[s]
        new = old
        if s in fresh:
            batch, new = fresh[s]
            require(new["case"] == old["case"] and new["sample"] == old["sample"])
            require(
                old["result"]["score"] == 0
                and old["identity"]["session"] != new["identity"]["session"]
            )
            require(new_eff[s]["teacher"] == first_eff[s]["teacher"])
        if s in tested:
            v = tested[s]
            require(
                new["identity"] == v["original_answer"]
                and new["result"]["label"] == "tests_timeout"
            )
            new = dict(new, result=v["result"], verification=v["verification"])
        require((s in expected or s in tested) or old == new)
        output[s] = new
        if s not in expected and s not in tested:
            continue
        entry = {
            "dataset": s.dataset,
            "case_sha256": old["case"],
            "sample": s.index,
            "first": old["identity"],
            "selected": new["identity"],
            "first_score": old["result"]["score"],
            "score": new["result"]["score"],
            "label": new["result"]["label"],
            "first_archive": old["archive"],
            "selected_archive": new["archive"],
            "mode": "answer" if s in fresh else "verify",
            "first_metrics": measures(BASE, s, old),
        }
        if s in fresh:
            entry.update(
                selected_metrics=measures(batch, s, new),
                complete=new_eff[s]["complete"],
                resample_label=fresh[s][1]["result"]["label"],
            )
        if s in tested:
            entry["test"] = tested[s]
        detail.append(entry)
    require(
        len(output) == len(rows) == 2679
        and len(detail) == len(expected | tested.keys())
    )
    require(len({i["identity"]["session"] for i in output.values()}) == len(output))
    return output, detail


def effects(detail):
    result = {}
    for unit in [*CFG["order"], "all"]:
        selected = [r for r in detail if unit == "all" or r["dataset"] == unit]
        if not selected:
            continue
        answers = [r for r in selected if r["mode"] == "answer"]
        tests = [r for r in selected if "test" in r]
        stats = {
            "positions": len(selected),
            "resampled": len(answers),
            "rechecked": len(tests),
            "complete": sum(r["complete"] for r in answers),
            "full_credit": sum(r["score"] == 1 for r in answers),
            "repeated_timeout": sum(r["label"] == "timeout" for r in answers),
            "labels": Counter(r["label"] for r in answers),
            "test_labels": Counter(r["test"]["result"]["label"] for r in tests),
            "test_delta": sum(r["test"]["result"]["score"] for r in tests),
            "delta": sum(r["score"] - r["first_score"] for r in selected),
        }
        for period in ("first", "selected"):
            measures_ = [r[period + "_metrics"] for r in answers]
            stats[period] = {
                k: PRIOR.distribution(m[k] for m in measures_)
                for k in ("seconds", "output", "tps", "header_p50")
            }
        result[unit] = stats
    return result


def compute():
    rows = ledger.manifest(BASE, campaign.BASE, archived=True)
    history = report.history(rows)
    genv1 = decisions.effective(report.original.MAIN, rows)
    require(all(genv1[s]["identity"] == history["genv1"][s]["identity"] for s in rows))
    initial, base_eff = checked(BASE, rows)
    baseline = report.compare(rows, {NEW: initial, **history})
    require(baseline == read(LOCAL / "comparison.json"))
    batches = {BASE: rows}
    fresh = {}
    new_eff = {}
    for seal in groups():
        b = seal.parent
        data, eff = checked(b, rows)
        require(not set(data) & fresh.keys())
        batches[b] = ledger.manifest(b, campaign.BASE, archived=True)
        require(
            read(b / "answer-endpoint.sha256") == read(BASE / "answer-endpoint.sha256")
        )
        fresh.update({s: (b, v) for s, v in data.items()})
        new_eff.update(eff)
    tested = test_results(batches)
    revised, detail = join(rows, initial, fresh, tested, base_eff, new_eff)
    adjusted = report.compare(rows, {NEW: revised, **history})
    impact = effects(detail)
    delivery = {}
    for unit in [*CFG["order"], "all"]:
        samples = [s for s in rows if unit == "all" or s.dataset == unit]
        retry = [s for s in samples if s in fresh]
        require(all(not base_eff[s]["complete"] for s in retry))
        delivery[unit] = {
            "n": len(samples),
            "complete": {
                NEW: sum(base_eff[s]["complete"] for s in samples),
                ADJUSTED: sum(new_eff.get(s, base_eff[s])["complete"] for s in samples),
                "genv1": sum(genv1[s]["complete"] for s in samples),
            },
        }
        if retry:
            scores = [revised[s]["result"]["score"] for s in retry]
            original = [genv1[s]["score"] for s in retry]
            impact[unit]["genv1_score"] = sum(original)
            impact[unit]["paired_genv1"] = PRIOR.paired(scores, original)
            impact[unit]["faster"] = sum(
                r["selected_metrics"]["tps"] > r["first_metrics"]["tps"]
                for r in detail
                if r["mode"] == "answer" and (unit == "all" or r["dataset"] == unit)
            )
    table = {}
    checks = {}
    for unit in CFG["order"]:
        base = baseline["results"][unit]
        follow = adjusted["results"][unit]
        require(
            follow[NEW]["score"] - base[NEW]["score"]
            == impact.get(unit, {}).get("delta", 0)
        )
        table[unit] = {
            NEW: base[NEW],
            ADJUSTED: follow[NEW],
            **{
                k: dict(
                    base[k],
                    after=follow[k]["paired"],
                    after_length=follow[k]["paired_length"],
                )
                for k in history
            },
        }
        group = {NEW: initial, ADJUSTED: revised, **history}
        s = next(
            s
            for s in rows
            if s.dataset == unit
            and all(
                g[s]["result"]
                and g[s]["output"] is not None
                and (g[s]["judge"] or unit not in PRIOR.EXPECTED["kd"])
                for g in group.values()
            )
        )
        checks[unit] = {k: g[s] for k, g in group.items()}
        require(len({v["case"] for v in checks[unit].values()}) == 1)
    total = {**baseline["total"], ADJUSTED: adjusted["total"][NEW]}
    require(
        total[ADJUSTED]["total"] - total[NEW]["total"]
        == impact["all"]["selected"]["output"]["total"]
        - impact["all"]["first"]["output"]["total"]
    )
    return {
        "results": table,
        "total": total,
        "judge": CFG["judge"],
        "spot_checks": checks,
        "impact": impact,
        "delivery": delivery,
        "adjustments_sha256": sha(encoded(detail)),
    }, detail


STYLES = """
main{max-width:1800px}
thead th:nth-child(5){background:#d6efe9;color:#075a4c}
tbody td:nth-child(5){background:#f0faf6}
td:nth-child(5) b{color:#07624e}td:nth-child(5) em{background:#13816a}
td:nth-child(6) em{background:#997230}td:nth-child(7) em{background:#885e8d}
td:nth-child(8) em{background:#836556}td:nth-child(9) em{background:#54667f}
#scores .effect{font-size:14px;color:#23465a;line-height:1.6}
@media screen and (min-width:901px){
#scores td:nth-child(4),#scores td:nth-child(5){border-bottom-color:#dbe4ec}
thead th:nth-child(n+4){overflow-wrap:anywhere;word-break:normal}
th:first-child,#lengths th:first-child{width:16.5%}
.ability{width:8%}.count{width:5%}#lengths .count{width:8%}
th,td,th:nth-child(n+4),td[data-label],#lengths th,#lengths td{padding-inline:6px}
#lengths td .stats>*{font-size:clamp(10px,.82vw,13.5px)}
#lengths thead .stats>*{font-size:clamp(10px,.82vw,13px)}
}
@media screen and (min-width:901px) and (max-width:1370px){
.aa-counts{grid-template-columns:auto}
.fraction{display:block;font-size:12px;margin:0}
.ability span{font-size:11px;padding-inline:4px}
.condition{white-space:normal}
}
@media screen and (min-width:901px) and (max-width:1180px){
#lengths thead .stats{display:none}
#lengths td .stats{grid-template-columns:1fr;gap:0}
#lengths td .stats>*{font-size:12px;display:flex;justify-content:space-between}
#lengths td .stats>*::before{content:attr(data-name);color:#536378;font-size:11px;font-weight:400}
}
@media screen and (max-width:900px){
#lengths td[data-label]::before,td[data-label]::before{white-space:normal;word-break:normal;overflow-wrap:anywhere}
td[data-label]{padding-block:7px}
}
@media print{
main{width:100%}
@page{size:A4 landscape;margin:7mm 8mm}
#scores{break-before:auto;margin-top:6px}
#scores .effect{font-size:10px}
thead th:nth-child(n+4){font-size:10px;word-break:normal}
#scores th,#scores td{line-height:1.26;padding:4px}
#scores tbody b{font-size:12px}
#scores .fraction{font-size:10px}
#scores .aa-counts{font-size:9px;gap:2px 4px}
#lengths th,#lengths td{padding:6px 3px}
#lengths .stats>*{font-size:9px}
#lengths small{font-size:9px}
#lengths .count{font-size:10px;width:8%}
th:first-child,#lengths th:first-child{width:16%}
.ability span{font-size:10px;padding-inline:3px}
section p{font-size:10px;line-height:1.4}
}
"""


def render(data, date):
    report.LABELS = LABELS
    html = report.render(data, date).replace(
        "GenV1 GenBioV1 与四路对照", "GenV1 GenBioV1 超时补测与四路对照"
    )
    impact = data["impact"]
    all_ = impact["all"]
    changes = []
    for k in CFG["order"]:
        if k in impact:
            x = impact[k]
            changes.append(f"{report.web.NAMES[k]} {x['delta']:+d}")
    note = (
        f"「超时替换后」采用首轮全部 {all_['resampled']} 道作答超时题的补测结果，并用原补丁重验 {all_['rechecked']} 道测试超时题。"
        f"作答补测中 {all_['full_credit']} 题得满分，{all_['repeated_timeout']} 题再次作答超时。原补丁重验新增 {all_['test_delta']} 分。"
        f"相对首轮的分项得分变化为{'、'.join(changes)}。"
    )
    html = html.replace("</style>", STYLES + "</style>").replace(
        "按 GenV1 GenBioV1 的均值", "按 GenV1 GenBioV1 首轮的均值"
    )
    html = html.replace("</table>", f'</table><p class="effect">{note}</p>', 1)
    require(html.count("<td data-label=") == 138 and html.count("<table ") == 2)
    return html


def fixture():
    data = read(LOCAL.parent / "task-20-deepseek-1214-genv1/comparison.json")
    for cols in [*data["results"].values(), data["total"]]:
        cols.update({NEW: cols["genv1"], ADJUSTED: cols["genv1"]})
    data["impact"] = {
        k: {
            "resampled": 0,
            "rechecked": 0,
            "full_credit": 0,
            "repeated_timeout": 0,
            "test_delta": 0,
            "delta": 0,
        }
        for k in ("all", "deepswe", "office", "browsecomp")
    }
    return render(data, "布局检查")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["--layout"]:
        print(fixture())
    else:
        require(not sys.argv[1:])
        report_data, changes = compute()
        freeze(SUP / "replacements.json", changes)
        freeze(SUP / "comparison.json", report_data)
        proof = SUP / "settlement.json"
        settlement = read(proof) if proof.exists() else settle(changes)
        require(
            settlement["verified"]
            and settlement["changes_sha256"] == sha(encoded(changes))
        )
        write(
            report.DOCS / "summary.html",
            render(report_data, settlement["at"][:10]).encode(),
            replace=True,
        )
        print(
            "checked",
            len(changes),
            "positions and",
            len(report_data["spot_checks"]) * len(LABELS),
            "paired spot checks",
        )
