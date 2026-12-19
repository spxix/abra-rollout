"""One allowance across independent immutable batch controllers. Retain until acknowledged."""

import json
import os
import sys
import time
from datetime import datetime

from experiment import (
    HERE,
    KD,
    PEER,
    abra,
    allocation,
    freeze,
    grade,
    ledger,
    read,
    require,
    sha,
)
from gates import cohort, pilot
from native import preflight

LABELS = ("swap", "dsh-kd", "dsh-gen", "mini-kd", "mini-gen")
OBS = HERE / "checks" / "shared"
END = datetime.fromisoformat("2026-12-20T01:50:00+00:00").timestamp()


def accept(label):
    batch, checks = cohort(label)
    with ledger.locked(checks / "approval"):
        pilot(label)
        if (checks / "expanded.json").exists():
            return
        for p in batch.glob("runs/*/receipt.json"):
            st = abra.cli("status", p.parent.name, "--json")
            require(
                st["status"] in ("COMPLETED", "FAILED")
                and st["cleanup"]["state"] == "completed"
            )
        for k in ("controller", "monitor"):
            os.kill(read(checks / "launch.json")[k], 0)
        preflight(checks)
        freeze(
            checks / "expanded.json",
            dict(
                at=abra.now(),
                proof=sha((checks / "pilot.json").read_bytes()),
                journal=sha((checks / "journal.json").read_bytes()),
                coordinator=sha((HERE / "coordinator.py").read_bytes()),
            ),
        )


def desired(counts, capacity):
    """Retain the earlier columns' priority when a pilot or temporary hold clears."""
    answer = {}
    for k, row in counts.items():
        n = min(capacity, row["want"])
        answer[k] = n
        capacity -= n
    return answer


def tick():
    paused = grade.quota(KD).paused()
    closed = time.time() >= END
    peer = allocation.totals(read(PEER.parent / "allocation.json"))
    require(
        peer["slots"] <= 128
        and peer["sandbox_slots"] <= 136
        and peer["verification_slots"] <= 8
    )
    state = {}
    info = {}
    for k in LABELS:
        b, c = cohort(k)
        exists = (b / "status.json").exists() and (c / "launch.json").exists()
        s = read(b / "status.json") if exists else {}
        stale = (
            not exists
            or time.time() - datetime.fromisoformat(s["at"]).timestamp() > 180
        )
        admitted = (c / "expanded.json").exists()
        finished = (
            exists and s["scored"] + s["quarantined"] == 113 and not s["reserved_runs"]
        )
        if admitted:
            proof = read(c / "expanded.json")
            require(
                proof["proof"] == sha((c / "pilot.json").read_bytes())
                and proof["journal"] == sha((c / "journal.json").read_bytes())
            )
        cap = (
            read(b.parent / "allocation.json")[b.name]
            if (b.parent / "allocation.json").exists()
            else None
        )
        charged = allocation.charge(cap) if cap else dict(allocation.ZERO)
        if not admitted and not finished:
            for key in ("slots", "verification_slots"):
                charged[key] = max(charged[key], 1)
            charged["sandbox_slots"] = max(2, charged["sandbox_slots"])
        state[k] = charged
        hold = (
            (c / "manual").exists()
            or bool(s.get("holds"))
            or bool(s.get("unknown"))
            or any(x["paused"] for x in s.get("isolation", {}).values())
        )
        a = s.get("reserved", {}).get("answer", 0)
        v = s.get("reserved", {}).get("verify", 0)
        waiting = sum(s.get("waiting", {}).values())
        want = 0 if finished or hold or closed or paused or stale else a + waiting
        if not admitted and not finished:
            want = 1
        info[k] = dict(
            admitted=admitted,
            finished=finished,
            hold=hold,
            stale=stale,
            at=s.get("at"),
            answers=a,
            verifying=v,
            backlog=s.get("verify_backlog", 0),
            scored=s.get("scored", 0),
            quarantined=s.get("quarantined", 0),
            waiting=waiting,
            want=want,
        )
    # Priorities across harnesses. Within a harness, if only one model has passed
    # its pilot it can use the other column's spare capacity.
    goal = desired(info, 128)
    ver = {k: int(not r["finished"]) for k, r in info.items()}
    extra = 8 - sum(ver.values())
    for k, row in info.items():
        n = min(extra, max(0, row["backlog"] + row["verifying"] - ver[k]))
        if row["admitted"] and not row["finished"]:
            ver[k] += n
            extra -= n
    for k in LABELS:
        row = info[k]
        if row["finished"] or not row["admitted"]:
            continue
        b, c = cohort(k)

        def room(limit, t):
            return max(0, limit - sum(v[t] for key, v in state.items() if key != k))

        v = min(ver[k], room(8, "verification_slots"), room(136, "sandbox_slots"))
        a = min(goal[k], room(128, "slots"), room(136, "sandbox_slots") - v)
        # A reduction must be observed by the controller before another batch can use it.
        cap = dict(
            slots=a,
            verification_slots=v,
            sandbox_slots=a + v,
            service_slots=a + 1,
            judge_workers=1,
        )
        with allocation.transaction(b.parent) as (data, _):
            rec = data[b.name]
            if any(rec[x] != allocation.ZERO for x in rec):
                rec["target"] = cap
                state[k] = allocation.charge(rec)
                row["grant"] = [a, v]
    limits = {
        k: sum(c[k] for c in state.values())
        for k in ("slots", "sandbox_slots", "verification_slots")
    }
    require(
        limits["slots"] <= 128
        and limits["sandbox_slots"] <= 136
        and limits["verification_slots"] <= 8
    )
    with (OBS / "dispatch.jsonl").open("a") as f:
        print(
            json.dumps(
                dict(
                    at=abra.now(),
                    closed=closed,
                    paused=paused,
                    peer=peer,
                    charged=limits,
                    columns=info,
                )
            ),
            file=f,
        )
    return all(r["finished"] for r in info.values())


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "serve":
        with ledger.locked(OBS):
            while not tick():
                time.sleep(8)
    else:
        accept(sys.argv[1])
