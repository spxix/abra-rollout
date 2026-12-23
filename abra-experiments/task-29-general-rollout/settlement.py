"""Batch closeout from verified decisions and the original formal draw only."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json, sys, os, traceback
from pathlib import Path

from batch import root_for, HERE, PRIVATE, FIRST
from core import campaign, decisions, allocation, scheduler, ledger, timing
from core.files import read, freeze, sha, encoded, write
from core.prepare import PRIVATE as FRAMEWORK
from backends.abra import require, now
import coverage_metrics
from backends import abra
from core import archive, grade
from forecast import checkpoint
import delivery as d
import release
import publish_dataset as publish

DISPLAY = dict(
    zip(
        FIRST,
        [
            "SAND-Math",
            "MathConstruct",
            "Geometry3K",
            "ClassicalMechanicsV1",
            "PhysReason",
            "ScienceWorld",
            "FinQA",
            "TAT-QA",
            "HotpotQA",
            "ORBIT-20K",
            "CodeContests⁺ HQ",
            "BigCodeBench",
            "KodCode-V1",
            "COLLIE-v1",
            "Multi-IF",
            "SEQUOR",
            "SWE-Gym-Verified",
            "SWE-smith",
            "FeatureBench",
            "Terminal-Lego-15k",
            "Nemotron-Terminal-Synthetic-Tasks",
            "OpenThoughts-Agent-v1-RL",
            "AppWorld",
            "OfficeRL-500",
            "SheetCopilot",
        ],
        strict=True,
    )
)
d.names.update(DISPLAY)
NEW = "2026-12-22-v1"


def training(root):
    info = read(root / "training.json")
    path = FRAMEWORK / "experiments" / root.name / "exports" / info["file"]
    d.protected(path, 0o600)
    require(sha(path.read_bytes()) == info["sha256"])
    rows = list(map(json.loads, path.read_bytes().splitlines()))
    require(
        len(rows) == info["rows"] and info["post_rollout"]["version"] == "whole-v1.1"
    )
    require(
        all(
            sum(r["k3"][k] for r in rows) == info[k]
            for k in ["supervision_tokens", "full_tokens", "images"]
        )
    )
    for r in rows:
        require(
            r["selected"]
            and all(decisions.select(r).values())
            and r["version"] == d.training.version()
        )
        require(sha(encoded(r["source"])) == r["source_sha256"])
    return rows


def index(root):
    src = campaign.private(root) / "index.json"
    require(sha(src.read_bytes()) == read(root / "checks/draw.json")["index_sha256"])
    return read(src)["rows"]


def roots(n):
    from rolling import roots as ordered_roots
    return ordered_roots(n)


def merged(n):
    from prefix import quotas
    groups = {k: [] for k in FIRST}
    for r in roots(n):
        rows = index(r)
        require(Counter(v["item"] for v in rows) == Counter(read(r/"checks/draw.json")["counts"]))
        for v in rows:
            require(v["item"] == v["dataset"])
            groups[v["item"]].append(v)
    require({k:len(g) for k,g in groups.items()} == quotas(n))
    return [v for values in groups.values() for v in values]


def identities(n):
    ids = set()
    for j in range(1, n + 1):
        ids.update((r["dataset"], r["id"]) for r in merged(j))
        require(len(ids) == 1000 * j)
    return sha(encoded(sorted(ids)))


def budget(b, s, r, meta):
    spec = read(archive.inputs(b, s, "answer", meta["backend"]) / "task_spec.json")
    entry = abra.entry(
        read(b / "config.json"),
        read(b / "schedule.json"),
        s.dataset,
        tools=abra.agentic(spec),
    )
    cap, window = entry["maxTokens"], entry["contextWindow"]
    raw = read(archive.packet(b, s, "answer") / r["identity"]["run"] / "archive.json")
    limits = [v.get("output_limit") for k, v in raw["wire"] if k == "abra.request"]
    stats = Counter()
    for n, estimate in zip(limits, raw["context_estimates"], strict=True):
        require(type(n) is int and 0 < n <= cap)
        stats["requests"] += 1
        stats["reduced"] += int(n < cap)
        if estimate is None:
            # First request or first request after compaction lacks prior usage.
            stats["no_prior_usage"] += 1
            require(n == cap)
        else:
            require(n == min(cap, max(1, window - estimate - 4096)))
            stats["remaining_verified"] += 1
    return stats


def measure_stage(counter, stage, row):
    counter[stage + "_rows"] += 1
    for k, v in [
        ("output", (row.get("usage") or {}).get("outputTokens")),
        ("supervision", (row.get("k3") or {}).get("supervision_tokens")),
    ]:
        counter[stage + "_" + k + ("_missing" if v is None else "")] += (
            1 if v is None else v
        )


def quality(root, rows):
    lookup = {}
    limits = defaultdict(Counter)
    retention = defaultdict(Counter)
    for name in campaign.experiment(root)["shards"]:
        batch = root / name
        samples = ledger.manifest(batch, campaign.BASE, archived=True)
        for s, row in decisions.effective(batch, samples).items():
            require(s not in lookup)
            lookup[s] = (batch, s, row)
            limits[row["item"]].update(budget(batch, s, row, samples[s]))
    selected = iter(rows)
    chosen = {r["sample_sha256"] for r in rows}
    order = [lookup.pop(ledger.Sample(r["dataset"], r["id"], 1)) for r in index(root)]
    require(not lookup and len(order) == 1000)
    counts = defaultdict(Counter)
    examples = {}
    for b, s, r in order:
        c = counts[r["item"]]
        c["dispatched"] += 1
        c["scored"] += int(r["score"] is not None)
        c["full_score"] += int(r["score"] == 1)
        c["base_eligible"] += int(r["selected"])
        stage = (
            "pending"
            if r["score"] is None
            else "loss"
            if r["score"] != 1
            else "base_excluded"
            if not r["selected"]
            else "screen_excluded"
        )
        c[stage] += 1
        if r["selected"] and r["sample_sha256"] in chosen:
            actual = next(selected)
            require(
                all(
                    actual[k] == r[k]
                    for k in [
                        "sample_sha256",
                        "source_sha256",
                        "projection_sha256",
                        "identity",
                        "k3",
                        "spans",
                    ]
                )
            )
            c["screen_excluded"] -= 1
            c["retained"] += 1
            c["supervision_tokens"] += r["k3"]["supervision_tokens"]
            stage = "retained"
        measure_stage(retention[r["item"]], "total", r)
        measure_stage(retention[r["item"]], stage, r)
        c["complete"] += int(r["complete"])
        if stage == "loss":
            c["partial" if r["score"] else "zero"] += 1
        examples.setdefault(
            r["item"] + "/" + stage,
            {
                k: r[k]
                for k in ("case_sha256", "sample", "identity", "termination", "score")
            },
        )
    require(next(selected, None) is None)
    for c in counts.values():
        require(
            c["dispatched"]
            == sum(
                c[k]
                for k in (
                    "pending",
                    "loss",
                    "base_excluded",
                    "screen_excluded",
                    "retained",
                )
            )
        )
    for c in retention.values():
        for unit in [
            "rows",
            "output",
            "supervision",
            "output_missing",
            "supervision_missing",
        ]:
            require(
                c["total_" + unit]
                == sum(
                    c[k + "_" + unit]
                    for k in (
                        "pending",
                        "loss",
                        "base_excluded",
                        "screen_excluded",
                        "retained",
                    )
                )
            )
    sched = release.timeline(root)
    return dict(
        sources=counts,
        budgets=limits,
        retention=retention,
        examples=examples,
        usage=release.model_usage(order),
        timing=sched,
        phases=timing.campaign_phases(root, sched),
    )


def expenses(n, current):
    usage = [read(checkpoint(j))["usage"] for j in range(1, n)] + [current]
    total = Counter()
    for u in usage:
        a = u["assistants"]
        total.update(
            questions=1000,
            inputs=sum(a.get(k, 0) for k in ("input", "cacheRead", "cacheWrite"))
            + u["delta"]["input"],
            outputs=a.get("output", 0) + u["delta"]["output"],
        )
    reference = dict(questions=4000, inputs=908012091, outputs=37715950)
    scenarios = {k: round(1655 * total[k] / v, 2) for k, v in reference.items()}
    return dict(
        cumulative=total,
        reference_counts=reference,
        reference_usd=1655,
        starting_estimate_usd=4800,
        actual_usd=None,
        estimated_usd_by_basis=scenarios,
        full_run_at_current_mix_usd={
            k: round(v * 10 / n, 2) for k, v in scenarios.items()
        },
        remaining_questions=10000 - total["questions"],
    )


def retire(batch):
    if not (batch / "retirement.json").exists():
        if (batch / "checks/unanswered.json").is_file():
            from recover import retire_science

            retire_science(batch)
        else:
            scheduler.call(batch, "retire")
    require(read(batch / "retirement.json")["readback"])


def office_readback(root):
    """Account for isolated verifier runs outside the original campaign run folders."""
    from core import grade

    checks = {}
    office = root / (root.name + "-office")
    for path in sorted(root.glob("checks/office-replay/*/runs/*/receipt.json")):
        folder = path.parents[2]
        rec = read(path)
        (cid,) = rec["ids"]
        rid = path.parent.name
        require(rec["kind"] == "verify" and rid == rec["run_id"] and rid not in checks)
        s = ledger.Sample(**rec["inputs"][cid]["sample"])
        proof = read(folder / s.path / "verification.json")
        decision = read(office / s.path / "adjudication.json")
        settled = read(folder / "settled.json")
        require(
            s.dataset == "office_rl"
            and proof == read(path.parent / (cid + ".validated.json"))
            and proof["identity"]["run"] == rid
            and proof["identity"] == decision["verification"] == settled["identity"]
            and sha(encoded(proof)) == settled["validated"] == decision["proof"]
            and decision["additional_generation"] == 0
            and settled["score"] == decision["result"]["score"]
        )
        packet, _ = grade.original(folder, s, proof, "verify")
        state = abra.cli("status", rid, "--json")
        require(
            state["runId"] == rid
            and state["status"] == "COMPLETED"
            and state["cleanup"]["state"] == "completed"
            and packet["receipt"]["kill_ok"] is True
            and not any(k == "abra.request" for k, _ in packet.get("wire", []))
        )
        checks[rid] = dict(verified=settled["validated"], score=settled["score"])
    return checks


def outstanding(batch):
    """Allow only individually evidenced, unresolved infrastructure cases."""
    from core import controller, grade
    from core.dispatch import TERMINAL

    snap = scheduler.snapshot(batch)
    require(scheduler.finished(snap) and snap["quarantined"] > 0)
    require(not snap.get("quota_paused") and not snap.get("judge_paused"))
    require(not (batch / "decisions.json").exists())
    rows = ledger.manifest(batch, campaign.BASE, archived=True)
    recs = controller.receipts(batch)
    owners = controller.owners(batch, recs, rows)
    result = {}
    states = {}
    for rid in recs:
        require((batch / "runs" / rid / "settled.json").exists())
    for s in rows:
        if (batch / s.path / "score.json").exists():
            continue
        key = sha(encoded(vars(s)))
        answer = batch / s.path / "answer.json"
        original = answer.exists()
        kind = "verify" if original else "answer"
        rid = owners.get((kind, s))
        if rid:
            path = batch / "checks/disk" / (rid + "-" + key + ".json")
            require((batch / "quarantine" / s.path / "incident.json").exists())
            proof = read(path)
            require(
                proof["status"] in ("startup_audit", "await_capacity")
                and proof["kill_ok"] is True
            )
            require(
                proof["run"] == rid
                and proof["archive"]
                == sha(
                    (archive.packet(batch, s, kind) / rid / "archive.json").read_bytes()
                )
            )
            require(proof["calls"] == 0)
            if rid not in states:
                q = abra.cli("status", rid, "--json")
                require(
                    q["runId"] == rid
                    and q["status"] in TERMINAL
                    and q["cleanup"]["state"] == "completed"
                )
                states[rid] = q
            (item,) = [t for t in states[rid]["result"] if t["id"] == proof["cid"]]
            require(
                item["sessionId"] == proof["session"]
                and item["taskId"] == proof["task"]
                and item["state"] == "failed"
                and item["stats"]["model"]["calls"] == 0
            )
        else:
            path = batch / "checks/deferred" / (key + ".json")
            proof = read(path)
            require(
                proof["status"] == "await_capacity"
                and proof["stage"] == "before_dispatch"
            )
            signal = proof["evidence"]
            require(
                signal["digest"] == proof["digest"]
                and sha((HERE / signal["evidence"]).read_bytes()) == signal["sha256"]
            )
        require(
            proof["sample_sha256"] == key
            and proof["case_sha256"] == sha(s.case.encode())
            and proof["shard"] == batch.name
            and proof["kind"] == kind
        )
        if original:
            require(
                proof["action"] == "verify_only"
                and proof["answer_sha256"] == sha(answer.read_bytes())
            )
            grade.original(batch, s, read(answer)["artifacts"], "answer")
        else:
            require(
                proof["action"] == "answer"
                and proof["digest"] == rows[s]["image"]["digest"]
            )
        result[s] = proof
    require(
        len(result) == snap["quarantined"] and len(rows) == snap["scored"] + len(result)
    )
    return result


def partial_decisions(b, rows, pending):
    # Leave immutable final decisions and published indexes open for recovery.
    import training as reader
    from backends import analysis_host

    c = read(b / "config.json")
    analysis_host.configure(c)
    schedule = read(b / "schedule.json")
    sources = {
        s: read(b / s.path / "answer.json")["artifacts"]["source"]
        for s in rows
        if s not in pending
    }
    counts = dict(reader.measure(sources, b / "checks/counts")) if sources else {}
    units = {
        (u["dataset"], cid): k for k, u in schedule["units"].items() for cid in u["ids"]
    }
    final = {}
    for s in rows:
        if s in pending:
            proof = pending[s]
            row = dict(
                item=s.dataset,
                sample_sha256=proof["sample_sha256"],
                score=None,
                selected=False,
                review=dict(issue=proof["status"], evidence=sha(encoded(proof))),
            )
            if proof["kind"] == "verify":
                a = read(b / s.path / "answer.json")["artifacts"]
                raw, _ = grade.original(b, s, a, "answer")
                row.update(
                    identity=a["identity"],
                    trace={},
                    usage=a.get("usage"),
                    http=dict(answer=raw["http_attempts"]),
                )
        else:
            row = decisions.resolve(
                b, s, rows[s], counts[s], units[s.dataset, s.case], c, schedule
            )
            row["stages"] = decisions.select(row)
            row["selected"] = all(row["stages"].values())
        final[s] = row
    freeze(b / "checks/interim-decisions.json", list(final.values()))
    return final


def interim(n):
    from backends import analysis_host
    from core import trajectories, inventory
    import training as reader
    from training import post_rollout

    r = root_for(n)
    p = campaign.experiment(r)
    cfg = read(r / "runtime.json")
    abra.preflight(cfg)
    from account import current as scan
    scan(cfg, exclude=roots(n))
    analysis_host.configure(cfg)
    remaining = {}
    lookup = {}
    for part in roots(n):
        require(allocation.totals(read(part / "allocation.json")) == allocation.ZERO)
        other = campaign.experiment(part)
        require(p["post_rollout"] == other["post_rollout"])
        for name in other["shards"]:
            b = part / name
            rows = ledger.manifest(b, campaign.BASE, archived=True)
            if (b / "report.json").exists():
                final = decisions.effective(b, rows)
                require(trajectories.verify_index(b, rows, read(b / "evaluation.json")) ==
                        sum(row["score"] is not None for row in final.values()))
            else:
                with ledger.locked(b):
                    left = outstanding(b)
                    remaining.update(left)
                    final = partial_decisions(b, rows, left)
            for sample, row in final.items():
                require(sample not in lookup)
                lookup[sample] = (b, sample, row)
    order = [lookup.pop(ledger.Sample(v["dataset"], v["id"], 1)) for v in merged(n)]
    require(not lookup and len(order) == 1000)
    version = post_rollout.policy(p["config"]["judge"])
    require(version == p["post_rollout"])
    active = r / "post-rollout" / post_rollout.VERSION
    folder = active / "interim"
    freeze(folder / "review-workers.json", read(active / "review-workers.json"))
    import screening
    chosen, report = screening.screen(
        folder, version, order, offline=(folder / "report.json").is_file()
    )
    # Keep verdicts reusable during final closeout, keyed by the full original request.
    for f in (folder / "cache").glob("*.json"):
        write(active / "cache" / f.name, f.read_bytes())
    output = decisions.delivery(r, chosen)
    summary = reader.verify_index(output, sha(output.read_bytes()))
    require(summary["rows"] == len(chosen) == report["kept"])
    sources = defaultdict(Counter)
    for b, s, row in order:
        c = sources[s.dataset]
        c["reserved"] += 1
        c["dispatched"] += int(
            s not in remaining
            or remaining[s].get("stage") != "before_dispatch"
            or remaining[s]["kind"] == "verify"
        )
        c["scored"] += int(row["score"] is not None)
        c["pending"] += int(row["score"] is None)
        if s in remaining:
            c[remaining[s]["status"]] += 1
    for b, s, row in chosen:
        sources[s.dataset]["retained"] += 1
        sources[s.dataset]["supervision_tokens"] += row["k3"]["supervision_tokens"]
    require(sum(c["reserved"] for c in sources.values()) == 1000)
    usage = release.model_usage(
        [(b, s, row) for b, s, row in order if row.get("identity")]
    )
    proof = dict(
        state="interim",
        identities=identities(n),
        sources=sources,
        usage=usage,
        expenses=expenses(n, usage),
        training=summary,
        pending={v["sample_sha256"]: v for v in remaining.values()},
        screening=sha(encoded(report)),
        resource_deletions=0,
    )
    freeze(r / "checks/interim.json", proof)
    print(now(), r.name, "interim", len(remaining), summary, flush=True)


def close(n):
    root = root_for(n)
    require(allocation.totals(read(root / "allocation.json")) == allocation.ZERO)
    p = campaign.experiment(root)
    require(all((root / k / "report.json").exists() for k in p["shards"]))
    with ledger.locked(root):
        # deliver verifies the chosen index before sealing it. An interrupted
        # closeout can only replay a sealed decision from the offline cache.
        campaign.deliver(root, offline=(root / "training.json").is_file())
    rows = training(root)
    require(len({r["sample_sha256"] for r in rows}) == len(rows))
    part = f"part-{n - 1:05}.parquet"
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(retire, root / k) for k in p["shards"]]
        coverage = pool.submit(coverage_metrics.summarize, d, rows)
        supplemental = pool.submit(office_readback, root)
        result = quality(root, rows)
        lock = d.protect()
        try:
            proof = d.run({part: rows}, root.name)
        finally:
            lock.close()
        for job in jobs:
            job.result()
        result["coverage"] = coverage.result()
        result["office_replays"] = supplemental.result()
    with ledger.locked(root):
        if not (root / "resources.json").exists():
            campaign.settle(root)
    if n == 1 and (root / "checks/warehouse-migration.json").exists():
        from smith_migration import clean
        from subscription import failure

        try:
            clean()
        except Exception as exc:
            # A reference or ownership conflict prevents cleanup only.
            failure(exc)
    result.update(
        training=read(root / "training.json"),
        readback=proof["totals"],
        resources=sha((root / "resources.json").read_bytes()),
        expenses=expenses(n, result["usage"]),
        identities=identities(n),
    )
    require(sum(x["retained"] for x in result["sources"].values()) == len(rows))
    freeze(root / "checks/settlement.json", result)
    print(now(), root.name, "closed", proof["totals"], flush=True)


def final():
    from forecast import DOMAIN
    from image_queue import account

    require(
        all((root_for(n) / "checks/settlement.json").exists() for n in range(1, 11))
    )
    identities(10)
    freeze(HERE / "checks/image-reconciliation.json", account(10))
    groups = {f"part-{n - 1:05}.parquet": training(root_for(n)) for n in range(1, 11)}
    lock = d.protect()
    try:
        folder = PRIVATE / NEW
        folder.mkdir(mode=0o700, exist_ok=True)
        for n, part in enumerate(groups, 1):
            src = PRIVATE / root_for(n).name
            proof = read(HERE / "checks" / (src.name + ".json"))
            require(d.verify.file_hash(src / part) == proof["hashes"][part])
            if not (folder / part).exists():
                os.link(src / part, folder / part)
            refs = PRIVATE / (src.name + "-proofs") / (part + ".json")
            write(PRIVATE / (NEW + "-proofs") / refs.name, refs.read_bytes())
        result = d.run(groups, NEW)
        doc = publish.doc(
            result,
            DOMAIN,
            DISPLAY,
            "2026 年 12 月 22 日启动采集。Gemini 4 Carbon 以 high 思考档和服务默认采样生成。无工具任务采用 400,000 上下文和 131,072 输出上限，有工具或客体时为 320,000 和 65,536。十批各 1,000 题，跨批按题目身份去重，保留首次有效作答。只保留完成、满分、可回放的整条轨迹，压缩前整轨最多 400,000 K3 tokens，工具配对、思考有效，经过整轨凭据与评分行为筛选。",
        )
        publish.publish(result, doc)
    finally:
        lock.close()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] == "publish":
            final()
        elif sys.argv[1] == "interim":
            n = int(sys.argv[2])
            from contextlib import ExitStack
            with ExitStack() as stack:
                for r in roots(n):
                    stack.enter_context(ledger.locked(r))
                interim(n)
        else:
            close(int(sys.argv[1]))
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        sys.exit(1)
