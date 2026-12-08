"""Paired, fixed-denominator rollout measurements. Never substitute a later model sample."""

import collections, itertools, json, os, statistics, sys
from execute import D, T, read, freeze, sha, encoded, ledger
from core.timing import seconds
from core.diagnostics import distribution
from verify_export import check

FAST = {"arxivmath", "apex", "office", "automation"}
TOOLS = {"deepswe", "office", "automation"}


def records(p):
    with p.open() as f:
        for line in f:
            yield json.loads(line)


def runtime(root):
    events = root / "events.jsonl"
    cycles = root / "cycles.jsonl"
    new = cycles.exists()
    counts = collections.Counter()
    sizes = collections.defaultdict(list)
    for e in records(events):
        if e["kind"] == "reserve":
            sizes[e["lane"]].append(e["count"])
        elif e["kind"] == "finished":
            counts[e["stage"]] += 1
    failures = collections.Counter()
    for path in (root / "incidents").glob("*.json"):
        e = read(path)
        if e["stage"] == "archive":
            failures["all"] += 1
            if any(f == "analysis_host.py" for f, _ in e.get("locations", [])):
                failures["ssh"] += 1
    # Use the last logged snapshot too, after the final cycle (which has no sleep).
    frames = [e["snapshot"] for e in records(events) if e["kind"] == "snapshot"]
    extra = {}
    if new:
        samples = list(records(cycles))
        frames = [x["snapshot"] for x in samples] + [frames[-1]]
        if len(frames) > 1 and frames[-1]["at"] == frames[-2]["at"]:
            frames.pop()
        extra = dict(
            work_s=distribution(
                [x["cycle_seconds"] for x in samples if x["cycle_seconds"] is not None]
            ),
            joint_peak=max(
                x["judge"] + x["snapshot"]["reserved"].get("answer", 0) for x in samples
            ),
            fast_queue_peak=max(x["fast_backlog"] for x in samples),
        )
        check(extra["joint_peak"] <= 128, "joint")
    stale = 3 * statistics.median(
        seconds(b["at"]) - seconds(a["at"]) for a, b in itertools.pairwise(frames)
    )
    first = next(i for i, r in enumerate(frames) if r["reserved"].get("answer"))
    last = max(i for i, r in enumerate(frames) if r["reserved"].get("answer")) + 1
    drain = next(i for i, r in enumerate(frames) if not sum(r["waiting"].values()))
    check(last < len(frames) and frames[-1]["scored"] == 2309, "terminal")

    def window(stop):
        totals = collections.Counter()
        peaks = collections.Counter()
        for a, b in itertools.pairwise(frames[first : stop + 1]):
            dt = seconds(b["at"]) - seconds(a["at"])
            check(dt >= 0, "clock")
            if dt > stale:
                totals["missing_s"] += dt
                continue
            totals["observed_s"] += dt
            x, y, z = a["limits"]
            busy = a["reserved"].get("answer", 0)
            held = a["reserved"].get("verify", 0)
            for k, n in dict(
                answer=busy,
                verify=held,
                capacity=min(x, z),
                free=a["free"],
                backlog=sum(a["grading_backlog"].values()),
                fast=sum(a["grading_backlog"].get(k, 0) for k in FAST),
            ).items():
                totals[k] += dt * n
                peaks[k] = max(peaks[k], n)
            totals["idle_" + a["idle_reason"]] += a["free"] * dt
            if a["unobserved"]:
                totals["queue_missing_s"] += dt
            else:
                totals["queued"] += dt * a["states"].get("queued", 0)
            trace = a.get("trace")
            if trace is None or seconds(b["at"]) - seconds(trace["at"]) > 120:
                totals["trace_missing_s"] += dt
            else:
                for k in ("visible", "missing", "pending"):
                    totals["trace_" + k] += dt * trace.get(k, 0)
        return dict(
            start=frames[first]["at"],
            end=frames[stop]["at"],
            fraction=totals["answer"] / totals["capacity"],
            slot_seconds=dict(totals),
            peaks=dict(peaks),
        )

    return dict(
        dispatch=window(drain),
        answer=window(last),
        runs={
            k: dict(n=len(v), one=v.count(1), samples=sum(v)) for k, v in sizes.items()
        },
        archive_completed=counts["archive"],
        archive_failures=dict(failures),
        **extra,
    )


def samples(path):
    a = read(path)
    out = {ledger.Sample(**x["sample"]): x for x in a}
    check(len(out) == len(a) == 2309, "coverage")
    return out


def quality(rows):
    result = {}
    for name in sorted({s.dataset for s in rows} | {"tools", "all"}):
        values = [
            v
            for s, v in rows.items()
            if name == "all"
            or s.dataset == name
            or name == "tools"
            and s.dataset in TOOLS
        ]
        durations = [t for v in values for t in v["seconds"].get("request_wait", [])]
        missing = [t for v in values for t in v["seconds"].get("interrupted_wait", [])]
        result[name] = dict(
            n=len(values),
            score=sum(v["scores"]["score"] for v in values),
            headers=len(durations) - len(missing),
            long_headers=sum(t >= 60 for t in durations)
            - sum(t >= 60 for t in missing),
            missing_headers=len(missing),
            long_lower_bounds=sum(t >= 60 for t in missing),
            flags={
                k: dict(
                    yes=sum(v["flags"].get(k) is True for v in values),
                    observed=sum(v["flags"].get(k) is not None for v in values),
                )
                for k in (
                    "long_wait",
                    "budget_exhausted",
                    "length",
                    "judge_transport",
                    "grading_incident",
                )
            },
        )
    return result


def main():
    oldroot = T / "task11-formal"
    root = D / "task12-formal"
    old = samples(T / "comparison/report-samples.json")
    baseline = dict(runtime=runtime(oldroot), quality=quality(old))
    check(baseline["quality"]["tools"]["score"] == 485, "baseline")
    freeze(D / "g5/baseline.json", baseline)
    if sys.argv[1:] == ["baseline"]:
        return
    new = samples(root / "report-samples.json")
    check(new.keys() == old.keys(), "paired")
    pairs = collections.defaultdict(collections.Counter)
    spots = {}
    for s, v in new.items():
        r = read(root / s.path / "score.json")["result"]
        a = read(root / s.path / "answer.json")
        check(all(r[k] == n for k, n in v["scores"].items()), "score")
        delta = r["score"] - old[s]["scores"]["score"]
        pairs[s.dataset]["up" if delta > 0 else "down" if delta < 0 else "same"] += 1
        key = s.dataset + "/" + r["label"]
        if key not in spots:
            from core.trajectories import scored

            entry = scored(root, s)
            check(entry["identity"] == a["identity"] and entry["result"] == r, "spot")
            spots[key] = dict(
                sample=vars(s),
                identity=a["identity"],
                scores=v["scores"],
                baseline=old[s]["scores"],
                termination=a["termination"],
                score_sha256=entry["score_sha256"],
            )
    freeze(D / "g5/spots.json", spots)
    freeze(
        D / "g5/current.json",
        dict(runtime=runtime(root), quality=quality(new), paired=dict(pairs)),
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
