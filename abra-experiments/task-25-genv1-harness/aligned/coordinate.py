"""Continue the existing live allocator across checked campaign transitions."""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import traceback
import json
import pace
import continuation as cont
import study

from study import abra, read, require, ledger

base_state = pace.state
base_advance = pace.advance


def routed(label):
    if label in cont.ROUTES:
        b, c = cont.cohort(label)
        if (c / "switch.json").is_file():
            return b, c
    return study.cohort(label)


def state(label, now):
    # Pace reads a single epoch for the controller and its allocation. A switch
    # is only published after the old allocation has been acknowledged at zero.
    r, charged, metrics = base_state(label, now)
    b, c = pace.cohort(label)
    if label in cont.ROUTES and (c / "switch.json").exists():
        s = read(b / "status.json")
        previous = read(study.cohort(label)[1] / "readback.json")
        require(previous["kept"] + s["planned"] == 113)
        r["epoch"] = "resume"
        r["scored"] += previous["kept"]
        r["done"] = s["scored"] == s["planned"] and not s["reserved_runs"]
        if not (c / "pilot.json").is_file():
            sent = any(b.glob("runs/*/receipt.json"))
            r["admitted"] = not sent and not r["answers"] and not s["scored"]
            r["waiting"] = min(r["waiting"], 1) if r["admitted"] else 0
    elif label in cont.ROUTES and (c / "drain.json").is_file():
        require(not any([r["answers"], r["verifying"], r["backlog"], r["unknown"]]))
        r.update(
            done=True,
            hold=True,
            waiting=0,
            admitted=False,
            stale=False,
            epoch="drained",
        )
    return r, charged, metrics


def advance(prev, metrics, now, active, ceiling):
    if ceiling and prev.get("limit") == 0:
        return dict(
            limit=min(ceiling, 2),
            time=now,
            change="observe",
            sample=metrics,
            active=active,
        )
    result = base_advance(prev, metrics, now, active, ceiling)
    # At one or two active solvers the ten-header window can stay empty of
    # decisions despite long, successful streams. Test a single extra slot
    # after a healthy window. All congestion and drain signals take precedence.
    if (
        result.get("time") != now
        or result["change"] != "observe"
        or active < result["limit"]
    ):
        return result
    if (
        result["limit"] <= 4
        and result["limit"] < ceiling
        and (
            metrics["requests"] >= 3
            and metrics["long"] >= 2
            and not metrics["errors"]
            and not metrics["wait60"]
            and not metrics["stream300"]
            and metrics["h50"] < 5
            and metrics["h95"] < 20
            and metrics["rate"] >= 0.7 * (prev.get("sample", {}).get("rate") or 0)
        )
    ):
        result.update(change="raise", limit=result["limit"] + 1)
    return result


def tick(account, apply):
    aliases = {k: routed(k) for k in study.LABELS}
    pace.cohort = aliases.__getitem__
    pace.state = state
    pace.advance = advance
    return pace.tick(account, apply)


def run():
    log = pace.LOG
    with ledger.locked(log), ThreadPoolExecutor(1) as executor:
        last = json.loads((log / "dispatch.jsonl").read_text().splitlines()[-1])
        account = last["account"]
        require(datetime.fromisoformat(account["at"]).timestamp() <= time.time())
        future = executor.submit(pace.scan)
        while True:
            try:
                if future and future.done():
                    f, future = future, None
                    next_scan = time.time() + 120
                    account = f.result()
                    next_scan = time.time() + 900
                if not future and time.time() >= next_scan:
                    future = executor.submit(pace.scan)
                if tick(account, True):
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
    if "check" in sys.argv:
        tick(dict(other=0, at=abra.now()), False)
    else:
        run()
