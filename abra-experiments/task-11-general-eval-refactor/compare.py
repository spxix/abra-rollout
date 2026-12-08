"""Read-only paired replay. Use the Automation interpreter for its own dataset."""

import collections
import contextlib
import io
import json
import os
import sys

from replay import D, P, adapter, failure, historical, need, pinned

# isort: split
# replay installs the frozen framework import path.
from core import ledger
from core.archive import material
from core.files import encoded, freeze, read, sha, write
from core.grade import original, stop
from core.prepare import BASE, SOURCES

root = D / "task11-formal"


def replay(s, m, proof, mod, lock, *, publishing=False):
    a, files = original(root, s, proof, "answer")
    folder = material(root, s)
    ref = pinned(folder / "reference.json", m["reference"])
    b = s.dataset
    reason = stop(a)
    if reason:
        result = {"label": reason, "score": 0}
        if b == "office":
            result["exact"] = 0
    elif b == "deepswe":
        v = read(root / s.path / "verification.json")
        verify, raw = original(root, s, v, "verify")
        need(
            verify["receipt"]["verification"]["files"]["model.patch"]["sha256"]
            == sha(files["model.patch"])
        )
        result = mod.verified(raw, files, verify["receipt"]["verifier_issues"])
    elif b == "automation":
        result = mod.grade(ref, a, files)
    elif b == "office":
        result = mod.grade(ref, a, files, src=SOURCES, lock=lock)
    elif not a["answer"].strip():
        result = {"score": 0, "label": "empty"}
    elif b in ("aa", "hle_diamond"):
        from benchmarks._llm_judge import judge_payload, verdict

        path = folder / s.path.name / "judge"
        model = read(root / "schedule.json")["judge"]["model"]
        payload = judge_payload(b, ref, a["answer"], model)
        body = sha(encoded(payload))
        result = None
        revision = root / s.path / "judge-revision.json"
        audit = read(revision) if revision.exists() else None
        n = len(list(path.glob("*.request")))
        replies = 0
        for i in range(n):
            need((path / f"{i}.request").read_text() == body)
            r = read(path / f"{i}.json")
            transport = path / f"{i}.transport"
            if transport.exists():
                sent = read(transport)
                wire = dict(payload, stream=True) if sent["stream"] else payload
                need(sent["logical_sha256"] == body)
                need(sent["wire_sha256"] == sha(encoded(wire)))
                need(all(r["timing"][k] == v for k, v in sent.items()))
            if r.get("transport") in ("read_timeout", "stream_error"):
                continue
            if "http" in r:
                need(r["http"] in (408, 425, 429, 500, 502, 503, 504))
                continue
            need(r["model"] == model and r["finish"] in ("stop", "length"))
            replies += 1
            need(replies <= 3)
            try:
                result = verdict(b, r["content"])
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            break
        if result is None:
            need(b == "hle_diamond" and replies == 3)
            result = {"score": 0, "label": "judge_failed", "attempts": 3}
        need(i + 1 == n)
        if audit:
            old = revision.with_name("score-before-transport-recovery.json")
            need(read(old)["result"]["label"] == "judge_failed")
            need(audit["previous_sha256"] == sha(old.read_bytes()))
            need(
                audit["archive"] == proof["archive_sha256"] and audit["request"] == body
            )
            need(audit["requests"] == n and audit["replies"] == replies)
            need(
                audit["outcomes"]
                == [sha((path / f"{j}.json").read_bytes()) for j in range(n)]
            )
            need(audit["result"] == result)
            if publishing:
                return a, files, result
    else:
        result = mod.score_answer(SOURCES, lock, ref, a["answer"])
    need(
        result == read(root / s.path / "score.json")["result"]
        and not result.get("audit")
    )
    return a, files, result


def baseline(name, b):
    rows = {}
    for folder, r in historical(name):
        if r["benchmark"] != b:
            continue
        cid = str(int(r["id"].split("-")[-1])) if b == "apex" else r["id"]
        need(cid not in rows)
        rows[cid] = folder, r
    return rows


def compare(b):
    mod, lock, backend = adapter(b)
    if b == "automation":
        mod.load(SOURCES, lock)
    rows = {s: m for s, m in ledger.manifest(root, BASE).items() if s.dataset == b}
    sources = (
        ["task8"]
        + (["official"] if backend == "dind" else [])
        + (["first"] if b == "automation" else [])
    )
    before = {name: baseline(name, b) for name in sources}
    need(
        rows
        and all(
            set(d) == {s.case for s in rows} and len(d) == len(rows)
            for d in before.values()
        )
    )
    totals = collections.defaultdict(collections.Counter)
    examples = {}
    pairs = []
    for s, m in rows.items():
        if not (root / s.path / "score.json").exists():
            continue
        proof = read(root / s.path / "answer.json")["artifacts"]
        a, files, result = replay(s, m, proof, mod, lock)
        identity = dict(sample=vars(s), **proof["identity"])
        row = dict(**identity, result=result, previous={})
        examples.setdefault("current/" + result["label"], identity)
        totals["labels"][result["label"]] += 1
        for name, d in before.items():
            folder, r = d[s.case]
            old = pinned(
                P / folder.name / "answers" / (r["id"] + ".json"), r["sha256"]
            )["archive"]
            prior = {
                "run": r["run_id"],
                "session": r["session_id"],
                "task": r["task_id"],
                "case": r["id"],
                "sample": r["sample"],
            }
            examples.setdefault(name + "/" + r["reason"], prior)
            same = (
                (
                    sha(__import__("base64").b64decode(old["artifact"]))
                    == sha(
                        files["model.patch" if b == "deepswe" else "world_state.json"]
                    )
                )
                if b in ("deepswe", "automation")
                else old["answer"] == a["answer"]
            )
            row["previous"][name] = dict(**prior, label=r["reason"], same_artifact=same)
            for metric in getattr(mod, "metrics", {"score": ()}):
                x, y = r[metric], result[metric]
                col = name + "/" + metric
                totals[col].update(
                    {
                        "old": x,
                        "current": y,
                        "delta": y - x,
                        "same_artifact": int(same),
                        "changed_same_artifact": int(same and x != y),
                    }
                )
                cell = f"{r['reason']}->{result['label']}" if b == "aa" else f"{x}->{y}"
                totals[col + "/transitions"][cell] += 1
                examples.setdefault(
                    col + "/" + cell, {"previous": prior, "current": identity}
                )
                row["previous"][name][metric] = x
        pairs.append(row)
    report = {
        "dataset": b,
        "planned": len(rows),
        "settled": len(pairs),
        "totals": totals,
        "examples": examples,
    }
    if len(pairs) == len(rows):
        freeze(D / "comparison" / (b + "-pairs.json"), pairs)
        freeze(D / "comparison" / (b + ".json"), report)
    return {k: v for k, v in report.items() if k != "examples"}


def distribution(values):
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return {"n": 0}
    return {
        "n": len(xs),
        "low": xs[0],
        "median": __import__("statistics").median(xs),
        "p95": xs[(95 * len(xs) - 1) // 100],
        "high": xs[-1],
    }


def judge_evidence():
    """Summarize attempts without exporting answer text, reasoning or HTTP bodies."""
    from benchmarks._llm_judge import verdict
    from core.prepare import PRIVATE
    from core.timing import seconds

    b = "hle_diamond"
    private = PRIVATE / "experiments" / root.name / b
    cfg = read(root / "schedule.json")["judge"]
    pilot = [
        read(p) for p in (root / b).glob("*/*/judge-stream-*.json") if read(p)["pilot"]
    ]
    need(len(pilot) == 3)
    start = min(seconds(p["started"]) for p in pilot)
    attempts = []
    answer = []
    for p in (root / b).glob("*/*/answer.json"):
        proof = read(p)["artifacts"]
        usage = proof["usage"]
        if usage.get("calls") == 1:
            answer.append(usage.get("firstByteMs"))
        folder = private / p.parent.parent.name / p.parent.name / "judge"
        for k in sorted(folder.glob("*.request")):
            q = k.with_suffix(".json")
            r = read(q) if q.exists() else {}
            timing = r.get("timing", {})
            sent = (
                read(k.with_suffix(".transport"))
                if k.with_suffix(".transport").exists()
                else {}
            )
            t = seconds(sent["started"]) if sent else k.stat().st_mtime
            end = q.stat().st_mtime if q.exists() else None
            if r.get("incident"):
                event = read(root / "incidents" / r["incident"])
                need(
                    event["error"] == "TimeoutError"
                    and root / event["target"] == p.parent
                )
                end = seconds(event["at"])
            status = str(r.get("http", r.get("transport", "pending")))
            if "content" in r:
                need(r["model"] == cfg["model"])
                try:
                    verdict(b, r["content"])
                    status = "valid"
                except (ValueError, TypeError, KeyError, AttributeError):
                    status = "invalid_" + r["finish"]
            attempts.append(
                {
                    "key": k.read_text(),
                    "start": t,
                    "attempt": int(k.stem) + 1,
                    "stream": sent.get("stream", False),
                    "status": status,
                    "seconds": timing.get(
                        "elapsed_s", round(end - t, 3) if end else None
                    ),
                    "output": (r.get("usage") or {}).get("completion_tokens"),
                    "prompt": (r.get("usage") or {}).get("prompt_tokens"),
                    "connected": timing.get("connected_s"),
                    "sent": timing.get("sent_s"),
                    "upstream_ms": timing.get("x-envoy-upstream-service-time"),
                    "processing_ms": timing.get("openai-processing-ms"),
                    "headers": timing.get("headers_s"),
                    "first_event": timing.get("first_event_s"),
                    "first_content": timing.get("first_content_s"),
                    "max_gap": timing.get("max_gap_s"),
                }
            )

    def summary(rows):
        return {
            k: {
                metric: distribution(r[metric] for r in rows if r["status"] == k)
                for metric in (
                    "seconds",
                    "output",
                    "prompt",
                    "connected",
                    "sent",
                    "upstream_ms",
                    "processing_ms",
                    "headers",
                    "first_event",
                    "first_content",
                    "max_gap",
                )
            }
            for k in sorted({r["status"] for r in rows})
        }

    keys = {p["logical_sha256"] for p in pilot}
    paired = [a for a in attempts if a["key"] in keys and a["attempt"] <= 2]
    nearby = [
        a
        for a in attempts
        if not a["stream"] and a["attempt"] == 2 and abs(a["start"] - start) <= 300
    ]
    completed = [a for a in attempts if not a["stream"] and a["output"] is not None]
    # The last snapshot before each send measures our reservations, not provider load.
    import bisect

    snapshots = [
        (seconds(e["snapshot"]["at"]), e["snapshot"]["reserved"].get("answer", 0))
        for line in (root / "events.jsonl").read_text().splitlines()
        if (e := json.loads(line))["kind"] == "snapshot"
    ]
    phases = collections.defaultdict(list)
    for a in attempts:
        if a["sent"] is None:
            continue
        t, slots = snapshots[
            bisect.bisect_right(snapshots, (a["start"], float("inf"))) - 1
        ]
        group = (
            "missing"
            if a["start"] - t > 120
            else "full"
            if slots >= 127
            else "draining"
            if slots
            else "released"
        )
        phases[group].append(a)
    return {
        "measured_by_answer_reservations": {k: summary(v) for k, v in phases.items()},
        "fast_nonstream": summary([a for a in completed if a["seconds"] < 30]),
        "slow_nonstream": summary([a for a in completed if a["seconds"] > 420]),
        "pilot_and_first": sorted(paired, key=lambda a: (a["key"], a["attempt"])),
        "nonstream_second_within_300s": sorted(nearby, key=lambda a: a["start"]),
        "prior": summary([a for a in attempts if a["start"] < start]),
        "nonstream": summary([a for a in attempts if not a["stream"]]),
        "streaming": summary([a for a in attempts if a["stream"]]),
        "single_call_answer_first_byte_ms": distribution(answer),
    }


def scheduling():
    """Use the controller's sampling convention, separating dispatch, drain and scoring."""
    import statistics
    from itertools import pairwise

    from core.timing import seconds

    events = [
        json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()
    ]
    rows = [e["snapshot"] for e in events if e["kind"] == "snapshot"]
    reserves = [e for e in events if e["kind"] == "reserve" and e["lane"] == "answer"]
    stale = 3 * statistics.median(
        seconds(b["at"]) - seconds(a["at"]) for a, b in pairwise(rows)
    )
    first = next(i for i, r in enumerate(rows) if r["reserved"].get("answer"))
    last = max(i for i, r in enumerate(rows) if r["reserved"].get("answer")) + 1
    drain = next(i for i, r in enumerate(rows) if not sum(r["waiting"].values()))
    need(last < len(rows) and rows[-1]["scored"] == 2309)

    def window(start, end):
        t = collections.Counter()
        gaps = []
        peak = collections.Counter()
        for i in range(start, end):
            a, b = rows[i : i + 2]
            dt = seconds(b["at"]) - seconds(a["at"])
            need(dt >= 0)
            if dt > stale:
                t["missing_s"] += dt
                gaps.append([a["at"], b["at"], round(dt, 2)])
                continue
            t["observed_s"] += dt
            x, y, z = a["limits"]
            busy = a["reserved"].get("answer", 0)
            held = a["reserved"].get("verify", 0)
            for k, n in dict(
                answer=busy,
                verify=held,
                combined=busy + held,
                answer_capacity=min(x, z),
                total_capacity=min(x + y, z),
                free=a["free"],
                backlog=sum(a["grading_backlog"].values()),
                **{"backlog_" + k: v for k, v in a["grading_backlog"].items()},
            ).items():
                t[k] += dt * n
                peak[k] = max(peak[k], n)
            t["idle_" + a["idle_reason"]] += dt * a["free"]
            if a["unobserved"]:
                t["queue_missing_s"] += dt
            else:
                t["queued"] += dt * a["states"].get("queued", 0)
            tr = a.get("trace")
            if tr is None or seconds(b["at"]) - seconds(tr["at"]) > 120:
                t["trace_missing_s"] += dt
            else:
                for k in ("pending", "visible", "missing"):
                    t["trace_" + k] += dt * tr[k]
        return {
            "start": rows[start]["at"],
            "end": rows[end]["at"],
            "peak": peak,
            "slot_seconds": {k: round(v, 3) for k, v in t.items()},
            "gaps": gaps,
        }

    metrics = collections.defaultdict(lambda: collections.defaultdict(list))
    for p in root.glob("*/*/*/answer.json"):
        a = read(p)
        proof = a["artifacts"]
        m = metrics[a["sample"]["dataset"]]
        for k, v in (proof["timing"] | proof["usage"]).items():
            m[k].append(v)
        m["archive_to_score_s"].append(
            round(
                (
                    p.parent
                    / (
                        "original-score.json"
                        if (p.parent / "original-score.json").exists()
                        else "score.json"
                    )
                )
                .stat()
                .st_mtime
                - p.stat().st_mtime,
                3,
            )
        )
        m["tool_errors"].append(proof["tool_stats"].get("errors", 0))
        m["tool_calls"].append(proof["tool_stats"].get("calls", 0))
        m["platform_" + proof["platform"]].append(1)
        m["stop_" + str(proof["stop"])].append(1)
    overlap = {}
    for r in rows[first:]:
        present = sorted(k for k, v in r["reserved_by_dataset"].items() if v)
        for i, k in enumerate(present):
            for j in present[i + 1 :]:
                if r["reserved_by_dataset"][k] > 1 and r["reserved_by_dataset"][j] > 1:
                    overlap.setdefault(
                        k + "/" + j,
                        {
                            key: r[key]
                            for key in (
                                "at",
                                "reserved",
                                "reserved_by_dataset",
                                "waiting",
                            )
                        },
                    )
    return {
        "stale_s": stale,
        "first_reserve": reserves[0],
        "last_reserve": reserves[-1],
        "dispatch": window(first, drain),
        "drain": window(drain, last),
        "answer": window(first, last),
        "scoring_tail": window(last, len(rows) - 1),
        "overall": window(first, len(rows) - 1),
        "overlap_including_verify": overlap,
        "datasets": {
            b: {k: distribution(v) for k, v in m.items()} for b, m in metrics.items()
        },
    }


def automation_feedback():
    """Use exactly the Task-10 trace classifier on this run's pinned sessions."""
    import ast
    import shlex

    from backends.analysis_host import ssh
    from core.files import encoded

    src = D.parent / "task-10-dind/automation_audit.py"
    remote = next(
        ast.literal_eval(n.value)
        for n in ast.parse(src.read_text()).body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "remote"
    )
    cfg = read(root / "config.json")
    base = f"/mnt/agenticfs/eval-pre/{cfg['tenant']}/{cfg['owner']}/sessions"
    jobs = []
    cohorts = collections.defaultdict(collections.Counter)
    pairs = read(D / "comparison/automation-pairs.json")
    need(len(pairs) == 600)
    for row in pairs:
        s = ledger.Sample(**row["sample"])
        proof = read(root / s.path / "answer.json")["artifacts"]
        a, _ = original(root, s, proof, "answer")
        receipt = a["receipt"]
        sid = proof["identity"]["session"]
        jobs.append(
            {
                "path": f"{base}/{sid}",
                "internal": receipt["session_id"],
                "world": receipt["world_state_sha256"],
            }
        )
        group = (
            "budget"
            if receipt["budget_exhausted"]
            else "step_limit"
            if receipt["step_limit_reached"]
            else "other"
        )
        cohorts[group].update(
            {
                "n": 1,
                "current": row["result"]["score"],
                "task10": row["previous"]["official"]["score"],
            }
        )
    calls = collections.Counter()
    cases = collections.Counter()
    for i in range(0, len(jobs), 30):
        batch = jobs[i : i + 30]
        lines = ssh("python3 -c " + shlex.quote(remote), encoded(batch)).splitlines()
        need(len(lines) == len(batch))
        for line in lines:
            counts = json.loads(line)["counts"]
            calls.update(counts)
            cases.update(k for k, v in counts.items() if v)
    return {
        "extractor_sha256": sha(remote.encode()),
        "cohorts": cohorts,
        "calls": calls,
        "cases": cases,
    }


def protocol_deltas():
    """Compare actual first request fingerprints and disjoint outcome groups."""
    from core.prepare import PRIVATE

    out = {}
    caps = {sha(str(n).encode()): n for n in (131072, 262144)}
    for b in read(root / "schedule.json")["order"]:
        old = baseline("task8", b)
        counts = collections.Counter()
        groups = collections.defaultdict(collections.Counter)
        failed = collections.Counter()
        for p in (root / b).glob("*/*/score.json"):
            record = read(p.parent / "answer.json")
            s = ledger.Sample(**record["sample"])
            a, _ = original(root, s, record["artifacts"], "answer")
            f, r = old[s.case]
            prior = pinned(P / f.name / "answers" / (r["id"] + ".json"), r["sha256"])[
                "archive"
            ].get("request", {})
            new = next(v["params"] for k, v in a["wire"] if k == "abra.request")
            field = "max_completion_tokens"
            x, y = caps[prior[field]] if prior else "missing", caps[new[field]]
            diff = sorted(
                k for k in prior.keys() | new.keys() if prior.get(k) != new.get(k)
            )
            counts[
                f"{x}->{y} " + (",".join(diff) or "same" if prior else "unknown")
            ] += 1
            score = read(p)["result"]
            if score["label"] == "judge_failed":
                folder = PRIVATE / "experiments" / root.name / s.path / "judge"
                attempts = [
                    read(k.with_suffix(".json"))
                    for k in sorted(folder.glob("*.request"), key=lambda k: int(k.stem))
                ]
                failed[
                    "/".join(
                        str(v.get("finish", v.get("http", v.get("transport"))))
                        for v in attempts
                    )
                ] += 1
            group = (
                score["label"]
                if score["label"] in ("length", "judge_failed")
                else "budget"
                if a["receipt"].get("budget_exhausted")
                else "other"
            )
            groups[group].update(
                {
                    "n": 1,
                    "old": r["score"],
                    "current": score["score"],
                    "old_over_new_cap": int(r["output_tokens"] > y),
                }
            )
        out[b] = {"first_request": counts, "outcomes": groups, "judge_failed": failed}
    return out


def publish_revisions():
    """Recheck all verdicts before promoting any revision. Keep the first release intact."""
    from backends.abra import now

    b = "hle_diamond"
    mod, lock, _ = adapter(b)
    history = D / "comparison" / "before-transport-recovery"
    with ledger.locked(root):
        need(read(root / "retirement.json")["readback"])
        changes = []
        for s, m in ledger.manifest(root, BASE).items():
            if s.dataset != b:
                continue
            folder = root / s.path
            answer = folder / "answer.json"
            old = folder / "score-before-transport-recovery.json"
            score = folder / "score.json"
            current = read(score)
            need(
                current["sample"] == vars(s)
                and current["answer_sha256"] == sha(answer.read_bytes())
            )
            _, _, result = replay(
                s, m, read(answer)["artifacts"], mod, lock, publishing=True
            )
            if not old.exists():
                continue
            revision = folder / "judge-revision.json"
            revised = dict(read(old), result=result)
            need(current in (read(old), revised))
            changes.append(
                (
                    score,
                    revised,
                    {
                        "sample": vars(s),
                        "revision_sha256": sha(revision.read_bytes()),
                        "result": result,
                    },
                )
            )
        need(len(changes) == 16)
        published = root / "score-revisions.json"
        if published.exists():
            need(read(published)["changes"] == [c for _, _, c in changes])
            need(all(read(p) == value for p, value, _ in changes))
            return {"revised": len(changes)}
        for p in [
            root / "report.json",
            *(
                D / "comparison" / name
                for name in (
                    "hle_diamond.json",
                    "hle_diamond-pairs.json",
                    "judge.json",
                    "protocol.json",
                    "checks.json",
                )
            ),
        ]:
            backup = history / p.name
            if not backup.exists():
                write(backup, p.read_bytes())
        for score, revised, _ in changes:
            original_score = score.with_name("original-score.json")
            if not original_score.exists():
                need(
                    read(score)
                    == read(score.with_name("score-before-transport-recovery.json"))
                )
                os.link(score, original_score)
            if read(score) != revised:
                write(score, encoded(revised), replace=True)
        for name in (
            "hle_diamond.json",
            "hle_diamond-pairs.json",
            "judge.json",
            "protocol.json",
        ):
            p = D / "comparison" / name
            if p.exists() and p.read_bytes() == (history / name).read_bytes():
                p.unlink()
        receipt = root / "score-revisions.json"
        if not receipt.exists():
            freeze(
                receipt,
                {
                    "at": now(),
                    "reason": "Exclude confirmed transport failures from the three judge responses",
                    "changes": [c for _, _, c in changes],
                },
            )
        return {"revised": len(changes)}


def primary():
    """Join published Task-9 DeepSeek budget scores and official Task-10 tool scores."""
    nine = D.parent / "task-9-kimi-k31-pro"
    trunc = read(nine / "truncation.json")
    final = read(nine / "final-comparison.json")
    need(trunc["limit"] == final["limit"] == 131072)
    limited = trunc["models"]["deepseek"]["cases"]
    used = set()
    summary = {}
    pairs = []
    for column, ref in final["columns"].items():
        b = column.removesuffix("_exact")
        field = "exact" if column.endswith("_exact") else "score"
        tools = b in ("office", "deepswe", "automation")
        historic = baseline("task8", b) if not tools and b != "aa" else {}
        counts = collections.Counter()
        groups = collections.defaultdict(collections.Counter)
        examples = {}
        source = (
            "task10" if tools else "task8_revised" if b == "aa" else "task9_deepseek"
        )
        for row in read(D / "comparison" / (b + "-pairs.json")):
            prior = row["previous"]["official" if tools else "task8"]
            x = prior[field]
            label = prior["label"]
            if historic:
                cid = prior["case"]
                _, old = historic[row["sample"]["case"]]
                historical = limited[cid]
                need(
                    (historical["archive"], historical["run"], historical["original"])
                    == (old["sha256"], prior["run"], x)
                )
                used.add(cid)
                x = historical["simulated"]
                if historical["over"]:
                    label = "simulated_length"
            y = row["result"][field]
            end = row["result"]["label"]
            key = f"{label}->{end}" if b == "aa" else f"{x}->{y}"
            counts.update({"n": 1, "old": x, "current": y, key: 1})
            group = end if end in ("length", "judge_failed") else "other"
            if tools:
                s = ledger.Sample(**row["sample"])
                a, _ = original(
                    root, s, read(root / s.path / "answer.json")["artifacts"], "answer"
                )
                group = "budget" if a["receipt"].get("budget_exhausted") else "other"
            groups[group].update({"n": 1, "old": x, "current": y})
            pair = {
                "column": column,
                "sample": row["sample"],
                "baseline": source,
                "previous": {
                    k: prior[k] for k in ("case", "sample", "run", "session", "task")
                }
                | {"value": x, "label": label},
                "current": {k: row[k] for k in ("run", "session", "task")}
                | {"value": y, "label": end},
            }
            pairs.append(pair)
            examples.setdefault(key, pair)
        need(counts["n"] == ref["n"])
        if not tools:
            need(counts["old"] == ref["scores"]["deepseek"]["points"])
        summary[column] = {
            "baseline": source,
            "counts": counts,
            "groups": groups,
            "examples": examples,
        }
    need(used == limited.keys())
    need(
        len(pairs) == 2442
        and len({(r["column"], r["sample"]["case"]) for r in pairs}) == 2442
    )
    need(len({(r["sample"]["dataset"], r["sample"]["case"]) for r in pairs}) == 2309)
    freeze(D / "comparison/primary-pairs.json", pairs)
    return {
        "limit": 131072,
        "task9_sha256": {
            p: sha((nine / p).read_bytes())
            for p in ("truncation.json", "final-comparison.json")
        },
        "columns": summary,
    }


def diagnostics_report():
    """Translate historical formats only. Use the production report reducer on both sides."""
    from core import diagnostics as diag

    evidence = D / "timeouts"
    comparison = D / "comparison"
    frozen = D.parents[1] / ".task11-runtime-new"
    samples = ledger.manifest(root, frozen)
    metrics = {
        s.dataset: getattr(adapter(s.dataset)[0], "metrics", {"score": (0, 1)})
        for s in samples
    }
    report = read(root / "report.json")
    summary = ledger.summary(root, frozen, metrics)
    for b, g in summary["groups"].items():
        need(all(report["groups"][b][k] == v for k, v in g.items()))

    def waits(sid, receipt):
        f = evidence / "traces" / (sid + ".json")
        if not f.exists():
            return None
        t = read(f)
        need(
            t["begin"] == receipt["started_ms"]
            and t["end"] == receipt["answer_finished_ms"]
        )
        return [
            [
                q["start"],
                max(0, min(t["end"], q.get("header", q["end"])) - q["start"]),
                "header" not in q,
            ]
            for q in t["requests"]
        ]

    current = diag.collect(root, samples, metrics, waits)
    reference = collections.defaultdict(dict)
    for pair in read(comparison / "primary-pairs.json"):
        k = "exact" if pair["column"].endswith("_exact") else "score"
        reference[ledger.Sample(**pair["sample"])][k] = pair["previous"]
    tools = {"office", "automation", "deepswe"}
    sources = {b: baseline("official" if b in tools else "task8", b) for b in metrics}
    replayed = {
        r["id"]
        for f in (D.parent / "task-10-dind/task10-regression/runs").glob(
            "*/replay-evidence.json"
        )
        if (r := read(f)).get("infra_confirmed")
    }
    previous = []
    for s in samples:
        b = s.dataset
        folder, r = sources[b][s.case]
        ref = reference[s]
        p = ref["score"]
        need(p["session"] == r["session_id"])
        a = pinned(P / folder.name / "answers" / (r["id"] + ".json"), r["sha256"])[
            "archive"
        ]
        receipt = a.get("receipt", {})
        result = dict(label=p["label"], **{k: v["value"] for k, v in ref.items()})
        if b in tools:
            stats = read(evidence / "platform" / (p["run"] + ".json"))[p["session"]]
            usage = stats["model"] or {}
            run = stats["runMs"]
        else:
            f = folder / "runs" / p["run"] / "usage.json"
            u = read(f).get(r["id"], {}) if f.exists() else {}
            usage = {"durationMs": u.get("model_ms"), "errors": u.get("errors")}
            run = u.get("run_ms")
        row = diag.observation(
            s, result, metrics[b], receipt, usage, run, waits(p["session"], receipt)
        )
        row["flags"]["length"] = p["label"] == "simulated_length" or bool(
            a.get("length")
        )
        if b == "deepswe":
            row["flags"].update(
                verification_environment=r["id"] in replayed, missing_test_log=None
            )
        previous.append(row)
    data = diag.summarize(current, previous)
    need(all(g["matched"] == g["planned"] for g in data.values()))
    for name, rows in (("report-samples", current), ("baseline-samples", previous)):
        freeze(comparison / (name + ".json"), rows)
    return dict(
        report,
        diagnostics=data,
        samples_sha256=sha(encoded(current)),
        baseline_sha256=sha(encoded(previous)),
        primary_sha256=sha((comparison / "primary-pairs.json").read_bytes()),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            name = sys.argv[1]
            analyses = {
                "judge": judge_evidence,
                "scheduling": scheduling,
                "feedback": automation_feedback,
                "protocol": protocol_deltas,
                "primary": primary,
                "diagnostics": diagnostics_report,
            }
            if name == "publish-revisions":
                result = publish_revisions()
            elif name in analyses:
                need(name == "feedback" or (root / "retirement.json").exists())
                result = analyses[name]()
                freeze(D / "comparison" / (name + ".json"), result)
            else:
                result = compare(name)
        print(json.dumps(result))
    except Exception as e:  # noqa: BLE001 - redact private input at the CLI boundary
        sys.exit(failure(e))
