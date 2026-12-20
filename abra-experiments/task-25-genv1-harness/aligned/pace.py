"""Coordinate answers across controllers. Reduce admission without interrupting active runs."""

import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from math import ceil

from study import (
    LABELS,
    MODELS,
    OUT,
    abra,
    allocation,
    cohort,
    encoded,
    grade,
    inventory,
    ledger,
    read,
    require,
    sha,
    write,
)

LOG = OUT / "dispatch"
SERVICES = ("bio", "kd")


def quant(v, f=0.5):
    return round(sorted(v)[ceil(f * len(v)) - 1], 2) if v else None


def state(k, now):
    b, c = cohort(k)
    charge = allocation.charge(read(b.parent / "allocation.json")[b.name])
    s = read(b / "status.json")
    m = read(c / "latest.json") if (c / "latest.json").exists() else {}
    a, v = (s["reserved"].get(t, 0) for t in ("answer", "verify"))
    gate = OUT / "checks" / (k.split("-")[0] + "-admission.json")
    visible = sum(
        bool(r.get("first"))
        and r["run"] in s["reserved_runs"]
        and not r.get("error")
        and now - r["sampled"] < 140
        for r in m.get("sessions", {}).values()
    )
    obs = dict(
        at=s["at"],
        answers=a,
        verifying=v,
        queue=s["states_by_lane"].get("answer", {}).get("queued", 0),
        visible=visible,
        backlog=s["verify_backlog"],
        waiting=sum(s["waiting"].values()),
        scored=s["scored"],
        quarantine=s["quarantined"],
        unknown=len(s["unknown"]),
        unobserved=s["unobserved"],
        dispatchable=s["dispatchable"],
        reason=s["idle_reason"],
        stale=now - datetime.fromisoformat(s["at"]).timestamp() > 180,
        hold=bool(
            (c / "manual").exists()
            or s["holds"]
            or s["unknown"]
            or any(x["paused"] for x in s["isolation"].values())
        ),
        admitted=(c / "pilot.json").is_file()
        and gate.is_file()
        and bool(read(gate))
        and all(
            (OUT / "checks" / (h + "-wire.json")).is_file()
            for h in ("pi", "dsh", "mini", "agy")
        ),
        done=s["scored"] + s["quarantined"] == 113 and not s["reserved_runs"],
    )
    return obs, charge, m


def metrics(data, now):
    points = [
        p
        for d in data
        for p in d.get("points", {}).get("deepswe", [])
        if p[0] > now - 300
    ]
    sessions = [
        x
        for d in data
        for x in d.get("sessions", {}).values()
        if not x.get("error") and now - x["sampled"] < 140
    ]
    headers = [p[2] for p in points if p[1] == "h"]
    waiting = [
        x["sampled"] - x["pending"]
        for x in sessions
        if x.get("pending") and not x.get("header")
    ]
    stream = [
        x["sampled"] - x["header"]
        for x in sessions
        if x.get("pending") and x.get("header")
    ]
    errors = sum(p[1] == "h" and (p[3] or 0) >= 400 for p in points)
    speed = [
        p[2] / p[3] for p in points if p[1] == "r" and (p[2] or 0) >= 500 and p[3] > 0
    ]
    resp = [p[2] for p in points if p[1] == "r"]
    return dict(
        h50=quant(headers),
        h95=quant(headers, 0.95),
        requests=len(headers),
        errors=errors,
        wait=len(waiting),
        wait60=sum(v >= 60 for v in waiting),
        stream=len(stream),
        stream300=sum(v >= 300 for v in stream),
        responses=len(resp),
        missing=resp.count(None),
        output_s=round(sum(t or 0 for t in resp) / 300, 1),
        long=len(speed),
        rate=quant(speed),
        r10=quant(speed, 0.10),
    )


def advance(prev, m, now, active, ceiling):
    # A full observation interval after changing the limit. Use measured plateaus,
    # not a hard cutoff on absolute decode rate across different backends.
    cap = min(prev.get("limit", 10), ceiling)
    fast_alarm = m["errors"] >= max(3, 0.04 * m["requests"]) or m["wait60"] >= max(
        2, 0.1 * active
    )
    elapsed = now - prev.get("time", 0)
    if elapsed < 300 and not (fast_alarm and elapsed > 100):
        return dict(prev, limit=cap)
    head = m["h50"] or 0
    tail = m["h95"] or 0
    enough = m["long"] >= 5 and m["requests"] >= 10
    base = prev.get("sample", {})
    lag = head >= 8 or tail >= 35 or m.get("stream300", 0) >= max(3, 0.25 * active)
    slow = enough and m["rate"] < 0.7 * (base.get("rate") or 0)
    flat = base.get("output_s", 0) > 0 and m["output_s"] < 1.06 * base["output_s"]
    grew = prev.get("change") == "raise"
    if fast_alarm or (lag and (head >= 13 or flat or slow)) or (grew and slow and flat):
        why = "drain"
        cap = min(ceiling, max(2, int(cap * 0.75)))
    elif active < 0.65 * cap or not enough:
        why = "observe"
    elif lag or m["wait60"] or head >= 5 or tail >= 20 or (grew and (slow or flat)):
        why = "hold"
    elif cap >= ceiling:
        why = "ceiling"
    else:
        why = "raise"
        cap = min(ceiling, cap + min(14, ceil(cap * 0.62)))
    return dict(time=now, limit=cap, change=why, sample=m, active=active)


def goals(info, limits, stop):
    left = dict(limits)
    ver = {k: 0 for k in info}
    free = 8
    for k, r in info.items():
        if r["verifying"] or r["backlog"]:
            ver[k] = 1
            free -= 1
    for k, r in info.items():
        add = min(free, max(0, r["verifying"] + r["backlog"] - ver[k]))
        ver[k] += add
        free -= add
    for k, r in info.items():
        t = k.split("-")[1]
        left[t] -= r["answers"]
    for k, r in info.items():
        t = k.split("-")[1]
        blocked = stop or r["done"] or not r["admitted"] or r["stale"] or r["hold"]
        more = 0 if blocked else min(max(left[t], 0), r["waiting"])
        r["want"] = r["answers"] + more if not blocked else 0
        if left[t] < 0:
            # The excess drains wherever departures occur, without canceling runs.
            r["want"] = max(0, r["want"] + left[t])
        r["checks"] = ver[k]
        left[t] -= more


def grant(info, charges, limits):
    for k, r in info.items():
        t = k.split("-")[1]

        def room(dim, budget, service=False, k=k, t=t):
            return max(
                0,
                budget
                - sum(
                    x[dim]
                    for u, x in charges.items()
                    if k != u and (not service or u.endswith(t))
                ),
            )

        v = min(r["checks"], room("verification_slots", 8), room("sandbox_slots", 136))
        avail = min(room("slots", 128), room("sandbox_slots", 136) - v)
        a = min(r["want"], avail, room("service_slots", limits[t], True))
        physical = min(avail, max(a, r["answers"]))
        cap = dict(
            slots=physical,
            service_slots=a,
            verification_slots=v,
            sandbox_slots=physical + v,
            judge_workers=1,
        )
        if r["done"]:
            cap = dict(allocation.ZERO)
        b, _ = cohort(k)
        with allocation.transaction(b.parent) as (data, _):
            rec = data[b.name]
            if not r["done"] and any(x != allocation.ZERO for x in rec.values()):
                rec["target"] = cap
            charges[k] = allocation.charge(rec)
            r["grant"] = rec["target"]["service_slots"]
            r["charged"] = charges[k]["slots"]
            r["verification_limit"] = rec["target"]["verification_slots"]
    total = {d: sum(x[d] for x in charges.values()) for d in allocation.ZERO}
    require(
        total["slots"] <= 128
        and total["sandbox_slots"] <= 136
        and total["verification_slots"] <= 8
    )
    return total


def scan():
    started = abra.now()
    active = {r["runId"] for r in inventory.scan()}
    ours = {p.parent.name for p in OUT.glob("**/runs/*/receipt.json")}
    return dict(
        at=abra.now(),
        started=started,
        active=len(active),
        other=len(active - ours),
        digest=sha(encoded(sorted(active))),
    )


def tick(account, apply):
    now = time.time()
    control = read(LOG / "control.json")
    prior = read(LOG / "state.json") if (LOG / "state.json").exists() else {}
    info, charges, cache = {}, {}, {}
    for k in LABELS:
        info[k], charges[k], cache[k] = state(k, now)
    paused = any(grade.quota(v).paused() for v in MODELS.values())
    stop = (
        paused
        or control.get("stop")
        or account["other"] > 128
        or now - datetime.fromisoformat(account["at"]).timestamp() > 3600
    )
    current, load, limits = {}, {}, {}
    for t in SERVICES:
        cols = [k for k in LABELS if k.endswith(t)]
        m = metrics([cache[k] for k in cols], now)
        active = sum(info[k]["answers"] for k in cols)
        load[t] = m
        current[t] = advance(
            prior.get(t, {}),
            m,
            now,
            active + control[t]["other"],
            control[t]["ceiling"],
        )
        limits[t] = min(
            control[t]["ceiling"], max(1, current[t]["limit"] - control[t]["other"])
        )
    goals(info, limits, stop)
    if not apply:
        return print(
            limits, load, {k: (v["want"], v["checks"]) for k, v in info.items()}
        )
    totals = grant(info, charges, limits)
    write(LOG / "state.json", encoded(current), replace=True)
    record = dict(
        at=abra.now(),
        account=account,
        quota=paused,
        blocked=bool(stop),
        budget=control,
        limits=limits,
        decisions={k: v["change"] for k, v in current.items()},
        load=load,
        charged=totals,
        columns=info,
    )
    with (LOG / "dispatch.jsonl").open("a") as f:
        print(json.dumps(record, separators=(",", ":")), file=f, flush=True)
    return all(r["done"] for r in info.values()) and not totals["sandbox_slots"]


def run():
    with ledger.locked(LOG), ThreadPoolExecutor(1) as executor:
        acc = scan()
        future = None
        next_scan = time.time() + 900
        while True:
            try:
                if future and future.done():
                    f, future = future, None
                    next_scan = time.time() + 120
                    acc = f.result()
                    next_scan = time.time() + 900
                if not future and time.time() >= next_scan:
                    future = executor.submit(scan)
                if tick(acc, True):
                    return
            except Exception as exc:
                print(
                    abra.now(),
                    type(exc).__name__,
                    [
                        (f.name, f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)[-5:]
                    ],
                    flush=True,
                )
            time.sleep(12)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 1:
        run()
    elif sys.argv[1] == "check":
        tick(dict(other=0, at=abra.now()), False)
    elif sys.argv[1] == "limits":
        bio, kd, other_bio, other_kd = map(int, sys.argv[2:])
        require(
            0 <= bio <= 128
            and 0 <= kd <= 128
            and 0 <= other_bio <= 12
            and 0 <= other_kd <= 12
        )
        write(
            LOG / "control.json",
            encoded(
                dict(
                    bio=dict(ceiling=bio, other=other_bio),
                    kd=dict(ceiling=kd, other=other_kd),
                )
            ),
            replace=True,
        )
