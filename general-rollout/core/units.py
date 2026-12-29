"""Independent pilot acceptance for multiple sources sharing a benchmark adapter."""

import json
from collections import Counter

from .files import freeze, read, sha
from .ledger import Sample

CAPACITY = {
    "slots": 128,
    "service_slots": 144,
    "verification_slots": 16,
    "judge_workers": 16,
    "sandbox_slots": 144,
}


def resize(config, changes):
    if changes.keys() - CAPACITY.keys() or any(
        type(n) is not int or n < 0 for k, n in changes.items()
    ):
        raise ValueError("invalid batch capacity")
    return dict(config, **changes)


def partition(schedule):
    order = schedule["unit_order"]
    units = schedule["units"]
    if not order or len(order) != len(set(order)) or set(order) != units.keys():
        raise ValueError("invalid unit order")
    groups = {}
    for name in order:
        item = units[name]
        groups[name] = [Sample(item["dataset"], cid, 1) for cid in item["ids"]]
        if not groups[name]:
            raise ValueError("empty unit")
    samples = [s for group in groups.values() for s in group]
    expected = [Sample(b, cid, 1) for b, ids in schedule["ids"].items() for cid in ids]
    if len(set(samples)) != len(samples) or Counter(samples) != Counter(expected):
        raise ValueError("unit coverage")
    return groups


def decision(root, unit, s, evidence, advance):
    evidence = (root / evidence).resolve()
    relative = evidence.relative_to(root.resolve())
    raw = evidence.read_bytes()
    data = json.loads(raw)
    folder = root / s.path
    answer_raw = (folder / "answer.json").read_bytes()
    score_raw = (folder / "score.json").read_bytes()
    answer = json.loads(answer_raw)
    score = json.loads(score_raw)
    if not (
        data["sample"] == score["sample"] == answer["sample"] == vars(s)
        and data["identity"] == answer["identity"]
        and score["answer_sha256"] == sha(answer_raw)
        and type(advance) is bool
    ):
        raise ValueError("pilot identity")
    if advance:
        if not isinstance(data.get("reason"), str) or not data["reason"].strip():
            raise ValueError("missing incident reason")
    elif not all(
        data.get(k + "_ok") is True
        for k in ("request", "termination", "artifact", "score", "trajectory")
    ):
        raise ValueError("pilot checks incomplete")
    return {
        "manifest": read(root / "manifest.sha256"),
        "unit": unit,
        "sample": vars(s),
        "score_sha256": sha(score_raw),
        "evidence": str(relative),
        "evidence_sha256": sha(raw),
        "advance": advance,
    }


def approve(root, unit, case, evidence, *, advance=False):
    samples = partition(read(root / "schedule.json"))[unit]
    (s,) = (s for s in samples if s.case == case)
    freeze(root / s.path / "pilot.json", decision(root, unit, s, evidence, advance))


def candidates(
    root, units, progress, blocked, validated=(), denied=(), *, direct=True
):
    """Fill ready units up to available capacity by default; gate on single-sample pilots only when direct=False."""
    pilots, bulk, status = [], [], {}
    for unit, samples in units.items():
        b = samples[0].dataset
        waiting = [s for s in samples if s in progress.waiting[b]]
        attempts = len(samples) - len(waiting)
        state = "ready"
        if direct:
            state = "direct"
        elif unit in validated:
            state = "approved"
        for s in () if state in ("direct", "approved") else samples:
            if s in progress.waiting[b]:
                break
            if s in progress.quarantine:
                continue
            if s not in progress.scores:
                state = "running"
                break
            path = root / s.path / "pilot.json"
            if not path.exists():
                state = "review"
                break
            try:
                record = read(path)
                if record != decision(
                    root, unit, s, record["evidence"], record["advance"]
                ):
                    raise ValueError("pilot approval changed")
            except (OSError, KeyError, ValueError, TypeError):
                state = "invalid_evidence"
                break
            if not record["advance"]:
                state = "approved"
                break
        if state == "ready" and attempts >= 3:
            state = "exhausted"
        if unit in denied:
            state = "invalid_evidence"
        paused = (
            unit in denied
            or b in blocked
            or (root / "unit-holds" / sha(unit.encode())).exists()
        )
        status[unit] = {
            "state": state,
            "attempts": attempts,
            "waiting": len(waiting),
            "blocked": paused,
        }
        if paused or not waiting:
            continue
        if state in ("direct", "approved"):
            bulk.append((b, waiting, True, False, attempts))
        elif state == "ready":
            pilots.append((b, waiting[:1], False, False, attempts))
    return pilots + bulk, status
