"""Compare real controller iterations with identical virtual file and platform latency."""

import io, json, os, statistics, subprocess, sys, tempfile, time, zipfile
from pathlib import Path
from unittest.mock import Mock, patch

D = Path(__file__).resolve().parent
T = D.parent / "task-11-general-eval-refactor"
G = D.parents[1] / "general-rollout"


def cycle(base, n, history, mode):
    sys.path.insert(0, base)
    from core import controller as ctl, ledger
    from core.files import freeze
    from backends import abra

    with tempfile.TemporaryDirectory(dir=D) as tmp:
        root = Path(tmp)
        cfg = dict(slots=1, owner="x", tenant="x", mode=mode, quota="q")
        schedule = dict(order=["aa"], judge=cfg)
        freeze(root / "config.json", cfg)
        freeze(root / "schedule.json", schedule)
        freeze(root / "manifest.sha256", "fixture")
        rows = {ledger.Sample("aa", str(i), 1): dict(backend="local") for i in range(n)}
        s = next(iter(rows))
        rid = "00000000-0000-0000-0000-000000000001"
        rec = dict(
            kind="answer",
            run_id=rid,
            experiment=root.name,
            ids=["x"],
            inputs=dict(x=dict(sample=vars(s), backend="local")),
        )
        freeze(root / "runs" / rid / "receipt.json", rec)
        counters = dict(scans=0, pages=0, status=0, metadata=0)

        def cli(cmd, *args):
            if cmd == "list":
                counters["scans"] += 1
                counters["pages"] += (history + 49) // 50
                return [
                    dict(runId=str(i), status="COMPLETED") for i in range(history - 1)
                ] + [dict(runId=rid, status="RUNNING")]
            assert cmd == "status" and args[0] == rid
            counters["status"] += 1
            return dict(
                runId=rid,
                status="RUNNING",
                progress=dict(cases=[dict(id="x", state="queued")]),
            )

        real = Path.exists

        def exists(path):
            counters["metadata"] += 1
            if path.name in ("score.json", "answer.json"):
                return False
            return real(path)

        times = []

        class Done(Exception):
            pass

        def tick(_):
            nonlocal start
            times.append(time.perf_counter() - start)
            if len(times) == 9:
                raise Done
            start = time.perf_counter()

        q = Mock()
        q.paused.return_value = False
        start = time.perf_counter()
        with (
            patch.object(ledger, "manifest", return_value=rows),
            patch.object(abra, "cli", cli),
            patch.object(abra, "preflight", return_value={}),
            patch.object(ctl, "quota", return_value=q),
            patch.object(ctl, "activity", return_value=None),
            patch.object(Path, "exists", exists),
            patch.object(ctl.time, "sleep", tick),
        ):
            try:
                ctl.run(root)
            except Done:
                pass
        status = json.loads((root / "status.json").read_bytes())
        assert status["reserved"]["answer"] == 1 and counters["status"] == 9
        return dict(
            samples=n,
            history=history,
            mode=mode,
            first_s=times[0],
            median_s=statistics.median(times[1:]),
            cycles=len(times),
            **counters,
        )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(
            json.dumps(
                cycle(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
            )
        )
    else:
        from hashlib import sha256

        os.umask(0o077)
        runtime = json.loads((T / "task11-formal/runtime.json").read_bytes())
        raw = (T / runtime["snapshot"]).read_bytes()
        assert sha256(raw).hexdigest() == runtime["sha256"]
        output = []
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                z.extractall(tmp)
            for n, h in [(10000, 500), (100000, 500), (100000, 50000)]:
                for base, mode in [(tmp, "strict"), (G, "strict"), (G, "sample")]:
                    args = [
                        sys.executable,
                        "-B",
                        __file__,
                        str(base),
                        str(n),
                        str(h),
                        mode,
                    ]
                    result = json.loads(subprocess.check_output(args))
                    result["framework"] = "task11" if base == tmp else "task12"
                    output.append(result)
                    print(result, flush=True)
        (D / "g0/cycles.json").write_text(json.dumps(output, indent=2) + "\n")
