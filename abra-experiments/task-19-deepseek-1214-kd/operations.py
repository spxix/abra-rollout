"""Recompute actual intervals, coverage, waits and capacity from redacted evidence."""

import os, json, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from records import (
    MAIN,
    ROOT,
    CHECKS,
    CFG,
    read,
    freeze,
    require,
    sha,
    encoded,
    campaign,
    ledger,
    decisions,
)
from core import archive, controller, timing
from compare import distribution


def peak(spans):
    points = sorted(
        (t, d)
        for a, b in spans
        if a is not None and b is not None and a < b
        for t, d in ((a, 1), (b, -1))
    )
    top = n = 0
    for t, d in points:
        n += d
        top = max(top, n)
    require(n == 0)
    return dict(
        n=len(points) // 2,
        peak=top,
        start=points[0][0] if points else None,
        end=points[-1][0] if points else None,
    )


def data(s):
    proof = read(MAIN / s.path / "answer.json")["artifacts"]
    raw = (
        archive.packet(MAIN, s, "answer") / proof["identity"]["run"] / "archive.json"
    ).read_bytes()
    require(sha(raw) == proof["archive_sha256"])
    packet = json.loads(raw)
    r = packet["receipt"]
    begin = min((h["started_ms"] for h in packet["http_attempts"]), default=None)
    end = r.get("answer_finished_ms")
    waits = [v[1] for v in packet["waits_ms"] if not v[2]]
    return dict(
        sample=sha(encoded(vars(s))),
        dataset=s.dataset,
        start=begin,
        end=end,
        timeout=r.get("budget_exhausted"),
        stop=r["stop_reason"],
        waits=waits,
        attempts=Counter(str(h.get("status")) for h in packet["http_attempts"]),
        turns=len(waits),
        incomplete_waits=sum(v[2] for v in packet["waits_ms"]),
        wire_output=sum(
            v.get("completion_tokens") or 0
            for k, v in packet["wire"]
            if k == "abra.response"
        ),
    )


def analyze(group):
    latency = distribution([v for g in group for v in g["waits"]])
    return dict(
        n=len(group),
        active=peak([(g["start"], g["end"]) for g in group]),
        latency_ms=latency,
        unfinished=sum(g["incomplete_waits"] for g in group),
        cumulative_wait_ms=distribution([sum(g["waits"]) for g in group]),
        elapsed_ms=distribution(
            [g["end"] - g["start"] for g in group if g["start"] and g["end"]]
        ),
        http=sum((g["attempts"] for g in group), Counter()),
        timeouts=[
            dict(
                sample=g["sample"],
                turns=g["turns"],
                output=g["wire_output"],
                wait_ms=sum(g["waits"]),
                max_wait_ms=max(g["waits"], default=None),
            )
            for g in group
            if g["timeout"]
        ],
    )


def audit_results():
    """Verify judge identity, replay agreement, and ordered image and prompt hashes."""
    from records import JUDGE, EXPECTED
    from rejudge import PRIVATE

    rows = ledger.manifest(MAIN, campaign.BASE)
    effective = decisions.effective(MAIN, rows)
    require(len(effective) == 2679)
    v = read(ROOT / "judge-slots/identity.json")
    require(
        v == JUDGE
        and v["service"] == "ds_flash_1214_kd"
        and v["model"] == "deepseek-v4.1-flash-1214"
        and v["shared_workers"] == 8
    )

    def audit(folder):
        calls = [read(p) for p in folder.glob("*.http")]
        resp = [read(p) for p in folder.glob("*.json")]
        require(all(x["service"] == JUDGE["service"] for x in calls))
        require(all(x.get("model") in (None, JUDGE["model"]) for x in resp))
        return (
            Counter(str(x.get("status")) for x in calls),
            Counter(str(x.get("finish", x.get("transport", "unknown"))) for x in resp),
            Counter(x["model"] for x in resp if x.get("model")),
        )

    def collect(folders):
        with ThreadPoolExecutor(6) as pool:
            counters = list(pool.map(audit, folders))
        return dict(
            rows=len(counters),
            **{
                k: sum(v, Counter())
                for k, v in zip(("http", "finish", "model"), zip(*counters))
            },
        )

    out = {}
    for lane in EXPECTED:
        folders = list((PRIVATE / lane).glob("*/calls"))
        require(len(folders) == sum(EXPECTED[lane].values()))
        out[lane] = collect(folders)
    out["genbio"] = collect(
        [
            archive.material(MAIN, s) / s.path.name / "judge"
            for s, row in effective.items()
            if row["http"]["judge"]
        ]
    )
    out["identity"] = JUDGE
    out["replay"] = Counter((r["state"]) for r in effective.values())
    out["reviewed"] = sum(
        r.get("archive_verified") and r.get("replay_verified")
        for r in effective.values()
    )
    out["discrepancies"] = sum(
        r.get("recorded_score") != r["score"] for r in effective.values()
    )
    checks = []
    for s, z in effective.items():
        if s.dataset != "mmmu_pro":
            continue
        proof = read(MAIN / s.path / "answer.json")["artifacts"]
        info = read(
            archive.packet(MAIN, s, "answer")
            / proof["identity"]["run"]
            / "archive.json"
        )
        spec = read(archive.inputs(MAIN, s, "answer", "local") / "task_spec.json")
        require(
            info["images"]
            and [i["sha256"] for i in spec["images"]] == info["images"]
            and info["users"] == [spec["prompt_sha256"]]
        )
        checks.append([info["users"], info["images"]])
    require(len(checks) == 300)
    out["mmmu_pro"] = {"verified": len(checks), "digest": sha(encoded(checks))}
    out["incidents"] = Counter(
        (read(f)["stage"] + "/" + read(f)["error"])
        for f in MAIN.glob("incidents/*.json")
    )
    out["traces"] = read(MAIN / "decisions.sha256")
    freeze(CHECKS / "audit.json", out)


def main():
    full = "--deep" not in sys.argv
    rows = ledger.manifest(MAIN, campaign.BASE)
    order = CFG["order"] if full else ["deepswe"]
    with ThreadPoolExecutor(8) as pool:
        current = list(pool.map(data, [s for s in rows if s.dataset in order]))
    by_unit = {b: analyze([r for r in current if r["dataset"] == b]) for b in order}
    if not full:
        print(json.dumps(by_unit))
        return
    effective = decisions.effective(MAIN, rows)
    receipts = controller.receipts(MAIN)
    http_judge = [h for row in effective.values() for h in row["http"]["judge"]]
    reservations = [json.loads(x) for x in (ROOT / "judge-slots/usage.jsonl").open()]
    total = peak([(r[2], r[3]) for r in reservations])
    with (MAIN / "events.jsonl").open("rb") as f:
        ticks = list(timing.snapshots(f, os.fstat(f.fileno()).st_size))
    peaks = {}
    for name, func in dict(
        answers=lambda x: x["reserved"].get("answer", 0),
        verification=lambda x: x["reserved"].get("verify", 0),
        physical=lambda x: sum(x["reserved"].values()),
        queue=lambda x: x["states"].get("queued", 0),
        visible=lambda x: (x.get("trace") or {}).get("visible", 0),
        free=lambda x: x["free"],
        dispatchable=lambda x: x["dispatchable"],
    ).items():
        peaks[name] = max(map(func, ticks))
    require(
        peaks["answers"] == 128
        and peaks["verification"] <= 8
        and peaks["physical"] <= 136
        and total["peak"] <= 8
    )
    minutes = [
        r
        for r in map(json.loads, (CHECKS / "minutes.jsonl").open())
        if r["epoch"] <= timing.seconds(ticks[-1]["at"])
    ]
    history = Counter()
    for r in minutes:
        for b, m in r["metrics"].items():
            if m.get("visible"):
                history[b] += 1
    audits = Counter()
    for f in (ROOT / "rejudge/incidents.jsonl").open():
        audits[json.loads(f)["error"]] += 1
    out = dict(
        actual=analyze(current),
        per_unit=by_unit,
        peaks=peaks,
        judge_lock_ns=total,
        dispatch_time=timing.timeline(MAIN),
        ticks=len(ticks),
        first=ticks[0]["at"],
        last=ticks[-1]["at"],
        answer_runs=sum(r["kind"] == "answer" for r in receipts.values()),
        verification_runs=sum(r["kind"] == "verify" for r in receipts.values()),
        releases=len(list(MAIN.glob("runs/*/*.released.json"))),
        allocations=sorted(
            {
                json.loads(x)["batches"][MAIN.name]["target"]["slots"]
                for x in (ROOT / "allocations.jsonl").open()
            }
        ),
        observed_minutes=len(minutes),
        minutes_with_requests=history,
        max_interval_s=max(
            b["epoch"] - a["epoch"] for a, b in zip(minutes, minutes[1:])
        ),
        judge_http=Counter(str(h.get("status")) for h in http_judge),
        rejudge_incidents=audits,
        monitor_errors=sum(m["errors"] for r in minutes for m in r["metrics"].values()),
    )
    audit_results()
    freeze(CHECKS / "operations.json", out)
    print("peaks", peaks, "judge", total["peak"])


if __name__ == "__main__":
    os.umask(0o077)
    main()
