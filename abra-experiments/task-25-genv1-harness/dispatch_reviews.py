"""Resume unfinished audits only. Stop admitting well before the campaign deadline."""

import os, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from review import queue, one, HERE, grade, KD, read
from core import ledger
from core.files import sha, encoded, freeze
from backends import abra

STOP = datetime.fromisoformat("2026-12-20T04:45:00+00:00").timestamp()


def rate(task):
    if time.time() >= STOP or grade.quota(KD).paused():
        return
    tag = task[0]
    target = HERE / "ratings" / (tag + ".json")
    if target.exists() or (HERE / "calls/audit-medium" / tag / "receipt.json").exists():
        return
    one(task)


def batch(name, n, w):
    assert all(
        (HERE / "checks" / ("fixture" + str(i) + ".json")).exists() for i in range(2)
    )
    with ledger.locked(HERE / "checks" / ("review-" + name)):
        tasks = [
            t
            for t in queue(name)
            if not (HERE / "calls/audit-medium" / t[0] / "receipt.json").exists()
        ][:n]
        if tasks:
            freeze(
                HERE
                / "checks"
                / ("review-" + name)
                / (str(int(time.time())) + ".json"),
                dict(
                    at=abra.now(),
                    n=len(tasks),
                    workers=w,
                    ids=sha(encoded([t[0] for t in tasks])),
                    program=sha((HERE / "review.py").read_bytes()),
                ),
            )
        with ThreadPoolExecutor(w) as pool:
            pending = {pool.submit(rate, x): x[0] for x in tasks}
            for f in as_completed(pending):
                try:
                    f.result()
                except Exception as e:
                    print(
                        "check",
                        pending[f],
                        type(e).__name__,
                        [
                            (x.name, x.lineno)
                            for x in traceback.extract_tb(e.__traceback__)[-4:]
                        ],
                        flush=True,
                    )


if __name__ == "__main__":
    os.umask(0o077)
    batch(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
