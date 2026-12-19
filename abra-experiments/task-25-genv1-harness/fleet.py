"""Share slots by actual demand, including pilots and the corrected DSH suffix."""

import json
import os
import time
from datetime import datetime

from coordinator import (
    END,
    HERE,
    KD,
    OBS,
    PEER,
    abra,
    allocation,
    desired,
    grade,
    ledger,
    read,
    require,
    sha,
)

LABELS = (
    "swap",
    "dsh-kd",
    "dsh-gen",
    "terminal-kd",
    "terminal-gen",
    "mini-kd",
    "mini-gen",
    "agy-kd",
    "agy-gen",
)
LIMITS = {"slots": 128, "verification_slots": 8, "sandbox_slots": 136}
PILOT = {"slots": 1, "verification_slots": 1, "sandbox_slots": 1}


def cohort(k):
    if k == "swap":
        return HERE / "t25-swap/t25-swap-main", HERE / "t25-swap/checks"
    h, m = k.split("-")
    root = HERE / ("t25-" + h)
    return root / ("t25-" + k), root / "checks" / m


def state(k):
    b, c = cohort(k)
    path = b.parent / "allocation.json"
    charge = (
        allocation.charge(read(path)[b.name])
        if path.exists()
        else dict(allocation.ZERO)
    )
    exists = (c / "launch.json").exists() and (b / "status.json").exists()
    s = read(b / "status.json") if exists else {}
    start = (c / "starting").exists() and not exists
    if start:
        for x, v in PILOT.items():
            charge[x] = max(v, charge[x])
    stale = (
        not exists or time.time() - datetime.fromisoformat(s["at"]).timestamp() > 180
    )
    admitted = (c / "expanded.json").exists() and not k.startswith("dsh-")
    finished = (
        exists
        and s["scored"] + s["quarantined"]
        == (1 if k.startswith("dsh-") else s["planned"])
        and not s["reserved_runs"]
    )
    if admitted:
        proof = read(c / "expanded.json")
        for name, field in [("pilot", "proof"), ("journal", "journal")]:
            require(proof[field] == sha((c / (name + ".json")).read_bytes()))
    hold = (
        (c / "manual").exists()
        or bool(s.get("holds"))
        or bool(s.get("unknown"))
        or any(x["paused"] for x in s.get("isolation", {}).values())
    )
    return charge, {
        "admitted": admitted,
        "finished": finished,
        "hold": hold,
        "stale": stale,
        "exists": exists,
        "starting": start,
        "pending": (c / "requested").exists() and not exists and not start,
        "at": s.get("at"),
        "answers": s.get("reserved", {}).get("answer", 0),
        "verifying": s.get("reserved", {}).get("verify", 0),
        "backlog": s.get("verify_backlog", 0),
        "scored": s.get("scored", 0),
        "quarantined": s.get("quarantined", 0),
        "waiting": sum(s.get("waiting", {}).values()),
    }


def targets(info, paused):
    vleft = LIMITS["verification_slots"]
    waiting = LIMITS["slots"]
    for row in info.values():
        if row["starting"] or row["pending"]:
            vleft -= 1
            waiting -= 1
        row["want"] = (
            0
            if (
                not row["admitted"]
                or paused
                or row["finished"]
                or row["stale"]
                or row["hold"]
            )
            else row["waiting"] + row["answers"]
        )
    ver = {k: 0 for k in info}
    # First let each pilot or busy column verify one. Any remaining slots
    # are assigned to actual backlogs, with the Pi intervention first.
    for k, r in info.items():
        if (
            vleft
            and r["exists"]
            and not r["finished"]
            and (r["verifying"] or r["backlog"])
        ):
            ver[k] = 1
            vleft -= 1
    for k, r in info.items():
        n = min(vleft, max(0, r["backlog"] + r["verifying"] - ver[k]))
        ver[k] += n
        vleft -= n
    # A shared 1214 service becomes slower at higher load. Keep its first
    # 80 requests in harness order and borrow unused capacity if GenV1
    # has no work left for those slots. Keep running answers charged below.
    gen = sum(r["want"] for k, r in info.items() if not k.endswith("-kd"))
    limit = max(80, waiting - gen)
    for k, r in info.items():
        if k.endswith("-kd"):
            r["unlimited"] = r["want"]
            r["want"] = min(limit, r["want"])
            limit -= r["want"]
    return desired(info, waiting), ver


def tick():
    peer = allocation.totals(read(PEER.parent / "allocation.json"))
    require(all(peer[k] <= n for k, n in LIMITS.items()))
    closed = time.time() >= END
    paused = grade.quota(KD).paused()
    charged, info = {}, {}
    for k in LABELS:
        charged[k], info[k] = state(k)
    want, ver = targets(info, paused or closed)
    for k, row in info.items():
        if not row["exists"] or (row["finished"] and not k.startswith("dsh-")):
            continue
        if (
            not row["admitted"]
            and not row["finished"]
            and (cohort(k)[1] / "supplement").exists()
        ):
            continue

        def room(key, k=k):
            return max(
                0, LIMITS[key] - sum(x[key] for name, x in charged.items() if name != k)
            )

        v = min(ver[k], room("verification_slots"), room("sandbox_slots"))
        a = min(want[k], room("slots"), room("sandbox_slots") - v)
        # Keep running answers in the physical sandbox budget. Otherwise
        # reducing admission could block independent verification until the
        # last busy solver exits. The service limit governs new answers.
        goal = a
        if row["admitted"] and row["answers"] > goal:
            a = min(row["answers"], room("slots"), room("sandbox_slots") - v)
        cap = {
            "slots": a,
            "verification_slots": v,
            "sandbox_slots": a + v,
            "service_slots": goal,
            "judge_workers": 1,
        }
        if row["finished"]:
            cap = dict(allocation.ZERO)
        b, _c = cohort(k)
        with allocation.transaction(b.parent) as (data, _):
            rec = data[b.name]
            if any(x != allocation.ZERO for x in rec.values()):
                rec["target"] = cap
                row["grant"] = [a, v]
                row["refill_limit"] = goal
            charged[k] = allocation.charge(rec)
    limits = {k: sum(x[k] for x in charged.values()) for k in LIMITS}
    require(all(limits[k] <= n for k, n in LIMITS.items()))
    with (OBS / "dispatch.jsonl").open("a") as f:
        print(
            json.dumps(
                {
                    "at": abra.now(),
                    "closed": closed,
                    "paused": paused,
                    "peer": peer,
                    "charged": limits,
                    "columns": info,
                }
            ),
            file=f,
        )
    return not any(limits.values()) and all(x["finished"] for x in info.values())


def reserve(label):
    b, c = cohort(label)
    require((b / "config.json").exists() and not (c / "launch.json").exists())
    (c / "requested").touch()
    while time.time() < END:
        with ledger.locked(OBS / "tick"):
            active = {k: state(k)[0] for k in LABELS}
            limits = {t: sum(r[t] for r in active.values()) for t in LIMITS}
            if all(limits[t] + PILOT[t] <= v for t, v in LIMITS.items()):
                require(not grade.quota(KD).paused())
                (c / "starting").touch()
                return
        time.sleep(8)
    raise TimeoutError


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(OBS):
        while True:
            with ledger.locked(OBS / "tick"):
                if tick():
                    break
            time.sleep(8)
