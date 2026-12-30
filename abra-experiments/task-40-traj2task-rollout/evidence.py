"""Audit the full delivery by sample hashes, emitting only aggregate and spot-check evidence."""

import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

from backends import abra, platform
from backends.abra import require
from collect import BATCH as B
from collect import CAT, EXP, HERE, NAME, SOURCE, digest
from core import decisions, ledger, prepare, timing
from core.files import freeze, read, sha
from finish import VERSION, WORK, config
from training.occ import PIN, assets, upstream
from training.occ.naming import asset_name
from training.occ.release import totals

sys.path.insert(0, str(HERE.parent / "task-21-genv1-regression"))
from behavior import callspec


def distribution(values):
    values = sorted(values)
    return {
        "n": len(values),
        "mean": round(sum(values) / len(values), 1),
        "median": median(values),
        "p95": values[math.ceil(0.95 * len(values)) - 1],
        "p99": values[math.ceil(0.99 * len(values)) - 1],
        "max": max(values),
    }


def schedule():
    events = [json.loads(x) for x in (B / "events.jsonl").read_bytes().splitlines()]
    steps = [e["snapshot"] for e in events if e["kind"] == "snapshot"]
    seconds = Counter()
    for row, nxt in zip(steps, steps[1:]):
        t = (
            datetime.fromisoformat(nxt["at"]) - datetime.fromisoformat(row["at"])
        ).total_seconds()
        reserved = row["reserved"].get("answer", 0)
        require(t >= 0 and reserved + row["free"] == 256)
        waiting = sum(row["waiting"].values())
        flags = {
            "elapsed": 1,
            "reserved": reserved,
            "platform_queued": row["states"].get("queued", 0),
            "unobserved": row["unobserved"],
            "free": row["free"],
            "dispatchable": row["dispatchable"],
            "free_waiting" if waiting else "free_tail": row["free"],
        }
        for k, v in flags.items():
            seconds[k] += t * v
    # Activity samples refer to an earlier observation than the controller snapshots.
    scans = {x["trace"]["at"]: x["trace"] for x in steps if x["trace"].get("at")}
    series = sorted(scans.values(), key=lambda x: x["at"])
    for now, nxt in zip(series, series[1:]):
        t = (
            datetime.fromisoformat(nxt["at"]) - datetime.fromisoformat(now["at"])
        ).total_seconds()
        for k in ("visible", "missing"):
            seconds[k] += t * now[k]
    grants = [e for e in events if e["kind"] == "reserve"]
    require(len(grants) == 600 and sum(e["count"] for e in grants) == 1178)
    return {
        "runs": len(grants),
        "start": steps[0]["at"],
        "last_grant": grants[-1]["at"],
        "end": steps[-1]["at"],
        "snapshots": len(steps),
        "activity_samples": len(series),
        "hours": {k: round(v / 3600, 4) for k, v in seconds.items()},
    }


def collect_usage(final):
    proof = HERE / "usage.json"
    if proof.exists():
        previous = read(proof)
        require(previous["decisions"] == read(B / "decisions.sha256"))
        return previous
    abra.preflight(read(B / "config.json"))
    counts = Counter()
    by_status = Counter()
    runs = {}
    for r in final.values():
        info = r["usage"]
        if info is None:
            require(r["score"] is None)
            ref = r["review"]
            rid = ref["run"]
            if rid not in runs:
                runs[rid] = platform.get(platform.run_path(rid))
            result = runs[rid]
            require(result["runId"] == rid and result["status"] == "COMPLETED")
            (item,) = [
                q
                for q in result["result"]
                if q["sessionId"] == ref["session"] and q["taskId"] == ref["task"]
            ]
            info = item["stats"]["model"]
        counts.update(
            {k: info[k] for k in ("calls", "inputTokens", "outputTokens", "errors")}
        )
        counts["samples"] += 1
        by_status.update(str(a["status"]) for a in r.get("http", {}).get("answer", []))
    result = {
        "decisions": read(B / "decisions.sha256"),
        "platform": counts,
        "http_scored_only": by_status,
        "scheduler": schedule(),
    }
    freeze(proof, result)
    return result


def records():
    require(digest(CAT) == SOURCE["corpus"])
    meta = [json.loads(x) for x in CAT.read_bytes().splitlines()]
    rows = ledger.manifest(B, prepare.BASE, archived=True)
    final = decisions.effective(B, rows)
    require(len(rows) == len(final) == len(meta) == 1178)
    for i, (s, m) in enumerate(zip(rows, meta, strict=True), 1):
        require(m["corpus_index"] == i and s.case == m["task_slug"] and s.index == 1)
        require(final[s]["case_sha256"] == sha(s.case.encode()))
    return final, meta


def token_usage(rows):
    result = Counter()
    for row in rows:
        if counts := row.get("flash1214"):
            result["measured"] += 1
            result.update(counts)
        else:
            result["missing"] += 1
    return result


def review_usage(folder):
    receipts = list((folder / "attempts").glob("*.end"))
    starts = list((folder / "attempts").glob("*.start"))
    require({f.stem for f in receipts} == {f.stem for f in starts})
    counts = Counter()
    for path in receipts:
        data = read(path)
        counts["requests"] += 1
        counts["valid"] += data["status"] == "ok"
        if all(k in data for k in ("prompt_tokens", "completion_tokens")):
            counts["metered"] += 1
            counts["prompt_tokens"] += data["prompt_tokens"]
            counts["completion_tokens"] += data["completion_tokens"]
    return counts


def factors(m):
    return {
        "tier": m["sub_tier"],
        "stack": m["primary_stack"],
        "start": "worktree" if m["s0_file_count"] else "empty",
        "history": "solved"
        if m["rollout_passes"]
        else "fair"
        if m["fairness_audit"]
        else "no_audit",
        "difficulty": m["difficulty"],
        "total": "all",
    }


def summarize(final, meta, kept):
    bins = defaultdict(lambda: defaultdict(Counter))
    for (s, r), m in zip(final.items(), meta, strict=True):
        haspass = r["score"] == 1
        track = kept.get(r.get("projection_sha256"))
        z = Counter(
            planned=1,
            passed=int(haspass),
            pending=int(r["score"] is None),
            eligible=int(r["selected"]),
        )
        if track:
            require(r["selected"] and s.case == track["question"])
            z.update(totals([track]))
        for key, group in factors(m).items():
            bins[key][group] += z
    for groups in bins.values():
        require(sum(groups.values(), Counter()) == bins["total"]["all"])
    return bins


# Same tool classifier as Task-29. Count tests in later assistant turns only.
TEST = re.compile(
    r"\b(pytest|unittest|jest|vitest|ctest|rspec|phpunit|go test|cargo test|make (?:check|test)|npm test|yarn test|pnpm test|mvn test|tox|gradle[w]? test|rake test|dotnet test|bundle exec rspec|flutter test)\b",
    re.I,
)
FAIL = re.compile(
    r"\b(?:[1-9]\d* failed|failures?\s*[:=]\s*[1-9]\d*)\b|^FAIL\s|test result: FAILED",
    re.I | re.M,
)
PASS = re.compile(
    r"\b(?:[1-9]\d* (?:passed|passing)|test result: ok|tests? passed|tests?:\s*[1-9]\d* passed|pass\s+[1-9]\d*)\b|^ok\s+\S+|^OK\s*$|^PASS\s*$",
    re.I | re.M,
)


def behavior(track, flags):
    events = iter(flags)
    tools = {}
    result = {}
    modified = 0
    failed = {}
    turn = 0
    for m in track:
        if m["role"] == "assistant":
            turn += 1
            operations = {}
            for call in m.get("tool_calls") or []:
                func = call["function"]
                args = func["arguments"]
                if isinstance(args, str):
                    args = json.loads(args)
                tags = set(callspec(func["name"], args))
                command = args.get("command", "") if "test" in tags else ""
                test = TEST.search(command)
                operations[call["id"]] = (
                    bool(tags & {"edit", "rewrite"}),
                    test[1].lower() if test else None,
                )
            writing = any(a for a, _ in operations.values())
            for key, (edit, test) in operations.items():
                tools[key] = (turn, edit, test if not writing else None)
        elif m["role"] == "tool":
            t, edit, test = tools.pop(m["tool_call_id"])
            error = next(events)
            if edit and not error:
                modified = t
                result.setdefault("modified", t)
            if test and 0 < modified < t:
                result.setdefault("retest", t)
                text = m.get("content") or ""
                if not isinstance(text, str):
                    text = " ".join(x.get("text", "") for x in text)
                if FAIL.search(text):
                    result.setdefault("explicit_failure", t)
                    failed[test] = t
                elif (
                    test in failed
                    and failed[test] < modified
                    and not error
                    and PASS.search(text)
                ):
                    result.setdefault("repaired", [failed[test], modified, t])
    require(not tools and next(events, None) is None)
    return result


def sample(r):
    identity = r["identity"] or r["review"]
    return {
        "case_sha256": r["case_sha256"],
        "sample": r["sample"],
        **{k: identity[k] for k in ("run", "session", "task")},
    }


def evidence(final, meta):
    from training.occ import verdict
    from training.occ.release import verify
    from training.reader import fingerprint

    upstream()
    out = assets.delivery(config())
    asset = asset_name(VERSION, NAME)
    folder = out / "datasets" / asset
    catalog = WORK / "catalog" / VERSION
    summary = read(catalog / "summary.json")
    require(all(digest(catalog / k) == v for k, v in summary["hashes"].items()))
    tracks = [
        json.loads(x) for x in (catalog / "tracks.jsonl").read_bytes().splitlines()
    ]
    kept = {t["id"]: t for t in tracks}
    require(len(tracks) == len(kept) == len({t["question"] for t in tracks}))
    require(totals(tracks) == summary["after"]["totals"])
    reg = read(out / "reports/assets.json")["assets"][asset]
    require(
        reg["totals"] == totals(tracks)
        and reg["sha256"] == assets.fingerprint(folder)
        and reg["path"] == str(folder.relative_to(out))
        and reg["data_id"] == asset
    )
    check = read(catalog / "validation.json")[asset]
    require(check["queries"] == digest(folder / "benchmark_query_ids.txt"))
    require(check["readme"] == digest(folder / "README.md"))
    reread = verify(folder, tracks)
    require(all(check[k] == v for k, v in reread.items()))
    require(read(WORK / "catalog/versions.json")["upstream"] == PIN)
    ok = {r["projection_sha256"]: r for r in final.values() if r["selected"]}
    training = read(EXP / "training.json")
    structural = EXP / "occ-gate"
    struct = read(structural / "structural.json")
    require(
        digest(structural / "structural.json")
        == read(structural / "structural-report.json")["decisions_sha256"]
    )
    require(
        digest(structural / "structural-report.json")
        == training["occ_structural"]["report_sha256"]
    )
    require(len(ok) == len(struct) == sum(r["selected"] for r in final.values()))
    require(set(ok) == {x["projection_sha256"] for x in struct})
    for x in struct:
        r = ok[x["projection_sha256"]]
        require(
            x["sample_sha256"] == r["sample_sha256"]
            and x["source_sha256"] == r["source_sha256"]
            and x["pin"] == PIN
        )
    post = EXP / "post-rollout/whole-v1.1"
    post_rows = read(post / "decisions.json")
    require(digest(post / "report.json") == training["post_rollout"]["report_sha256"])
    require(
        digest(post / "decisions.json")
        == read(post / "report.json")["decisions_sha256"]
    )
    require(
        {x["projection_sha256"] for x in struct if x["action"] == "KEEP"}
        == {x["projection_sha256"] for x in post_rows}
    )
    screened = {x["projection_sha256"] for x in post_rows if x["action"] == "KEEP"}
    require(len(screened) == training["rows"])
    require(read(WORK / "audit.json").keys() == screened)
    verdict.binding(WORK)
    dropped = {x["id"] for x in read(catalog / "excluded.json")}
    pending = (
        {x["id"] for x in read(catalog / "unresolved.json")}
        if (catalog / "unresolved.json").exists()
        else set()
    )
    require(set(kept) | dropped | pending == screened)
    require(len(kept) + len(dropped) + len(pending) == len(screened))
    require(
        list(kept)
        == [x["projection_sha256"] for x in post_rows if x["projection_sha256"] in kept]
        == [
            r["projection_sha256"]
            for r in final.values()
            if r.get("projection_sha256") in kept
        ]
    )
    flags = Counter()
    examples = {}
    observations = Counter()
    restored = Counter()
    for r in final.values():
        label = r["result"]["label"] if r["result"] else "pending"
        examples.setdefault(label, sample(r))
        if "incident.json" in r["evidence"] and r["score"] is not None:
            examples.setdefault("restored_" + label, sample(r))
            if r["projection_sha256"] in kept:
                restored.update(totals([kept[r["projection_sha256"]]]))
        if r["score"] == 1 and r["trace"].get("error_turns"):
            examples.setdefault("interrupted_pass", sample(r))
    for x in struct:
        for reason in x["errors"]:
            examples.setdefault(reason, sample(ok[x["projection_sha256"]]))
    for x in post_rows:
        for reason in x["reasons"]:
            examples.setdefault(reason, sample(ok[x["projection_sha256"]]))
    reviews = read(WORK / "judge/final.json")
    require({h for h, x in reviews.items() if x["action"] == "DROP"} == dropped)
    require({h for h, x in reviews.items() if x["action"] == "PENDING"} == pending)
    pending_rounds = Counter()
    for x in reviews.values():
        if x["action"] == "PENDING":
            pending_rounds["/".join(a["action"] for a in x["rounds"])] += 1
        if x["action"] != "KEEP":
            examples.setdefault("quality_" + x["action"], sample(ok[x["id"]]))
    training_events = read(WORK / "events.json")
    for h, t in kept.items():
        r = ok[h]
        proof = read(WORK.parent / "staged" / (h + ".json"))
        require(digest(WORK.parent / "staged" / (h + ".jsonl")) == proof["raw_sha256"])
        require(fingerprint([proof["whole"], proof["tools"]]) == h)
        require(training_events[h] == [proof["flags"], proof["cuts"]])
        require(len(proof["flags"]) == r["trace"]["calls"])
        require(sum(proof["flags"]) == r["trace"]["tool_errors"])
        observations["compactions"] += len(proof["cuts"])
        require(t["question"] and sha(t["question"].encode()) == r["case_sha256"])
        require(sum(z["turns"] for z in t["parts"]) == r["trace"]["turns"])
        if len(t["parts"]) == 1:
            part = t["parts"][0]
            require(part["digest"] == r["token_sha256"])
            require(
                all(
                    part[k] == r["flash1214"][k]
                    for k in ("full_tokens", "supervision_tokens", "images", "thought")
                )
            )
        actions = behavior(proof["whole"], proof["flags"])
        flags.update(actions.keys())
        for k, pos in actions.items():
            examples.setdefault(k, dict(**sample(r), turn=pos))
        observations.update(
            {k: r["trace"].get(k, 0) for k in ("calls", "tool_errors", "turns")}
        )
    metrics = {
        key: distribution([sum(p[key] for p in t["parts"]) for t in tracks])
        for key in ("full_tokens", "supervision_tokens", "turns")
    }
    groups = summarize(final, meta, kept)
    require(all(groups["total"]["all"][k] == v for k, v in reg["totals"].items()))
    judges = read(WORK / "judge/report.json")
    findings = read(WORK / "findings.json")
    timeline = timing.timeline(B)
    require(timeline == read(B / "report.json")["timing"])
    flagged = set(read(WORK / "review.json"))
    require(flagged <= screened and len(flagged) == findings["flagged"])
    require(all(t["flagged"] == (t["id"] in flagged) for t in tracks))
    require(observations["turns"] == reg["totals"]["turns"])
    result = {
        "asset": asset,
        "pin": PIN,
        "manifest": read(B / "manifest.sha256"),
        "decisions": read(B / "decisions.sha256"),
        "index": training["sha256"],
        "fingerprint": reg["sha256"],
        "hashes": summary["hashes"],
        "totals": reg["totals"],
        "restored_included": restored,
        "labels": Counter(
            r["result"]["label"] if r["result"] else "pending" for r in final.values()
        ),
        "timing": timeline,
        "tokens": {
            "collection": token_usage(final.values()),
            "eligible": token_usage(ok.values()),
            "quality_excluded": token_usage(ok[h] for h in dropped),
            "quality_pending": token_usage(ok[h] for h in pending),
            "retained": token_usage(ok[h] for h in kept),
        },
        "review_usage": {
            "post": review_usage(post),
            "quality": review_usage(WORK / "judge"),
        },
        "validations": {
            k: check[k]
            for k in ("tracks", "segments", "paired", "source_equality", "loss_ranges")
        },
        "query_ids_sha256": check["queries"],
        "files": [x["sha256"] for x in check["files"]],
        "groups": groups,
        "distribution": metrics,
        "behaviors": flags,
        "tools": observations,
        "post": {k: v for k, v in read(post / "report.json").items() if k != "by_item"},
        "post_flagged": sum(bool(x["votes"]) for x in post_rows),
        "structural": {
            k: v
            for k, v in read(EXP / "occ-gate/structural-report.json").items()
            if k != "by_item"
        },
        "upstream": {k: findings[k] for k in ["unique", "flagged", "checks"]},
        "quality": {
            k: judges[k]
            for k in ("coverage", "actions", "sources", "reasons", "valid_reviews")
        },
        "quality_pending": len(pending),
        "pending_rounds": pending_rounds,
        "quality_excluded": len(dropped),
        "examples": examples,
    }
    freeze(HERE / "acceptance.json", result)
    return result


if __name__ == "__main__":
    os.umask(0o077)
    try:
        final, meta = records()
        print("collection", collect_usage(final)["platform"], flush=True)
        if sys.argv[1] == "verify":
            print("validated", evidence(final, meta)["totals"], flush=True)
        else:
            require(sys.argv[1] == "usage")
    except Exception as exc:
        import traceback

        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
