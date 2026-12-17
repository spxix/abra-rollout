"""Verify the entire rejudge ledger offline, including exhausted verdicts."""

from concurrent.futures import ThreadPoolExecutor
import os, sys, json
from collections import Counter
from records import (
    ledger,
    MAIN,
    JUDGE,
    CHECKS,
    EXPECTED,
    history,
    campaign,
    encoded,
    freeze,
    read,
    sha,
    require,
)
from rejudge import PRIVATE, OUT, run_one
from benchmarks._llm_judge import JudgeExhausted, TransportExhausted


def verify(job):
    lane, s, folder, row, meta = job
    key = row["sample_sha256"]
    path = OUT / lane / (key + ".json")
    try:
        require(run_one(job, offline=True) == "verified")
        return "verified"
    except (JudgeExhausted, TransportExhausted) as error:
        require(not path.exists())
        calls = PRIVATE / lane / key / "calls"
        issues = []
        for p in sorted(calls.glob("*.json")):
            data = read(p)
            require("model" not in data or data["model"] == JUDGE["model"])
            issues.append(
                dict(
                    sha256=sha(p.read_bytes()),
                    http=data.get("http"),
                    model=data.get("model"),
                    finish=data.get("finish"),
                    transport=data.get("transport"),
                    tokens=(data.get("usage") or {}).get("completion_tokens"),
                )
            )
        require(issues)
        kind = type(error).__name__
        freeze(
            OUT / "pending" / lane / (key + ".json"),
            dict(
                reason=kind,
                original=sha(encoded(row)),
                identity=row["identity"],
                judge=JUDGE,
                sample_sha256=key,
                item=s.dataset,
                replayed=True,
                attempts=issues,
            ),
        )
        return kind


def main():
    rows = ledger.manifest(MAIN, campaign.BASE)
    jobs = []
    for lane in EXPECTED:
        found = history(lane, rows)
        for s, (f, r) in found.items():
            if r["http"]["judge"]:
                jobs.append((lane, s, f, r, rows[s]))
    require(len(jobs) == 2983)
    with ThreadPoolExecutor(6) as pool:
        counts = Counter(pool.map(verify, jobs))
    require(sum(counts.values()) == len(jobs))
    freeze(CHECKS / "history-replay.json", dict(counts=counts, total=len(jobs)))
    print(dict(counts))


def current():
    """Populate the normal certification cache for settled rows only."""
    from training import measure
    from core import decisions
    from backends import analysis_host

    cfg = read(MAIN / "config.json")
    analysis_host.configure(cfg)
    rows = ledger.manifest(MAIN, campaign.BASE)
    dest = MAIN / "checks"

    def path(s):
        return dest / "decisions" / MAIN.name / (sha(encoded(vars(s))) + ".json")

    completed = [
        ledger.Sample(**json.loads(x)["sample"])
        for x in (MAIN / "progress.jsonl").open("rb")
        if x.endswith(b"\n")
    ]
    group = [s for s in completed if not path(s).exists()]
    require(len(group) == len(set(group)))
    schedule = read(MAIN / "schedule.json")
    sources = {
        s: read(MAIN / s.path / "answer.json")["artifacts"]["source"] for s in group
    }
    stamps = dict(measure(sources, dest / "counts"))

    def check(s):
        row = decisions.resolve(MAIN, s, rows[s], stamps[s], s.dataset, cfg, schedule)
        require(row["replay_verified"] and row["archive_verified"])
        freeze(path(s), row)
        return s.dataset

    with ThreadPoolExecutor(5) as pool:
        print(dict(Counter(pool.map(check, group))), flush=True)
    print("reviewed", len(completed))


if __name__ == "__main__":
    os.umask(0o077)
    current() if "--current" in sys.argv else main()
