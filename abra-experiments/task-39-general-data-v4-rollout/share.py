"""Move released grants between frozen campaigns; each controller retains its own ledger lock."""

from contextlib import contextmanager
import fcntl
import threading
from operate import *

LIMITS = read(CFG)["limits"]
require(
    LIMITS
    == dict(
        slots=256,
        verification_slots=32,
        judge_workers=32,
        service_slots=0,
        sandbox_slots=288,
    )
)


def enrolled():
    roots = {p.parent for p in HERE.glob("t39-*/admission.json")}
    for path in HERE.glob("t39-*/allocation.json"):
        if path.parent not in roots:
            require(allocation.totals(read(path)) == allocation.ZERO)
    return sorted(roots, key=lambda root: root.name)


REVIEW_WORKERS = 16
SCHEDULER = sha(Path(__file__))


def review_active():
    with (HERE / "balance/review.lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


@contextmanager
def review_lease():
    """Keep the grant through child exit, including a lost parent process."""
    with (HERE / "balance/review.lock").open("a") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        for root in enrolled():
            batch = root / (root.name + "-carbon")
            if not (batch / "evaluation.json").is_file():
                require(
                    read(HERE / "balance" / (root.name + ".scheduler")) == SCHEDULER
                )
        while True:
            try:
                if balance() == REVIEW_WORKERS:
                    break
            except BlockingIOError:
                pass
            time.sleep(2)
        yield (lease.fileno(),)


def balance():
    with ledger.locked(HERE / "balance"):
        roots = enrolled()
        states = {}
        requested = {}
        free = LIMITS.copy()
        unallocated = LIMITS.copy()
        review = REVIEW_WORKERS if review_active() else 0
        unallocated["judge_workers"] -= review
        deferred = []
        for root in roots:
            name = root.name + "-carbon"
            batch = root / name
            status = (
                read(batch / "status.json") if (batch / "status.json").exists() else {}
            )
            rec = read(root / "allocation.json")[name]
            held = allocation.charge(rec)
            states[root] = (rec, held)
            for k, value in held.items():
                free[k] -= value
                require(free[k] >= 0)
            if status:
                avail = sum(
                    v
                    for ds, v in status["waiting"].items()
                    if not status["isolation"][ds]["paused"]
                    and ds not in status["holds"]
                )
                if status["idle_reason"] in ("quota", "paused", "inventory"):
                    avail = 0
                count = avail + status["reserved"].get("answer", 0)
                v = status["verify_backlog"] + status["reserved"].get("verify", 0)
                j = status["judge_backlog"] + status["judge_reserved"]
                if status["planned"] > status["scored"] + status["quarantined"] and (
                    count or j or v
                ):
                    deferred.append(root)
            else:
                count = read(root / "offline.json")["rows"]
                v = j = 0
                deferred.append(root)
            plan = dict(slots=count, verification_slots=v, judge_workers=j)
            desired = allocation.ZERO.copy()
            for k, n in plan.items():
                desired[k] = min(n, unallocated[k])
                unallocated[k] -= desired[k]
            requested[root] = desired
        # Reserve review capacity only after previous grants are acknowledged.
        free["judge_workers"] = max(0, free["judge_workers"] - review)
        if deferred:
            for k in ("verification_slots", "judge_workers"):
                requested[deferred[0]][k] += unallocated[k]
        for root in roots:
            rec, held = states[root]
            target = requested[root]
            for k in ("slots", "verification_slots", "judge_workers"):
                target[k] = min(target[k], free[k] + held[k])
            target["sandbox_slots"] = target["slots"] + target["verification_slots"]
            spare = free["sandbox_slots"] + held["sandbox_slots"]
            if target["sandbox_slots"] > spare:
                target["verification_slots"] = min(spare, target["verification_slots"])
                target["slots"] = spare - target["verification_slots"]
                target["sandbox_slots"] = spare
            for k in free:
                free[k] -= max(0, target[k] - held[k])
            if target != rec["target"]:
                allocation.grant(root, {root.name + "-carbon": target})
        actual = {
            root.name: allocation.totals(read(root / "allocation.json"))
            for root in roots
        }
        available = LIMITS["judge_workers"] - sum(
            a["judge_workers"] for a in actual.values()
        )
        granted = review if review <= available else 0
        if granted:
            actual["review"] = dict(allocation.ZERO, judge_workers=granted)
        require(all(sum(a[k] for a in actual.values()) <= n for k, n in LIMITS.items()))
        path = HERE / "balance/current.json"
        if not path.exists() or read(path) != actual:
            write(path, encoded(actual), replace=True)
            with (HERE / "balance/history.jsonl").open("ab") as log:
                log.write(
                    json.dumps(dict(at=abra.now(), charged=actual)).encode() + b"\n"
                )

        return granted


def rebalance(stop):
    while not stop.wait(2):
        try:
            balance()
        except BlockingIOError:
            continue
        except Exception as e:
            print(
                "balance",
                type(e).__name__,
                [
                    (Path(t.filename).name, t.lineno)
                    for t in traceback.extract_tb(e.__traceback__)[-4:]
                ],
                flush=True,
            )
            stop.wait(10)


def start(root):
    batch = root / (root.name + "-carbon")
    with ledger.locked(batch):
        offline = read(root / "offline.json")
        require(
            (
                read(batch / "recovery-update.json")["source_commit"]
                if (batch / "recovery-update.json").exists()
                else read(batch / "operational-update.json")["source_commit"]
                if (batch / "operational-update.json").exists()
                else offline["source"]
            )
            == campaign.source_version()
            and offline["manifest"] == read(batch / "manifest.sha256")
        )
        require(allocation.bound_for(root)["limits"] == LIMITS)
        c = read(batch / "config.json")
        clear = abra.preflight(c)
        require(
            not grade.quota(c).paused()
            and not grade.quota(read(batch / "schedule.json")["judge"]).paused()
        )
        owned = set().union(
            *(
                set(controller.receipts(r / (r.name + "-carbon")))
                for r in set(enrolled()) | {root}
            )
        )
        counts = active(owned)
        print("ready", root.name, counts, flush=True)
        with (root / "capacity.jsonl").open("ab") as f:
            f.write(
                json.dumps(dict(at=abra.now(), external=counts, limits=LIMITS)).encode()
                + b"\n"
            )
        freeze(
            root / "admission.json",
            dict(offline=sha(root / "offline.json"), limits=LIMITS),
        )
        while True:
            try:
                balance()
                break
            except BlockingIOError:
                time.sleep(0.2)
        write(
            HERE / "balance" / (root.name + ".scheduler"),
            encoded(SCHEDULER),
            replace=True,
        )
        stop = threading.Event()
        thread = threading.Thread(target=rebalance, args=(stop,), daemon=True)
        thread.start()
        try:
            controller.run(batch)
        finally:
            stop.set()
            thread.join()


if __name__ == "__main__":
    try:
        start(HERE / campaign.name_ok(sys.argv[1]))
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
        )
        sys.exit(1)
