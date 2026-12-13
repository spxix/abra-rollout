"""Reproducible grouped scheduling measurements. No platform, material or model I/O."""

import sys, time, statistics, tempfile, resource, json
from pathlib import Path
from core import ledger, units
from core.files import freeze
from core.progress import Progress
from unittest.mock import patch


def trial(n, root):
    freeze(root / "manifest.sha256", "b" * 64)
    clock = time.perf_counter
    start = clock()
    rows = {ledger.Sample("abc", str(i), 1): {} for i in range(n)}
    schedule = dict(order=["abc"])
    grouped = {"first": list(rows)}
    p = Progress(root, rows, schedule, {}, {})
    prepared = clock() - start

    def cycle(progress):
        pairs = []
        for _ in range(11):
            begin = clock()
            for _ in range(2):
                waves, states = units.candidates(
                    root, grouped, progress, set(), {"first"}
                )
                assert len(waves[0][1]) == len(progress.waiting["abc"])
            pairs.append((clock() - begin) * 1000)
        return statistics.median(pairs)

    initial = cycle(p)
    old = list(rows)[: n // 2]
    backlog = list(rows)[n // 2 : n // 2 + 128]
    used = {("answer", s): "r" for s in old + backlog}
    freeze(
        root / "checkpoint.json",
        dict(
            offset=0,
            manifest="b" * 64,
            scores=[
                dict(sample=vars(s), digest="c" * 64, result={"score": 1}) for s in old
            ],
        ),
    )
    counts = dict(stats=0, opens=0)
    orig, op = Path.stat, Path.open

    def stat(*args, **kw):
        counts["stats"] += 1
        return orig(*args, **kw)

    def opened(*args, **kw):
        counts["opens"] += 1
        return op(*args, **kw)

    with patch.object(Path, "stat", stat), patch.object(Path, "open", opened):
        start = clock()
        restored = Progress(root, rows, schedule, {}, used)
        elapsed = clock() - start
        assert len(restored.scores) == len(old) and list(restored.unfinished) == backlog
        during = counts.copy()
        cycle(restored)
    return dict(
        samples=n,
        prepare_s=prepared,
        initial_pair_ms=initial,
        recovery_s=elapsed,
        history=len(old),
        backlog=len(backlog),
        resume_access=during,
        steady_access_11_pairs={k: v - during[k] for k, v in counts.items()},
        recovered_pair_ms=cycle(restored),
        peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        print(json.dumps(trial(int(sys.argv[1]), Path(d))))
