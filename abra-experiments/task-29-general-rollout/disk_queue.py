"""Digest-scoped disk evidence. Only platform errors can hold a new image."""

import os, re, sys, traceback, time
from collections import Counter
from pathlib import Path

from batch import HERE, root_for, campaign, ledger, read, freeze, encoded, sha, require
from backends import abra
from core import archive, controller, grade
from core.dispatch import TERMINAL
from core.files import write

HOLD = HERE / "checks/disk-holds"


def classify(error, receipt):
    # No inference from compressed bytes, host free space, a generic transport
    # error, or output produced by the model/guest.
    pulling = receipt.get("pull_started_ms") and not receipt.get("pull_finished_ms")
    stage = (
        "image_pull"
        if pulling
        else "initialization"
        if receipt.get("initialization", {}).get("failed_stage")
        else "execution"
    )
    observed = (receipt.get("guest_disk_free_bytes") or {}).get("minimum")
    if re.search(r"\benospc\b|no space left on device|disk (?:is )?full", error, re.I):
        return stage, "platform_enospc"
    if observed == 0:
        return stage, "guest_zero_free"
    return stage, None


def inspect(b, s, recs, rows, rid, cid, status):
    folder = b / "runs" / rid
    rec = recs[rid]
    kind = rec["kind"]
    require(kind in ("answer", "verify"))
    require(rec["inputs"][cid]["sample"] == vars(s))
    require(status["runId"] == rid and status["status"] in TERMINAL)
    require(status["cleanup"]["state"] == "completed")
    (x,) = [u for u in status["result"] if u["id"] == cid]
    if x["state"] != "failed" or (x.get("failure") or {}).get("source") != "sandbox":
        return
    a = archive.packet(b, s, kind) / rid / "archive.json"
    if not a.exists():
        return
    record = read(a)
    v = record["receipt"]
    if v.get("execution_env") != "dind":
        return
    pin = v["image"].rsplit("@", 1)[-1]
    require(re.fullmatch("sha256:[0-9a-f]{64}", pin))
    if kind == "answer":
        require(rows[s]["image"]["digest"] == pin)
    else:
        spec = archive.inputs(b, s, kind, "dind") / "task_spec.json"
        require(sha(spec.read_bytes()) == rec["inputs"][cid]["files"][spec.name])
        require(read(spec)["image"] == v["image"])
    error = x.get("error") or ""
    stage, signal = classify(error, v)
    if not signal and stage != "image_pull":
        return
    require(
        record["source"]["session"] == x["sessionId"]
        and record["source"]["task"] == x["taskId"]
    )
    calls = x["stats"]["model"]["calls"]
    original = b / s.path / "answer.json"
    no_answer = (
        kind == "answer"
        and not original.exists()
        and calls == 0
        and x["stats"]["tools"]["calls"] == 0
        and record["answer_sha256"] == sha(b"")
        and not any(
            record.get(k)
            for k in (
                "assistants",
                "tools",
                "calls",
                "http_attempts",
                "ready_matches",
                "quota_exhausted",
                "payment_required",
            )
        )
        and not v.get("exports")
        and not any((a.parent / "files").glob("*"))
        and not (folder / (cid + ".validated.json")).exists()
    )
    if kind == "verify":
        answer = read(original)["artifacts"]
        grade.original(b, s, answer, "answer")
    plan = "verify_only" if kind == "verify" else "answer" if no_answer else "audit"
    proof = dict(
        batch=b.parent.name,
        shard=b.name,
        dataset=s.dataset,
        case_sha256=sha(s.case.encode()),
        sample_sha256=sha(encoded(vars(s))),
        sample=s.index,
        digest=pin,
        run=rid,
        cid=cid,
        session=x["sessionId"],
        task=x["taskId"],
        kind=kind,
        stage=stage,
        signal=signal,
        status="await_capacity" if signal else "startup_audit",
        action=plan,
        calls=calls,
        archive=sha(a.read_bytes()),
        error_sha256=sha(error.encode()),
        answer_sha256=sha(original.read_bytes()) if original.exists() else None,
        completed=read(folder / "settled.json")["at"],
        kill_ok=v.get("kill_ok"),
        pull_ms=v["answer_finished_ms"] - v["pull_started_ms"]
        if stage == "image_pull"
        else None,
        guest_minimum=(v.get("guest_disk_free_bytes") or {}).get("minimum"),
    )
    entry = b / "checks/disk" / (rid + "-" + proof["sample_sha256"] + ".json")
    freeze(entry, proof)
    if signal:
        hold = HOLD / (pin[7:] + ".json")
        if not hold.exists():
            freeze(
                hold,
                dict(
                    digest=pin,
                    evidence=str(entry.relative_to(HERE)),
                    sha256=sha(entry.read_bytes()),
                ),
            )
    return proof


def scan(n, checked=None):
    r = root_for(n)
    observed = {}
    for b in sorted(r.glob("t29-*")):
        if not (b / "manifest.sha256").is_file() or (b / "report.json").exists():
            continue
        recs = rows = owners = None
        for f in sorted(b.glob("quarantine/*/*/*/incident.json")):
            if checked is not None and (f, f.stat().st_mtime_ns) in checked:
                continue
            s = ledger.Sample(**read(f)["sample"])
            if rows is None:
                rows = ledger.manifest(b, campaign.BASE, archived=True)
                recs = controller.receipts(b)
                owners = controller.owners(b, recs, rows)
            ready = True
            for kind in ("verify", "answer"):
                rid = owners.get((kind, s))
                if not rid:
                    continue
                folder = b / "runs" / rid
                if not (folder / "settled.json").exists():
                    ready = False
                    continue
                (cid,) = [
                    k
                    for k, item in recs[rid]["inputs"].items()
                    if item["sample"] == vars(s)
                ]
                if recs[rid]["inputs"][cid]["backend"] != "dind":
                    continue
                dest = b / "checks/disk" / (rid + "-" + sha(encoded(vars(s))) + ".json")
                if dest.exists():
                    continue
                if (folder / (cid + ".validated.json")).exists() and kind == "answer":
                    continue
                if rid not in observed:
                    observed[rid] = abra.cli("status", rid, "--json")
                inspect(b, s, recs, rows, rid, cid, observed[rid])
            if ready and checked is not None and f.is_file():
                checked.add((f, f.stat().st_mtime_ns))
    return summary()


def summary():
    active = []
    for f in sorted(HERE.glob("t29-b*/t29-*/checks/disk/*.json")):
        v = read(f)
        path = f.parents[2] / "runs" / v["run"]
        if not (path / (v["cid"] + ".released.json")).exists():
            active.append(v)
    for f in sorted(HERE.glob("t29-b*/t29-*/checks/deferred/*.json")):
        active.append(read(f))
    result = dict(counts=Counter(v["status"] for v in active), items=active)
    path = HERE / "checks/disk-queue.json"
    if not path.exists() or read(path) != result:
        write(path, encoded(result), replace=True)
    return dict(result["counts"])


def wait(n):
    from batch import PRIVATE
    from core import allocation, scheduler

    r = root_for(n)
    names = campaign.experiment(r)["shards"]
    checked = set()
    while True:
        try:
            scan(n, checked)
            pending = [
                r / k
                for k in names
                if not all(
                    (r / k / p).exists() for p in ("evaluation.json", "report.json")
                )
            ]
            if (
                all(
                    scheduler.finished(scheduler.snapshot(b))
                    and scheduler.snapshot(b)["quarantined"] > 0
                    and (
                        any(b.glob("checks/disk/*.json"))
                        or any(b.glob("checks/deferred/*.json"))
                    )
                    for b in pending
                )
                and allocation.totals(read(r / "allocation.json")) == allocation.ZERO
            ):
                with ledger.locked(r / "operator"), ledger.locked(r):
                    for b in pending:
                        with ledger.locked(b):
                            pass
                    base = PRIVATE / "image-queue" / r.name
                    if (base / "ahead").exists():
                        (base / "ahead/yield").touch()
                    (base / "native-drain").touch()
                    return "interim" if pending else "close"
        except (BlockingIOError, FileNotFoundError):
            pass
        except Exception as exc:
            print(
                type(exc).__name__,
                [
                    (Path(f.filename).name, f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)
                ],
                file=sys.stderr,
                flush=True,
            )
        time.sleep(15)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(abra.now(), scan(int(sys.argv[1])))
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        sys.exit(1)
