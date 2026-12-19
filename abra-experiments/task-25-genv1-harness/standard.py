"""Apply the frozen general-rollout judge policy to the blind Task-25 rubric."""

import os, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from benchmarks._llm_judge import configured
import review, calibration
from replay import invoke
from dispatch_reviews import STOP
from core import ledger, grade
from core.files import read, freeze, sha, encoded
from probe import HERE, KD, abra

OUT = HERE / "standard"


def inference(group, slot, c, body):
    return invoke("standard", slot, c, configured(body))


def rate(task):
    tag = task[0]
    if time.time() >= STOP or grade.quota(KD).paused():
        return
    if (OUT / "ratings" / (tag + ".json")).exists():
        return
    review.one(task)


def run(group, limit, w):
    review.invoke = inference
    review.HERE = calibration.HERE = OUT
    if group == "fixtures":
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(calibration.calibrate, range(2)))
        return
    assert all(
        (OUT / "checks" / ("fixture" + str(i) + ".json")).exists() for i in range(2)
    )
    with ledger.locked(OUT / group):
        tasks = [
            t
            for t in review.queue(group)
            if not (OUT / "ratings" / (t[0] + ".json")).exists()
        ][:limit]
        if tasks:
            freeze(
                OUT / group / (str(int(time.time())) + ".json"),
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
    run(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
