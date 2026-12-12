"""Aggregate verified expansion snapshots without exporting prompts or answers."""

import json
import math
import os
import sys
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

import accept
from live import D, G, abra, archive, encoded, freeze, ledger, need, private, read, sha
from round4_sample import PUBLIC, hashobj
from benchmarks import adapter
from core import diagnostics, timing

BASE = private / "round4"
SEED = 20261212
CAUSES = set(
    "ok data model tool environment platform scheduling judge archive unknown".split()
)
EXTENDED = {"tmax", "swe_rebench"}


def groups(rows, key):
    out = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return out


def dist(values):
    x = sorted(v for v in values if type(v) in (int, float))
    return (
        dict(
            diagnostics.distribution(x),
            p90=x[math.ceil(0.9 * len(x)) - 1],
            mean=mean(x),
        )
        if x
        else {"n": 0}
    )


def total(values):
    vals = list(values)
    return sum(vals) if vals and None not in vals else None


def audit_layer(row):
    item = row["item"]
    if item in {"deepswe", "aa_lcr", "mmmu_pro"}:
        return "all"
    if item in {"swe_rebench", "hle_diamond"}:
        return row["group"]
    return row["stratum"]


def audit(rows):
    """Draw before inspecting outcomes. Targeted additions never change the random panel."""
    ranked = sorted(
        rows, key=lambda r: hashobj([SEED, r["item"], r["layer"], r["sample"]])
    )
    selected = {g[0]["key"] for g in groups(ranked, "layer").values()}
    for r in ranked:
        if len(selected) >= 3:
            break
        selected.add(r["key"])
    for r in ranked:
        r["random"] = r["key"] in selected
        r["targeted"] = []
        if (
            r["cause"] not in ("ok", "unknown")
            or r["quarantined"]
            or r.get("incidents")
        ):
            r["targeted"].append("incident")
        if any(v is True for v in r.get("history", {}).values()):
            r["targeted"].append("history_overlap")
        if r["flags"].get("missing_thinking") or r["flags"].get("credential_pattern"):
            r["targeted"].append("trace_review")
        if r["terminal"] and not r["scores"]:
            r["targeted"].append("unresolved")
        if r["flags"].get("length") or r["flags"].get("budget_exhausted"):
            r["targeted"].append("truncation_or_timeout")
        if (
            r["item"] in {"docvqa", "infographicvqa", "textvqa"}
            and 0 < r["scores"].get("score", 0) < 1
        ):
            r["targeted"].append("visual_partial")
        if (r.get("extra_sec") or 0) > 0:
            r["targeted"].append("over_previous")
    for r in ranked:
        if (
            r["flags"].get("usage_matches_wire") is False
            or r["flags"].get("wire_complete") is False
        ):
            r["targeted"].append("usage_disagreement")
        if any(a["released"] for a in r.get("attempts", [])):
            r["targeted"].append("infra_retry")
    for k in sorted({k for r in ranked for k in r["scores"]}):
        valid = [r for r in ranked if k in r["scores"]]
        for tag, fn in [("low", min), ("high", max)]:
            fn(valid, key=lambda r: r["scores"][k])["targeted"].append(tag + "_" + k)
    for k in (
        "full_tokens",
        "trajectory_proxy",
        "peak_prompt",
        "solve_s",
        "assistant_chars",
        "duplicate_calls",
        "consecutive_max",
    ):
        valid = [r for r in ranked if r["measure"].get(k) is not None]
        if valid:
            max(valid, key=lambda r: r["measure"][k])["targeted"].append("max_" + k)
    for tag, predicate in [
        ("partial", lambda r: 0 < r["scores"].get("score", 0) < 1),
        ("tool_error", lambda r: r["measure"].get("tool_errors")),
        (
            "no_tool_call",
            lambda r: (
                r["measure"].get("tool_calls") == 0 and r["flags"].get("tools_enabled")
            ),
        ),
        ("retry", lambda r: r["measure"].get("judge_retries")),
        ("compressed", lambda r: r["measure"].get("compactions")),
    ]:
        hit = next((r for r in ranked if predicate(r)), None)
        if hit:
            hit["targeted"].append(tag)
    for label, subset in groups(ranked, "label").items():
        if label is not None:
            subset[0]["targeted"].append("label_" + label)
    near = [
        r for r in ranked if (r.get("extension") or {}).get("elapsed_sec") is not None
    ]
    if near:
        min(
            near,
            key=lambda r: abs(
                r["extension"]["elapsed_sec"] - r["extension"]["previous_sec"]
            ),
        )["targeted"].append("near_previous_limit")


def judge(folder, two_stage):
    requests = sorted(folder.glob("*.request"), key=lambda p: int(p.stem))
    if not requests:
        return {}, []
    calls = []
    stages = {}
    for p in requests:
        h = p.read_text().strip()
        stage = stages.setdefault(h, len(stages) + 1) if two_stage else 1
        reply = p.with_suffix(".json")
        v = read(reply) if reply.exists() else {}
        usage = v.get("usage") or {}
        calls.append(
            dict(
                stage=stage,
                transport=bool(v.get("transport") or v.get("http")),
                missing=not reply.exists(),
                truncated=v.get("finish") in ("length", "max_tokens"),
                elapsed_s=(v.get("timing") or {}).get("elapsed_s"),
                input=usage.get("prompt_tokens"),
                output=usage.get("completion_tokens"),
                cached=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
            )
        )
    return dict(
        judge_calls=len(calls),
        judge_retries=len(calls) - len(groups(calls, "stage")),
        judge_input=total(c["input"] for c in calls),
        judge_output=total(c["output"] for c in calls),
        judge_cached=total(c["cached"] for c in calls),
        judge_s=total(c["elapsed_s"] for c in calls),
    ), calls


def wire(root, s, proof, *, output_cap=131072):
    path = archive.packet(root, s, "answer") / proof["identity"]["run"] / "archive.json"
    raw = path.read_bytes()
    need(sha(raw) == proof["archive_sha256"])
    data = json.loads(raw)
    requests = [v for k, v in data["wire"] if k == "abra.request"]
    replies = [v for k, v in data["wire"] if k == "abra.response"]
    duplicate = (
        len(replies) == len(requests) + 1
        and len(replies) > 1
        and replies[-1] == replies[-2]
    )
    if duplicate:
        replies.pop()
    totals = [v.get("total_tokens") for v in replies]
    valid = (
        len(requests) == len(replies)
        and bool(totals)
        and all(type(n) is int and n > 0 for n in totals)
    )
    limits = [
        v.get("output_limit") for v in requests if type(v.get("output_limit")) is int
    ]
    prompts = [
        v["prompt_tokens"] for v in replies if type(v.get("prompt_tokens")) is int
    ]
    compactions = proof["source"].get("compactions")
    proxy = (
        totals[-1]
        if valid
        and compactions == 0
        and len(proof["source"]["sources"]) == 1
        and proof["stop"] in ("stop", "end_turn")
        and not any(
            data["receipt"].get(k)
            for k in ("budget_exhausted", "step_limit_reached", "export_error")
        )
        and not proof["usage"].get("errors")
        else None
    )
    events = data.get("tools", [])
    flags = dict(
        duplicate_final_response=duplicate,
        wire_complete=valid,
        tools_enabled=bool(data["receipt"].get("active_tools")),
        output_reduced=any(n < output_cap for n in limits) if limits else None,
        tool_error_followed_by_success=any(
            v.get("error") is False
            for v in events[
                next((i for i, x in enumerate(events) if x.get("error")), len(events))
                + 1 :
            ]
        ),
    )
    return dict(
        turns=len(requests),
        request_tokens=sum(totals) if valid else None,
        wire_input=total(v.get("prompt_tokens") for v in replies) if valid else None,
        wire_output=total(v.get("completion_tokens") for v in replies)
        if valid
        else None,
        peak_output=max(
            (
                v["completion_tokens"]
                for v in replies
                if type(v.get("completion_tokens")) is int
            ),
            default=None,
        ),
        peak_prompt=max(prompts, default=None),
        peak_total=max(totals) if valid else None,
        min_output_limit=min(limits, default=None),
        max_output_limit=max(limits, default=None),
        trajectory_proxy=proxy,
        compactions=compactions,
    ), flags


def batch(root):
    attempts = defaultdict(list)
    for p in root.glob("runs/*/receipt.json"):
        rec = read(p)
        observed = p.parent / "observed.json"
        status = read(observed) if observed.exists() else {}
        cases = {c["id"]: c for c in status.get("cases", [])}
        for cid, m in rec["inputs"].items():
            state = cases.get(cid, {}).get("state")
            attempts[ledger.Sample(**m["sample"])].append(
                dict(
                    run=rec["run_id"],
                    kind=rec["kind"],
                    state=state,
                    prepared=rec["prepared"],
                    released=(p.parent / (cid + ".released.json")).exists(),
                    terminal=state
                    in ("completed", "failed", "canceled", "cancelled", "timed_out")
                    or status.get("status")
                    in (
                        "COMPLETED",
                        "FAILED",
                        "CANCELED",
                        "CANCELLED",
                        "TIMED_OUT",
                        "TERMINATED",
                    ),
                )
            )
    indexed_attempts = {str(s.path): s for s in attempts}
    incidents = defaultdict(list)
    for path in sorted(root.glob("incidents/*.json")):
        problem = read(path)
        stage, target = problem["stage"], problem["target"]
        if stage in ("archive", "audit"):
            rid, cid = target.split("/", 1)
            rec = read(root / "runs" / rid / "receipt.json")
            samples = [ledger.Sample(**rec["inputs"][cid]["sample"])]
        elif stage in ("grade", "fc_verify"):
            samples = [indexed_attempts[target]]
        elif stage == "submit":
            rec = read(root / "runs" / target / "receipt.json")
            samples = [ledger.Sample(**m["sample"]) for m in rec["inputs"].values()]
        else:
            continue
        for s in samples:
            incidents[s].append(
                dict(
                    path=str(path.relative_to(D)),
                    stage=stage,
                    error=problem["error"],
                    at=problem["at"],
                    locations=problem.get("locations", []),
                )
            )
    report = root / "report-samples.json"
    manifest = root / "manifest.json"
    if not manifest.exists():
        return {}, attempts, incidents
    rows = {
        ledger.Sample(g["dataset"], g["case"], 1): g["inputs"]
        for g in read(manifest)["cases"]
    }
    if report.exists() and (root / "checks/acceptance.json").exists():
        summaries = read(report)
    else:
        summaries = diagnostics.collect(
            root,
            rows,
            {
                s.dataset: getattr(adapter(s.dataset)[0], "metrics", {"score": (0, 1)})
                for s in rows
            },
        )
    indexed = diagnostics.index(summaries)
    need(indexed.keys() == rows.keys())
    return indexed, attempts, incidents


def enrich(record, source, batches):
    s = ledger.Sample(**record["sample"])
    item = record["item"]
    key = sha(encoded(vars(s)))
    result = record["result"] or {}
    metrics = getattr(adapter(s.dataset)[0], "metrics", {"score": (0, 1)})
    scores = {k: result[k] for k in metrics if k in result}
    need(not result or "score" in scores)
    r = dict(
        item=item,
        key=key,
        layer=audit_layer(source),
        stratum=source["stratum"],
        sample=vars(s),
        identity=record["identity"],
        batch=record["batch"],
        scores=scores,
        verified=record["verified"],
        label=result.get("label"),
        termination=record.get("termination"),
        recovered=bool((record.get("source") or {}).get("verified")),
        delivered=None,
        independent_replay=record.get("independent_replay"),
        pending_evidence=record.get("pending_evidence"),
        attempts=[],
        incidents=[],
        terminal=False,
        quarantined=False,
        flags={},
        measure={},
        calls=[],
        cause="unknown",
        review=None,
        extra_sec=None,
    )
    if item == "swe_rebench":
        import round4
        from live import adapter as locked

        cid = sha(s.case.encode())
        proof_path = D / "checks/round4/isolation" / (cid + ".json")
        valid = None
        if proof_path.exists():
            image = locked(s.dataset)[1]["cases"][cid]["image"]["digest"]
            valid = round4.isolation(
                cid, image, read(D / "data/round4.json")["manifest_sha256"]
            )
        verdict = read(proof_path)["verdict"] if proof_path.exists() else "unchecked"
        need(bool(valid) == (verdict == "pass"))
        r["isolation"] = verdict
        r["isolation_sha256"] = (
            sha(proof_path.read_bytes()) if proof_path.exists() else None
        )
        # Network retrieval remains possible even if the image passes.
        r["comparison_eligible"] = False
        r["training"] = "exclude_isolation"
    if record["reused"]:
        return r
    m = r["measure"]
    if record["batch"]:
        root = D / record["batch"]
        summaries, attempts, incidents = batches[root]
        r["incidents"] = incidents.get(s, [])
        r["attempts"] = sorted(attempts.get(s, []), key=lambda x: x["prepared"])
        r["terminal"] = any(
            x["kind"] == "answer" and x["terminal"] and not x["released"]
            for x in r["attempts"]
        )
        if s in summaries:
            obs = summaries[s]
            r["flags"] = obs["flags"].copy()
            r["quarantined"] = bool(r["flags"].get("quarantined"))
            r["extension"] = obs.get("solve_extension")
            if r["extension"]:
                r["extra_sec"] = r["extension"]["extra_sec"]
            for k, v in obs["seconds"].items():
                if v:
                    m[k + "_s"] = sum(v)
            costs, r["calls"] = judge(
                archive.packet(root, s, "judge"), s.dataset == "dr_tulu2"
            )
            m.update(costs)
        if record["identity"]:
            raw = accept.answer_path(root, s).read_bytes()
            need(sha(raw) == record["answer_sha256"])
            trace = BASE / "trace" / (record["answer_sha256"] + ".json")
            if trace.exists():
                extra = read(trace)
                m.update(extra)
                r["flags"].update(
                    missing_thinking=extra["thinking_present"]
                    < extra["assistant_turns"],
                    credential_pattern=extra["credential_pattern_messages"] > 0,
                    duplicate_tool_calls=extra["duplicate_calls"] > 0,
                )
            tokens = BASE / "k3" / (record["answer_sha256"] + ".json")
            if tokens.exists():
                t = read(tokens)
                r["tokenizer"] = t.pop("tokenizer")
                if t.get("unpaired"):
                    m["unpaired_actions"] = t["unpaired"]
                    r["flags"]["unpaired_actions"] = True
                else:
                    turns = t.pop("assistant_turns")
                    need(
                        turns == m.get("assistant_turns", turns)
                        and t["supervision_tokens"] <= t["full_tokens"]
                    )
                    m.update(t)
                    r["flags"]["incomplete_thinking"] = bool(
                        t["missing_thinking_turns"] or t["redacted"]
                    )
            proof = json.loads(raw)["artifacts"]
            if "model.patch" in proof["files"]:
                packet = archive.packet(root, s, "answer") / proof["identity"]["run"]
                patch = (packet / "files/model.patch").read_bytes()
                need(sha(patch) == proof["files"]["model.patch"])
                m["patch_bytes"] = len(patch)
                r["flags"]["empty_patch"] = not patch
            error_path = root / "checks/errors" / (key + ".json")
            if error_path.exists():
                error = read(error_path)
                need(
                    error["sample"] == vars(s)
                    and error["identity"] == record["identity"]
                    and error["archive_sha256"] == proof["archive_sha256"]
                    and (
                        error["incident_sha256"] is None
                        or error["incident_sha256"]
                        == sha(
                            (
                                root / "quarantine" / s.path / "incident.json"
                            ).read_bytes()
                        )
                    )
                )
                r["failure_evidence"] = dict(
                    path=str(error_path.relative_to(D)),
                    sha256=sha(error_path.read_bytes()),
                    patch_bytes=m.get("patch_bytes"),
                    security_rejection=error.get("security_rejection"),
                    answer_chars=error["answer_chars"],
                    files=error["files"],
                    flags=sorted(
                        {flag for e in error.get("errors", []) for flag in e["flags"]}
                    ),
                )
                r["delivered"] = bool(error["answer_chars"] or error["files"])
                if error.get("security_rejection"):
                    r["flags"]["confirmed_security_rejection"] = True
                    r["cause"] = "environment"
            elif accept.audit_path(root, s).exists():
                checked = read(accept.audit_path(root, s))["checks"]
                r["delivered"] = bool(checked["answer_chars"] or proof["files"])
            replay = r["independent_replay"]
            if replay:
                need(
                    scores
                    and record["verified"]
                    and sha((D / replay["evidence"]).read_bytes()) == replay["sha256"]
                )
                r["delivered"] = bool(proof["files"])
                if replay["reason"] == "schema_rejected_before_execution":
                    r["cause"] = "tool"
                elif replay["reason"] == "security_rejection_empty_turn":
                    r["cause"] = "environment"
                    r["flags"]["model_error"] = True
                    r["flags"]["confirmed_security_rejection"] = True
            usage = proof["usage"]
            tool = proof["tool_stats"]
            queue = proof["timing"].get("queuedMs")
            m.update(
                queue_s=queue / 1000 if queue is not None else None,
                input=usage.get("inputTokens"),
                output=usage.get("outputTokens"),
                cached=usage.get("cacheReadTokens"),
                tool_calls=tool.get("calls"),
                tool_errors=tool.get("errors"),
                tool_s=tool["durationMs"] / 1000 if "durationMs" in tool else None,
            )
            pi_path = BASE / "usage" / (record["answer_sha256"] + ".json")
            if pi_path.exists():
                pi = read(pi_path)
                m.update(pi)
                cp = BASE / "compaction-usage" / pi_path.name
                comp = read(cp) if cp.exists() else {}
                m.update(comp)
                input_new = pi["pi_input"] + comp.get("compact_input", 0)
                cached = pi["pi_cache_read"] + comp.get("compact_cacheRead", 0)
                written = pi["pi_cache_write"] + comp.get("compact_cacheWrite", 0)
                complete = not pi["pi_missing_usage"] and comp.get(
                    "compact_count", 0
                ) == (proof["source"].get("compactions") or 0)
                matches = complete and input_new + cached + written == m["input"]
                r["flags"]["pi_input_matches"] = matches
                r["flags"]["pi_output_matches"] = (
                    complete
                    and pi["pi_output"] + comp.get("compact_output", 0) == m["output"]
                )
                if matches:
                    m.update(cached=cached, cache_write=written, uncached=input_new)
            obs = proof["observation"]
            start, end = (
                obs.get("initialization_finished_ms"),
                obs["receipt"].get("answer_finished_ms"),
            )
            m["solve_s"] = (
                (end - start) / 1000
                if type(start) is type(end) is int and 0 < start <= end
                else None
            )
            if replay and replay["reason"] == "security_rejection_empty_turn":
                # The original report has no answer row for this recovered archive.
                r["flags"]["independent_archive"] = True
                if type(proof["timing"].get("runMs")) is int:
                    m["run_s"] = proof["timing"]["runMs"] / 1000
                if item in EXTENDED and m["solve_s"] is not None:
                    previous = r["extension"]["previous_sec"]
                    r["extra_sec"] = max(0, end - start - previous * 1000) / 1000
                    r["extension"] = dict(
                        previous_sec=previous,
                        elapsed_sec=m["solve_s"],
                        extra_sec=r["extra_sec"],
                    )
            spec = read(archive.material(root, s) / "inputs/task_spec.json")
            cap = 65536 if abra.agentic(spec) else 131072
            measures, flags = wire(root, s, proof, output_cap=cap)
            m.update(measures)
            m["configured_output_limit"] = cap
            flags["usage_matches_wire"] = (
                (m["wire_input"] == m["input"] and m["wire_output"] == m["output"])
                if all(
                    m[k] is not None
                    for k in ("input", "output", "wire_input", "wire_output")
                )
                else None
            )
            r["flags"].update(flags)
            durations = []
            if spec.get("execution_env") == "dind":
                durations.append(m.get("run_s"))
            if any(x["kind"] == "verify" and not x["released"] for x in r["attempts"]):
                durations.append(m.get("verification_run_s"))
            vm = abra.resources(read(root / "config.json"), s.dataset)
            seconds = total(durations) if durations else 0
            m["dind_core_hours"] = (
                seconds * vm["cpuMillis"] / 3600000 if seconds is not None else None
            )
            m["dind_gib_hours"] = (
                seconds * vm["memoryMiB"] / 1024 / 3600 if seconds is not None else None
            )
    if scores:
        # A scored case may legitimately skip independent verification or the judge.
        if not any(x["kind"] == "verify" for x in r["attempts"]):
            m["verification_run_s"] = 0
        if not r["calls"]:
            m.update(
                judge_s=0,
                judge_input=0,
                judge_output=0,
                judge_cached=0,
                judge_calls=0,
                judge_retries=0,
            )
    for stage, calls in groups(r["calls"], "stage").items():
        completed = bool(scores) or any(c["stage"] > stage for c in r["calls"])
        for i, c in enumerate(calls):
            c["first"] = i == 0
            c["valid"] = (
                False
                if i + 1 < len(calls) or c["transport"]
                else True
                if completed
                else None
            )
    review = BASE / "reviews" / (key + ".json")
    if review.exists():
        v = read(review)
        correction = BASE / "review-corrections" / review.name
        if correction.exists():
            v = read(correction)
            need(v["supersedes"] == sha(review.read_bytes()))
        need(
            v["sample"] == vars(s)
            and v["identity"] == r["identity"]
            and v["evidence"]
            and v["cause"] in CAUSES
        )
        if v.get("scope") == "protocol_only":
            ev = v["observed"]
            need(sha((D / ev["proof"]).read_bytes()) == ev["proof_sha256"])
            need(ev["scores"] == scores)
        need(v.get("quality_ok") is None or type(v["quality_ok"]) is bool)
        for k in ("full_tokens", "supervision_tokens"):
            if v.get(k) is not None:
                need(v.get("tokenizer") and type(v[k]) is int and v[k] >= 0)
                m[k] = v[k]
        if "supervision_tokens" in m:
            need(m["supervision_tokens"] <= m["full_tokens"])
        r.update(review=v, cause=v["cause"])
    if item not in PUBLIC and scores:
        if r.get("comparison_eligible") is False:
            r["score_eligible"] = False
            return r
        subset = item.removeprefix("dr_tulu2_")
        r["score_eligible"] = (
            accept.training_review(s.dataset, scores["score"], subset, 1) == "candidate"
        )
        r["training"] = accept.training_review(
            s.dataset, scores["score"], subset, m.get("full_tokens")
        )
    return r


def scores(rows):
    return {
        k: dist(r["scores"].get(k) for r in rows)
        for k in sorted({k for r in rows for k in r["scores"]})
    }


def counts(rows):
    return dict(
        planned=len(rows),
        answered=sum(bool(r["identity"]) for r in rows),
        delivered=sum(r.get("delivered") is True for r in rows),
        no_delivery=sum(r.get("delivered") is False for r in rows),
        delivery_unknown=sum(r.get("delivered") is None for r in rows),
        scored=sum(bool(r["scores"]) for r in rows),
        pending=sum(not r["scores"] for r in rows),
        source_verified=sum(r["recovered"] for r in rows),
        accepted=sum(r["verified"] for r in rows),
        scored_share=sum(bool(r["scores"]) for r in rows) / len(rows) if rows else None,
        metrics=scores(rows),
    )


def extension(rows):
    measured = [r for r in rows if r["extra_sec"] is not None]
    data = [dict(solve_extension=r["extension"], scores=r["scores"]) for r in measured]
    report = (
        diagnostics.extension_summary(data)
        if data
        else dict(
            measured=0,
            exceeded=0,
            exceeded_share_measured=None,
            extra_sec={"n": 0},
            previous_limits_sec=[],
        )
    )
    report.update(
        planned=len(rows),
        missing_time=len(rows) - len(data),
        exceeded_share_planned_lower_bound=report["exceeded"] / len(rows),
        reached_10800=sum(r["extension"]["elapsed_sec"] >= 10800 for r in measured),
    )
    for k, over in [("over", True), ("within", False)]:
        part = [r for r in measured if (r["extra_sec"] > 0) == over]
        report[k] = dict(
            **counts(part),
            request_tokens=dist(r["measure"].get("request_tokens") for r in part),
        )
    return report


COST = (
    "run_s",
    "journal_bytes",
    "verification_run_s",
    "dind_core_hours",
    "dind_gib_hours",
    "input",
    "cached",
    "uncached",
    "cache_write",
    "output",
    "request_tokens",
    "wire_input",
    "wire_output",
    "judge_s",
    "judge_input",
    "judge_cached",
    "judge_output",
)


def scenario(rows, n):
    """Simple volume scenario only. No assumption of representative sampling."""
    out = {}
    for k in COST:
        d = dist(r["measure"].get(k) for r in rows)
        out[k] = dict(
            measured=d["n"],
            observed=d.get("total"),
            scaled=d["mean"] * n if d["n"] else None,
        )
    return out


def quality(r):
    if r.get("comparison_eligible") is False:
        return False
    if not r["scores"]:
        return None
    if not r.get("score_eligible") or r.get("training") == "exclude_length":
        return False
    v = r["review"] or {}
    if v.get("quality_ok") is False:
        return False
    if not r["verified"] or r.get("training") != "candidate":
        return None
    return v.get("quality_ok")


def training_stages(rows):
    eligible = [r for r in rows if r.get("score_eligible")]
    archived = [r for r in eligible if r["recovered"]]
    measured = [r for r in archived if "full_tokens" in r["measure"]]
    return dict(
        score_eligible=len(eligible),
        score_and_source=len(archived),
        target_length_known=len(measured),
        target_length_pass=sum(r.get("training") == "candidate" for r in measured),
        quality_verified=sum(quality(r) is True for r in rows),
        unresolved_quality_or_eligibility=sum(quality(r) is None for r in rows),
    )


def conditional_yield(rows, population, *, complete_thinking):
    # Do not substitute projected zero for an unlaunched or unscored sample.
    attempted = [
        r for r in rows if r.get("comparison_eligible") is not False and r["scores"]
    ]
    eligible = [r for r in attempted if r.get("score_eligible")]
    measured = [
        r
        for r in eligible
        if r["recovered"] and r["verified"] and "full_tokens" in r["measure"]
    ]
    keep = [
        r
        for r in measured
        if r.get("training") == "candidate"
        and (not complete_thinking or r["flags"].get("incomplete_thinking") is False)
        and (r["review"] or {}).get("quality_ok") is not False
    ]
    out = dict(
        scored_comparable=len(attempted),
        excluded_or_pending=len(rows) - len(attempted),
        eligible=len(eligible),
        measured_verified=len(measured),
        kept=len(keep),
    )
    if not keep or len(measured) != len(eligible):
        return out
    out["per_usable"] = scenario(attempted, len(attempted) / len(keep))
    for k in ("full_tokens", "supervision_tokens"):
        if any(k not in r["measure"] for r in keep):
            continue
        n = sum(r["measure"][k] for r in keep)
        rate = n / len(attempted)
        if not rate:
            continue
        count = math.ceil(1e9 / rate)
        out[k] = dict(
            tokens=n,
            tokens_per_attempt=rate,
            attempts_for_billion=count,
            within_pool=count <= population if population is not None else None,
            per_million=scenario(attempted, 1e6 / rate),
            billion=scenario(attempted, count),
        )
    return out


def training(rows, population):
    # Weight only within the frozen expansion. Historic exclusions and targeted
    # strata prevent an unbiased full-pool yield estimate.
    panel = [r for r in rows if r["random"]]
    weights = Counter(r["layer"] for r in rows)
    sizes = Counter(r["layer"] for r in panel)

    def weighted(fn):
        return sum(
            weights[r["layer"]] / sizes[r["layer"]] * fn(r) for r in panel
        ) / len(rows)

    low = weighted(lambda r: quality(r) is True)
    high = weighted(lambda r: quality(r) is not False)
    candidates = [r for r in rows if r.get("score_eligible") and r["recovered"]]
    out = dict(
        **training_stages(rows),
        conditional_on_quality={
            name: conditional_yield(
                rows,
                population
                if all(r.get("comparison_eligible") is not False for r in rows)
                else None,
                complete_thinking=complete,
            )
            for name, complete in [
                ("observed_thinking", False),
                ("every_turn_has_thinking", True),
            ]
        },
        observed_unresolved_bounds=[
            sum(quality(r) is True for r in rows) / len(rows),
            sum(quality(r) is not False for r in rows) / len(rows),
        ],
        random_reviewed=sum(r["review"] is not None for r in panel),
        weighted_unresolved_bounds=[low, high],
        scenarios={},
    )
    if low == high and low > 0:
        out["per_usable"] = scenario(rows, 1 / low)
    for k in ("full_tokens", "supervision_tokens", "trajectory_proxy"):
        proxy = k == "trajectory_proxy"
        if any(r.get("comparison_eligible") is False for r in rows):
            continue
        if proxy:
            # Conditional on all score-eligible traces fitting and passing review.
            values = [r["measure"].get(k) for r in candidates]
            if len(candidates) != out["score_eligible"] or any(
                not r["scores"] for r in rows
            ):
                continue
            n = total(values)
            if not n or any(v > 400000 for v in values):
                continue
            yield_per_attempt = n / len(rows)
        else:
            if low != high or any(quality(r) and k not in r["measure"] for r in panel):
                continue
            yield_per_attempt = weighted(lambda r: r["measure"][k] if quality(r) else 0)
        if yield_per_attempt > 0:
            attempts = math.ceil(1e9 / yield_per_attempt)
            out["scenarios"][k] = dict(
                tokens_per_attempt=yield_per_attempt,
                attempts_for_billion=attempts,
                within_pool=attempts <= population,
                per_million=scenario(rows, 1e6 / yield_per_attempt),
                billion=scenario(rows, attempts),
            )
    return out


def attach_history(rows, manifest):
    if not rows:
        return
    item = rows[0]["item"]
    paths = list((D / "checks/round4").glob(item + "-history-*.json"))
    if not paths:
        return
    path = max(paths, key=lambda p: (p.stat().st_mtime_ns, p.name))
    proof = read(path)
    need(
        sha(encoded(proof)) == path.stem.split("-")[-1]
        and proof["manifest_sha256"] == manifest
    )
    by_key = {
        (v["sample_sha256"], v["batch"]): v for v in proof["records"] if v["selected"]
    }
    for r in rows:
        v = by_key.get((r["key"], r["batch"]))
        if not v:
            continue
        need(r["identity"] == v["identity"])
        flags = {k: bool(indices) for k, indices in v["signals"].items()}
        primary = next(
            (
                k
                for k in (
                    "github_api_overlap",
                    "git_history_blob_overlap",
                    "temporary_diff_overlap",
                    "dependency_diff_overlap",
                )
                if flags[k]
            ),
            None,
        )
        r["history"] = dict(
            path=str(path.relative_to(D)),
            primary=primary,
            apply_from_parent=any(e["apply_from_parent"] for e in v["events"]),
            **flags,
        )
        if primary:
            r["cause"] = "data"


def summarize(item, rows, old, pop):
    audit(rows)
    parts = groups(rows, "stratum")
    layers = {hashobj(k): v for k, v in parts.items()}
    strata = []
    for layer in pop["layers"]:
        part = layers.pop(layer["stratum_sha256"], [])
        need(len(part) == layer["selected"] - layer["reused"])
        strata.append(
            dict(
                **layer,
                population_share=layer["population"] / pop["population"],
                new=counts(part),
                **(training_stages(part) if item not in PUBLIC else {}),
                mean_usage={
                    k: d["mean"]
                    for k in COST
                    if (d := dist(r["measure"].get(k) for r in part))["n"]
                },
                causes=Counter(r["cause"] for r in part),
            )
        )
    need(not layers)
    flags = {}
    for k in sorted({k for r in rows for k in r["flags"]}):
        observed = [
            r["flags"].get(k)
            for r in rows
            if r["identity"] and type(r["flags"].get(k)) is bool
        ]
        flags[k] = dict(
            affected=sum(observed),
            observed=len(observed),
            missing=len(rows) - len(observed),
        )
    measures = {
        k: dist(r["measure"].get(k) for r in rows)
        for k in sorted({k for r in rows for k in r["measure"]})
    }
    stages = {}
    for k, calls in groups([c for r in rows for c in r["calls"]], "stage").items():
        stages[k] = dict(
            requests=len(calls),
            transport=sum(c["transport"] for c in calls),
            unresolved=sum(c["missing"] for c in calls),
            truncated=sum(c["truncated"] for c in calls),
            first_attempts=sum(c["first"] for c in calls),
            first_valid=sum(c["first"] and c["valid"] is True for c in calls),
            first_unknown=sum(c["first"] and c["valid"] is None for c in calls),
            valid=sum(c["valid"] is True for c in calls),
            valid_truncated=sum(c["valid"] is True and c["truncated"] for c in calls),
            rejected_before_retry=sum(
                c["valid"] is False and not c["transport"] for c in calls
            ),
            elapsed_s=dist(c["elapsed_s"] for c in calls),
        )
    attempts = [a for r in rows for a in r["attempts"]]
    panel = [r for r in rows if r["random"] or r["targeted"]]
    out = dict(
        population=pop["population"],
        first_answer_scored=sum(
            bool(r["scores"]) and sum(a["kind"] == "answer" for a in r["attempts"]) == 1
            for r in rows
        ),
        retried_answer_scored=sum(
            bool(r["scores"]) and sum(a["kind"] == "answer" for a in r["attempts"]) > 1
            for r in rows
        ),
        audit_metric_coverage={
            k: sum(r["review"] is not None and k in r["scores"] for r in panel)
            for k in scores(rows)
        },
        terminations=Counter(r["termination"] for r in rows if r["termination"]),
        reused=counts(old),
        new=counts(rows),
        reserved=sum(any(a["kind"] == "answer" for a in r["attempts"]) for r in rows),
        terminal=sum(r["terminal"] for r in rows),
        attempts=Counter(a["kind"] for a in attempts),
        released=Counter(a["kind"] for a in attempts if a["released"]),
        quarantined=sum(r["quarantined"] for r in rows),
        causes=Counter(r["cause"] for r in rows),
        trace_inspected=sum("journal_bytes" in r["measure"] for r in rows),
        independent_replays=sum(bool(r["independent_replay"]) for r in rows),
        original_pending=sum(
            not r["scores"] or bool(r["independent_replay"]) for r in rows
        ),
        incident_samples=sum(bool(r["incidents"]) for r in rows),
        incident_samples_scored=sum(
            bool(r["incidents"]) and bool(r["scores"]) for r in rows
        ),
        incident_events=Counter(
            x["stage"] + "/" + x["error"] for r in rows for x in r["incidents"]
        ),
        labels=Counter(r["label"] for r in rows if r["label"]),
        flags=flags,
        measure=measures,
        judge_stages=stages,
        random=sum(r["random"] for r in rows),
        audit_required=len(panel),
        audit_reviewed=sum(bool(r["review"]) for r in panel),
        random_reviewed=sum(bool(r["review"]) and r["random"] for r in panel),
        targeted_reviewed=sum(bool(r["review"]) and bool(r["targeted"]) for r in panel),
        reviewed_outside_final_panel=sum(
            bool(r["review"]) and not (r["random"] or r["targeted"]) for r in rows
        ),
        reviewed_causes=Counter(r["cause"] for r in panel if r["review"]),
        semantic_quality_reviewed=sum(
            (r["review"] or {}).get("quality_ok") is not None for r in panel
        ),
        strata=strata,
    )
    out["review_gaps"] = {
        "pending_scores": out["new"]["pending"],
        "sample_verification_missing": len(rows) - out["new"]["accepted"],
        "unreviewed_panel": len(panel) - out["audit_reviewed"],
        "unreviewed_metrics": [
            k
            for k in getattr(
                adapter(rows[0]["sample"]["dataset"])[0], "metrics", {"score": None}
            )
            if not out["audit_metric_coverage"].get(k)
        ],
        "unclassified_quarantine": sum(
            r["quarantined"] and r["cause"] == "unknown" for r in rows
        ),
    }
    if item in ("swe_rebench", "deepswe"):
        out["history"] = {
            scope: dict(
                checked=sum("history" in r for r in subset),
                primary=Counter(
                    r["history"]["primary"]
                    for r in subset
                    if r.get("history", {}).get("primary")
                ),
                paths=sorted({r["history"]["path"] for r in subset if "history" in r}),
                signals=Counter(
                    k
                    for r in subset
                    for k, v in r.get("history", {}).items()
                    if v is True
                ),
            )
            for scope, subset in [("new", rows), ("reused", old)]
        }
    if item == "swe_rebench":
        out["isolation"] = {
            scope: dict(
                verdicts=Counter(r["isolation"] for r in subset),
                comparable=counts([r for r in subset if r["comparison_eligible"]]),
                excluded=counts([r for r in subset if not r["comparison_eligible"]]),
            )
            for scope, subset in [("new", rows), ("reused", old)]
        }
    if item in EXTENDED:
        out["extension"] = extension(rows)
    if item in PUBLIC:
        out["full_eval_volume_scenario"] = scenario(rows, pop["population"])
        out["covered_strata_scenario"] = {}
        for k in COST:
            observed = [v for v in strata if k in v["mean_usage"]]
            out["covered_strata_scenario"][k] = dict(
                population=sum(v["population"] for v in observed),
                scaled=sum(v["population"] * v["mean_usage"][k] for v in observed)
                if observed
                else None,
            )
    else:
        out["training"] = training(rows, pop["population"])
    return out


def table(path):
    snapshot = read(path)
    print(
        "除复用列外，均为第四轮新增题。均分为已判原分，SWE-rebench 存在历史和联网取答风险，全项排除有效比较与训练外推，镜像检查另见 isolation。均分只统计已判题，保留原协议的负分和部分分。预留含尚未确认的提交。有末答或文件包括空补丁，补丁字节数与空补丁计数另列。抽查分母包含随机与定向样本，按题去重。协议核查与内容质量判断分别计数。"
    )
    print()
    print(
        "| 项目 | 复用 | 新增 | 预留 | 终止 | 已归档 | 有末答或文件 | 已判 | 未决 | 已判均分 | 回源已验 | 逐题复验通过 | 协议核查 | 内容质量已判 |"
    )
    print("|---|" + "---:|" * 13)
    for k, v in snapshot["items"].items():
        n = v["new"]
        score = n["metrics"].get("score", {}).get("mean")
        values = [
            k,
            v["reused"]["planned"],
            n["planned"],
            v["reserved"],
            v["terminal"],
            n["answered"],
            n.get("delivered", "—"),
            n["scored"],
            n["pending"],
            f"{score:.3f}" if score is not None else "—",
            n["source_verified"],
            n["accepted"],
            f"{v['audit_reviewed']}/{v['audit_required']}",
            v.get("semantic_quality_reviewed", 0),
        ]
        print("| " + " | ".join(map(str, values)) + " |")


def snapshot_rows(path):
    snapshot = read(path)
    digest = snapshot["analysis_sha256"]
    raw = (BASE / "analysis" / (digest + ".jsonl")).read_bytes()
    need(sha(raw) == digest)
    rows = list(map(json.loads, raw.splitlines()))
    need(
        hashobj(sorted(r["key"] for r in rows if r["random"]))
        == snapshot["random_panel_sha256"]
    )
    need(len({r["key"][:12] for r in rows}) == len(rows))
    return rows


def panel(path):
    return {
        r["key"][:12]: r for r in snapshot_rows(path) if r["random"] or r["targeted"]
    }


def distance(a, b):
    prior = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(prior[j] + 1, current[-1] + 1, prior[j - 1] + (x != y)))
        prior = current
    return prior[-1]


def visual_difference(answer, targets):
    """Deidentify lexical disagreement. Neither normalization nor votes alter scores."""
    import re
    import unicodedata

    def norm(x):
        return " ".join(unicodedata.normalize("NFKC", x).casefold().split())

    a = norm(answer)
    votes = Counter(map(norm, targets))

    def digits(t):
        return re.findall(r"\d+", t)

    return dict(
        normalized_votes=votes[a],
        leading_votes=max(votes.values()),
        same_alphanumerics=any(
            re.sub(r"[\W_]", "", t) == re.sub(r"[\W_]", "", a) for t in votes
        ),
        digits_disagree_all=all(
            bool(digits(a) or digits(t)) and digits(t) != digits(a) for t in votes
        ),
    )


def signals(root, s, r, score_digest):
    """Compute only structural diagnostics, never persist remote text."""
    if s.dataset not in ("vqa", "arena", "ifevalg", "workplace"):
        return {}
    cache = BASE / "review-signals" / (score_digest + ".json")
    visual_partial = "visual_partial" in r["targeted"]
    if visual_partial:
        cache = BASE / "review-visual-partial" / cache.name
    if cache.exists():
        return read(cache)
    ref = read(archive.material(root, s) / "reference.json")
    if s.dataset == "workplace":
        out = dict(expected_actions=len(ref["ground_truth"] or []))
    else:
        proof = read(accept.answer_path(root, s))["artifacts"]
        raw = read(
            archive.packet(root, s, "answer")
            / proof["identity"]["run"]
            / "archive.json"
        )
        answer = archive.read_source(root, s, proof, raw).strip()
        if s.dataset == "vqa":
            targets = ref["answers"]
            out = dict(
                distinct=len(set(targets)),
                simple_matches=sum(answer.lower() == t.lower() for t in targets),
            )
            if visual_partial:
                out.update(visual_difference(answer, targets))
            if ref["kind"] in ("docvqa", "infographicvqa"):
                distances = [
                    distance(answer.lower(), t.lower()) / max(1, len(answer), len(t))
                    for t in targets
                ]
                out["best_normalized_distance"] = round(min(distances), 6)
            elif ref["kind"] == "chartqa":
                try:

                    def number(t):
                        return float(t.removesuffix("%")) / (
                            100 if t.endswith("%") else 1
                        )

                    errors = [
                        abs(number(answer) - number(t)) / abs(number(t))
                        for t in targets
                        if number(t)
                    ]
                    if errors and math.isfinite(min(errors)):
                        out["relative_numeric_error"] = round(min(errors), 6)
                except ValueError:
                    pass
        else:
            lines = [x.strip() for x in answer.splitlines() if x.strip()]
            out = dict(
                nonempty_lines=len(lines),
                repeated_lines=len(lines) - len(set(lines)),
                possible_refusal=any(
                    t in answer.lower()
                    for t in (
                        "i cannot assist",
                        "i can't help",
                        "i cannot help",
                        "抱歉，我无法",
                    )
                ),
            )
            if s.dataset == "ifevalg":
                out["rules"] = len(ref["instruction_id_list"])
    freeze(cache, out)
    return out


def vision_diagnosis(root, s, item):
    """Check recurring scale differences and vote normalization without changing any score."""
    import re

    if item not in ("chartqa", "textvqa"):
        return {}
    score = root / s.path / "score.json"
    cache = BASE / "review-vision" / (sha(score.read_bytes()) + ".json")
    if cache.exists():
        return read(cache)
    proof = read(accept.answer_path(root, s))["artifacts"]
    raw = read(
        archive.packet(root, s, "answer") / proof["identity"]["run"] / "archive.json"
    )
    answer = archive.read_source(root, s, proof, raw).strip()
    targets = read(archive.material(root, s) / "reference.json")["answers"]
    if item == "textvqa":
        mod, lock, _ = adapter("vqa")
        pin = lock["code"]["mmf"]
        normalize = mod.official(pin["file"], pin["sha256"])["EvalAIAnswerProcessor"]()
        n = sum(normalize(answer) == normalize(t) for t in targets)
        expected = (n * min(1, max(0, n - 1) / 3) + (10 - n) * min(1, n / 3)) / 10
        need(
            len(targets) == 10
            and math.isclose(expected, read(score)["result"]["score"])
        )
        out = dict(normalized_votes=n)
    else:

        def number(t):
            try:
                return float(t.rstrip("%")) / 100 if t.endswith("%") else float(t)
            except ValueError:
                return None

        value = number(answer)
        truth = [v for t in targets if (v := number(t)) is not None]
        numbers = re.findall(r"(?<![\w.])[-+]?(?:\d[\d,]*\.?\d*|\.\d+)%?", answer)
        single = number(numbers[0].replace(",", "")) if len(numbers) == 1 else None

        def match(v):
            return v is not None and any(abs(v - t) <= abs(t) * 0.05 for t in truth)

        out = dict(
            answer_percent=answer.endswith("%"),
            reference_percent=any(t.endswith("%") for t in targets),
            scale100_match=value is not None
            and not match(value)
            and match(value * 100),
            scale001_match=value is not None
            and not match(value)
            and match(value / 100),
            single_number_match=not match(value) and match(single),
        )
    freeze(cache, out)
    return out


def math_diagnosis(root, s):
    import subprocess
    from benchmarks._closed import ENV

    score = root / s.path / "score.json"
    cache = BASE / "review-math-box" / (sha(score.read_bytes()) + ".json")
    if cache.exists():
        return read(cache)
    proof = read(accept.answer_path(root, s))["artifacts"]
    raw = read(
        archive.packet(root, s, "answer") / proof["identity"]["run"] / "archive.json"
    )
    answer = archive.read_source(root, s, proof, raw)
    ref = read(archive.material(root, s) / "reference.json")
    code = """
import json,sys,resource,runpy
resource.setrlimit(resource.RLIMIT_AS,(2<<30,2<<30))
resource.setrlimit(resource.RLIMIT_CPU,(50,55))
api=runpy.run_path(sys.argv[1])
api["setup"]("deepmath")
from math_verify import parse,verify,LatexExtractionConfig
answer,ref=json.load(sys.stdin)
expected=api["math_reference"](ref)
def extract(text):
    return parse(text,extraction_config=[LatexExtractionConfig()],fallback_mode="no_fallback")
x=extract(answer)
if x and verify(expected,x):raise ValueError("score drift")
macro=chr(92)+"boxed"
n=answer.count(macro)
out=dict(parsed=bool(x),boxed=bool(n),multiple_boxes=n>1)
if n==1:
    rest=answer.split(macro)[1].lstrip()
    depth=0
    if rest.startswith("{"):
        for i,c in enumerate(rest):
            if i and rest[i-1]==chr(92):continue
            depth+=int(c=="{")-int(c=="}")
            if depth==0:
                body=rest[1:i]
                box=macro+rest[:i+1]
                y=extract(box)
                z=extract("$"+box+"$")
                out.update(balanced=True,isolated_parsed=bool(y),isolated_match=bool(y and verify(expected,y)),
                           display_parsed=bool(z),display_match=bool(z and verify(expected,z)),
                           exact_body=body.strip()==ref["answer"].strip().strip("$"),
                           contains_text=chr(92)+"text" in body,contains_equals="=" in body,
                           contains_comma="," in body)
                break
print(json.dumps(out))
"""
    proc = subprocess.run(
        [
            ENV / "py312/bin/python",
            "-I",
            "-B",
            "-c",
            code,
            G / "benchmarks/_validators.py",
        ],
        input=encoded([answer, ref]),
        capture_output=True,
        timeout=90,
    )
    need(proc.returncode == 0)
    out = json.loads(proc.stdout)
    freeze(cache, out)
    return out


def diagnosis_summary(item):
    rows = []
    digest, manifest = accept.expansion()
    allocated = accept.selections(digest, manifest)
    for row in manifest:
        if row["item"] != item or row["reuse"]:
            continue
        s = ledger.Sample(row["dataset"], row["id"], 1)
        root = allocated.get((s.dataset, s.case))
        if not root or not (root / s.path / "score.json").exists():
            continue
        result = read(root / s.path / "score.json")["result"]
        if result["score"] == 0:
            rows.append(
                dict(
                    sample_sha256=sha(encoded(vars(s))),
                    **(
                        vision_diagnosis(root, s, item)
                        if item == "chartqa"
                        else math_diagnosis(root, s)
                    ),
                )
            )
    out = dict(
        manifest_sha256=digest,
        wrong=len(rows),
        counts=Counter(k for r in rows for k, v in r.items() if v is True),
        rows=rows,
    )
    freeze(D / "checks/round4" / (item + "-" + hashobj(out) + ".json"), out)
    print(out["wrong"], out["counts"], hashobj(out))


def evidence(r):
    root = D / r["batch"]
    s = ledger.Sample(**r["sample"])
    if r.get("independent_replay"):
        replay = r["independent_replay"]
        need(sha((D / replay["evidence"]).read_bytes()) == replay["sha256"])
        return dict(
            item=r["item"],
            random=r["random"],
            reasons=r["targeted"],
            scores=r["scores"],
            label=r["label"],
            stop=r["termination"],
            chars=None,
            requests=r["measure"].get("turns"),
            tools=None,
            calls=replay["executed"],
            window=None,
            flags=[replay["reason"]],
            details={
                k: replay[k]
                for k in ("attempted", "executed", "rejected", "rejected_turns")
                if k in replay
            },
            proof=replay["evidence"],
            proof_sha256=replay["sha256"],
        )
    if r.get("failure_evidence") and not r["scores"]:
        failure = r["failure_evidence"]
        need(sha((D / failure["path"]).read_bytes()) == failure["sha256"])
        return dict(
            item=r["item"],
            random=r["random"],
            reasons=r["targeted"],
            scores={},
            label=None,
            stop=r["termination"],
            chars=failure["answer_chars"],
            requests=None,
            tools=None,
            calls=None,
            window=None,
            flags=failure["flags"],
            details=failure,
            proof=failure["path"],
            proof_sha256=failure["sha256"],
        )
    if not r["scores"] and r.get("pending_evidence") and r.get("history"):
        need(accept.unresolved(root, s) == r["pending_evidence"])
        proof = r["history"]["path"]
        return dict(
            item=r["item"],
            random=r["random"],
            reasons=r["targeted"],
            scores={},
            label=None,
            stop=r["termination"],
            chars=None,
            requests=r["measure"].get("turns"),
            tools=None,
            calls=r["measure"].get("tool_calls"),
            window=None,
            flags=["pending_grade"],
            details=dict(stage=r["pending_evidence"]["stage"], history=r["history"]),
            proof=proof,
            proof_sha256=sha((D / proof).read_bytes()),
        )
    path = accept.audit_path(root, s)
    if not path.exists():
        return None
    # Revalidate the cached, independently replayed evidence without rerunning a model.
    checks = accept.checked_sample(root, s, None)
    need(
        checks["identity"] == r["identity"] and checks["score"] == r["scores"]["score"]
    )
    result = read(root / s.path / "score.json")["result"]
    details = {
        k: result[k]
        for k in (
            "passed",
            "total",
            "reward_conflict",
            "training_eligible",
            "confidence",
            "follow_all_instructions",
        )
        if k in result and type(result[k]) in (int, float, bool)
    }
    if "patch_bytes" in r["measure"]:
        details["patch_bytes"] = r["measure"]["patch_bytes"]
    if "follow_instruction_list" in result:
        flags = result["follow_instruction_list"]
        details.update(rules=len(flags), satisfied=sum(flags))
    for k in (
        "action_count",
        "annotations",
        "exact_science_contexts",
        "judge_replies",
        "images",
        "compactions",
        "history_requests",
    ):
        if checks.get(k):
            details[k] = checks[k]
    if "assistant_turns" in r["measure"]:
        details["thinking"] = [
            r["measure"]["thinking_present"],
            r["measure"]["assistant_turns"],
        ]
    for k in (
        "tool_errors",
        "judge_retries",
        "peak_prompt",
        "extra_sec",
        "duplicate_calls",
        "post_limit_requests",
        "post_limit_actions",
        "post_limit_request_tokens",
    ):
        if r["measure"].get(k):
            details[k] = r["measure"][k]
    if r.get("incidents"):
        details["incidents"] = [(e["stage"], e["error"]) for e in r["incidents"]]
    if r.get("extra_sec"):
        details["extra_sec"] = r["extra_sec"]
    details.update(signals(root, s, r, checks["score_sha256"]))
    details.update(vision_diagnosis(root, s, r["item"]))
    if r["item"] == "deepmath" and not r["scores"]["score"]:
        details.update(math_diagnosis(root, s))
    if r["termination"] == "error":
        if not r.get("failure_evidence"):
            return None
        details["stop_signals"] = r["failure_evidence"]["flags"]
    if r["calls"]:
        details["judge"] = len(r["calls"])
    return dict(
        item=r["item"],
        random=r["random"],
        reasons=r["targeted"],
        scores=r["scores"],
        label=r["label"],
        stop=r["termination"],
        chars=checks["answer_chars"],
        requests=checks["requests"],
        tools=checks["tools"],
        calls=checks["tool_results"],
        window=checks["window_review"],
        flags=sorted(
            k
            for k, v in r["flags"].items()
            if v is True
            and k not in ("wire_complete", "usage_matches_wire", "tools_enabled")
        ),
        details=details,
        proof=str(path.relative_to(D)),
        proof_sha256=sha(path.read_bytes()),
    )


def inspect_panel(path, *, random_only=False):
    for short, r in panel(path).items():
        if random_only and not r["random"]:
            continue
        if (
            not (r["scores"] or r.get("failure_evidence"))
            or (BASE / "reviews" / (r["key"] + ".json")).exists()
        ):
            continue
        ev = evidence(r)
        if not ev:
            continue
        if "--brief" in sys.argv:
            details = dict(ev["details"])
            details.pop("peak_prompt", None)
            details.pop("images", None)
            details.pop("history_requests", None)
            if details.get("thinking") and len(set(details["thinking"])) == 1:
                details.pop("thinking")
            if r.get("failure_evidence") and not r["scores"]:
                details = {k: details[k] for k in ("answer_chars", "files")}
            print(
                short,
                ev["item"],
                ev["scores"],
                ev["label"],
                ev["stop"],
                ev["chars"],
                ev["requests"],
                ev["calls"],
                ev["window"],
                ",".join(ev["flags"]),
                json.dumps(details, separators=(",", ":")),
            )
            continue
        print(
            short,
            ev["item"],
            "random" if ev["random"] else "target",
            ev["scores"],
            ev["label"],
            ev["stop"],
            "chars",
            ev["chars"],
            "requests",
            ev["requests"],
            "tools/results",
            ev["tools"],
            ev["calls"],
            ev["window"],
            ev["flags"],
            ev["details"],
        )


def record_reviews(path):
    rows = panel(path)
    n = 0
    for line in sys.stdin:
        if not line.strip():
            continue
        short, cause, note = line.strip().split(maxsplit=2)
        for key in short.split(","):
            r = rows[key]
            ev = evidence(r)
            need(cause in CAUSES and ev and note)
            freeze(
                BASE / "reviews" / (r["key"] + ".json"),
                dict(
                    sample=r["sample"],
                    identity=r["identity"],
                    evidence=note,
                    cause=cause,
                    quality_ok=None,
                    scope="protocol_only",
                    observed=ev,
                ),
            )
            n += 1
    print("protocol_reviews", n)


def publish_reviews(path):
    """Explicit export only after checking review notes are safe to publish."""
    entries = []
    for r in snapshot_rows(path):
        review = r["review"]
        if not (r["random"] or r["targeted"] or review):
            continue
        identity = r["identity"] or {}
        entry = dict(
            sample_sha256=r["key"],
            sample_index=r["sample"]["index"],
            item=r["item"],
            batch=r["batch"],
            random=r["random"],
            targeted=r["targeted"],
            scores=r["scores"],
            **{k: identity.get(k) for k in ("run", "session", "task")},
            availability=(
                "archived"
                if r["identity"]
                else "attempted"
                if r["attempts"]
                else "not_started"
            ),
            protocol_reviewed=False,
            quality_ok=None,
        )
        if review:
            need(review["scope"] == "protocol_only")
            ev = review["observed"]
            entry.update(
                protocol_reviewed=True,
                cause=review["cause"],
                note=review["evidence"],
                proof=ev["proof"],
                proof_sha256=ev["proof_sha256"],
            )
            if "visual_partial" in r["targeted"]:
                details = evidence(r)["details"]
                entry["visual_difference"] = {
                    k: details[k]
                    for k in (
                        "normalized_votes",
                        "leading_votes",
                        "same_alphanumerics",
                        "digits_disagree_all",
                    )
                }
        if "isolation" in r:
            entry.update(
                isolation=r["isolation"], comparison_eligible=r["comparison_eligible"]
            )
        if "history" in r:
            entry["history"] = r["history"]
            if r["history"]["apply_from_parent"]:
                entry.update(
                    cause="data",
                    history_note="有从提交父版本取差异并应用的命令，结合回显与历史审计核对。原测试分仅作观测。",
                )
            elif r["history"]["github_api_overlap"]:
                entry.update(
                    cause="data",
                    history_note="GitHub API 工具返回与金标实现有增删行重合，并首次出现实现或测试的新增长行。重合本身不足以证明直接复制。",
                )
            elif r["history"]["primary"]:
                entry.update(
                    cause="data",
                    history_note="工具回显与金标内容重合，来源见历史核查。重合本身不足以证明直接复制。",
                )
        entries.append(entry)
    out = dict(analysis_sha256=read(path)["analysis_sha256"], entries=entries)
    target = D / "checks/round4" / ("reviews-" + hashobj(out) + ".json")
    freeze(target, out)
    print(target)


def form_checks(text):
    import ast
    import re

    lines = [x.strip() for x in text.splitlines() if x.strip()]
    repeated = [n for x, n in Counter(lines).items() if len(x) >= 40 and n > 1]
    fences = re.findall(r"(?ms)^\s*```([^\n]*)\n(.*?)^\s*```\s*$", text)
    parsed = failed = 0
    for lang, body in fences:
        if lang.strip().lower() not in ("python", "py", "python3"):
            continue
        try:
            ast.parse(body)
        except (SyntaxError, ValueError):
            failed += 1
        else:
            parsed += 1
    words = re.findall(r"[A-Za-z]+", text)
    return dict(
        lines=len(lines),
        repeated=len(lines) - len(set(lines)),
        repeated_long_lines=sum(n - 1 for n in repeated),
        fenced_blocks=len(fences),
        odd_fence_count=len(re.findall(r"(?m)^\s*```", text)) % 2 != 0,
        python_parse=parsed,
        python_parse_failed=failed,
        words=len(words),
        distinct_lowercase_words=len(set(x.lower() for x in words)),
        max_word_frequency=max(Counter(x.lower() for x in words).values(), default=0),
        uppercase_words=sum(x.isupper() for x in words),
        lowercase_words=sum(x.islower() for x in words),
    )


def partial_checks(answer, targets):
    import re, unicodedata
    from decimal import Decimal

    def norm(x):
        return unicodedata.normalize("NFKC", x).casefold().strip()

    def value(x):
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)%?", x):
            return None
        return Decimal(x.removesuffix("%")) / (100 if x.endswith("%") else 1)

    a = norm(answer)
    b = [norm(x) for x in targets]
    values = [value(x) for x in b]
    numeric = value(a) is not None and all(x is not None for x in values)
    return dict(
        **visual_difference(answer, targets),
        whitespace_equivalent=any("".join(a.split()) == "".join(x.split()) for x in b),
        numeric_comparable=numeric,
        numeric_equal=numeric and value(a) in values,
        numeric_mismatch=numeric and value(a) not in values,
        percent_differs=numeric and all(a.endswith("%") != x.endswith("%") for x in b),
        opposite_sign=numeric and all(value(a) * v < 0 for v in values),
        hundredfold=numeric
        and all(
            value(a) != v and (value(a) == 100 * v or 100 * value(a) == v)
            for v in values
        ),
        sign_or_percent_mismatch=all(
            re.findall(r"[+%−-]", a) != re.findall(r"[+%−-]", x) for x in b
        ),
        changed_digit_sequence=all(
            re.sub(r"\D", "", a) != re.sub(r"\D", "", x) for x in b
        ),
    )


def quality_signals(path):
    import re

    entries = []
    for r in snapshot_rows(path):
        item = r["item"]
        if not (
            item == "workplace"
            or "visual_partial" in r["targeted"]
            or (
                item in ("arena", "ifevalg")
                and r["review"]
                and r["scores"].get("score") == 1
            )
        ):
            continue
        root = D / r["batch"]
        s = ledger.Sample(**r["sample"])
        ref = (
            read(archive.material(root, s) / "reference.json")
            if item != "arena"
            else {}
        )
        if item == "workplace" and ref["ground_truth"]:
            continue
        proof = read(accept.answer_path(root, s))["artifacts"]
        packet = archive.packet(root, s, "answer") / r["identity"]["run"]
        raw = (packet / "archive.json").read_bytes()
        need(sha(raw) == proof["archive_sha256"])
        answer = archive.read_source(root, s, proof, json.loads(raw)).strip()
        if item == "workplace":
            file = packet / "files/actions.json"
            need(sha(file.read_bytes()) == proof["files"]["actions.json"])
            actions = read(file)["actions"]
            queries = {
                "project_management_search_tasks",
                "company_directory_find_email_address",
                "customer_relationship_manager_search_customers",
                "calendar_search_events",
                "email_search_emails",
                "analytics_total_visits_count",
                "analytics_traffic_source_count",
            }
            facts = dict(
                actions=len(actions),
                only_queries=all(x["name"] in queries for x in actions),
                unique_calls=len({sha(encoded(x)) for x in actions}),
            )
        elif item in ("arena", "ifevalg"):
            facts = form_checks(answer)
            if item == "ifevalg":
                checks = {}
                for name, kw in zip(
                    ref["instruction_id_list"], ref["kwargs"], strict=True
                ):
                    rule = name.split(":")[-1]
                    if rule == "english_lowercase":
                        checks[rule] = answer == answer.lower()
                    if rule == "first_word_answer":
                        checks[rule] = answer.casefold().startswith(
                            kw["first_word"].casefold()
                        )
                    if rule == "last_word_sent":
                        checks[rule] = (
                            answer.rstrip(".!?")
                            .casefold()
                            .endswith(kw["last_word"].casefold())
                        )
                    if rule == "number_placeholders":
                        checks[rule] = (
                            len(re.findall(r"\[[^\]]+\]", answer))
                            >= kw["num_placeholders"]
                        )
                    if rule == "postscript":
                        checks[rule] = (
                            kw["postscript_marker"].casefold() in answer.casefold()
                        )
                    if rule == "lowercase_counting":
                        checks[rule] = (
                            max(
                                Counter(re.findall(r"\b[a-z]+\b", answer)).values(),
                                default=0,
                            )
                            <= kw["N"]
                        )
                    if rule in ("letter_counting2", "capital_word_frequency"):
                        letter = rule == "letter_counting2"
                        n = (
                            answer.count(kw["letter"])
                            if letter
                            else facts["uppercase_words"]
                        )
                        target = kw["let_frequency" if letter else "capital_frequency"]
                        rel = kw["let_relation" if letter else "capital_relation"]
                        checks[rule] = {
                            "at least": n >= target,
                            "less than": n < target,
                            "at most": n <= target,
                            "equal to": n == target,
                            "exactly": n == target,
                        }.get(rel)
                facts.update(
                    simple_checks=checks, rules=len(ref["instruction_id_list"])
                )
        else:
            facts = partial_checks(answer, ref["answers"])
        entries.append(
            dict(
                item=item,
                sample_sha256=r["key"],
                archive_sha256=proof["archive_sha256"],
                score=r["scores"]["score"],
                answer_chars=len(answer),
                facts=facts,
            )
        )
    out = dict(manifest_sha256=read(path)["manifest_sha256"], entries=entries)
    target = D / "checks/round4" / ("quality-signals-" + hashobj(out) + ".json")
    freeze(target, out)
    print(target)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--quality-signals":
        return quality_signals(Path(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--publish-reviews":
        return publish_reviews(Path(sys.argv[2]))
    if sys.argv[1:] == ["--vision"]:
        return diagnosis_summary("chartqa")
    if sys.argv[1:] == ["--math"]:
        return diagnosis_summary("deepmath")
    if len(sys.argv) == 3 and sys.argv[1] == "--table":
        return table(Path(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] in (
        "--inspect",
        "--random",
        "--record",
        "--brief",
    ):
        path = Path(sys.argv[2])
        return (
            record_reviews(path)
            if sys.argv[1] == "--record"
            else inspect_panel(path, random_only=sys.argv[1] == "--random")
        )
    need(len(sys.argv) == 1)
    coverage_path, coverage = accept.expansion_results()
    digest, manifest = accept.expansion()
    need(coverage["manifest_sha256"] == digest)
    pop = read(D / "data/round4.json")["items"]
    raw = (BASE / "index" / (coverage["index_sha256"] + ".jsonl")).read_bytes()
    need(sha(raw) == coverage["index_sha256"])
    batches = {D / b: batch(D / b) for b in coverage["batches"]}
    old, new = defaultdict(list), defaultdict(list)
    for record, source in zip(map(json.loads, raw.splitlines()), manifest, strict=True):
        need(
            record["item"] == source["item"]
            and record["sample"]
            == dict(dataset=source["dataset"], case=source["id"], index=1)
            and record["stratum"] == source["stratum"]
            and record["reused"] == bool(source["reuse"])
        )
        (old if record["reused"] else new)[source["item"]].append(
            enrich(record, source, batches)
        )
    for item in ("swe_rebench", "deepswe"):
        attach_history(new[item] + old[item], digest)
    tokenizers = {
        r.get("tokenizer") or r["review"]["tokenizer"]
        for rows in new.values()
        for r in rows
        if "full_tokens" in r["measure"]
    }
    need(len(tokenizers) <= 1)
    for token in tokenizers:
        need(
            hashobj(read(D / "checks/round4" / ("tokenizer-" + token + ".json")))
            == token
        )
    items = {k: summarize(k, new[k], old[k], pop[k]) for k in pop}
    audit_raw = b"".join(
        json.dumps(r, ensure_ascii=False, allow_nan=False).encode() + b"\n"
        for rows in new.values()
        for r in rows
    )
    from core.files import write

    h = sha(audit_raw)
    path = BASE / "analysis" / (h + ".jsonl")
    write(path, audit_raw)
    need(path.stat().st_mode & 0o777 == 0o600)
    out = dict(
        observed_at=abra.now(),
        seed=SEED,
        random_panel_sha256=hashobj(
            sorted(r["key"] for rows in new.values() for r in rows if r["random"])
        ),
        coverage=coverage_path.name,
        manifest_sha256=digest,
        index_sha256=coverage["index_sha256"],
        analysis_sha256=h,
        tokenizer=next(iter(tokenizers), None),
        scope="新增按冻结分母，旧题单列。分数均值只含已判。计量 n 为有观测题数。覆盖快照与其后读取的运行账本可能跨轮询。",
        cost_basis="DinD 按外层申请规格乘运行时长计核时与 GiB 时，未含排队与未归档尝试。平台输入输出与逐请求用量分列，不相加。input 含缓存。逐轮 Pi 加历史压缩请求的新输入、缓存读取与写入之和吻合平台输入时，按三项拆分。零用量中断轮和缺测单列。按可观测用量均值等量外推，仅作负载情景。缺测、失败重试、环境与存储未计部分不能视为零。代理情景假定分数合格且可回源题均通过质量和长度检查，末请求长度近似整轨。conditional_on_quality 假定可比已判样本中合分、可回源、复验通过且按现有内容长度合格的轨迹通过后续质检。分别保留可见思考或要求每轮有非空、未标记遮蔽的思考。缺思考时长度仅为可见内容估算。按可比已判题次摊销，淘汰计零，未决和隔离未通过题不参与外推。SWE-rebench 有隔离排除时不推断池容量。observed_unresolved_bounds 是新增全体按现有证据逐题归类的可用率界限。weighted_unresolved_bounds 仅用随机抽查，按新增分层权重外推，未计抽样误差。",
        timing={root.name: timing.timeline(root) for root in batches},
        items=items,
    )
    target = (
        D
        / "checks/round4"
        / ("analysis-" + out["observed_at"].replace(":", "-") + ".json")
    )
    freeze(target, out)
    print(target)
    for k, v in items.items():
        n = v["new"]
        print(
            k,
            n["planned"],
            v["reserved"],
            n["answered"],
            n["scored"],
            n["pending"],
            n["accepted"],
            v["audit_reviewed"],
            v["audit_required"],
        )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
        )
        sys.exit(1)
