"""Independent single-candidate grading. Use one blind rubric for both readers."""

import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from summaries import (
    PRIVATE,
    OUT,
    ROWS,
    calibration,
    encoded,
    freeze,
    history,
    judge,
    ledger,
    read,
    require,
    review,
    saved,
    setup,
    sha,
    source,
)


def control(who):
    results = {}
    for key, txt in calibration.options:
        rec = judge(
            who, "control-" + key, calibration.source, [("candidate", txt)], True
        )
        results[key] = rec
    ok = all(x["ratings"] for x in results.values())
    if ok:
        good, blank, bad = [r["ratings"]["candidate"] for r in results.values()]
        ok = (
            good["commit"] == good["goal"] == good["state"] == 2
            and not good["error"]
            and blank["state"]
            == blank["commit"]
            == blank["goal"]
            == blank["error"]
            == 0
            and bad["error"] == 2
        )
    freeze(
        OUT / "checks" / (who + "-single.json"), dict(results=results, passed=bool(ok))
    )
    print(who, "calibrated", ok, flush=True)


def evaluate(who, tag, d, candidates):
    vals = {}
    for k, v in candidates:
        r = judge(who, tag + "-" + k, source(d), [("candidate", v)], True)
        vals[k] = dict(
            content=sha(v.encode()),
            rating=(r["ratings"] or {}).get("candidate"),
            evidence=r["record"],
        )
    return vals


def paired(who, i):
    tag = f"{i:02}"
    dest = OUT / "ratings" / who / (tag + ".json")
    if dest.exists():
        return
    row = ROWS[i]
    seal = read(OUT / "pairs" / (tag + ".json"))
    require(row["key"] == seal["key"] and row["cut"] == seal["cut"])
    with review.LOCK:
        d = history.recover(row)
    require(seal["input"] == d["input"] and seal["before"] == d["before"])
    records = seal["results"]
    data = {}
    for k, r in records.items():
        require(r["messages"] == sha(encoded(d["request"]["messages"])))
        if k == "bio":
            text = read(PRIVATE / "pairs" / (tag + "-bio.json"))["text"]
            require(sha(text.encode()) == r["hash"])
            data[k] = text if r["stop"] == "stop" else ""
        else:
            data[k] = saved(i, k, r)
    keys = ["bio", "gen", "kd"]
    keys = keys[i % 3 :] + keys[: i % 3]
    if i % 2:
        keys.reverse()
    grades = evaluate(who, "pair-" + tag, d, [(k, data[k]) for k in keys])
    freeze(dest, dict(key=row["key"], cut=row["cut"], ratings=grades))


def natural(who, item):
    from checkpoints import reconstruct

    row, cut = item
    tag = row["archive"] + "-" + str(cut["seq"])
    dest = OUT / "natural" / who / (tag + ".json")
    if dest.exists():
        return
    with review.LOCK:
        d = reconstruct(row, cut)
    require(d["input"] == cut["input"] and d["before"] == cut["before"])
    grades = evaluate(who, tag, d, [("natural", d["observed"])])
    freeze(
        dest,
        dict(
            key=row["key"],
            cut=cut["seq"],
            before=d["before"],
            input=d["input"],
            ratings=grades,
        ),
    )


def run(who, group, workers):
    setup()
    if group == "test":
        return control(who)
    require(
        who in ("kd", "bio") and read(OUT / "checks" / (who + "-single.json"))["passed"]
    )
    require(group in ("paired", "natural") and 0 < workers <= 6)
    if group == "paired":
        tasks = [i for i in range(50) if (OUT / "pairs" / f"{i:02}.json").exists()]
        fn = paired
    else:
        tasks = [
            (r, c) for r in read(OUT / "results/pi-checkpoints.json") for c in r["cuts"]
        ]
        fn = natural
    with (
        ledger.locked(OUT / "checks" / (group + "-" + who)),
        ThreadPoolExecutor(workers) as pool,
    ):
        jobs = {pool.submit(fn, who, t): idx for idx, t in enumerate(tasks)}
        for job in as_completed(jobs):
            try:
                job.result()
            except Exception as e:
                print(
                    "check",
                    jobs[job],
                    type(e).__name__,
                    [
                        (f.name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-6:]
                    ],
                    flush=True,
                )


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], int(sys.argv[3]))
