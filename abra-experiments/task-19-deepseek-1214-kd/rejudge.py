"""Score only the selected original deliveries, never write to their batches."""

from records import (
    ROOT,
    MAIN,
    JUDGE,
    EXPECTED,
    CHECKS,
    history,
    require,
    campaign,
    ledger,
    read,
    sha,
    encoded,
    freeze,
)
import os, sys, time, traceback, json
from concurrent.futures import ThreadPoolExecutor, as_completed
from core import grade, replay, judge_slots, archive
from core.files import write
from core.quota import QuotaPaused
from benchmarks._llm_judge import TransportExhausted
from backends.abra import now

POOL = ROOT / "judge-slots"
OUT = ROOT / "rejudge"
PRIVATE = campaign.private(ROOT) / "rejudge"


def bind(row, meta, proof):
    require(
        row["identity"] == proof["identity"]
        and row["archive_sha256"] == proof["archive_sha256"]
        and row["source_sha256"] == sha(encoded(proof["source"]))
        and row["replay_verified"]
        and row["archive_verified"]
    )
    return dict(
        sample=row["sample_sha256"],
        item=row["item"],
        original=sha(encoded(row)),
        archive=row["archive_sha256"],
        material=sha(encoded(meta)),
        identity=row["identity"],
        judge=JUDGE,
    )


def run_one(job, offline=False):
    lane, s, folder, row, meta = job
    key = row["sample_sha256"]
    dest = OUT / lane / (key + ".json")
    cache = PRIVATE / lane / key
    receipt = cache / "origin.json"
    logs = cache / "calls"
    proof = read(folder / s.path / "answer.json")["artifacts"]
    origin = bind(row, meta, proof)
    if not receipt.exists():
        require(not logs.exists() and not dest.exists() and not offline)
        freeze(receipt, origin)
    require(
        read(receipt) == origin
        and logs != archive.material(folder, s) / s.path.name / "judge"
    )
    if dest.exists() and not offline:
        require(read(dest)["origin"] == origin)
        return "existing"
    seen = []

    def score(source, sample, ref, text):
        require(source == folder and s == sample and text and not seen)
        seen.append(True)
        if not offline:
            new = grade.routed_judge(
                logs, s, ref, text, JUDGE, proof, POOL, archived=True
            )
        result = replay.recorded_judge(MAIN, s, ref, text, folder=logs)
        require(offline or new == result)
        return result

    result = grade.evaluate(folder, s, meta, verify=None, replay_judge=score)
    require(seen and result["score"] in (-1, 0, 1))
    attempts = [read(f) for f in logs.glob("*.http")]
    require(
        attempts
        and all(
            a["service"] == JUDGE["service"]
            and all(a[k] == row["identity"][k] for k in ("run", "session", "task"))
            for a in attempts
        )
    )
    evidence = {
        p.name: sha(p.read_bytes())
        for p in sorted(logs.iterdir())
        if p.suffix in (".request", ".http", ".json")
    }
    final = dict(
        origin=origin,
        result=result,
        original=row["result"],
        attempts=len(attempts),
        evidence=evidence,
        replayed=True,
    )
    if offline:
        require(read(dest) == final)
    else:
        freeze(dest, final)
    return "verified"


def worker(job, offline):
    lane, s, folder, row, meta = job
    for i in range(3):
        if not offline and (
            grade.quota(JUDGE).paused()
            or (POOL / "identity-error").exists()
            or (OUT / "pause").exists()
        ):
            return "paused"
        try:
            return run_one(job, offline)
        except Exception as exc:
            reason = type(exc).__name__
            record = dict(
                at=now(),
                key=row["sample_sha256"],
                lane=lane,
                error=reason,
                attempt=i + 1,
                trace=[
                    (t.name, t.lineno)
                    for t in traceback.extract_tb(exc.__traceback__)[-6:]
                ],
            )
            with (OUT / "incidents.jsonl").open("a") as f:
                print(json.dumps(record), file=f)
            if isinstance(exc, QuotaPaused):
                return "paused"
            if offline or isinstance(exc, (ValueError, TransportExhausted)) or i == 2:
                return "unresolved"
            time.sleep(10 * (i + 1))


def run(offline=False):
    from collections import Counter

    rows = ledger.manifest(MAIN, campaign.BASE)
    require(
        read(CHECKS / "alignment.json")["manifest"] == read(MAIN / "manifest.sha256")
    )
    require(
        JUDGE == read(MAIN / "schedule.json")["judge"]
        and JUDGE["service"] == "ds_flash_1214_kd"
        and JUDGE["model"] == "deepseek-v4.1-flash-1214"
        and JUDGE["shared_workers"] == 8
    )
    judge_slots.checked_provider(JUDGE, POOL)
    jobs = []
    with ThreadPoolExecutor(2) as pool:
        for lane, found in zip(
            EXPECTED, pool.map(lambda lane: history(lane, rows), EXPECTED)
        ):
            jobs.extend(
                (lane, s, *found[s], rows[s])
                for s in rows
                if found[s][1]["http"]["judge"]
            )
    require(len(jobs) == len(set((l, s) for l, s, *_ in jobs)) == 2983)
    freeze(
        OUT / "scope.json",
        dict(
            counts=EXPECTED,
            sources={l: read(CHECKS / (l + "-source.json")) for l in EXPECTED},
            judge=JUDGE,
            total=len(jobs),
        ),
    )
    tally = Counter()
    with ThreadPoolExecutor(8) as pool:
        for f in as_completed([pool.submit(worker, job, offline) for job in jobs]):
            key = f.result()
            tally[key] += 1
            if sum(tally.values()) % 10 == 0 or sum(tally.values()) == len(jobs):
                write(
                    OUT / ("offline.json" if offline else "progress.json"),
                    encoded(dict(at=now(), counts=tally)),
                    replace=True,
                )
    print(dict(tally), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(OUT):
        run("--offline" in sys.argv)
