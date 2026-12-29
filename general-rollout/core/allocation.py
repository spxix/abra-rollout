"""Move only released capacity. The last applied grant survives a controller crash."""

from contextlib import contextmanager
import fcntl
import json
import os
from backends.abra import now, require
from .files import encoded, read, write, freeze
from .units import CAPACITY, resize

ZERO = dict.fromkeys(CAPACITY, 0)
# Larger campaigns opt in through their own limits. Keep the standard preset intact.
MAX_CAPACITY = dict(
    CAPACITY,
    slots=700,
    verification_slots=32,
    judge_workers=32,
    service_slots=732,
    sandbox_slots=732,
)


def usage(snapshot):
    a, v = (snapshot["reserved"].get(k, 0) for k in ("answer", "verify"))
    j = snapshot["judge_reserved"]
    return dict(
        slots=a,
        verification_slots=v,
        sandbox_slots=a + v,
        # Use the controller's admission decision. Older snapshots charged both.
        service_slots=a + j if snapshot.get("shared_service", True) else 0,
        judge_workers=j,
    )


def charge(rec):
    return {
        k: max(rec["target"][k], rec["applied"][k], rec["retained"][k])
        for k in CAPACITY
    }


def totals(state):
    return {k: sum(charge(rec)[k] for rec in state.values()) for k in CAPACITY}


def init(root, batches, limits):
    require(
        limits.keys() == CAPACITY.keys()
        and all(v <= MAX_CAPACITY[k] for k, v in resize({}, limits).items())
    )
    freeze(root / "limits.json", dict(batches=list(batches), limits=limits))
    if not (root / "allocation.json").exists():
        freeze(
            root / "allocation.json",
            {n: dict(target=ZERO, applied=ZERO, retained=ZERO) for n in batches},
        )


def bound_for(root):
    original = read(root / "limits.json")
    amendment = root / "capacity-change.json"
    if not amendment.exists():
        return original
    change = read(amendment)
    require(change["campaign"] == read(root / "experiment.sha256"))
    require(change["before"] == original)
    limits = change["limits"]
    require(limits.keys() == CAPACITY.keys())
    require(all(original["limits"][k] <= v <= MAX_CAPACITY[k]
                for k, v in resize({}, limits).items()))
    return dict(original, limits=limits)


@contextmanager
def transaction(root):
    with (root / "allocation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        bound = bound_for(root)
        state = read(root / "allocation.json")
        require(list(state) == bound["batches"])
        previous = encoded(state)
        yield state, bound["limits"]
        if previous != encoded(state):
            occupied = totals(state)
            require(all(n <= bound["limits"][k] for k, n in occupied.items()))
            write(root / "allocation.json", encoded(state), replace=True)
            with (root / "allocations.jsonl").open("a") as out:
                print(
                    json.dumps(dict(at=now(), occupied=occupied, batches=state)),
                    file=out,
                    flush=True,
                )
                os.fsync(out.fileno())


def grant(root, changes):
    with transaction(root) as (state, limits):
        for name, update in changes.items():
            rec = state[name]
            rec["target"] = resize(rec["target"], update)
        return totals(state)


def acquire(batch, snapshot=None, *, done=False):
    # Snapshot describes the interval just closed. Only this batch controller
    # (holding its experiment lock) can acknowledge a reduction.
    with transaction(batch.parent) as (state, limits):
        rec = state[batch.name]
        if snapshot is None:
            # After a crash there is no end-of-tick occupancy observation.
            # A receipt could have been written under any part of the last grant.
            rec["retained"] = {
                k: max(rec["applied"][k], rec["retained"][k]) for k in CAPACITY
            }
        else:
            require(snapshot["applied_capacity"] == rec["applied"])
            rec["retained"] = usage(snapshot)
        if done:
            require(snapshot is not None and rec["retained"] == ZERO)
            rec["target"] = ZERO
        rec["applied"] = rec["target"]
        return rec["applied"]
