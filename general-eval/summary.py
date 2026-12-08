"""Summarize only the current experiment. Keep ungraded samples in the denominator."""

from collections import Counter
import hashlib, json
import attempts


def read(p):
    return json.loads(p.read_bytes())


def summary(out, private, rows):
    receipts = {}
    skipped = attempts.excluded(out)
    for path in out.glob("runs/*/receipt.json"):
        rec = read(path)
        if rec.get("kind") == "verify":
            continue
        for cid in rec["ids"]:
            if cid in skipped.get(rec["run_id"], set()):
                continue
            if cid in receipts or cid not in rows:
                raise ValueError("duplicate or unknown sample")
            receipts[cid] = rec["run_id"]
    revision = out / "score-revisions.json"
    revisions = read(revision) if revision.exists() else {}
    if not revisions.keys() <= receipts.keys():
        raise ValueError("unknown revised sample")
    groups = {}
    for cid, meta in rows.items():
        b = meta["benchmark"]
        g = groups.setdefault(
            b,
            dict(
                n=0,
                submitted=0,
                scored=0,
                points=0,
                reasons=Counter(),
                input_tokens=0,
                output_tokens=0,
            ),
        )
        g["n"] += 1
        g["submitted"] += cid in receipts
        path = out / "scores" / (cid + ".json")
        if cid in revisions:
            change = revisions[cid]
            path = (out / change["path"]).resolve()
            if (
                not path.is_relative_to(out.resolve())
                or hashlib.sha256(path.read_bytes()).hexdigest() != change["sha256"]
            ):
                raise ValueError("revised score mismatch")
        if not path.exists():
            continue
        r = read(path)
        raw = private / "answers" / (cid + ".json")
        if (
            r["run_id"] != receipts[cid]
            or r["id"] != cid
            or r["sample"] != 1
            or r["benchmark"] != b
            or any(r.get(k) != v for k, v in read(raw)["identity"].items())
            or hashlib.sha256(raw.read_bytes()).hexdigest() != r["sha256"]
        ):
            raise ValueError("invalid score evidence")
        g["scored"] += 1
        g["points"] += r["score"]
        if b == "office":
            g["exact"] = g.get("exact", 0) + r["exact"]
        for k in ("input_tokens", "output_tokens"):
            g[k] += r[k]
        g["reasons"][r["reason"]] += 1
    for b, g in groups.items():
        missing = g["n"] - g["scored"]
        g["missing"] = missing
        g["projected_ungraded_tokens"] = (
            round((g["input_tokens"] + g["output_tokens"]) * missing / g["scored"])
            if g["scored"]
            else None
        )
        g["known_contribution_pct"] = 100 * g["points"] / g["n"]
        g["score_pct"] = None if missing else 100 * g["points"] / g["n"]
        g["possible_pct"] = [
            100 * (g["points"] - (missing if b == "aa" else 0)) / g["n"],
            100 * (g["points"] + missing) / g["n"],
        ]
        if b == "office":
            g["exact_pct"] = None if missing else 100 * g["exact"] / g["n"]
    return dict(
        benchmarks=groups,
        timeline=timeline(out, len(rows)),
        usage_scope="scored answers",
        spent=None,
        estimated_total=None,
        sampled_and_scored=all(g["missing"] == 0 for g in groups.values()),
        revised=len(revisions),
        judge_failures=sum(g["reasons"]["judge_failed"] for g in groups.values()),
        audit_files=sum(p.stem not in revisions for p in out.glob("audit/*.json")),
        retirement=(out / "retirement.json").exists(),
        released=False,
    )


def timeline(out, target):
    import statistics

    import datetime

    path = out / "events.jsonl"
    if not path.exists():
        return None
    events = sorted(
        (json.loads(x) for x in path.read_bytes().splitlines() if x),
        key=lambda e: e["time"],
    )
    if not any(e["kind"] == "reserve" for e in events):
        return None
    start = next(i for i, e in enumerate(events) if e["kind"] == "reserve")
    events = events[start:]

    def ts(e):
        return datetime.datetime.fromisoformat(e["time"]).timestamp()

    snapshots = [e for e in events if e["kind"] == "snapshot"]
    intervals = [ts(b) - ts(a) for a, b in zip(snapshots, snapshots[1:])]
    if not intervals:
        return None
    gap = 3 * statistics.median(intervals)
    slots = read(out / "config.json")["slots"]
    seconds = Counter()
    current = None
    activity = None
    reserved = eligible = submitted = 0
    for i, e in enumerate(events[:-1]):
        if e["kind"] == "snapshot":
            current = e
            reserved = e["reserved"]
            eligible = e["eligible"]
        elif e["kind"] == "reserve":
            submitted += e["count"]
            reserved += e["count"]
            eligible = max(0, eligible - e["count"])
        elif e["kind"] == "activity":
            activity = e
        elif e["kind"] == "activity_unknown":
            activity = None
        end = ts(events[i + 1])
        dt = end - ts(e)
        if dt < 0:
            raise ValueError("clock order")
        if current is None or end - ts(current) > gap:
            seconds["missing_seconds"] += dt
            continue
        seconds["observed_interval"] += dt
        seconds["reserved_slot_seconds"] += dt * reserved
        free = max(0, slots - reserved)
        seconds["eligible_idle_slot_seconds"] += dt * min(free, eligible)
        other = current.get("blocked_by") or (
            "paused"
            if current.get("paused")
            else "tail"
            if submitted >= target
            else "pending_readiness"
        )
        seconds[other + "_idle_slot_seconds"] += dt * max(0, free - eligible)
        if "queued" in current:
            seconds["platform_queued_slot_seconds"] += dt * current["queued"]
        else:
            seconds["queue_unobserved_seconds"] += dt
        if activity and end - ts(activity) <= 120:
            seconds["trace_seconds"] += dt
            seconds["pending_response_slot_seconds"] += (
                dt * activity["pending_response"]
            )
            seconds["missing_trace_slot_seconds"] += dt * activity["missing_trace"]
        else:
            seconds["trace_unobserved_seconds"] += dt
    return dict(
        method="Last scheduler snapshot plus subsequent reservations. Mark stale after three median poll intervals. Trace observations expire after 120 s. An open request need not be computing.",
        stale_seconds=gap,
        totals=seconds,
        first=events[0]["time"],
        last=events[-1]["time"],
        reservation_fraction=seconds["reserved_slot_seconds"]
        / (slots * seconds["observed_interval"])
        if seconds["observed_interval"]
        else None,
        actual_model_busy_seconds=None,
        price=None,
        spent=None,
        estimated_remaining=None,
        estimated_total=None,
    )
