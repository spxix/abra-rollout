"""Measure dispatch selection separately from startup, account scans and remote work."""

import json, sys, tempfile, time, statistics, tracemalloc, os
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
T = D.parent / "task-11-general-eval-refactor"
sys.path.insert(0, str(ROOT / "general-rollout"))
from core import ledger, diagnostics, timing
from core.progress import Progress
from core.dispatch import dispatch
from core.files import freeze, read, sha, encoded
from benchmarks import adapter


def measure(parent, n):
    with tempfile.TemporaryDirectory(dir=parent) as t:
        r = Path(t)
        schedule = dict(order=["x"], samples_per_case=10)
        freeze(r / "config.json", {})
        freeze(r / "schedule.json", schedule)
        ledger.check(
            r,
            r,
            [],
            dict(x={str(i): dict(files={"example": "a" * 64}) for i in range(n // 10)}),
        )
        start = time.perf_counter()
        rows = ledger.manifest(r, r)
        p = Progress(r, rows, schedule, {}, {})
        assert len(rows) == n and len({id(m) for m in rows.values()}) == n // 10
        startup = time.perf_counter() - start

        def choose(items):
            return dispatch([("x", items, True, False, 1)], [], (128, 16, 144), 96, 0)

        def old():
            # Lower bound on Task-11's pass: omit all random filesystem reads.
            return choose([s for s in rows if s.dataset == "x"])

        def new():
            return choose(p.take("x", 128))

        assert old() == new()

        def bench(fn):
            times = []
            for _ in range(101):
                a = time.perf_counter_ns()
                fn()
                times.append((time.perf_counter_ns() - a) / 1000)
            return dict(median_us=statistics.median(times), p95_us=sorted(times)[95])

        result = dict(
            samples=n,
            manifest_bytes=(r / "manifest.json").stat().st_size,
            startup_s=startup,
            old_selection_lower_bound=bench(old),
            queue_selection=bench(new),
        )
        from datetime import datetime, timezone

        with (r / "events.jsonl").open("w") as f:
            for i in range(n):
                f.write(
                    json.dumps(
                        dict(
                            kind="snapshot",
                            snapshot=dict(
                                at=datetime.fromtimestamp(i, timezone.utc).isoformat(),
                                limits=[128, 16, 144],
                                reserved={"answer": 96},
                                states={},
                                idle_reason="tail",
                                unobserved=0,
                            ),
                        )
                    )
                    + "\n"
                )
        tracemalloc.start()
        timeline = timing.timeline(r)
        result["timeline_peak_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert timeline["totals"]["observed_seconds"] == n - 1
        return result


def history():
    root = T / "task11-formal"
    m = read(root / "manifest.json")
    rows = {ledger.Sample(**r["sample"]): r["inputs"] for r in m["rows"]}
    metrics = {
        b: getattr(adapter(b)[0], "metrics", {"score": (0, 1)})
        for b in m["schedule"]["order"]
    }
    before = read(T / "comparison/report-samples.json")

    def waits(sid, receipt):
        path = T / "timeouts/traces" / (sid + ".json")
        if not path.exists():
            return None
        t = read(path)
        assert (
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

    now = diagnostics.collect(root, rows, metrics, waits)
    old = diagnostics.index(before)
    mismatches = {}
    for s, row in diagnostics.index(now).items():
        for key, val in old[s]["flags"].items():
            if row["flags"].get(key) != val:
                mismatches[key] = mismatches.get(key, 0) + 1
        assert row["scores"] == old[s]["scores"]
    assert len(now) == len(old) == 2309
    result = dict(
        n=len(now),
        flag_mismatches=mismatches,
        baseline_sha256=sha(encoded(before)),
        timing_equal=timing.timeline(root) == read(root / "report.json")["timing"],
    )
    print(result, flush=True)
    assert not mismatches and result["timing_equal"]
    freeze(D / "g0/diagnostics.json", result)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "history":
        history()
    else:
        result = {
            name: [measure(parent, n) for n in (10000, 100000)]
            for name, parent in (("local", "/tmp"), ("shared", D))
        }
        freeze(D / "g0/scale.json", result)
        print(result)
