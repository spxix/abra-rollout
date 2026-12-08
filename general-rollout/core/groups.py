"""Complete case groups have point estimates. Pending groups keep their denominators."""

from collections import Counter
from math import ceil, comb
from statistics import fmean, median, pvariance


def case_stats(results, metrics, passed):
    n = len(results)
    pending = results.count(None)
    if pending:
        return dict(n=n, pending=pending, state="pending")
    c = sum(bool(passed(r)) for r in results)
    return dict(
        n=n,
        pending=0,
        passed=c,
        state="all_correct" if c == n else "all_wrong" if not c else "mixed",
        pass_at_k={
            str(k): 1 - comb(n - c, k) / comb(n, k) for k in (1, 2, 4, 8) if k <= n
        },
        metrics={
            key: dict(
                mean=fmean(r[key] for r in results),
                variance=pvariance(r[key] for r in results),
            )
            for key in metrics
        },
    )


def distribution(values):
    v = sorted(values)
    return (
        dict(mean=fmean(v), median=median(v), p95=v[ceil(0.95 * len(v)) - 1])
        if v
        else None
    )


def aggregate(cases, metrics):
    complete = [r for r in cases.values() if not r["pending"]]
    return dict(
        planned_cases=len(cases),
        complete_cases=len(complete),
        states=Counter(r["state"] for r in cases.values()),
        pass_at_k={
            k: fmean(r["pass_at_k"][k] for r in complete)
            for k in complete[0]["pass_at_k"]
            if all(k in r["pass_at_k"] for r in complete)
        }
        if len(complete) == len(cases) and complete
        else None,
        complete_only={
            key: {
                stat: distribution(r["metrics"][key][stat] for r in complete)
                for stat in ("mean", "variance")
            }
            for key in metrics
        },
        cases=cases,
    )
