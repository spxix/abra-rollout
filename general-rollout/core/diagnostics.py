"""Offline, nonexclusive sample flags. Missing observations never count as normal."""

import json
from bisect import bisect_right
from collections import defaultdict
from math import ceil
from statistics import median

from benchmarks import adapter

from .archive import packet
from .files import read, sha
from .ledger import Sample
from .timing import seconds

LONG_MS = 60000


def distribution(values):
    v = sorted(values)
    if not v:
        return {"n": 0}
    return dict(
        n=len(v),
        p50=median(v),
        p95=v[ceil(0.95 * len(v)) - 1],
        maximum=v[-1],
        total=sum(v),
    )


def observation(sample, result, metrics, receipt, usage, run_ms, waits):
    label = result.get("label")
    flags = {
        "budget_exhausted": receipt.get("budget_exhausted"),
        "step_limit": receipt.get("step_limit_reached"),
        "length": label == "length" if label else None,
        "judge_failed": label == "judge_failed" if label else None,
        "model_error": bool(usage["errors"])
        if usage.get("errors") is not None
        else None,
        "long_wait": None,
        "missing_header": None,
        "grading_incident": None,
        "verification_environment": None,
        "judge_transport": None,
    }
    if label and (extra := getattr(adapter(sample.dataset)[0], "anomalies", None)):
        flags.update(extra(result))
    durations = {}
    for k, ms in (
        ("run", run_ms),
        ("model", usage.get("durationMs")),
        ("platform_first_byte_total", usage.get("firstByteMs")),
    ):
        if ms is not None and ms >= 0:
            durations[k] = [ms / 1000]
    if (
        receipt.get("started_ms") is not None
        and receipt.get("answer_finished_ms") is not None
    ):
        durations["answer"] = [
            (receipt["answer_finished_ms"] - receipt["started_ms"]) / 1000
        ]
    # Platform firstByteMs is cumulative. Only a single call identifies an individual wait.
    if (
        not waits
        and usage.get("calls") == 1
        and usage.get("firstByteMs") is not None
        and usage["firstByteMs"] >= 0
    ):
        waits = [[None, usage["firstByteMs"], False]]
    if waits:
        values = [v / 1000 for _, v, _ in waits]
        flags["long_wait"] = any(v >= LONG_MS for _, v, _ in waits)
        if waits[0][0] is not None:
            flags["missing_header"] = any(x[2] for x in waits)
        durations.update(
            request_wait=values,
            first_wait=values[:1],
            wait_total=[sum(values)],
            interrupted_wait=[v / 1000 for _, v, c in waits if c],
        )
    return {
        "sample": vars(sample),
        "scores": {k: result[k] for k in metrics if k in result},
        "flags": flags,
        "seconds": durations,
    }


def collect(root, samples, metrics, trace=None):
    incidents = set()
    archive_incidents = set()
    exhausted = set()
    for path in (root / "incidents").glob("*.json"):
        r = read(path)
        if r["stage"] in ("archive", "audit"):
            rid, cid = r["target"].split("/", 1)
            rec = read(root / "runs" / rid / "receipt.json")
            archive_incidents.add(Sample(**rec["inputs"][cid]["sample"]))
            if rec["kind"] == "verify":
                incidents.add(str(Sample(**rec["inputs"][cid]["sample"]).path))
        if r["stage"] in ("grade", "fc_verify"):
            incidents.add(r["target"])
            if r.get("error") == "JudgeExhausted":
                exhausted.add(r["target"])
    released = set()
    for path in (root / "runs").glob("*/*.released.json"):
        rec = read(path.parent / "receipt.json")
        if rec["kind"] == "verify":
            released.add(Sample(**rec["inputs"][read(path)["id"]]["sample"]))
    rows = []
    starts = []
    ends = []
    first = []
    from .decisions import effective

    final = effective(root, samples)
    for s in samples:
        folder = root / s.path
        score = folder / "score.json"
        result = (
            (final[s]["result"] or {})
            if final is not None
            else read(score)["result"]
            if score.exists()
            else {}
        )
        proof = {}
        a = {}
        waits = None
        answer = folder / "answer.json"
        if answer.exists():
            proof = read(answer)["artifacts"]
            identity = proof["identity"]
            path = packet(root, s, "answer") / identity["run"] / "archive.json"
            a = proof.get("observation", {})
            if not a and path.exists():
                raw = path.read_bytes()
                if sha(raw) != proof["archive_sha256"]:
                    raise ValueError("archive drift")
                a = json.loads(raw)
            waits = a.get("waits_ms")
            if not waits and trace:
                waits = trace(identity["session"], a.get("receipt", {}))
        row = observation(
            s,
            result,
            metrics[s.dataset],
            a.get("receipt", {}),
            proof.get("usage", {}),
            proof.get("timing", {}).get("runMs"),
            waits,
        )
        previous_limit = samples[s].get("previous_timeout_sec")
        if previous_limit is not None:
            # DinD arms the solve timer immediately after saving initialization.
            # Container start includes setup, and runMs also includes verification.
            start = a.get("initialization_finished_ms")
            end = a.get("receipt", {}).get("answer_finished_ms")
            elapsed = extra = None
            if type(start) is int and type(end) is int and 0 < start <= end:
                elapsed = (end - start) / 1000
                extra = max(0, end - start - previous_limit * 1000) / 1000
            row["solve_extension"] = dict(
                previous_sec=previous_limit, elapsed_sec=elapsed, extra_sec=extra
            )
        if a:
            stops = [a["receipt"].get("stop_reason"), *a.get("stops", [])]
            stops.extend(m.get("stopReason") for m in a.get("assistants", []))
            stops.extend(
                v.get("finish_reason")
                for k, v in a.get("wire", [])
                if k == "abra.response"
            )
            if a.get("truncated") or {"length", "max_tokens"}.intersection(stops):
                row["flags"]["length"] = True
        rows.append(row)
        flags = row["flags"]
        times = row["seconds"]
        flags.update(
            judge_unresolved=False,
            archive_incident=s in archive_incidents,
            quarantined=(root / "quarantine" / s.path / "incident.json").exists(),
            grading_incident=str(s.path) in incidents or s in released,
            verification_environment=s in released,
        )
        if not result and str(s.path) in exhausted:
            flags["judge_failed"] = True
        if waits and waits[0][0] is not None:
            first.append((waits[0][0] / 1000, row))
        verify = folder / "verification.json"
        if (
            verify.exists()
            and (ms := read(verify).get("timing", {}).get("runMs")) is not None
        ):
            times["verification_run"] = [ms / 1000]
        judge = packet(root, s, "judge")
        needs_judge = (
            samples[s].get("backend") == "local"
            and hasattr(adapter(s.dataset)[0], "judge_payload")
            and result.get("label") not in ("length", "empty", "content_filter")
        )
        if judge.exists() or (result and not needs_judge):
            flags["judge_transport"] = False
        for key in judge.glob("*.request"):
            path = key.with_suffix(".json")
            if not path.exists():
                flags["judge_unresolved"] = True
                continue
            r = read(path)
            if r.get("transport") or r.get("http"):
                flags["judge_transport"] = True
            start = key.stat().st_mtime
            end = (
                seconds(read(root / "incidents" / r["incident"])["at"])
                if r.get("incident")
                else path.stat().st_mtime
            )
            if end >= start:
                starts.append(start)
                ends.append(end)
                times.setdefault("judge_request", []).append(end - start)
        flags["recovered_after_incident"] = bool(
            result
            and (
                flags["archive_incident"]
                or flags["grading_incident"]
                or flags["judge_transport"]
            )
        )
    starts.sort()
    ends.sort()
    for t, row in first:
        row["judge_clients_at_first"] = bisect_right(starts, t) - bisect_right(ends, t)
    return rows


def describe(rows):
    # Timings include only measured events. A sample may have multiple judge/model requests.
    times = defaultdict(list)
    for r in rows:
        for k, v in r["seconds"].items():
            times[k].extend(v)
    measured = [
        r["seconds"]
        for r in rows
        if "answer" in r["seconds"] and "wait_total" in r["seconds"]
    ]
    wall = sum(t["answer"][0] for t in measured)
    return {
        "wait_share_of_answer": sum(t["wait_total"][0] for t in measured) / wall
        if wall
        else None,
        "wait_share_samples": len(measured),
        "seconds": {k: distribution(v) for k, v in sorted(times.items())},
        "judge_clients_at_first": distribution(
            r["judge_clients_at_first"] for r in rows if "judge_clients_at_first" in r
        ),
    }


def paired(pairs):
    totals = {}
    for k in sorted(
        {m for a, b in pairs for m in a["scores"].keys() & b["scores"].keys()}
    ):
        scores = [
            (a["scores"][k], b["scores"][k])
            for a, b in pairs
            if k in a["scores"] and k in b["scores"]
        ]
        x, y = map(sum, zip(*scores, strict=True))
        totals[k] = {
            "n": len(scores),
            "previous": x,
            "current": y,
            "delta": y - x,
            "up": sum(i < j for i, j in scores),
            "down": sum(i > j for i, j in scores),
        }
    return totals


def index(rows):
    out = {}
    for r in rows:
        s = Sample(**r["sample"])
        if s in out:
            raise ValueError("duplicate comparison sample")
        out[s] = r
    return out


def extension_summary(rows):
    measured = [r for r in rows if r["solve_extension"]["extra_sec"] is not None]
    over = [r for r in measured if r["solve_extension"]["extra_sec"] > 0]
    scores = [
        r["scores"]["score"] for r in over if r["scores"].get("score") is not None
    ]
    return dict(
        planned=len(rows),
        previous_limits_sec=sorted(
            {r["solve_extension"]["previous_sec"] for r in rows}
        ),
        measured=len(measured),
        missing_time=len(rows) - len(measured),
        exceeded=len(over),
        exceeded_share_measured=len(over) / len(measured) if measured else None,
        exceeded_share_planned_lower_bound=len(over) / len(rows),
        exceeded_missing_score=len(over) - len(scores),
        exceeded_score=distribution(scores),
        exceeded_mean_score=sum(scores) / len(scores) if scores else None,
        extra_sec=distribution([r["solve_extension"]["extra_sec"] for r in over]),
    )


def summarize(rows, previous=()):
    old = index(previous)
    groups = defaultdict(list)
    for s, r in index(rows).items():
        groups[s.dataset].append((old.get(s), r))
    report = {}
    for b, items in groups.items():
        current = [r for _, r in items]
        matched = [(a, r) for a, r in items if a is not None]
        flags = {}
        report[b] = dict(
            planned=len(items),
            matched=len(matched),
            paired_scores=paired(matched),
            long_wait_ms=LONG_MS,
            **describe(current),
            anomalies=flags,
        )
        extended = [r for r in current if "solve_extension" in r]
        if extended:
            report[b]["solve_extension"] = extension_summary(extended)
        for key in sorted(
            {k for a, r in items for row in (a, r) if row for k in row["flags"]}
        ):

            def value(row, k=key):
                return row["flags"].get(k)

            affected = [r for r in current if value(r)]
            known = sum(value(r) is not None for r in current)
            entry = flags[key] = dict(
                count=len(affected),
                observed=known,
                missing=len(items) - known,
                percent=100 * len(affected) / known if known else None,
                **describe(affected),
            )
            if not matched:
                continue
            common = [
                (a, r)
                for a, r in matched
                if value(a) is not None and value(r) is not None
            ]
            x = sum(value(a) for a, r in common)
            y = sum(value(r) for a, r in common)
            entry["comparison"] = {
                "previous_timing": describe([a for a, r in matched if value(a)]),
                "observed_both": len(common),
                "previous": x,
                "current": y,
                "previous_percent": 100 * x / len(common) if common else None,
                "current_percent": 100 * y / len(common) if common else None,
                "change_pp": 100 * (y - x) / len(common) if common else None,
                "current_affected": paired([(a, r) for a, r in matched if value(r)]),
                "previous_affected": paired([(a, r) for a, r in matched if value(a)]),
                "either_affected": paired(
                    [(a, r) for a, r in common if value(a) or value(r)]
                ),
            }
    return report
