"""Reallocate one batch using mixed supervision shares, without dividing by yield."""

from collections import Counter
from batch import HERE, FIRST, PILOTS, assets, read, freeze, require, root_for
from operate import OLD

CATEGORIES = {
    "数学": 16,
    "科学": 21,
    "检索": 14,
    "算法编程": 8,
    "指令与对话": 9,
    "SWE": 14,
    "终端操作": 13,
    "办公": 5,
}
LEGACY = {
    "deepmath": 4.04,
    "science_open": 4.43,
    "science_python": 4.68,
    "dr_tulu2_web": 3.20,
    "dr_tulu2_finance": 0.59,
    "deepcoder": 2.17,
    "nemotron_if": 1.71,
    "ifevalg": 1.58,
    "arena": 0.55,
    "swe_rebench": 3.60,
    "tmax": 4.00,
    "workplace": 1.87,
}
REFERENCE = dict(
    zip(
        FIRST,
        [
            1.60,
            4.96,
            2.20,
            2.50,
            2.99,
            2.20,
            2.10,
            2.10,
            1.71,
            1.50,
            1.73,
            1.25,
            1.25,
            1.56,
            1.30,
            0.50,
            3,
            2.60,
            2,
            2.90,
            2.90,
            0.60,
            0.45,
            1,
            0.68,
        ],
        strict=True,
    )
)


def domains(keys, sizes):
    return dict(
        zip(
            keys,
            [name for name, n in zip(CATEGORIES, sizes, strict=True) for _ in range(n)],
            strict=True,
        )
    )


DOMAIN = domains(FIRST, [3, 3, 4, 3, 3, 3, 3, 3]) | domains(
    LEGACY, [1, 2, 2, 1, 3, 1, 1, 1]
)
TARGET = {k: round(v * 1000000) for k, v in (LEGACY | REFERENCE).items()}


def allocate(total, weights, capacity, minimum=None):
    minimum = minimum or {}
    out = {k: minimum.get(k, 0) for k in weights}
    require(sum(out.values()) <= total <= sum(capacity.values()))
    require(all(0 <= out[k] <= capacity[k] for k in weights))
    for _ in range(total - sum(out.values())):
        eligible = [k for k in out if out[k] < capacity[k]]
        choice = max(eligible, key=lambda k: weights[k] / (out[k] + 0.5))
        out[choice] += 1
    return out


def bump(goal, predicted):
    return max(0.90, min(1.10, 1 + 0.25 * (goal - predicted) / goal))


def predict(done, previous, used, tokens, old, remaining):
    rounds = 10 - done
    units = {k: [s for s in FIRST if DOMAIN[s] == k] for k in CATEGORIES}
    totals = {s: min(TARGET[s], old[s]["supervision_tokens"]) for s in LEGACY}
    previous = {k: previous.get(k, 0) for k in FIRST}
    capacity = {k: remaining[k] for k in FIRST}
    lower = {k: 4 for k in PILOTS.values()}
    ceiling = {k: v - lower.get(k, 0) * (rounds - 1) for k, v in capacity.items()}
    projected = allocate(1000 * rounds, previous, capacity)
    for k in FIRST:
        totals[k] = round(tokens[k] * (1 + projected[k] / used[k]))
    den = sum(totals.values())
    detail = {
        k: dict(
            reference=TARGET[k] / 80000000,
            predicted=v / den,
            gap=v / den - TARGET[k] / 80000000,
            supply=v,
        )
        for k, v in totals.items()
    }
    classes = {}
    for g in CATEGORIES:
        y = sum(v for k, v in totals.items() if DOMAIN[k] == g)
        goal = CATEGORIES[g] / 100
        classes[g] = dict(
            reference=goal,
            predicted=y / den,
            gap=y / den - goal,
            previous=sum(previous[k] for k in units[g]),
        )
    volume = allocate(
        1000,
        {
            g: v["previous"] * bump(v["reference"], v["predicted"])
            for g, v in classes.items()
        },
        {g: sum(ceiling[k] for k in keys) for g, keys in units.items()},
        {g: sum(lower.get(k, 0) for k in keys) for g, keys in units.items()},
    )
    take = {}
    for g, keys in units.items():
        classes[g]["next"] = volume[g]
        weights = {
            k: previous[k] * bump(detail[k]["reference"], detail[k]["predicted"])
            for k in keys
        }
        target = allocate(volume[g], weights, {k: ceiling[k] for k in keys}, lower)
        take.update(target)
        for k in keys:
            detail[k].update(
                previous=previous[k],
                remaining=remaining[k],
                next=target[k],
                delta=target[k] - previous[k],
                projected_questions=projected[k],
                actual=tokens[k],
                dispatched=used[k],
                yield_per_question=tokens[k] / used[k],
                cause="inventory"
                if target[k] == ceiling[k]
                else "below"
                if detail[k]["gap"] < 0
                else "above"
                if detail[k]["gap"] > 0
                else "aligned",
            )
    require(sum(take.values()) == 1000)
    return dict(after=done, total=den, groups=classes, sources=detail, take=take)


def checkpoint(n):
    path = root_for(n) / "checks/settlement.json"
    return path if path.exists() else path.with_name("interim.json")


def freeze_next(done):
    require(1 <= done <= 9)
    used, tokens = Counter(), Counter()
    missing = Counter()
    for j in range(1, done + 1):
        proof = read(checkpoint(j))
        for k, v in proof["sources"].items():
            used[k] += v.get("reserved", v["dispatched"])
            tokens[k] += v.get("supervision_tokens", 0)
            missing[k] += v.get("pending", 0)
    require(sum(used.values()) == done * 1000)
    catalog = read(assets.CATALOG)
    remaining = {k: catalog["pools"][k]["count"] - used[k] for k in FIRST}
    old = read(HERE / "checks" / (OLD + ".json"))["sources"]
    from prefix import quotas
    current = quotas(done)
    forecast = predict(done, current, used, tokens, old, remaining)
    forecast["unresolved"] = missing
    freeze(root_for(done + 1) / "checks/forecast.json", forecast)
    return forecast["take"]
