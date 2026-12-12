"""Choose ready samples in caller order, including while another pilot awaits grading."""

import json

TERMINAL = {"COMPLETED", "FAILED", "CANCELED", "CANCELLED", "TIMED_OUT", "TERMINATED"}


def grading_workers(config):
    n = config.get("grading_workers", 16)
    if type(n) is not int or n < 1:
        raise ValueError("grading_workers must be a positive integer")
    return n


def external_runs(out, config, own, runs):
    """Recognize only uniquely receipted sibling Runs under this account."""
    peers, unknown = {}, []
    for run in runs:
        rid = run["runId"]
        if rid in own or run["status"] in TERMINAL:
            continue
        try:
            roots = [out.parent]
            for relative in config.get("verification_peer_dirs", []):
                base = (out.parent / relative).resolve()
                if not base.is_relative_to(out.parent.resolve()):
                    raise ValueError("invalid verification directory")
                roots.append(base)
            (path,) = (
                p for base in roots for p in base.glob(f"*/runs/{rid}/receipt.json")
            )
            sibling = path.parents[2]
            receipt = json.loads(path.read_bytes())
            other = json.loads((sibling / "config.json").read_bytes())
            if (
                sibling != out
                and (sibling.parent == out.parent or receipt["kind"] == "verify")
                and path.resolve() == path
                and receipt["run_id"] == rid
                and receipt["experiment"] == sibling.name
                and all(
                    config[k] and other[k] == config[k] == receipt[k]
                    for k in ("owner", "tenant")
                )
                and all(other[k] == receipt[k] for k in ("commit", "image"))
                and len(receipt["ids"]) == len(receipt["inputs"])
                and set(receipt["ids"]) == receipt["inputs"].keys()
                and receipt["ids"]
            ):
                peers[rid] = receipt
                continue
        except (OSError, ValueError, KeyError, TypeError):
            pass
        unknown.append(rid)
    return peers, unknown


def allocate(groups, free, *, tools=None, tool_free=0):
    chosen = []
    for name, pending, validated, checking, attempts in groups:
        if free <= 0:
            break
        if not validated and (checking or attempts >= 3):
            continue
        n = free if validated else 1
        if tools is not None and name in tools:
            n = min(n, tool_free)
        take = pending[:n]
        if tools is not None and name in tools:
            tool_free -= len(take)
        if take:
            chosen.append((name, take))
            free -= len(take)
    return chosen


def capacities(config, ceiling=None, *, allow_zero=False):
    """Sandbox budgets allocated to this experiment. Local workers use neither."""
    answers = config["slots"]
    checks = config.get("verification_slots", 16)
    total = config.get("sandbox_slots")
    for key, value in (
        ("slots", answers),
        ("verification_slots", checks),
        ("sandbox_slots", total),
    ):
        if key == "sandbox_slots" and value is None:
            continue
        if type(value) is not int or value < (0 if allow_zero else 1):
            raise ValueError(f"invalid {key}")
    budget = min(total, answers + checks) if total is not None else answers + checks
    return min(answers, ceiling or answers), checks, budget


def dispatch(groups, pending, limits, busy, held, *, tools=None, tool_free=0):
    """Count queued and uncertain receipts in their own lane and the shared total."""
    answers, checks, total = limits
    room = max(0, total - busy - held)
    if tools is not None:
        pending = pending[:tool_free]
    ready = pending[: min(room, max(0, checks - held))]
    # Under a tight physical budget let one waiting verifier progress, then
    # refill answers first. Unused capacity remains available to either lane.
    reserve = int(bool(ready) and not held)
    waves = allocate(
        groups,
        min(room - reserve, max(0, answers - busy)),
        tools=tools,
        tool_free=tool_free - reserve,
    )
    remaining = room - sum(len(ids) for _, ids in waves)
    if tools is not None:
        remaining = min(
            remaining, tool_free - sum(len(ids) for b, ids in waves if b in tools)
        )
    return waves, ready[:remaining]
