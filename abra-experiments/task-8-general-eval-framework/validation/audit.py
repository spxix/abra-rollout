"""Independently reconcile the completed run, judge transitions and resource readbacks."""

import collections, datetime, json, os, sys
from pathlib import Path

V = Path(__file__).resolve().parent
D = V.parent
sys.path[:0] = [str(D), str(D.parents[1] / "general-eval")]
from compare import P, N, read, lines, save, digest, require
from cloud import api, retire


def main():
    summary = read(D / "summary.json")
    comparison = read(D / "comparison.json")
    revisions = read(D / "score-revisions.json")
    replay = read(V / "deepseek-replay.json")
    rows = {}
    runs = {}
    for f in D.glob("runs/*/receipt.json"):
        rec = read(f)
        rid = f.parent.name
        require(rec["run_id"] == rid and (f.parent / "settled.json").exists())
        usage = read(f.parent / "usage.json")
        require(set(rec["ids"]) == usage.keys())
        for cid in rec["ids"]:
            require(cid not in rows)
            runs[cid] = rid
            rows[cid] = usage[cid]
    require(
        rows.keys() == replay.keys()
        and len(rows) == 2301
        and all("error" not in r for r in replay.values())
    )
    events = lines(D / "events.jsonl")
    graded = collections.Counter()
    for e in events:
        if e["kind"] == "graded":
            require(runs[e["id"]] == e["run"])
            graded[e["id"]] += 1
    totals = collections.defaultdict(collections.Counter)
    repeated = collections.Counter()
    transitions = collections.Counter()
    late={}
    intervals = []
    examples = {}
    for cid, r in rows.items():
        path = (
            D / revisions[cid]["path"]
            if cid in revisions
            else D / "scores" / (cid + ".json")
        )
        score = read(path)
        b = score["benchmark"]
        raw = P / "answers" / path.name
        a = read(raw)["archive"]
        require(
            digest(raw) == score["sha256"] == raw.with_suffix(".sha256").read_text()
        )
        require(score["run_id"] == runs[cid] and r["benchmark"] == b)
        require(
            score["input_tokens"] == r["inputs"]
            and score["output_tokens"] == r["outputs"]
        )
        t = totals[b]
        t["scored"] += 1
        t["points"] += score["score"]
        t["exact"] += score.get("exact", 0)
        t["images"] += replay[cid]["images"]
        t["replay_checks"] += replay[cid]["replay_checks"]
        if graded[cid] > 1:
            repeated[b] += graded[cid] - 1
        if b == "deepswe":
            for phase in ("historical", "formal"):
                folder = D / "deep" / cid / phase
                result = read(folder / "result.json")
                require(read(folder / "sandbox.json")["termination_http"] == 404)
                for name, h in result["files"].items():
                    require(digest(P / "deep" / cid / phase / name) == h)
                if phase == "formal":
                    require(result["reward"] == score["score"])
        if "receipt" in a:
            receipt = a["receipt"]
            if not receipt["kill_ok"]:
                late[cid]=api.gone(receipt["sandbox_id"])
                require(late[cid]==404)
            require(
                score["termination_http"] == 404
                and receipt["sandbox_id"] == score["sandbox_id"]
            )
            for x in receipt["creation_attempts"]:
                intervals.extend([(x["began_ms"], 1), (x["ended_ms"], -1)])
            t["sandbox_ms"] += (
                receipt["kill_finished_ms"]
                - receipt["creation_attempts"][0]["began_ms"]
            )
            if r["state"] != "completed":
                require(
                    receipt["export_ok"]
                    and (receipt["step_limit_reached"] or receipt["budget_exhausted"])
                )
                key = r["state"] + "/" + str(score["score"])
                transitions[key] += 1
                examples.setdefault(
                    key,
                    {
                        k: score[k]
                        for k in ("id", "sample", "run_id", "session_id", "task_id")
                    },
                )
        if b in ("aa", "hle_diamond"):
            folder = P / ("hle-fixed" if cid in revisions else "judge") / cid
            requests = sorted(folder.glob("*.request"))
            require(
                1 <= len(requests) <= 3 and len({p.read_bytes() for p in requests}) == 1
            )
            for i, x in enumerate(requests):
                require(x.stem == str(i) and x.with_suffix(".json").exists())
    for b, n in N.items():
        col = comparison["columns"][b]
        t = totals[b]
        require(
            col["n"] == n
            and t["scored"] == col["scored"]
            and t["points"] == col["observed_sum"] == summary["benchmarks"][b]["points"]
        )
    require(
        totals["office"]["exact"]
        == comparison["columns"]["office_exact"]["observed_sum"]
    )
    concurrency = peak = 0
    for _, delta in sorted(intervals):
        concurrency += delta
        peak = max(peak, concurrency)
    require(concurrency == 0)
    # The shared directory acquired later batches after this campaign retired.
    # Recheck only the template IDs and ledgers bound to these formal scores.
    ledgers={}
    for cid,r in rows.items():
        if r["benchmark"] not in ("office","automation","deepswe"):continue
        folder=D/"deep"/cid if r["benchmark"]=="deepswe" else D/r["benchmark"]
        path=folder/"templates.json"
        m=ledgers.setdefault(path,read(path))
        score=read(D/"scores"/(cid+".json"))
        require(score["template_id"] in {v["template_id"] for v in m["items"].values()})
        require(m["retired"]<=read(D/"retirement.json")["at"])
    require(len(ledgers)==read(D/"retirement.json")["batches"]==111)
    require(
        not retire.inspect_all(ledgers, api.ACR())
        and all(m["state"] == "retired" for m in ledgers.values())
    )
    access = lines(V / "access.jsonl")
    require(not sum(x["denied"] for x in access))
    save(
        "validation/audit.json",
        dict(
            at=datetime.datetime.now(datetime.UTC).isoformat(),
            runs=len(set(runs.values())),
            unique=len(rows),
            totals=totals,
            repeated_grade_events=repeated,
            platform_noncompleted=transitions,
            examples=examples,
            late_termination_readbacks=late,peak_answer_creations=peak,
            retired_ledgers=len(ledgers),
            python_accesses=sum(x["checked"] for x in access),
            denied=0,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
