"""Reconcile cross-campaign activity with immutable receipts, including replay runs."""
from collections import Counter
from batch import HERE, PRIVATE, read, require, freeze, encoded, sha, ledger, campaign, root_for
from core import inventory, allocation, build, grade
from backends import abra, platform
from core.dispatch import TERMINAL
from core.files import write
from core.errors import RolloutError
from concurrent.futures import ThreadPoolExecutor
import urllib.parse


def receipts(active, cfg, exclude=()):
    ids = {x["runId"] for x in active}
    rejected = {x["runId"] for x in active if x["status"]=="RESERVED_413"}
    require(len(ids) == len(active))
    found = {}
    for r in HERE.glob("t29-b*/runtime.json"):
        r = r.parent
        for base in [r, r / "checks/office-replay"]:
            folders=list(base.glob("*/runs"))
            if rejected and base==r:
                folders.extend(base.glob("*/unaccepted"))
            for directory in folders:
                for path in directory.iterdir():
                    if path.name not in ids:
                        continue
                    if directory.name=="unaccepted":
                        require(path.name in rejected)
                        rejected_verifier(directory.parent,path.name)
                    rid = path.name
                    b = directory.parent
                    require(rid not in found and r not in exclude and path.resolve() == path)
                    rec = read(path / "receipt.json")
                    other = read(b / "config.json")
                    require(rec["run_id"] == rid and rec["experiment"] == b.name)
                    require(rec["kind"] in (["answer", "verify"] if base == r else ["verify"]))
                    require(rec["ids"] and len(rec["ids"]) == len(rec["inputs"])
                            and set(rec["ids"]) == rec["inputs"].keys())
                    require(all(cfg[k] and rec[k] == cfg[k] == other[k]
                                for k in ("owner", "tenant", "commit", "image")))
                    found[rid] = r.name
    require(set(found) == ids)
    require(all(x.get("commit",cfg["commit"]) == cfg["commit"] for x in active))
    return found


def scan(cfg, exclude=(), full=False):
    # After a complete inventory, reconcile all prior live UUIDs and every
    # subsequent page up to the previous head, including overlaps.
    previous = PRIVATE/"account"/"cursor.json"
    with ledger.locked(previous.parent):
        started = abra.now()
        if full or not previous.exists():
            rows = abra.cli("list","--all")
            require(len({x["runId"] for x in rows}) == len(rows))
            live = [x for x in rows if x["status"] not in TERMINAL]
        else:
            old = read(previous)
            rows = []
            page = "runs"
            seen = set()
            while True:
                data = platform.get(page)
                rows.extend(data["runs"])
                if any(v["runId"] == old["head"] for v in data["runs"]):
                    break
                cursor = data["cursor"]
                require(cursor and cursor not in seen)
                seen.add(cursor)
                page = "runs?" + urllib.parse.urlencode({"cursor":cursor})
            require(len({x["runId"] for x in rows}) == len(rows))
            live = [x for x in rows if x["status"] not in TERMINAL]
            missing = set(old["active"]) - {x["runId"] for x in rows}
            def status(rid):
                v = abra.cli("status",rid,"--json")
                require(v["runId"] == rid)
                return dict(runId=rid, status=v["status"])
            with ThreadPoolExecutor(8) as pool:
                live.extend(x for x in pool.map(status,missing) if x["status"] not in TERMINAL)
        owned = receipts(live,cfg,exclude)
        stamp = dict(at=abra.now(),started=started,head=rows[0]["runId"],active=sorted(owned),
                     counts=dict(Counter(owned.values())),pages_rows=len(rows))
        write(previous,encoded(stamp),replace=True)
        print(stamp["at"],"account",stamp["counts"],len(rows),flush=True)
        return live


if __name__ == "__main__":
    from subscription import setup, failure
    import sys
    try:
        r = setup(2)
        c = read(r/"runtime.json")
        scan(c,full=True)
    except Exception as e:
        failure(e)
        sys.exit(1)


def rejected_verifier(b,rid):
    """A known oversize rejection still owns its verification slot until recovery."""
    folder=b/"runs"/rid
    if not folder.exists():
        folder=b/"unaccepted"/rid
        audit=b/"verify-transport"/rid
        require((b/"pause-controller").is_file())
        require(read(audit/"staged.json")["proof"]==sha((audit/"transport.json").read_bytes()))
        require(read(audit/"transport.json")["receipt"]==sha((folder/"receipt.json").read_bytes()))
    rec=read(folder/"receipt.json")
    require(b.name.endswith("-contests") and rec["kind"]=="verify" and len(rec["ids"])==1)
    require(not any((folder/p).exists() for p in ("observed.json","settled.json")))
    attempts=[read(p) for p in folder.glob("submit-*.json")]
    require(len(attempts)>=2 and all(not x["accepted"] for x in attempts))
    proof=b/"checks/resume"/rid
    event=read(proof/"failure-1.json")
    first=read(proof/"attempt-1.json")
    require(event["checked_absence"] and not event["accepted"] and event["statuses"]==["413"])
    require(first["absent"]==404 and first["receipt"]==sha(encoded(rec)) and first["kind"]=="verify")
    status=read(b/"status.json")
    charged=allocation.charge(read(b.parent/"allocation.json")[b.name])
    require(rid in status["reserved_runs"] and status["unobserved"]>0)
    require(charged["verification_slots"]>=status["reserved"]["verify"]>0)
    return dict(runId=rid,status="RESERVED_413",commit=rec["commit"])


def current(cfg, exclude=()):
    """Read through the verified idle baseline. Include in-flight prepared receipts."""
    from datetime import datetime
    baseline = read(root_for(1)/"checks/account-5431740752f3.json")
    require(baseline["active"] == 0 and baseline["image"] == cfg["image"])
    since = datetime.fromisoformat(baseline["time"])
    page, cursors, seen = "runs", set(), {}
    started = abra.now()
    while True:
        data = platform.get(page)
        for row in data["runs"]:
            rid = row["runId"]
            if rid in seen:
                require(all(row[k] == seen[rid][k] for k in ("startedAt","commit")))
            seen[rid] = row
        if not data.get("cursor") or max(datetime.fromisoformat(x["startedAt"]) for x in data["runs"]) < since:
            break
        cursor = data["cursor"]
        require(cursor not in cursors)
        cursors.add(cursor)
        page = "runs?" + urllib.parse.urlencode({"cursor":cursor})
    old = read(HERE/"checks/handoff-2026-12-22T16-29-14.json")
    pending = set(old["runs"]) if isinstance(old["runs"],dict) else set(read(HERE.parents[1]/"abra-ops/state.json")["tasks"][HERE.name]["active_runs"])
    pending.update(read(HERE.parents[1]/"abra-ops/state.json")["tasks"][HERE.name]["unconfirmed_runs"])
    reservations={}
    for path in HERE.glob("t29-b*/t29-*/status.json"):
        for rid in read(path)["reserved_runs"]:
            require(rid not in reservations)
            reservations[rid]=path.parent
    pending.update(reservations)
    pending.update(rid for rid,row in seen.items() if row["status"] not in TERMINAL)
    def status(rid):
        try:
            v = abra.cli("status",rid,"--json")
        except RolloutError as e:
            if e.http_status!=404 or rid in seen or rid not in reservations:
                raise
            return rejected_verifier(reservations[rid],rid)
        require(v["runId"] == rid)
        return dict(runId=rid, status=v["status"],commit=seen.get(rid,cfg)["commit"])
    with ThreadPoolExecutor(10) as pool:
        live = [x for x in pool.map(status,sorted(pending)) if x["status"] not in TERMINAL]
    owned = receipts(live,cfg,exclude)
    stamp = dict(at=abra.now(),started=started,active=sorted(owned),rechecked=len(pending),
                 counts=dict(Counter(owned.values())),seen=len(seen))
    held=[x["runId"] for x in live if x["status"]=="RESERVED_413"]
    if held:stamp.update(reserved_not_received=held)
    freeze(HERE/"checks"/("scan-"+sha(encoded(stamp))[:12]+".json"),stamp)
    print(stamp["at"],"verified",stamp["counts"],len(pending),len(seen),flush=True)
    return live
