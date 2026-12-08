"""G3 only. Keep the original archive intact through sample isolation and strict replay."""

import os, sys, time, traceback
from execute import D, G, read, freeze, write, encoded, ledger, sha
from core import controller as ctl
from verify_export import check
from backends.abra import now

root = D / "task12-mixed"
evidence = root / "exercise"


def switch(mode):
    c = read(root / "config.json")
    write(root / "config.json", encoded(dict(c, isolation_mode=mode)), replace=True)


def exercise(action):
    rows = ledger.manifest(root, G)
    sample = next(s for s in rows if s.dataset == "apex")
    marker = root / "quarantine" / sample.path / "incident.json"
    hold = root / "holds" / sample.dataset
    original = ctl.validate
    grade = ctl.grade

    def fault(directory, rec, item, proof):
        if rec["inputs"][item["id"]]["sample"] == vars(sample):
            freeze(
                evidence / "injection.json",
                dict(
                    sample=vars(sample),
                    proof=proof,
                    script=sha(__import__("pathlib").Path(__file__).read_bytes()),
                ),
            )
            raise ValueError("controlled audit fault")
        return original(directory, rec, item, proof)

    def slow(directory, s, meta):
        if s.dataset == "aa" and s == [x for x in rows if x.dataset == "aa"][0]:
            start = evidence / "delay-start.json"
            if not start.exists():
                freeze(start, dict(at=now(), max_seconds=1200))
            if not (evidence / "delay-end.json").exists():
                deadline = time.monotonic() + 1200
                while time.monotonic() < deadline:
                    if any(
                        (root / x.path / "score.json").exists()
                        and (root / x.path / "score.json").stat().st_mtime
                        > start.stat().st_mtime
                        for x in rows
                        if x.dataset != "aa"
                    ):
                        break
                    time.sleep(5)
                freeze(evidence / "delay-end.json", dict(at=now()))
        return grade(directory, s, meta)

    if action == "sample":
        status = read(root / "status.json")
        check(status["unknown"] and not ctl.receipts(root), "external strict block")
        freeze(evidence / "strict-block.json", status)
        switch("sample")
        (root / "pause-controller").unlink(missing_ok=True)
        ctl.validate = fault
        ctl.grade = slow
        # A separate simulated judge budget can only add a pause. The real shared
        # credential gate remains in force for every answer and judge request.
        native_quota = ctl.quota

        def budget(config):
            real = native_quota(config)
            if "commit" in config:
                return real

            class Judge:
                def paused(self):
                    if real.paused():
                        return True
                    end = evidence / "independent-restored.json"
                    if end.exists():
                        return False
                    start = evidence / "independent-paused.json"
                    if not start.exists():
                        freeze(start, dict(at=now(), synthetic=True))
                    if time.time() - start.stat().st_mtime < 30:
                        return True
                    freeze(end, dict(at=now()))
                    return False

            return Judge()

        ctl.quota = budget

        # Inject one congestion observation only into the decision input.
        # Preserve the unmodified platform trace and distinguish the drill in evidence.
        def observation(path):
            value = read(path)
            marker = evidence / "synthetic-pressure.json"
            if (
                path == root / "activity.json"
                and value.get("visible")
                and not marker.exists()
            ):
                freeze(
                    marker, dict(at=now(), original=value.get("new_limits"), injected=1)
                )
                return dict(value, new_limits=1)
            return value

        ctl.read = observation
    elif action == "strict":
        check(
            read(root / "report.json")["quarantined"] == 1
            and not read(root / "report.json")["scored_all"],
            "pending",
        )
        check(read(marker)["sample"] == vars(sample), "identity")
        freeze(evidence / "sample-report.json", read(root / "report.json"))
        marker.parent.rename(evidence / "isolated")
        run = read(evidence / "injection.json")["proof"]["identity"]["run"]
        settled = root / "runs" / run / "settled.json"
        settled.rename(evidence / "sample-settled.json")
        switch("strict")
        ctl.validate = fault
    elif action == "recover":
        check(
            read(hold)["stage"] == "audit"
            and read(hold)["target"].split("/")[0]
            == read(evidence / "injection.json")["proof"]["identity"]["run"],
            "hold",
        )
        hold.rename(evidence / "strict-hold.json")
        (root / "pause-controller").unlink(missing_ok=True)
    else:
        raise ValueError("action")
    ctl.run(root)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with ledger.locked(root):
            exercise(sys.argv[1])
    except Exception as e:
        print(
            type(e).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]],
        )
        sys.exit(1)
