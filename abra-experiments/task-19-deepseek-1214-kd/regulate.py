"""Apply bounded backpressure from the per-dataset minute observations."""

from records import ROOT, MAIN, CHECKS, read, ledger, os
from core import allocation
from backends.abra import now
import json, math, time


def propose(rows, target, last):
    row = rows[-1]
    before = [r for r in rows[:-1] if 120 <= row["epoch"] - r["epoch"] <= 600]
    danger = []
    good = True
    for dataset, m in row["metrics"].items():
        n = m["visible"]
        if not n:
            continue
        median, p95, _ = m["headers"] or (0, 0, 0)
        ref = [
            r["metrics"][dataset]
            for r in before
            if r["metrics"][dataset]["visible"] >= max(3, n * 0.65)
        ]
        ref = [v for v in ref if v.get("responses", 0) >= 10 and v["headers"]]
        wait = m.get("wait60", 0)
        stalled = wait >= max(2, math.ceil(0.1 * n))
        slow = (
            median > 15
            and p95 > 30
            and any(
                median > 2 * max(1, v["headers"][0])
                and (
                    m["responses"] / n < 0.75 * v["responses"] / v["visible"]
                    or m["output"] / n < 0.7 * v["output"] / v["visible"]
                )
                for v in ref
            )
        )
        if (
            stalled
            or slow
            or (n >= 3 and median > 35)
            or (wait and n <= 2 and m["age"][-1] > 180)
        ):
            danger.append(dataset)
        if (
            wait
            or (median > 5 or p95 > 20)
            or m["errors"]
            or (n >= 5 and not m["responses"])
        ):
            good = False
    busy = row["reserved"].get("answer", 0)
    if danger and target > 8 and row["epoch"] - last >= 110 and busy <= target + 2:
        return max(8, int(target * 0.75)), danger
    if (
        good
        and target < 128
        and busy
        and row["epoch"] - last >= 300
        and not row.get("watch")
        and sum(m.get("responses_min", 0) for m in row["metrics"].values()) > 0
    ):
        return min(128, target + max(4, target // 8)), ["recovery"]
    return target, []


def main():
    path = CHECKS / "minutes.jsonl"
    log = CHECKS / "regulation.jsonl"
    prior = json.loads(log.read_text().splitlines()[-1]) if log.exists() else {}
    last = prior.get("epoch", 0)
    observed = 0
    with path.open() as f:
        rows = []
        while not (MAIN / "retirement.json").exists():
            rows = (rows + [json.loads(x) for x in f])[-12:]
            if (
                rows
                and observed != rows[-1]["epoch"]
                and time.time() - rows[-1]["epoch"] < 90
            ):
                r = rows[-1]
                observed = r["epoch"]
                cap = read(ROOT / "allocation.json")[MAIN.name]
                target = cap["target"]["slots"]
                if (
                    target == cap["applied"]["slots"]
                    and target
                    and not (MAIN / "pause-controller").exists()
                    and not (CHECKS / "manual").exists()
                ):
                    new, reason = propose(rows, target, last)
                    if new != target:
                        with allocation.transaction(ROOT) as (grants, limits):
                            if grants[MAIN.name]["target"]["slots"] != target:
                                continue
                            grants[MAIN.name]["target"]["slots"] = new
                        last = observed
                        with log.open("a") as out:
                            print(
                                json.dumps(
                                    dict(
                                        at=now(),
                                        epoch=observed,
                                        old=target,
                                        new=new,
                                        busy=r["reserved"],
                                        reason=reason,
                                    )
                                ),
                                file=out,
                                flush=True,
                            )
            time.sleep(4)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(CHECKS / "regulator"):
        main()
