"""Apply verified replacements to ten fixed cohorts, with a reversible, immutable crosswalk."""

import json
import math
import os
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from statistics import median
from wave import configure, failure

import summary
import swe_audit as swe
from backends import abra, analysis_host
from batch import (
    FIRST,
    HERE,
    PRIVATE,
    campaign,
    encoded,
    freeze,
    ledger,
    read,
    require,
    root_for,
    sha,
)
from core import assets, decisions
from core.files import write
from forecast import DOMAIN
from service_retry import CLAIMS, SCOPE, directory, samples
from settlement import (
    DISPLAY,
    FRAMEWORK,
    budget,
    coverage_metrics,
    d,
    measure_stage,
    merged,
    publish,
)

sys.path.insert(0, str(HERE / "swe-gym-replay"))
import gym_resolution as gym

OUT = HERE / "checks/effective"
NAME = "2026-12-23-v1-interim"
HISTORICAL = "2026-12-22-v1-interim"
ORDER = range(1, 11)


def key(r):
    return sha(encoded(vars(ledger.Sample(r["dataset"], r["id"], 1))))


def training(folder, info):
    p = folder / "exports" / ("training-" + info["sha256"] + ".jsonl")
    d.protected(p, 0o600)
    raw = p.read_bytes()
    require(sha(raw) == info["sha256"])
    rows = list(map(json.loads, raw.splitlines()))
    require(
        len(rows) == info["rows"]
        and sum(x["k3"]["supervision_tokens"] for x in rows)
        == info["supervision_tokens"]
    )
    return rows


def original():
    base = read(HERE / "checks/collection.json")
    summary.validate(base)
    old = read(HERE / "checks" / (HISTORICAL + ".json"))
    require(base["readback"] == sha(encoded(old)) and old["reader"] == d.version())
    require(
        sha(encoded(base))
        == read(SCOPE / "scope.json")["original"]
        == read(swe.R / "checks/draw.json")["original"]
    )
    sources = read(campaign.private(root_for(1)) / "index.json")["sources"]
    original = {n: merged(n) for n in ORDER}
    disk = {
        x["sample_sha256"]: x for x in read(HERE / "checks/disk-queue.json")["items"]
    }
    require(
        Counter(x["dataset"] for x in disk.values()) == Counter(feature=129, swe_gym=11)
    )
    require(
        all(
            x["calls"] == 0 and x["kind"] == "answer" and x["status"] == "startup_audit"
            for x in disk.values()
        )
    )
    slots = defaultdict(list)
    pending = {}
    for n, rows in original.items():
        c = read(root_for(n) / "checks/interim.json")
        require(len(rows) == 1000 and pending.keys().isdisjoint(c["pending"]))
        pending.update(c["pending"])
        for v in rows:
            h = key(v)
            if h in disk:
                require(
                    disk[h] == c["pending"][h] and disk[h]["dataset"] == v["dataset"]
                )
                slots[v["dataset"], n].append(h)
    require(pending == disk)

    def rotate(k):
        return [
            h for col in zip_longest(*(slots[k, i] for i in ORDER)) for h in col if h
        ]

    order = rotate("swe_gym") + rotate("feature")
    require(len(order) == len(set(order)) == 140)
    require(read(swe.TMP / "combined.json")["sources"].items() <= sources.items())
    return base, sources, original, disk, order


def supplemental():
    proof = read(swe.CHECKS / "collection.json")
    require(proof["gym"] == sha(gym.REPORT.read_bytes()))
    require(
        proof["readback"]
        == sha((HERE / "checks" / (proof["name"] + ".json")).read_bytes())
    )
    inputs = read(swe.TMP / "combined.json")
    require(sha(encoded(inputs)) == read(swe.CHECKS / "draw.json")["combined"])
    decisions_by_id = {}
    for b in swe.LANES:
        for _, s, row in swe.results(b):
            row = gym.effective(b, s, row)
            h = row["sample_sha256"]
            require(h not in decisions_by_id and h == sha(encoded(vars(s))))
            decisions_by_id[h] = (b, s, row)
    valid = []
    rejected = []
    for v in inputs["rows"]:
        b, s, x = decisions_by_id.pop(key(v))
        if x["score"] is None:
            rejected.append(
                {
                    "dataset": s.dataset,
                    "shard": b.name,
                    "sample_sha256": key(v),
                    "reason": x["review"]["issue"],
                    "identity": x.get("identity"),
                    "decision": sha(encoded(x)),
                }
            )
        else:
            valid.append((v, b, s, x))
    require(not decisions_by_id and len(valid) == proof["totals"]["scored"])
    require(
        len(valid) + len(rejected) == 140
        and Counter(x["reason"] for x in rejected) == Counter(proof["unresolved"])
    )
    return (
        valid,
        rejected,
        training(FRAMEWORK / "experiments" / swe.T.name, proof["training"]),
    )


def retries():
    report = read(SCOPE / "resolution.json")
    require(report["scope"] == sha((SCOPE / "scope.json").read_bytes()))
    records = {v["sample_sha256"]: v for v in report["items"]}
    valid = {}
    rejected = []
    for b, s, x, meta in samples():
        h = x["sample_sha256"]
        r = records.pop(h)
        dest = directory(b, x)
        require(
            r["original"] == x["identity"]
            and r["ledger"] == str(dest.relative_to(HERE))
        )
        require(x["score"] is None and x["review"] == {"issue": "no_delivery"})
        if r["score"] is None:
            rejected.append(r)
            continue
        row = read(dest / "checks/decision.json")
        require(sha(encoded(row)) == r["decision"] and r["score"] == row["score"])
        require(
            row["sample_sha256"] == h
            and row["identity"] == r["second"]
            and row["identity"] != r["original"]
        )
        valid[h] = (dest, s, row, x, meta, b)
    require(not records and len(valid) + len(rejected) == 6)
    return valid, rejected, training(CLAIMS, report["training"])


def restored_gym():
    report = read(gym.REPORT)
    require(report["version"] == sha((gym.BASE / "version.json").read_bytes()))
    require(report["screening"] == sha((gym.SCREEN / "report.json").read_bytes()))
    scopes = {
        x["sample_sha256"]: x for x in report["items"] if x["group"] == "original"
    }
    require(len(scopes) == 71 and not report["counts"]["original"]["changed_prior"])
    pending = {}
    previous = {}
    for b, s in gym.locate():
        h = sha(encoded(vars(s)))
        if h not in scopes:
            continue
        x = scopes[h]
        if b not in previous:
            previous[b] = gym.previous(b)
        prior = previous[b][s]
        row = gym.effective(b, s, prior)
        require(sha(encoded(row)) == x["decision"] and x["prior"] == prior["score"])
        if x["prior"] is None and x["score"] is not None:
            pending[h] = (b, s, row, prior)
        elif x["prior"] is not None:
            require(x["prior_retained"] == x["retained"])
    current = training(gym.CLAIM, report["training"])
    extra = [v for v in current if v["sample_sha256"] in pending]
    require(len(pending) == report["counts"]["original"]["restored"])
    return pending, extra


def screen(base, restored):
    verdicts = {}
    reasons = Counter(base["screening_reasons"])
    reviews = Counter(base["review_usage"])
    for root, proof in [(swe.CHECKS, swe.T), (SCOPE, SCOPE)]:
        active = proof / "post-rollout/whole-v1.1"
        folder = active / "interim"
        rep = read(folder / "report.json")
        control = read(
            root / ("resolution.json" if root == SCOPE else "collection.json")
        )
        require(sha(encoded(rep)) == control["screening"])
        data = read(folder / "decisions.json")
        require(
            sha(encoded(data))
            == rep["decisions_sha256"]
            == read(folder / "decisions.sha256")
        )
        reasons.update(rep["reasons"])
        for path in active.glob("sealed/*/decisions.json"):
            reviews["early_candidates"] += len(read(path))
        for path in active.glob("**/attempts/*.end"):
            v = read(path)
            require(path.with_suffix(".start").is_file())
            reviews[str(v["status"])] += 1
            for k in ("prompt_tokens", "completion_tokens"):
                reviews[k] += v.get(k, 0)
        for v in data:
            h = v["sample_sha256"]
            require(h not in verdicts and v["action"] in ("KEEP", "DROP"))
            if "REVIEW_UNRESOLVED" in v["reasons"]:
                require(
                    v["action"] == "DROP"
                    and sha((folder / "unresolved" / (h + ".json")).read_bytes())
                    == v["review_pending"]
                )
            verdicts[h] = v
    checked = read(gym.SCREEN / "decisions.json")
    require(
        sha(encoded(checked)) == read(gym.SCREEN / "report.json")["decisions_sha256"]
    )
    for v in checked:
        h = v["sample_sha256"]
        if h in restored:
            require(h not in verdicts)
            verdicts[h] = v
            reasons.update(v["reasons"])
        elif h in verdicts:
            require(verdicts[h] == v)
    for path in gym.SCREEN.parent.glob("sealed/*/decisions.json"):
        reviews["early_candidates"] += len(read(path))
    for path in gym.SCREEN.parent.glob("**/attempts/*.end"):
        v = read(path)
        require(path.with_suffix(".start").is_file())
        reviews[str(v["status"])] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            reviews[k] += v.get(k, 0)
    return verdicts, reasons, reviews


def change(b, s, x, added, verdicts):
    h = x["sample_sha256"]
    require(x["score"] is not None and x["item"] == s.dataset and x["archive_verified"])
    require(
        x["identity"] == read(b / s.path / "answer.json")["identity"]
        and x["selected"] == all(decisions.select(x).values())
    )
    state = "loss" if x["score"] != 1 else "base_excluded"
    unresolved = False
    if x["selected"]:
        v = verdicts.pop(h)
        require(
            x["score"] == 1
            and v["projection_sha256"] == x["projection_sha256"]
            and v["tokens"] == x["k3"]["supervision_tokens"]
        )
        state = "retained" if v["action"] == "KEEP" else "screen_excluded"
        unresolved = "REVIEW_UNRESOLVED" in v["reasons"]
    require((h in added) == (state == "retained"))
    if h in added:
        require(
            all(
                added[h][k] == x[k]
                for k in (
                    "identity",
                    "source_sha256",
                    "projection_sha256",
                    "k3",
                    "spans",
                )
            )
        )
    return {
        "dataset": s.dataset,
        "sample_sha256": h,
        "case_sha256": sha(s.case.encode()),
        "sample": s.index,
        "ledger": str(b.relative_to(HERE)),
        "identity": x["identity"],
        "score": x["score"],
        "stage": state,
        "review_pending": unresolved,
        "decision": sha(encoded(x)),
        "archive": x["archive_sha256"],
    }


def shifts(counts, stages, issues, prior, issue, record, x):
    counts[prior["item"]].subtract(
        {
            "reserved": 1,
            "dispatched": 1,
            "pending": 1,
            "archived": int(bool(prior.get("identity"))),
        }
    )
    require(prior["score"] is None and not prior["selected"] and issues[issue] > 0)
    issues[issue] -= 1
    prev = Counter()
    for k in ("total", "pending"):
        measure_stage(prev, k, prior)
    stages.subtract(prev)
    stage = record["stage"]
    c = counts[x["item"]]
    c.update(
        reserved=1,
        dispatched=1,
        archived=1,
        scored=1,
        full_score=int(x["score"] == 1),
        base_eligible=int(x["selected"]),
        review_pending=int(record["review_pending"]),
    )
    c[stage] += 1
    if stage == "loss":
        c["partial" if x["score"] else "zero"] += 1
    if stage == "retained":
        c["supervision_tokens"] += x["k3"]["supervision_tokens"]
    for k in ("total", stage):
        measure_stage(stages, k, x)


def reconcile():
    base, sources, batches, disk, slots = original()
    valid, skipped, swe_rows = supplemental()
    service, failed, svc_rows = retries()
    restored, gym_rows = restored_gym()
    restored_count = len(restored)
    verdicts, reasons, reviews = screen(base, restored)
    added = {r["sample_sha256"]: r for r in swe_rows + svc_rows + gym_rows}
    require(len(added) == len(swe_rows) + len(svc_rows) + len(gym_rows))
    manifests = {b: ledger.manifest(b, campaign.BASE, archived=True) for b in swe.LANES}
    supplied = dict(zip(slots, valid))
    require(len(supplied) == len(valid))
    changes = []
    parts = {}
    metrics = {}
    unique = defaultdict(set)
    allrows = []
    budgets = Counter(base["budgets"])
    digest = {}
    for n, batch in batches.items():
        root = root_for(n)
        info = read(root / "checks/interim.json")
        initial = training(FRAMEWORK / "experiments" / root.name, info["training"])
        current = {v["sample_sha256"]: v for v in initial}
        cohort = read(root / "checks/cohort.json")
        counts = defaultdict(
            Counter, {k: Counter(v) for k, v in cohort["sources"].items()}
        )
        previous = base["batches"][n - 1]
        require(
            previous["batch"] == n and previous["unresolved"] == cohort["unresolved"]
        )
        stages = Counter(previous["stages"])
        issues = Counter(previous["unresolved"])
        roster = []
        chosen = []
        for pos, v in enumerate(batch, 1):
            h = key(v)
            if h in supplied or h in service or h in restored:
                require(h not in current)
                if h in supplied:
                    first = disk[h]
                    old = {"item": v["dataset"], "score": None, "selected": False}
                    issue = first["status"]
                    who = {k: first[k] for k in ("run", "task", "session")}
                    v, b, s, x = supplied.pop(h)
                    budgets.update(budget(b, s, x, manifests[b][s]))
                elif h in restored:
                    b, s, x, old = restored.pop(h)
                    issue = old["review"]["issue"]
                    who = old["identity"]
                    require(
                        x["identity"] == who
                        and x["archive_sha256"] == old["archive_sha256"]
                    )
                else:
                    b, s, x, old, meta, prior = service.pop(h)
                    issue = old["review"]["issue"]
                    who = old["identity"]
                    budgets.subtract(budget(prior, s, old, meta))
                    budgets.update(budget(b, s, x, meta))
                require(
                    key(v) == x["sample_sha256"]
                    and (
                        who["session"] != x["identity"]["session"]
                        or issue in ("test_collection_error", "test_target_mismatch")
                    )
                )
                record = change(b, s, x, added, verdicts)
                shifts(counts, stages, issues, old, issue, record, x)
                changes.append(
                    {
                        "batch": n,
                        "position": pos,
                        "original": {
                            "dataset": old["item"],
                            "sample_sha256": h,
                            "identity": who,
                            "reason": issue,
                        },
                        "effective": record,
                    }
                )
                h = key(v)
                if h in added:
                    current[h] = added[h]
            roster.append(v)
            if h in current:
                chosen.append(current.pop(h))
        require(
            not current
            and len(roster) == 1000
            and [r for r in chosen if r["sample_sha256"] not in added] == initial
        )
        require(
            all(v >= 0 for c in [*counts.values(), stages, issues] for v in c.values())
        )
        require(
            Counter(v["dataset"] for v in roster)
            == Counter({k: c["reserved"] for k, c in counts.items()})
        )
        idx = {"sources": sources, "rows": roster}
        out = PRIVATE / "effective" / root.name / "index.json"
        freeze(out, idx)
        d.protected(out, 0o600)
        digest[root.name] = sha(out.read_bytes())
        allrows.extend(roster)
        for v in chosen:
            src = d.source(v)
            for k in (
                "sample_sha256",
                "token_sha256",
                "id",
                "session_id",
                "task_id",
                "agenticfs_path",
            ):
                token = v[k] if k in ("sample_sha256", "token_sha256") else src[k]
                require(token and token not in unique[k])
                unique[k].add(token)
        parts[f"part-{n - 1:05}.parquet"] = chosen
        metrics[n] = (counts, +stages, +issues)
    require(
        not service
        and not supplied
        and not restored
        and not verdicts
        and len(changes) == len(valid) + 6 - len(failed) + restored_count
    )
    require(len({r["effective"]["sample_sha256"] for r in changes}) == len(changes))
    for r in changes:
        if (
            r["original"]["reason"] == "startup_audit"
            and r["original"]["dataset"] == "swe_gym"
        ):
            require(r["effective"]["dataset"] == "swe_gym")
    require(
        len({r["effective"]["identity"]["session"] for r in changes}) == len(changes)
    )
    require(
        {
            r["effective"]["sample_sha256"]
            for r in changes
            if r["effective"]["stage"] == "retained"
        }
        == added.keys()
    )
    require(len(unique["sample_sha256"]) == base["totals"]["retained"] + len(added))
    require(
        budgets["requests"] == budgets["remaining_verified"] + budgets["no_prior_usage"]
    )
    ids = sorted((r["dataset"], r["id"]) for r in allrows)
    require(len(ids) == len(set(ids)) == 10000)
    assets.check_index({"sources": sources, "rows": allrows})
    crosswalk = {
        "original": sha(encoded(base)),
        "denominator": len(ids),
        "identities": sha(encoded(ids)),
        "indexes": digest,
        "service": sha((SCOPE / "resolution.json").read_bytes()),
        "supplement": sha((swe.CHECKS / "collection.json").read_bytes()),
        "gym_resolution": sha(gym.REPORT.read_bytes()),
        "restored_original_gym": restored_count,
        "swe_replaced": len(valid),
        "service_replaced": 6 - len(failed),
        "unchanged_startup": len(skipped),
        "changes": changes,
        "excluded_supplement": skipped,
        "unresolved_retry": failed,
        "added_tracks": len(added),
    }
    freeze(OUT / "replacements.json", crosswalk)
    base.update(
        identities=crosswalk["identities"],
        replacement=sha(encoded(crosswalk)),
        review_usage=reviews,
        screening_reasons=reasons,
        budgets=budgets,
        name=NAME,
    )
    for p in (
        OUT / "replacements.json",
        gym.REPORT,
        gym.BASE / "version.json",
        gym.BASE / "checks/regression.json",
        gym.BASE / "checks/terminal.json",
        HERE / "checks/collection.json",
        HERE / "checks/disk-queue.json",
        swe.CHECKS / "collection.json",
        swe.CHECKS / "incomplete-export.json",
        SCOPE / "resolution.json",
        SCOPE / "scope.json",
    ):
        base["evidence"][str(p.relative_to(HERE))] = sha(p.read_bytes())
    print(
        abra.now(),
        "effective",
        len(changes),
        len(added),
        len(skipped),
        len(failed),
        flush=True,
    )
    return base, parts, metrics, added


def coverage(parts, added):
    extra = {}
    for n, rows in enumerate(parts.values(), 1):
        path = OUT / root_for(n).name / "coverage-added.json"
        new = [v for v in rows if v["sample_sha256"] in added]
        sig = sha(encoded([r["sample_sha256"] for r in new]))
        if new:
            if not path.is_file():
                freeze(path, dict(samples=sig, **coverage_metrics.summarize(d, new)))
            delta = read(path)
            require(delta["samples"] == sig)
            extra[n] = delta
    return extra


def final_metrics(base, parts, metrics, proof, added, extra):
    combined = {k: Counter() for k in FIRST}
    classes = defaultdict(Counter)
    outstanding = Counter()
    stages = Counter()
    for n, f in enumerate(proof["files"], 1):
        require(f["name"] == f"part-{n - 1:05}.parquet")
        counts, loss, issues = metrics[n]
        c = read(root_for(n) / "checks/interim-coverage.json")
        cov = defaultdict(Counter, {k: Counter(v) for k, v in c["sources"].items()})
        if n in extra:
            require(all(extra[n][k] == c[k] for k in ("reader", "classifier")))
            for k, v in extra[n]["sources"].items():
                cov[k].update(v)
        cats = defaultdict(Counter)
        for k in FIRST:
            q = counts[k]
            v = Counter(f["sources"].get(k, {}))
            require(
                v["tracks"] == q["retained"] == cov[k]["tracks"]
                and v["supervision_tokens"] == q["supervision_tokens"]
            )
            for j in ("segments", "turns", "full_tokens", "original_tokens", "images"):
                q[j] = v[j]
            require(q["reserved"] == q["dispatched"] == q["scored"] + q["pending"])
            require(
                q["scored"] == q["loss"] + q["full_score"]
                and q["loss"] == q["zero"] + q["partial"]
            )
            require(
                q["full_score"] == q["base_eligible"] + q["base_excluded"]
                and q["base_eligible"] == q["retained"] + q["screen_excluded"]
            )
            cats[DOMAIN[k]].update(q)
            combined[k].update(q)
            combined[k].update(cov[k])
        totals = sum(cats.values(), Counter())
        require(
            totals["reserved"] == loss["total_rows"] == 1000
            and totals["pending"] == sum(issues.values()) == loss["pending_rows"]
        )
        require(
            totals["retained"] == len(parts[f["name"]]) == loss["retained_rows"]
            and totals["supervision_tokens"] == loss["retained_supervision"]
        )
        batch = base["batches"][n - 1]
        batch.update(
            categories=cats,
            coverage=sum(cov.values(), Counter()),
            stages=loss,
            unresolved=issues,
            totals=totals,
        )
        outstanding.update(issues)
        stages.update(loss)
        freeze(
            OUT / root_for(n).name / "cohort.json",
            {
                "sources": counts,
                "coverage": cov,
                "unresolved": issues,
                "stages": loss,
                "totals": totals,
                "parquet": f["sha256"],
            },
        )
    for k, c in combined.items():
        classes[DOMAIN[k]].update(c)
    totals = sum(combined.values(), Counter())
    old = base["totals"]
    require(totals["retained"] == old["retained"] + len(added))
    require(
        totals["supervision_tokens"]
        == old["supervision_tokens"]
        + sum(v["k3"]["supervision_tokens"] for v in added.values())
    )
    require(
        totals["review_pending"]
        == base["screening_reasons"].get("REVIEW_UNRESOLVED", 0)
    )
    require(
        totals["scored"]
        == old["scored"] + len(read(OUT / "replacements.json")["changes"])
    )
    for k in (
        "tracks",
        "segments",
        "turns",
        "full_tokens",
        "supervision_tokens",
        "images",
        "original_tokens",
    ):
        require(proof["totals"].get(k, 0) == totals[k])
    lengths = sorted(
        v["k3"]["supervision_tokens"] for rows in parts.values() for v in rows
    )
    require(
        len(lengths) == totals["retained"]
        and sum(lengths) == totals["supervision_tokens"]
    )
    sizes = {
        "median": median(lengths),
        "p95": lengths[math.ceil(0.95 * len(lengths)) - 1],
        "top_decile": sum(lengths[-math.ceil(0.1 * len(lengths)) :]),
    }
    base.update(
        totals=totals,
        stages=stages,
        sources=combined,
        classes=classes,
        unresolved=outstanding,
        supervision_distribution=sizes,
        readback=sha(encoded(proof)),
    )
    summary.validate(base)


def total_usage(base):
    first = base["batches"][-1]["costs"]
    c = Counter(first["cumulative"])
    for f, count in [
        (swe.CHECKS / "collection.json", 140),
        (SCOPE / "resolution.json", 6),
    ]:
        u = read(f)["usage"]
        a = u["assistants"]
        c.update(
            questions=count,
            inputs=sum(a.get(k, 0) for k in ("input", "cacheRead", "cacheWrite"))
            + u["delta"]["input"],
            outputs=a.get("output", 0) + u["delta"]["output"],
        )
    require(c["questions"] == 10146)
    ref = first["reference_counts"]
    usd = first["reference_usd"]
    return {
        "cumulative": c,
        "reference_counts": ref,
        "reference_usd": usd,
        "actual_usd": None,
        "estimated_usd_by_basis": {k: round(usd * c[k] / v, 2) for k, v in ref.items()},
    }


def deliver():
    analysis_host.configure(read(root_for(1) / "runtime.json"))
    base, parts, metrics, added = reconcile()
    base["costs_including_replacements"] = total_usage(base)
    base["batch_timing_and_usage"] = "initial_dispatch"
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(coverage, parts, added)
        proof = d.run(parts, NAME)
        extra = job.result()
    final_metrics(base, parts, metrics, proof, added, extra)
    rec = read(OUT / "replacements.json")
    c = base["totals"]
    folder = PRIVATE / NAME
    doc = publish.doc(
        proof,
        DOMAIN,
        DISPLAY,
        f"本受限暂结包为十批 10,000 题的替换后合并版。{rec['swe_replaced']} 道新 SWE 题替换无作答的启动失败题，{rec['service_replaced']} 道服务异常题按原题首次有效结果回填，另有 {rec['restored_original_gym']} 道原批次 SWE-Gym 通过原补丁复判恢复。共 {c['scored']:,} 题完成判分，{c['pending']} 题未决。"
        "教师为 Gemini 4 Carbon，高思考档，服务默认采样。按来源使用原版规则、独立验证或模型判分。仅保留满分、完整、可回放并通过整轨筛选的示范。"
        "本包已包含入选的增补轨迹，请单独读取，避免叠加首轮暂结包或 SWE 增补包造成重复。",
    )
    write(folder / "README.md", doc)
    expected = dict(proof["hashes"], **{"README.md": sha(doc)})
    publish.check(folder, expected)
    count = subprocess.check_output(
        [sys.executable, "-B", "-c", publish.EXAMPLE],
        cwd=folder,
        stderr=subprocess.DEVNULL,
    )
    require(
        count.decode().strip() == str(c["segments"]) + " 段" and len(expected) == 13
    )
    base.update(
        instructions=sha(doc),
        checks={
            "files": len(expected),
            "bytes": sum(p.stat().st_size for p in folder.iterdir()),
            "example_segments": c["segments"],
            "verified": expected,
        },
    )
    freeze(OUT / "collection.json", base)
    print(abra.now(), "complete", c, base["unresolved"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        configure()
        lock = d.protect()
        try:
            deliver()
        finally:
            lock.close()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
