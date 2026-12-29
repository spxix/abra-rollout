"""Share one campaign's judge slots across current and archived answers."""

from contextlib import contextmanager
import fcntl
import json
import time
import uuid

from backends.abra import provider, require
from .files import freeze, sha, read, encoded
from .quota import QuotaPaused


def checked_provider(cfg, pool):
    p = provider(cfg)
    if sha(p["baseUrl"].encode()) != cfg["endpoint_sha256"] or [
        m["id"] for m in p["models"]
    ] != [cfg["model"]]:
        freeze(pool / "identity-error", True)
        raise ValueError("judge identity")
    return p


def waiting(pool):
    for path in pool.glob("waiting-*.ready"):
        with path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            path.unlink(missing_ok=True)
    return False


@contextmanager
def slot(pool, cfg, archived=False):
    pool.mkdir(mode=0o700, exist_ok=True, parents=True)
    freeze(pool / "identity.json", cfg)
    n = cfg["shared_workers"]
    amendment = pool / "capacity-change.json"
    if amendment.exists():
        from .allocation import bound_for
        update = read(amendment)
        require(update["identity"] == sha(encoded(cfg)))
        require(update["experiment"] == read(pool.parent / "experiment.sha256"))
        limit = bound_for(pool.parent)["limits"]["judge_workers"]
        require(n <= update["workers"] == limit)
        n = limit
    require(type(n) is int and n > 0)
    marker = pool / ("waiting-" + uuid.uuid4().hex + ".ready")
    ticket = None
    if not archived:
        temp = marker.with_suffix(".tmp")
        ticket = temp.open("x")
        fcntl.flock(ticket, fcntl.LOCK_EX)
        temp.rename(marker)
    try:
        while True:
            if (pool / "identity-error").exists():
                raise QuotaPaused("judge identity")
            if not archived or not waiting(pool):
                for i in range(n):
                    with (pool / str(i)).open("a") as lock:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            continue
                        marker.unlink(missing_ok=True)
                        started = time.time_ns()
                        try:
                            yield checked_provider(cfg, pool)
                        finally:
                            with (pool / "usage.jsonl").open("ab") as out:
                                out.write(
                                    (
                                        json.dumps(
                                            [i, archived, started, time.time_ns()]
                                        )
                                        + "\n"
                                    ).encode()
                                )
                        return
            time.sleep(0.3)
    finally:
        if ticket:
            ticket.close()
            marker.unlink(missing_ok=True)
