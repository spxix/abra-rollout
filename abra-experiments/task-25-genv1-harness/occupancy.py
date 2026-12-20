"""Integrate the observed controller snapshots. Missing sampling time has its own denominator."""

import itertools
import json
import os
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import UTC, datetime

from fleet import END, LABELS, cohort
from history import HERE, freeze, read, sha


def when(v):
    return datetime.fromisoformat(v).timestamp()


def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds")


def gather():
    start, end = {}, {}
    ticks = set()
    series = {}
    approved = {}
    provenance = {}
    partials = []
    for label in LABELS:
        b, c = cohort(label)
        if not (b / "events.jsonl").exists():
            continue
        series[label] = []
        closed = read(c / "readback.json") if (c / "readback.json").exists() else {}
        partial = closed.get("unsubmitted", 0) and not label.startswith("dsh-")
        if partial:
            partials.append(closed)
        for p in (b / "events.jsonl", c / "minutes.jsonl"):
            d = {}
            raw = p.read_bytes()
            provenance[str(p.relative_to(HERE))] = sha(raw)
            for line in raw.splitlines():
                x = json.loads(line)
                if p.name == "events.jsonl":
                    if x["kind"] != "snapshot":
                        continue
                    x = x["snapshot"]
                    finished = (
                        x["scored"] + x["quarantined"]
                        == (1 if label.startswith("dsh") else x["planned"])
                        and not x["reserved_runs"]
                    )
                    if partial and when(x["at"]) >= END:
                        finished = (
                            x["scored"] + x["quarantined"] == closed["submitted"]
                            and sum(x["waiting"].values()) == closed["unsubmitted"]
                            and not any(
                                x[k]
                                for k in (
                                    "reserved_runs",
                                    "holds",
                                    "unknown",
                                    "verify_backlog",
                                )
                            )
                        )
                    if finished and label not in end:
                        end[label] = when(x["at"])
                    x = {
                        k: x[k]
                        for k in (
                            "at",
                            "states_by_lane",
                            "reserved",
                            "waiting",
                            "dispatchable",
                            "quota_paused",
                            "holds",
                            "unknown",
                            "quarantined",
                            "unobserved",
                            "scored",
                        )
                    }
                else:
                    x = dict(
                        at=x["at"],
                        **{
                            k: x["metrics"].get("deepswe", {}).get(k)
                            for k in (
                                "active",
                                "visible",
                                "waiting",
                                "streaming",
                                "missing",
                            )
                        },
                    )
                d[when(x["at"])] = x
            series[label].append((sorted(d), d))
            ticks.update(d)
        start[label] = series[label][0][0][0]
        approve = c / ("expanded.json" if label == "swap" else "active.json")
        if approve.exists():
            approved[label] = when(read(approve)["at"])

    def current(key, ix, t, expiry):
        times, store = series[key][ix]
        i = bisect_right(times, t) - 1
        return store[times[i]] if i >= 0 and t - times[i] <= expiry else None

    a = min(start.values())
    z = (
        max(end.values())
        if set(end) == set(LABELS)
        else max(max(s[0][0]) for s in series.values())
    )
    epochs = sorted(
        t for t in (ticks | set(approved.values()) | {a, z, END}) if a <= t <= z
    )
    idle = Counter()
    area = Counter()
    peak = Counter()
    joint = defaultdict(float)
    curve = {}
    missing = 0
    duration = z - a
    for t, nxt in itertools.pairwise(epochs):
        elapsed = nxt - t
        ongoing = {
            k: current(k, 0, t, 180) for k in start if start[k] <= t < end.get(k, z)
        }
        if any(x is None for x in ongoing.values()):
            missing += elapsed
            continue
        lanes = {k: x["reserved"].get("answer", 0) for k, x in ongoing.items()}
        a_count = sum(lanes.values())
        v_count = sum(q["reserved"].get("verify", 0) for q in ongoing.values())
        metrics = {k: current(k, 1, t, 150) for k in lanes if lanes[k]}
        full = all(m and m["visible"] is not None for m in metrics.values())
        q_count = sum(
            q["states_by_lane"].get("answer", {}).get("queued", 0)
            for q in ongoing.values()
        )
        disp = sum(q["dispatchable"] for q in ongoing.values())
        rec = {
            "answers": a_count,
            "verifiers": v_count,
            "queued": q_count,
            "dispatchable": disp,
            "unobserved": sum(q["unobserved"] for q in ongoing.values()),
        }
        if full:
            rec.update(
                trace=sum(x["visible"] for x in metrics.values()),
                observed_seconds=1,
                waiting=sum(x["waiting"] or 0 for x in metrics.values()),
                streaming=sum(x["streaming"] or 0 for x in metrics.values()),
            )
        # The snapshots do not land simultaneously. Record and inspect any apparent overage.
        free = max(0, 128 - a_count)
        backlog = sum(
            sum(v["waiting"].values())
            for k, v in ongoing.items()
            if approved.get(k, float("inf")) <= t
        )
        hold = any(
            v["quota_paused"] or v["unknown"] or v["holds"] for v in ongoing.values()
        )
        if hold and free:
            idle["hold"] += elapsed * free
        elif t >= END and (
            backlog or any(when(v["at"]) >= END and v["unsubmitted"] for v in partials)
        ):
            idle["deadline"] += elapsed * free
        else:
            refill = min(free, backlog)
            idle["refill"] += elapsed * refill
            ungated = any(
                not k.startswith("dsh-") and approved.get(k, float("inf")) > t
                for k in LABELS
            )
            idle["pilots" if ungated else "tail"] += elapsed * (free - refill)
        for k, val in rec.items():
            area[k] += elapsed * val
            peak[k] = max(peak[k], val)
        active = sorted(k for k, v in lanes.items() if v)
        for i, l in enumerate(active):
            for r in active[i + 1 :]:
                joint[l + "/" + r] += elapsed
        bucket = int((t - a) / 300)
        if bucket not in curve:
            curve[bucket] = dict(at=iso(t), **rec, lanes=lanes)
    valid = duration - missing
    duration_visible = area["observed_seconds"]
    receipts = [
        json.loads(line) for line in (HERE / "checks/shared/dispatch.jsonl").open()
    ]
    maxima = {
        k: max(v["charged"][k] for v in receipts)
        for k in ("slots", "verification_slots", "sandbox_slots")
    }
    assert (
        maxima["slots"] <= 128
        and maxima["verification_slots"] <= 8
        and maxima["sandbox_slots"] <= 136
    )
    return {
        "start": iso(a),
        "end": iso(z),
        "missing_s": round(missing, 1),
        "valid_s": round(valid, 1),
        "visible_s": round(duration_visible, 1),
        "charged_peak": maxima,
        "peak": dict(peak),
        "average": {
            k: round(
                v
                / (
                    duration_visible
                    if k in ("trace", "streaming", "waiting")
                    else valid
                ),
                3,
            )
            for k, v in area.items()
            if k != "observed_seconds"
        },
        "slot_hours": {k: round(v / 3600, 3) for k, v in idle.items()},
        "overlap_minutes": {k: round(v / 60, 2) for k, v in joint.items()},
        "admitted": {k: iso(v) for k, v in approved.items()},
        "completed": {k: iso(v) for k, v in end.items()},
        "observations": list(curve.values()),
        "source": provenance,
    }


def resources():
    """Account once for each build (including setup failures), answer and verifier."""
    from core.files import encoded

    from fleet import abra, allocation

    ids = set()
    totals = Counter()
    groups = {}
    builds = {}
    previous = HERE / "results/resources.json"
    existing = read(previous)["builds"] if previous.exists() else {}
    for root in [HERE / "t25-swap", *sorted(HERE.glob("*build*"))]:
        for p in root.glob("default/runs/*/receipt.json"):
            rec = read(p)
            rid = rec["run_id"]
            assert p.parent.name == rid and rid not in ids
            st = abra.cli("status", rid, "--json")
            assert st["runId"] == rid and st["cleanup"]["state"] == "completed"
            assert st["status"] in ("COMPLETED", "FAILED")
            if (root / "build.json").exists():
                assert (
                    st["status"] == "COMPLETED"
                    and read(root / "build.json")["run"] == rid
                )
            else:
                assert st["status"] == "FAILED"
            builds[rid] = dict(
                at=existing[rid]["at"] if rid in existing else abra.now(),
                commit=rec["commit"],
                status=st["status"],
                cleanup="completed",
            )
            ids.add(rid)
    for group in ("swap", "dsh", "terminal", "mini", "agy"):
        root = HERE / ("t25-" + group)
        rec = read(root / "resources.json")
        assert (
            rec["cloud_delete_calls"] == 0
            and allocation.totals(read(root / "allocation.json")) == allocation.ZERO
        )
        build = read(root / "build.json")["run"]
        assert builds[build]["status"] == "COMPLETED"
        counts = Counter()
        for label in LABELS:
            b, c = cohort(label)
            if b.parent != root:
                continue
            report = read(
                b / "retirement.json" if label == "swap" else c / "readback.json"
            )
            assert report["readback"] and not report["cloud_delete_calls"]
            local = []
            for p in b.glob("runs/*/receipt.json"):
                row = read(p)
                rid = row["run_id"]
                assert (
                    rid not in ids
                    and rid == p.parent.name
                    and row["kind"] in ("answer", "verify")
                )
                assert (p.parent / "settled.json").is_file()
                local.append(rid)
                ids.add(rid)
                counts[row["kind"]] += 1
            if label != "swap":
                if group == "dsh":
                    assert report["settled"] == sorted(local)
                else:
                    assert report["ids"] == sha(encoded(sorted(local)))
        totals.update(counts)
        assert rec["platform"]["terminal"] == sum(counts.values()) + 1
        groups[group] = dict(
            build=build,
            **counts,
            at=rec["platform"]["at"],
            templates_unchanged=rec["templates_unchanged"],
            live=rec["live"],
            cloud_delete_calls=rec["cloud_delete_calls"],
            inventory=sha((root / "resources.json").read_bytes()),
        )
    assert totals["answer"] == 754 and len(ids) == len(builds) + sum(totals.values())
    return dict(
        **totals,
        builds=builds,
        total=len(ids),
        identities=sha(encoded(sorted(ids))),
        groups=groups,
    )


if __name__ == "__main__":
    os.umask(0o077)
    r = gather()
    if "--seal" in sys.argv:
        assert set(r["completed"]) == set(LABELS)
        freeze(HERE / "results/occupancy.json", r)
    if "--resources" in sys.argv:
        freeze(HERE / "results/resources.json", resources())
    print(
        {
            k: r[k]
            for k in (
                "end",
                "missing_s",
                "valid_s",
                "visible_s",
                "average",
                "slot_hours",
                "charged_peak",
            )
        }
    )
