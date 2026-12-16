"""Publish additive per-item totals and enforce the closeout boundary for recalibration."""

import json
import math
import os
import sys
from collections import Counter
from datetime import datetime
from statistics import median
from series import (
    HERE,
    OLD,
    WORK,
    ITEMS,
    WEIGHTS,
    TARGET,
    VERSION,
    aggregate,
    contribution,
    root_for,
    read,
    digest,
    freeze,
    fail,
    sha,
    encoded,
    need,
)
from proof import ordered_rows, index_for, training_info
from core import allocation, archive, campaign, ledger, timing, controller
from core.files import write
import metrics

CATEGORIES = ("zero", "pending", "base_exclusion", "screen_exclusion", "retained")


def partition(row, screen):
    if row["score"] is None:
        need(row["review"].get("issue"))
        return "pending"
    need(row["score"] in (0, 1))
    if not row["score"]:
        return "zero"
    if not row["selected"]:
        return "base_exclusion"
    need(screen["action"] in ("DROP", "KEEP"))
    return "retained" if screen["action"] == "KEEP" else "screen_exclusion"


def lengths(rows):
    detail = {}
    for k in ("full_tokens", "supervision_tokens"):
        sizes = sorted(r["k3"][k] for r in rows)
        n = len(sizes)
        total = sum(sizes)
        detail[k] = dict(
            total=total,
            median=median(sizes) if n else None,
            p95=sizes[math.ceil(0.95 * n) - 1] if n else None,
            maximum=max(sizes, default=None),
            top10=sum(sizes[-math.ceil(n / 10) :]) / total if total else None,
        )
    return dict(rows=len(rows), **detail)


def tallies(rows):
    return dict(
        rows=len(rows), supervision=sum(r["k3"]["supervision_tokens"] for r in rows)
    )


def demonstrations(item, kept, signals, index):
    def calls(r):
        return signals[r["sample_sha256"]]["tools"]

    if item == "science_python":
        return dict(python=tallies([r for r in kept if r["trace"].get("python_calls")]))
    if item.startswith("dr_tulu2"):
        groups = []
        for r in kept:
            entries = calls(r)
            # Count paired retrieval actions by model turn, including parallel fan-out once.
            groups.append(
                (
                    r,
                    len(
                        {
                            a["t"]
                            for a in entries
                            if a["tool"] in ("search", "webterminal")
                        }
                    ),
                    len({a["t"] for a in entries if a["tool"] == "search"}),
                )
            )
        return {
            name: tallies([r for r, n, q in groups if (q if search else n) >= minimum])
            for name, search, minimum in [
                ("retrieval", False, 1),
                ("multi_retrieval", False, 2),
                ("search", True, 1),
                ("multi_search", True, 2),
            ]
        }
    if item == "workplace":
        return dict(
            business=tallies([r for r in kept if any(e["ok"] for e in calls(r))])
        )
    if item in ITEMS[-4:]:
        return dict(
            originals=len({index[r["sample_sha256"]]["image_sha256"] for r in kept}),
            inputs=sum(r["k3"]["images"] for r in kept),
        )
    return {}


def model_usage(ordered):
    usage = Counter()
    costs = Counter()
    delta = Counter()
    requests = []
    for b, s, r in ordered:
        raw = read(
            archive.packet(b, s, "answer") / r["identity"]["run"] / "archive.json"
        )
        session = Counter()
        for a in raw["assistants"]:
            v = a.get("usage") or {}
            cost = (v.get("cost") or {}).get("total")
            costs["missing" if cost is None else "zero" if cost == 0 else "priced"] += 1
            if cost:
                costs["reported"] += cost
            session.update(
                {
                    k: v.get(k) or 0
                    for k in ("input", "cacheRead", "cacheWrite", "output", "reasoning")
                }
            )
        usage.update(session)
        seen = r.get("usage") or {}
        diff = (seen.get("inputTokens") or 0) - sum(
            session[k] for k in ("input", "cacheRead", "cacheWrite")
        )
        delta.update(
            input=diff,
            output=(seen.get("outputTokens") or 0) - session["output"],
            cases=int(bool(diff)),
            compactions=r["trace"].get("compactions", 0),
        )
        requests.extend(
            z["request_id"] for z in r["http"]["answer"] if z.get("request_id")
        )
    return dict(
        assistants=usage,
        cost=costs,
        delta=delta,
        identified=len(requests),
        unique=len(set(requests)),
        request_digest=sha(encoded(sorted(requests))),
    )


def service_usage(root):
    trial = root / "checks/trial" / VERSION
    groups = {"screen": [], "blind": [], "challenge": []}
    attempts = {}
    for f in (trial / "attempts").glob("*.start"):
        start = read(f)
        end = read(f.with_suffix(".end"))
        attempts.setdefault(start["request"], []).append((start["time"], end))
        groups["screen"].append(end)
    # Only add metering to an unambiguous sequence of invalid HTTP 200 responses.
    # It is already present for successful requests.
    for f in (root / "checks/diagnostics").glob("*.json"):
        if not f.stem.rsplit("-", 1)[1].isdigit():
            continue
        diag = read(f)
        if diag["valid"] or not diag["responses"]:
            continue
        offset = int(f.stem.rsplit("-", 1)[1])
        targets = sorted(attempts[diag["request"]], key=lambda x: x[0])[
            offset : offset + 3
        ]
        if len(targets) != len(diag["responses"]):
            continue
        for (at, rec), response in zip(targets, diag["responses"], strict=True):
            need(at >= diag["started"] and rec["status"] == "invalid")
            rec.update(response["usage"])
    for row in map(
        json.loads,
        (root / "checks/blind/votes.jsonl").read_bytes().splitlines()
        if (root / "checks/blind/votes.jsonl").exists()
        else [],
    ):
        if row["status"] != "start":
            groups["blind" if row["mode"] == "a" else "challenge"].append(row)
    out = {}
    for key, rows in groups.items():
        out[key] = dict(
            requests=len(rows),
            statuses=Counter(str(z["status"]) for z in rows),
            ok=sum(z["status"] == "ok" for z in rows),
            metered=sum(
                "prompt_tokens" in z and "completion_tokens" in z for z in rows
            ),
            input=sum(z.get("prompt_tokens", 0) for z in rows),
            output=sum(z.get("completion_tokens", 0) for z in rows),
        )
    for f in (root / "checks/blind/normalized").glob("*.json"):
        rec = read(f)
        key = "blind" if rec["mode"] == "a" else "challenge"
        need(rec["origin"] in ("verified_excerpt_offsets", "single_turn_scope"))
        failed = [z for z in groups[key] if z["input_sha256"] == rec["input_sha256"]]
        need(all(z["status"] == "ValueError" for z in failed))
        need([z["uuid"] for z in failed] == rec["attempts"])
        out[key]["offline_decoded"] = out[key].get("offline_decoded", 0) + 1
    return out


def timeline(root):
    totals = Counter()
    times = []
    peak = Counter()
    adjustments = []
    examples = {}
    attempts = Counter()
    limits = campaign_limits(root)
    for line in (root / "allocations.jsonl").read_bytes().splitlines():
        rec = json.loads(line)
        charge = allocation.totals(rec["batches"])
        need(
            charge == rec["occupied"]
            and all(charge[k] <= cap for k, cap in limits.items())
        )
        peak |= Counter(charge)
        active = {
            k: v["target"]["slots"]
            for k, v in rec["batches"].items()
            if v["target"]["slots"]
        }
        if len(active) > 1:
            examples.setdefault(tuple(active), dict(at=rec["at"], targets=active))
        adjustments.append((datetime.fromisoformat(rec["at"]), charge["slots"]))
    for n in campaign.experiment(root)["shards"]:
        batch = root / n
        summary = timing.timeline(batch)
        if summary:
            totals.update(summary["totals"])
            with (batch / "events.jsonl").open("rb") as stream:
                end = stream.seek(0, 2)
                stale = 3 * median(dt for _, dt in timing.intervals(stream, end))
                for row, dt in timing.intervals(stream, end):
                    if dt > stale or "dispatchable" not in row:
                        totals["dispatch_missing_seconds"] += dt
                    else:
                        totals["dispatchable"] += dt * row["dispatchable"]
        else:
            totals["unmeasured_shards"] += 1
        for rid, rec in controller.receipts(batch).items():
            folder = batch / "runs" / rid
            times.extend(
                [
                    datetime.fromisoformat(rec["prepared"]),
                    datetime.fromisoformat(read(folder / "settled.json")["at"]),
                ]
            )
            stage = rec["kind"]
            attempts[stage + "_runs"] += 1
            attempts[stage + "_samples"] += len(rec["ids"])
            attempts[stage + "_submits"] += len(list(folder.glob("submit-*.json")))
            attempts[stage + "_released"] += len(list(folder.glob("*.released.json")))
    # The allocation ledger changes only on grants or acknowledgment, even
    # between snapshots. Integrate that ceiling separately from worker telemetry.
    begin, end = min(times), max(times)
    idle = Counter()
    previous, used = begin, 0
    for at, current in adjustments + [(end, 0)]:
        if at > previous:
            seconds = (min(at, end) - previous).total_seconds()
            idle["charged"] += used * seconds
            idle["unallocated"] += (limits["slots"] - used) * seconds
            previous = min(at, end)
        if at >= end:
            break
        used = current
    need(
        math.isclose(
            sum(idle.values()), (end - begin).total_seconds() * limits["slots"]
        )
    )
    return dict(
        ledger=digest(root / "allocations.jsonl"),
        allocation_slot_seconds=idle,
        changes=len(adjustments),
        peak=peak,
        examples=list(examples.values()),
        first=min(times).isoformat(),
        last=max(times).isoformat(),
        seconds=(max(times) - min(times)).total_seconds(),
        slot_seconds=totals,
        attempts=attempts,
    )


def campaign_limits(root):
    return read(root / "limits.json")["limits"]


def reconciliation(root, ordered):
    incidents = []
    filtered = []
    for b, s, row in ordered:
        if (row["result"] or {}).get("label") == "content_filter":
            filtered.append(filtered_delivery(b, s, row))
        p = b / "quarantine" / s.path / "incident.json"
        if not p.exists():
            need(row["score"] is not None)
            continue
        issue = read(p)
        need(issue["sample"] == vars(s) and issue["incident"]["stage"] == "grade")
        disposition = (
            row["review"].get("issue")
            or (row["result"] or {}).get("failure")
            or (row["result"] or {}).get("label")
        )
        need(disposition and str(disposition).replace("_", "").isalnum())
        record = {
            k: row[k]
            for k in (
                "case_sha256",
                "sample",
                "identity",
                "item",
                "score",
                "archive_sha256",
                "state",
                "termination",
            )
        }
        z = issue["incident"]
        evidence = dict(http=Counter(str(h["status"]) for h in row["http"]["answer"]))
        if s.dataset == "swe_rebench":
            base = archive.packet(b, s, "answer") / row["identity"]["run"]
            files = read(b / s.path / "answer.json")["artifacts"]["files"]
            if "test_output.log" in files:
                raw = (base / "files/test_output.log").read_bytes()
                need(sha(raw) == files["test_output.log"])
                evidence.update(
                    log=sha(raw),
                    download=b"failed to download" in raw.lower(),
                    resolution=b"could not resolve" in raw.lower(),
                )
        if s.dataset == "tmax" and disposition == "submitted_subprocess":
            evidence.update(
                {
                    k: row["result"][k]
                    for k in ("log_sha256", "program_edits", "test_edits")
                }
            )
        incidents.append(
            dict(
                **record,
                stage=z["stage"],
                at=z["at"],
                error=z["error"],
                source=digest(p),
                disposition=disposition,
                evidence=evidence,
            )
        )
    need(len(incidents) == len(list(root.glob("*/quarantine/*/*/*/incident.json"))))
    recovery = []
    for b, s, row in ordered:
        if s.dataset != "deepcoder":
            continue
        for file in (b / "verify-transport").glob("*/transport.json"):
            meta = read(file)
            if meta["sample"] != row["sample_sha256"]:
                continue
            prior = b / "unaccepted" / meta["run"]
            need(
                digest(prior / "receipt.json") == meta["original_receipt"]
                and all(not read(z)["accepted"] for z in prior.glob("submit-*.json"))
            )
            proof = read(b / s.path / "verification.json")
            rid = proof["identity"]["run"]
            rec = read(b / "runs" / rid / "receipt.json")
            (inp,) = [v for v in rec["inputs"].values() if v["sample"] == vars(s)]
            need(
                inp["files"] == meta["files"]
                and row["archive_sha256"] == meta["archive"]
                and rec["kind"] == "verify"
                and row["score"] is not None
            )
            recovery.append(
                dict(
                    initial=meta["run"],
                    rejected_uploads=len(list(prior.glob("submit-*.json"))),
                    transport=digest(file),
                    identity=proof["identity"],
                    score=row["score"],
                    verification=proof["archive_sha256"],
                    model_calls=proof["usage"].get("calls", 0),
                )
            )
    need(len(recovery) == len(list(root.glob("*/unaccepted/*/receipt.json"))))
    return dict(incidents=incidents, recovery=recovery, filtered=filtered)


def filtered_delivery(b, sample, row):
    """A publisher test after a failed turn is a separate observation."""
    from core import grade
    from core.errors import InconclusiveVerifier
    from benchmarks import swe_rebench, tmax
    from backends import analysis_host

    need(row["score"] == 0 and not row["complete"] and not row["selected"])
    proof = read(b / sample.path / "answer.json")["artifacts"]
    analysis_host.configure(read(b / "config.json"))
    raw, files = grade.original(b, sample, proof, "answer")
    finishes = [v.get("finish_reason") for k, v in raw["wire"] if k == "abra.response"]
    need(finishes[-1] == "content_filter" and not raw["ready_matches"])
    need("answer" not in row["delivery"] and not raw.get("ready_conflict"))
    record = {
        k: row[k]
        for k in (
            "case_sha256",
            "sample",
            "identity",
            "item",
            "termination",
            "score",
            "delivery",
            "archive_sha256",
        )
    }
    record.update(calls=len(raw["calls"]), fragment_sha256=raw["answer_sha256"])
    if sample.dataset in ("swe_rebench", "tmax"):
        ref_path = archive.material(b, sample) / "reference.json"
        info = ledger.manifest(b, campaign.BASE, archived=True)[sample]
        need(digest(ref_path) == info["reference"])
        mod = swe_rebench if sample.dataset == "swe_rebench" else tmax
        try:
            observed = mod.grade(read(ref_path), raw, files, src=None, lock=None)
        except InconclusiveVerifier as e:
            observed = dict(score=None, issue=e.tag)
        except ValueError as exc:
            # A filtered turn has no submitted answer. Record an inconclusive
            # auxiliary test separately, without attributing its failure to the model.
            if (
                mod is not tmax
                or str(exc) != "verify TMax environment"
                or files["reward.txt"].strip() != b"0"
            ):
                raise
            observed = dict(
                score=None,
                issue="tmax_environment_signal",
                log_sha256=sha(files["test.log"]),
            )
        if mod == swe_rebench:
            need(observed["score"] == proof["observation"]["inplace_verifier"]["score"])
        record.update(test=observed)
    return record


def summarize(root, ordered):
    folder = root / "checks"
    index = {r["fingerprint"]: r for r in index_for(root).values()}
    draw = read(folder / "draw.json")
    forecast = read(folder / "forecast.json")
    delivery = read(folder / "delivery.json")
    signals = {}
    for f in sorted((folder / "source").glob("source-*.json")):
        for z in read(f):
            need(z["sample"] not in signals)
            signals[z["sample"]] = z
    votes = read(root / "post-rollout" / VERSION / "decisions.json")
    drops = {z["sample_sha256"]: z for z in votes}
    need(
        drops.keys()
        == signals.keys()
        == {r["sample_sha256"] for _, _, r in ordered if r["selected"]}
    )
    buckets = {k: [] for k in ITEMS}
    kept = []
    examples = {}
    for b, s, r in ordered:
        x = metrics.sample_stats(b, s, r)
        cat = partition(r, drops.get(r["sample_sha256"]))
        x["category"] = cat
        buckets[r["item"]].append(x)
        if cat == "retained":
            kept.append(r)
        examples.setdefault(
            r["item"] + "_" + cat,
            {
                k: r[k]
                for k in (
                    "sample",
                    "case_sha256",
                    "identity",
                    "score",
                    "batch",
                    "termination",
                    "stages",
                )
            },
        )
    amount = sum(r["k3"]["supervision_tokens"] for r in kept)
    need(
        delivery["totals"]
        == dict(
            rows=len(kept),
            **{
                k: sum(r["k3"][k] for r in kept)
                for k in ("supervision_tokens", "full_tokens", "images")
            },
        )
    )
    history = sum(r["supervision"] for r in forecast["items"].values())

    def unit(item, group):
        n = len(group)
        pred = forecast["items"][item]
        target = pred["forecast"]
        available = draw["items"][item]["available"]
        need(n == pred["take"])
        counts = Counter({k: 0 for k in CATEGORIES})
        counts.update(x["category"] for x in group)
        need(sum(counts.values()) == n)
        selected = [s["row"] for s in group if s["category"] == "retained"]
        actual = sum(r["k3"]["supervision_tokens"] for r in selected)
        cumulative = pred["supervision"] + actual
        prior_mean = pred["supervision"] / pred["selected"]
        change = (len(selected) - pred["forecast_selected"]) * prior_mean
        length = actual - len(selected) * prior_mean
        need(abs(change + length - (actual - target)) < 0.001)
        realized = cumulative / (history + amount)
        summary = metrics.summarize(group, available) if group else {}
        if summary:
            summary["base"] = summary.pop("selected")
            summary["base_yield"] = summary.pop("yield")
            summary.pop("run_hours_per_million")
        return dict(
            stages=summary,
            outcomes=counts,
            retained=lengths(selected),
            rates={
                k: (v / n if n else None)
                for k, v in dict(
                    complete=sum(x["row"]["complete"] for x in group),
                    scored=n - counts["pending"],
                    retained=len(selected),
                ).items()
            },
            forecast=target,
            actual=actual,
            delta=actual - target,
            relative=(actual / target - 1 if target else None),
            quantity_effect=change,
            length_effect=length,
            cumulative=cumulative,
            share=realized,
            gap=max(0, float(TARGET * WEIGHTS[item]) - cumulative),
            difference_pp=(realized - float(WEIGHTS[item])) * 100,
            demonstrations=demonstrations(item, selected, signals, index),
            nonempty=sum(
                (s["row"]["result"] or {}).get("nonempty", False) for s in group
            )
            if item == "arena"
            else None,
        )

    groups = {k: unit(k, v) for k, v in buckets.items()}
    bands = {}
    for band in "356789":
        group = [
            s
            for s in buckets["deepmath"]
            if index[s["row"]["sample_sha256"]]["layer"] == band
        ]
        subset = tallies([s["row"] for s in group if s["category"] == "retained"])
        bands[band] = dict(
            planned=len(group),
            unit=subset["supervision"] / len(group) if group else None,
            **subset,
        )
    need(sum(z["planned"] for z in bands.values()) == len(buckets["deepmath"]))
    all_rows = sum(buckets.values(), [])
    summary = metrics.summarize(
        all_rows, sum(z["available"] for z in draw["items"].values())
    )
    summary["base"] = summary.pop("selected")
    summary["base_yield"] = summary.pop("yield")
    summary.pop("run_hours_per_million")
    schedule = timeline(root)
    totals = sum((v["outcomes"] for v in groups.values()), Counter())
    need(sum(totals.values()) == len(ordered) == 1000)
    final = dict(
        groups=groups,
        outcomes=totals,
        examples=examples,
        bands=bands,
        all=summary,
        forecast=forecast["forecast"],
        actual=amount,
        delta=amount - forecast["forecast"],
        relative=amount / forecast["forecast"] - 1,
        quantity_effect=sum(r["quantity_effect"] for r in groups.values()),
        length_effect=sum(r["length_effect"] for r in groups.values()),
        cumulative=amount + history,
        retained=lengths(kept),
        service=service_usage(root),
        billing=model_usage(ordered),
        build=read(root / "default/usage.json"),
        audit=reconciliation(root, ordered),
        schedule=schedule,
        hours_per_million={
            k: schedule["slot_seconds"][k + "_reserved"] / 3600 * 1e6 / amount
            if amount
            else None
            for k in ("answer", "verify")
        },
    )
    freeze(folder / "metrics.json", final)
    print("outcomes", totals, "supervision", amount, flush=True)


def external_tags(folder, current, resources, acr):
    """Require an independent snapshot or a late addition, with no local writer."""
    before = read(folder / "before.json")
    need(
        digest(folder / "before.json") == resources["before"]
        and sha(encoded(current)) == resources["after"]
    )
    last = max(
        datetime.fromisoformat(read(f)["at"])
        for f in (folder / "bindings").glob("*/*/bound.json")
    )
    result = {}
    for name, summary in resources["repos"].items():
        old = before["repos"][name]
        new = current["repos"][name]
        base = folder / "mirror" / name
        need(old["rid"] == new["rid"] and old["tags"].items() <= new["tags"].items())
        receipts = {r.parent for r in base.rglob("receipt.json")}
        need(
            all(
                receipts == {f.parent for f in base.rglob(record)}
                for record in ("publishing.json", "published.json")
            )
        )
        writers = {p.name: read(p / "published.json")["digest"] for p in receipts}
        need(len(writers) == len(receipts) == summary["created"] == summary["retained"])
        need(
            writers.items() <= new["tags"].items()
            and not writers.keys() & old["tags"].keys()
        )
        need(all(read(p / "receipt.json")["tag"] == p.name for p in receipts))
        extra = new["tags"].keys() - old["tags"].keys() - writers.keys()
        need(len(extra) == summary["unowned"])
        if not extra:
            continue
        witnessed = {}
        for path in receipts:
            rec = read(path / "receipt.json")
            prior = rec.get("tags_before", rec.get("before"))
            if not isinstance(prior, dict):
                continue
            need(
                sha(encoded(prior)) == rec.get("tags_sha256", rec.get("before_sha256"))
            )
            for tag in extra & prior.keys():
                need(prior[tag] == new["tags"][tag])
                witnessed[tag] = max(
                    witnessed.get(tag, 0),
                    datetime.fromisoformat(rec.get("time", rec.get("at"))).timestamp()
                    * 1000,
                )
        rows = []
        for tag in sorted(extra):
            response = acr.call("get_repo_tag", repo_id=new["rid"], tag=tag)
            need(
                response.code == "success"
                and response.tag == tag
                and response.status == "NORMAL"
            )
            need(
                "sha256:" + response.digest.removeprefix("sha256:") == new["tags"][tag]
            )
            created = response.image_create
            need(
                type(created) is int
                and datetime.fromisoformat(before["at"]).timestamp() * 1000
                < created
                <= datetime.fromisoformat(current["at"]).timestamp() * 1000
                and (
                    last.timestamp() * 1000 < created
                    or created <= witnessed.get(tag, 0)
                )
            )
            rows.append([tag, new["tags"][tag], created])
        result[name] = dict(
            count=len(rows),
            in_writer_snapshots=len(witnessed),
            sha256=sha(encoded(rows)),
            first_ms=min(r[2] for r in rows),
            last_ms=max(r[2] for r in rows),
        )
    return dict(
        before=resources["before"],
        after=resources["after"],
        last_binding=last.isoformat(),
        outside=result,
    )


def seal(root):
    checks = root / "checks"
    folders = campaign.experiment(root)["shards"]
    resources = read(root / "resources.json")
    need(
        resources["templates_unchanged"]
        and not resources["live"]
        and not resources["cloud_delete_calls"]
    )
    need(all(z["created"] == z["retained"] for z in resources["repos"].values()))
    need(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    need(
        resources["platform"]["terminal"]
        == len(list(root.glob("*/runs/*/receipt.json")))
    )
    files = [
        "resources.json",
        str(training_info(root).relative_to(root)),
        "allocation.json",
        "allocations.jsonl",
        "experiment.json",
        "build.json",
        "runtime.json",
        "experiment.sha256",
    ] + [
        "checks/" + f
        for f in (
            "dispatch.json",
            "quality.json",
            "metrics.json",
            "review.json",
            "readback.json",
            "delivery.json",
            "delivery.sha256",
            "draw.json",
            "config.json",
            "forecast.json",
            "pilots.json",
            "source/summary.json",
            "source/protocol.json",
            "source/swe.json",
            "source/alerts.json",
            "blind/coverage.json",
            "blind/protocol.json",
            "findings.json",
            "review-set.json",
        )
    ]
    if any(v["unowned"] for v in resources["repos"].values()):
        from backends import mirror

        folder = campaign.private(root) / "images"
        after = read(folder / ("after-" + resources["after"] + ".json"))
        verified = mirror.reconcile(folder, campaign.job_list(root), after)
        need(all(resources[k] == v for k, v in verified.items()))
        proof = external_tags(folder, after, resources, mirror.api.ACR())
        freeze(checks / "external-tags.json", proof)
        files.append("checks/external-tags.json")
    if "scheduler" in campaign.experiment(root)["config"]:
        files.extend(
            ["scale.json", "checks/scheduler.json", "checks/source-commit.json"]
        )
    files.extend(
        str(p.relative_to(root))
        for p in sorted((root / "checks").glob("preflight-*.json"))
    )
    if (checks / "review-workers.json").exists():
        from training import review

        stats = read(checks / "review-performance.json")
        need(stats == review.summarize(checks))
        for key, item in stats.items():
            need(
                item["overall"]["completed"]
                == read(checks / "metrics.json")["service"][key]["requests"]
            )
        files.extend(["checks/review-workers.json", "checks/review-performance.json"])
        if (checks / "review-transport.json").exists():
            files.append("checks/review-transport.json")
    if (checks / "source/clearance.json").exists():
        files.append("checks/source/clearance.json")
    if (checks / "revision.json").exists():
        files.append("checks/revision.json")
        files.extend(
            str(p.relative_to(root))
            for p in sorted((checks / "whole-v1/source").glob("*.json"))
        )
    for path in (
        "default/usage.json",
        "checks/source/repository.json",
        "checks/source/chronology.json",
        "checks/blind/votes.jsonl",
    ):
        files.append(path)
    for pattern in (
        "source/structural.json",
        "source/context.json",
        "source/objects.json",
        "source/neutral.json",
        "source/positions.json",
        "source/paths.json",
        "source/target-check.json",
        "review-resume/*.json",
        "diagnostics/*.json",
        "blind/format/*/*.json",
        "blind/normalized/*.json",
        "quality/*.json",
        "trial/*/decisions.json",
        "trial/*/report.json",
        "trial/*/protocol.json",
        "blind/[ab].json",
        "source/source-*.json",
    ):
        files.extend(str(f.relative_to(root)) for f in sorted(checks.glob(pattern)))
    for n in folders:
        need(read(root / n / "retirement.json")["readback"])
        files.extend(
            n + "/" + path
            for path in (
                "retirement.json",
                "manifest.sha256",
                "decisions.sha256",
                "report.json",
                "evaluation.json",
            )
        )
    need(
        read(checks / "quality.json")["verified"]
        and not read(checks / "quality.json")["unresolved"]
    )
    record = dict(
        campaign=root.name, accepted=True, proofs={f: digest(root / f) for f in files}
    )
    freeze(checks / "accepted.json", record)
    print(root.name, "sealed", digest(checks / "accepted.json"), flush=True)


def prior_tools(b, replay=False):
    path = HERE / "checks/prior-tools.json"
    if path.exists() and not replay:
        return read(path)
    from screen import signals_for
    from backends import analysis_host

    analysis_host.configure(read(root_for(0) / "runtime.json"))
    items = ["workplace", "dr_tulu2_web", "dr_tulu2_finance"]
    selected = [
        z
        for line in (WORK / b["info"]["path"]).read_bytes().splitlines()
        if (z := json.loads(line))["item"] in items
    ]
    inputs = [dict(z, n=i) for i, z in enumerate(selected, 1)]
    signals = {}
    for i in range(0, len(inputs), 30):
        part = inputs[i : i + 30]
        for row, x in zip(part, signals_for(part), strict=True):
            need(
                row["sample_sha256"] == x["sample"]
                and row["projection_sha256"] == x["projection"]
            )
            signals[x["sample"]] = dict(tools=x["tools"])
    summary = {
        k: demonstrations(k, [z for z in selected if z["item"] == k], signals, {})
        for k in items
    }
    freeze(
        path,
        dict(index=b["info"]["sha256"], source=sha(encoded(signals)), summary=summary),
    )
    return read(path)


def capacity(n, m):
    date = datetime.fromisoformat
    p = root_for(n)
    schedule = m["schedule"]
    need(schedule["ledger"] == digest(p / "allocations.jsonl"))
    changes = [
        (date(z["at"]), z["occupied"]["slots"])
        for l in (p / "allocations.jsonl").read_bytes().splitlines()
        if (z := json.loads(l))
    ]
    a = date(schedule["first"])
    b = date(schedule["last"])
    first128 = min(t for t, k in changes if k == 128)
    first16 = min(t for t, k in changes if k >= 16)
    bind = {}
    other = []
    all_times = []
    for name in campaign.experiment(p)["shards"]:
        times = [
            date(z["prepared"])
            for f in (p / name / "runs").glob("*/receipt.json")
            if (z := read(f))["kind"] == "answer"
        ]
        all_times += times
        k = name.rsplit("-", 1)[1]
        if k in ("swe", "tmax"):
            group = {"swe": "swe_rebench", "tmax": "tmax"}[k]
            expect = {
                job["case_sha256"]
                for job in campaign.job_list(p)
                if job["group"] == group
            }
            events = {
                f.parent.name: date(read(f)["at"])
                for f in (campaign.private(p) / "images/bindings" / group).glob(
                    "*/bound.json"
                )
            }
            need(events.keys() == expect and max(events.values()) <= min(times))
            bind[k] = [max(events.values()), min(times), max(times)]
        else:
            other += times
    end = max(all_times)
    cuts = set([a, b, end, max(other), first16, first128, *sum(bind.values(), [])])
    state = {}
    for at, slots in changes:
        state[at] = slots
        cuts.add(at)
    prev = 0
    out = Counter()
    phases = Counter()
    points = sorted(cuts)
    for t, u in zip(points, points[1:]):
        prev = state.get(t, prev)
        if t < a or t >= b:
            continue
        if t < first16:
            kind = "acceptance"
        elif t < first128:
            kind = "ramp"
        elif t >= end:
            kind = "tail"
        elif (
            t >= max(other)
            and any(t < z[0] for z in bind.values())
            and not any(z[0] <= t < z[2] for z in bind.values())
        ):
            kind = "mirror"
        else:
            kind = "dispatch"
        dt = (u - t).total_seconds()
        phases[kind] += dt
        out[kind] += (128 - prev) * dt
    need(
        math.isclose(
            sum(out.values()),
            schedule["allocation_slot_seconds"]["unallocated"],
            abs_tol=0.001,
        )
    )
    return dict(
        timing={k: [t.isoformat() for t in v] for k, v in bind.items()},
        other_last=max(other).isoformat(),
        last=end.isoformat(),
        first16=first16.isoformat(),
        first128=first128.isoformat(),
        phase_seconds=phases,
        unallocated=out,
    )


def cumulative(number):
    """Reconcile effective indices against every independent receipt, including Task-14."""
    batches = {root_for(i).name: contribution(root_for(i)) for i in range(number + 1)}
    return summarize_batches(
        batches, [root_for(0)], [root_for(i) for i in range(1, number + 1)], HERE, 4
    )


def summarize_batches(batches, history, additions, destination, final_count):
    """Report the frozen and effective scopes independently of the series length."""
    number = len(additions)
    need(number <= final_count)
    roots = history + additions
    need([p.name for p in roots] == list(batches))
    base = read(OLD / "pool/sample.json")["items"]
    first = read(roots[1] / "checks/draw.json")["items"] if len(roots) > 1 else None
    initial = roots[0].name
    prior = prior_tools(batches[initial])
    need(prior["index"] == batches[initial]["info"]["sha256"])
    summaries = {initial: prior["summary"]}
    for root in roots[1:]:
        m = read(root / "checks/metrics.json")
        summaries[root.name] = {k: v["demonstrations"] for k, v in m["groups"].items()}
    selected = {}
    manifest = []
    roster = bytearray()
    for name, b in batches.items():
        info = b["info"]
        path = WORK / info["path"]
        need(digest(path) == info["sha256"])
        keep = {}
        for j, line in enumerate(path.read_bytes().splitlines(), 1):
            row = json.loads(line)
            key = row["sample_sha256"]
            need(key not in selected and row["sample"] == 1)
            selected[key] = {
                k: row[k] for k in ("item", "k3", "trace", "sample_sha256")
            }
            keep[key] = j
        for z in b["rows"]:
            key = z["fingerprint"]
            record = [name, b["screen"], key, z["item"], keep.get(key)]
            roster.extend((json.dumps(record, separators=(",", ":")) + "\n").encode())
        manifest.append(dict(**info, delivery_sha256=b["delivery"], screen=b["screen"]))

    def summarize_scope(scope):
        history, counts, values = aggregate(scope)
        index = {z["fingerprint"]: z for b in scope.values() for z in b["rows"]}
        need(len(index) == len(scope) * 1000 == len(history["identities"]))
        kept = [selected[key] for key in index if key in selected]
        totals = lengths(kept)
        checks = {
            k: sum(b["info"][k] for b in scope.values())
            for k in ("rows", "full_tokens", "supervision_tokens", "images")
        }
        need(
            totals["rows"] == checks["rows"]
            and all(
                totals[k]["total"] == checks[k]
                for k in ("full_tokens", "supervision_tokens")
            )
            and sum(z["k3"]["images"] for z in kept) == checks["images"]
        )
        visual = [z for z in kept if z["item"] in ITEMS[-4:]]
        photos = {index[z["sample_sha256"]]["image_sha256"] for z in visual}
        need(all(z["k3"]["images"] == 1 for z in visual))
        bands = {}
        for band in "356789":
            keys = {
                key
                for key, z in index.items()
                if z["item"] == "deepmath" and z["layer"] == band
            }
            stats = tallies([selected[key] for key in keys if key in selected])
            bands[band] = dict(
                planned=len(keys),
                **stats,
                unit=stats["supervision"] / len(keys) if keys else None,
            )
        need(sum(v["planned"] for v in bands.values()) == counts["deepmath"])
        groups = {}
        for item in ITEMS:
            group = [z for z in kept if z["item"] == item]
            sup = sum(values[item])
            need(sup == tallies(group)["supervision"])
            example = {}
            if item in ("workplace", "dr_tulu2_web", "dr_tulu2_finance"):
                for name in scope:
                    for k, v in summaries[name][item].items():
                        example.setdefault(k, Counter()).update(v)
            else:
                example = demonstrations(item, group, {}, index)
            share = (
                sup / checks["supervision_tokens"]
                if checks["supervision_tokens"]
                else None
            )
            groups[item] = dict(
                planned=counts[item],
                retained=lengths(group),
                unit=sup / counts[item] if counts[item] else None,
                share=share,
                demonstrations=example,
            )
        return dict(
            total=totals,
            readback=checks,
            frozen=len(index),
            groups=groups,
            math=bands,
            image_inputs=checks["images"],
            original_images=len(photos),
            tool_images=checks["images"] - len(visual),
            distinct={k: len(v) for k, v in history.items()},
        )

    full = summarize_scope(batches)
    need(len(selected) == full["readback"]["rows"])
    for item, v in full["groups"].items():
        target = float(TARGET * WEIGHTS[item])
        pool = base[item]["available"]
        if item == "deepmath" and first:
            pool = first[item]["available"] + batches[initial]["counts"][item]
        gap = max(0, target - v["retained"]["supervision_tokens"]["total"])
        left = pool - v["planned"]
        need(left >= 0)
        v.update(
            target=target,
            gap=gap,
            remaining=left,
            difference_pp=(v["share"] - float(WEIGHTS[item])) * 100,
            projected_shortfall=max(0, gap - left * v["unit"]),
        )
    report = dict(batches=manifest, cumulative=full)
    if number:
        report["new"] = summarize_scope({p.name: batches[p.name] for p in additions})
        at = additions[-1] / "checks"
        report.update(
            roster_sha256=sha(roster),
            columns=[
                "campaign",
                "version",
                "fingerprint",
                "item",
                "training_line_1based",
            ],
        )
        if number == final_count or "scheduler" in read(
            additions[-1] / "checks/config.json"
        ):
            report["capacity"] = {
                root.name: (
                    timing.campaign_phases(
                        root, read(root / "checks/metrics.json")["schedule"]
                    )
                    if "scheduler" in read(root / "checks/config.json")
                    else capacity(i, read(root / "checks/metrics.json"))
                )
                for i, root in enumerate(additions, 1)
            }
        if number == final_count:
            write(destination / "checks/frozen.jsonl", roster)
            if len(history) > 1:
                subset = b"".join(roster.splitlines(keepends=True)[-1000 * number :])
                write(destination / "checks/new.jsonl", subset)
                report["new_roster_sha256"] = sha(subset)
        freeze(at / "cumulative.json", report)
    return report


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root = root_for(int(sys.argv[1]))
        need(root.parent == HERE)
        with ledger.locked(root / "checks/independent"):
            ordered = ordered_rows(root)
            summarize(root, ordered)
            seal(root)
            print("cumulative", cumulative(int(sys.argv[1]))["cumulative"]["readback"])
    except Exception as exc:
        fail(exc)
