"""Check counts and reconcile capacity, scoring exceptions, export coverage and both freezes."""

import collections, gzip, itertools, json, os, statistics
from execute import D, G, T, ledger, archive, read, sha, encoded, freeze
from core.timing import seconds
from benchmarks._llm_judge import verdict
from verify_export import check


def main():
    r = D / "task12-formal"
    rows = ledger.manifest(r, G)
    (old,) = r.glob("recovery/*/transition.json")
    transition = read(old)
    a = read(old.parent / "manifest.json")
    b = read(r / "manifest.json")
    av = a.pop("versions")
    bv = b.pop("versions")
    check(
        a == b
        and {k for k in av.keys() | bv.keys() if av.get(k) != bv.get(k)}
        == {"core/trajectories.py"},
        "freeze",
    )
    check(
        transition["prior"] == read(r / "checks/paired-inputs.json")["new"]
        and transition["next"] == read(r / "manifest.sha256"),
        "migration",
    )
    cycles = list(map(json.loads, (r / "cycles.jsonl").open()))
    stale = 3 * statistics.median(
        seconds(y["at"]) - seconds(x["at"]) for x, y in itertools.pairwise(cycles)
    )
    t = collections.Counter()
    peak = collections.Counter()
    for x, y in itertools.pairwise(cycles):
        s = x["snapshot"]
        dt = seconds(y["at"]) - seconds(x["at"])
        if not sum(s["waiting"].values()) or dt > stale:
            continue
        free = s["free"]
        judge = min(free, x["judge"])
        t["judge"] += judge * dt
        t[s["idle_reason"]] += dt * (free - judge)
        t["joint"] += (s["reserved"].get("answer", 0) + x["judge"]) * dt
        t["capacity"] += 128 * dt
        for k, v in s["grading_backlog"].items():
            peak[k] = max(peak[k], v)
    transport = list(map(json.loads, (r / "archive-transport.jsonl").open()))
    source = read(r / "checks/export.json")
    base = archive.material(r, next(iter(rows))).parents[1]
    path = base / "exports" / source["file"]
    scores = set()
    missing = collections.Counter()
    interrupted = collections.Counter()
    with gzip.open(path, "rb") as f:
        for line in f:
            row = json.loads(line)
            s = ledger.Sample(**row["sample"])
            scores.add(row["score_sha256"])
            for session in row["trajectory"]["sessions"]:
                interrupted[s.dataset] += len(session.get("unexecuted_at_stop", []))
            if row["result"]["label"] == "judge_failed":
                folder = archive.material(r, s) / s.path.name / "judge"
                invalid = 0
                for p in folder.glob("*.json"):
                    reply = read(p)
                    if "content" not in reply:
                        continue
                    try:
                        verdict(s.dataset, reply["content"])
                    except (ValueError, KeyError, TypeError, AttributeError):
                        invalid += 1
                    else:
                        raise ValueError("valid verdict")
                check(invalid == 3, "verdict budget")
                missing[s.dataset] += 1
    stream = [h for p in r.glob("checks/stream/*.json") for h in read(p)["scores"]]
    check(
        len(stream) == len(scores) == 2309 and scores == set(stream), "stream coverage"
    )
    oldlabels = {
        k: read(T / "comparison" / (k + ".json"))["totals"]["labels"]
        for k in a["schedule"]["order"]
    }
    result = dict(
        idle_slot_seconds=dict(t),
        backlog_peaks=dict(peak),
        ssh_batches=len(transport),
        ssh_failed=sum(not x["ok"] for x in transport),
        ssh_sample_reads=sum(x["samples"] for x in transport),
        invalid_three=dict(missing),
        unexecuted=dict(interrupted),
        bytes=path.stat().st_size,
        stream_checked=len(stream),
        baseline_labels=oldlabels,
    )
    freeze(D / "g5/details.json", result)
    print({k: v for k, v in result.items() if k != "baseline_labels"})


if __name__ == "__main__":
    os.umask(0o077)
    main()
