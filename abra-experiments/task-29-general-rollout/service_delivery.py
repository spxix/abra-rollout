"""Read back original-ledger retries. Preserve the first ten-batch snapshot."""

from service_retry import *
from settlement import release
from core.progress import Journal
from training import post_rollout
import screening, training


def close_attempts(cases):
    """Only return the six answer grants after complete terminal and archive proof."""
    runs = {}
    held = Counter()
    for b, s, x, _ in cases:
        dest = directory(b, x)
        held[b] += 1
        with ledger.locked(dest):
            recs = controller.receipts(dest)
            require(sum(r["kind"] == "answer" for r in recs.values()) == 1)
            for rid, rec in recs.items():
                proof = read(dest / "runs" / rid / "settled.json")
                require(
                    rid not in runs
                    and proof["state"] in TERMINAL
                    and proof["cleanup"] == "completed"
                )
                require(
                    proof["receipt"] == sha(encoded(rec))
                    and proof["cases"] == proof["stats"]["validated"] == 1
                )
                runs[rid] = proof
            if (dest / s.path / "score.json").is_file():
                continue
            # A failed first response has no score. Journal its real grading failure
            # and let the ordinary independent replay classify the archived response.
            require(
                len(recs) == 1 and not (dest / s.path / "verify-ready.json").exists()
            )
            proof = read(dest / s.path / "answer.json")["artifacts"]
            rid = proof["identity"]["run"]
            raw, files = grade.original(dest, s, proof, "answer")
            require(
                proof["stop"] == "error"
                and not files
                and not raw["calls"]
                and not raw["tools"]
            )
            require(
                raw["answer_sha256"] == sha(b"")
                and not raw["stops"]
                and not grade.incomplete_reason(raw)
            )
            require(
                not any(
                    raw.get(k)
                    for k in (
                        "quota_exhausted",
                        "payment_required",
                        "ready_matches",
                        "ready_conflict",
                    )
                )
            )
            (http,) = raw["http_attempts"]
            (response,) = [v for k, v in raw["wire"] if k == "abra.response"]
            require(
                http["call"] == http["attempt"] == 1
                and http["status"] == 200
                and not any(
                    response.get(k) for k in ("usage", "finish_reason", "reasoning")
                )
            )
            q = abra.cli("status", rid, "--json")
            (t,) = q["result"]
            require(
                q["runId"] == rid
                and q["cleanup"]["state"] == "completed"
                and t["state"] == "failed"
            )
            require(
                t["sessionId"] == proof["identity"]["session"]
                and t["taskId"] == proof["identity"]["task"]
            )
            h = sha(t["error"].encode())
            require(
                h in ERRORS
                and not t["stats"]["tools"]["calls"]
                and t["stats"]["model"]["calls"] == 1
            )
            try:
                grade.stop(raw)
            except ValueError as exc:
                incident = dict(
                    at=runs[rid]["at"],
                    stage="grade",
                    error=type(exc).__name__,
                    sample_sha256=x["sample_sha256"],
                    identity=proof["identity"],
                    archive=proof["archive_sha256"],
                    http=200,
                    requests=1,
                    tool_calls=0,
                    answer_bytes=0,
                    finish_reason=None,
                    wire_usage=None,
                    upstream=ERRORS[h],
                    error_sha256=h,
                    additional_attempts=0,
                )
                Journal(dest, read(dest / "config.json")).isolate(s, incident)
                require(
                    read(dest / "quarantine" / s.path / "incident.json")["incident"]
                    == incident
                )
            else:
                raise ValueError("unclassified delivery")
    freeze(
        SCOPE / "terminal-runs.json",
        dict(runs=runs, counts=Counter(r["kind"] for r in runs.values())),
    )
    require(
        allocation.totals(read(SCOPE / "verification/allocation.json"))
        == allocation.ZERO
    )
    for r in sorted({b.parent for b in held}):
        changes = {}
        for b, count in held.items():
            if b.parent != r:
                continue
            state = read(r / "allocation.json")[b.name]
            require(state["applied"] == state["retained"] == allocation.ZERO)
            require(
                state["target"]
                in (
                    dict(allocation.ZERO, slots=count, sandbox_slots=count),
                    allocation.ZERO,
                )
            )
            if state["target"] != allocation.ZERO:
                changes[b.name] = allocation.ZERO
        if changes:
            require(allocation.grant(r, changes) == allocation.ZERO)


def results(cases):
    cfg = read(cases[0][0] / "config.json")
    analysis_host.configure(cfg)
    sources = {}
    for b, s, x, meta in cases:
        dest = directory(b, x)
        require(
            read(dest / "parent.json")["first"] == x["identity"]
            and read(dest / "config.json") == read(b / "config.json")
        )
        require(read(dest / "schedule.json") == read(b / "schedule.json"))
        require(read(dest / "manifest.sha256") == read(b / "manifest.sha256"))
        recs = controller.receipts(dest)
        require(
            Counter(rec["kind"] for rec in recs.values())
            == Counter(
                answer=1, verify=int((dest / s.path / "verify-ready.json").exists())
            )
        )
        for rid, rec in recs.items():
            run = dest / "runs" / rid
            proof = read(run / "settled.json")
            require(
                proof["receipt"] == sha(encoded(rec))
                and proof["cleanup"] == "completed"
                and proof["cases"] == 1
            )
            require(
                rec["experiment"] == b.name
                and rec["inputs"][rec["ids"][0]]["sample"] == vars(s)
            )
        answer = read(dest / s.path / "answer.json")
        require(
            answer["identity"]["run"] in recs
            and answer["identity"]["run"] != x["identity"]["run"]
        )
        sources[s] = answer["artifacts"]["source"]
    measured = dict(training.measure(sources, SCOPE / "counts"))
    order = []
    for b, s, x, meta in cases:
        dest = directory(b, x)
        row = decisions.resolve(
            dest,
            s,
            meta,
            measured[s],
            x["item"],
            read(b / "config.json"),
            read(b / "schedule.json"),
        )
        require(
            row["teacher"] == x["teacher"]
            and row["sample_sha256"] == x["sample_sha256"]
            and row["protocol"] == x["protocol"]
        )
        row["stages"] = decisions.select(row)
        row["selected"] = all(row["stages"].values())
        freeze(dest / "checks/decision.json", row)
        order.append((dest, s, row))
    return order


def process(cases, order):
    p = campaign.experiment(root_for(1))
    version = post_rollout.policy(p["config"]["judge"])
    require(
        all(
            campaign.experiment(b.parent)["post_rollout"] == version
            for b, _, _, _ in cases
        )
    )
    folder = SCOPE / "post-rollout" / post_rollout.VERSION / "interim"
    freeze(
        folder / "review-workers.json",
        read(
            root_for(1) / "post-rollout" / post_rollout.VERSION / "review-workers.json"
        ),
    )
    with ledger.locked(PRIVATE / "t29-b11-mix/review"):
        require(not grade.quota(p["config"]["judge"]).paused())
        kept, report = screening.screen(
            folder, version, order, offline=(folder / "report.json").is_file()
        )
    index = decisions.delivery(SCOPE, kept, destination=CLAIMS / "exports")
    summary = training.verify_index(index, sha(index.read_bytes()))
    rows = list(map(json.loads, index.read_bytes().splitlines()))
    require(summary["rows"] == report["kept"] == len(rows) == len(kept))
    retained = {v["sample_sha256"]: v for v in rows}
    records = []
    for (b, s, x, meta), (dest, other, row) in zip(cases, order, strict=True):
        require(s == other and x["score"] is None)
        verify = dest / s.path / "verification.json"
        item = dict(
            shard=b.name,
            dataset=x["item"],
            case_sha256=x["case_sha256"],
            sample=s.index,
            sample_sha256=x["sample_sha256"],
            original=x["identity"],
            second=row["identity"],
            verification=read(verify)["identity"] if verify.exists() else None,
            ledger=str(dest.relative_to(HERE)),
            archive=row["archive_sha256"],
            decision=sha(encoded(row)),
            score=row["score"],
            issue=(row.get("review") or {}).get("issue"),
            eligible=row["selected"],
            retained=x["sample_sha256"] in retained,
            termination=row["termination"],
            supervision_tokens=retained.get(x["sample_sha256"], {})
            .get("k3", {})
            .get("supervision_tokens", 0),
        )
        records.append(item)
    freeze(
        SCOPE / "resolution.json",
        dict(
            items=records,
            usage=release.model_usage(order),
            training=summary,
            scope=sha((SCOPE / "scope.json").read_bytes()),
            screening=sha(encoded(report)),
        ),
    )
    print(
        abra.now(),
        "resolved",
        Counter((r["dataset"], r["score"], r["retained"]) for r in records),
        summary,
        flush=True,
    )
    return rows, records


def archived(cases):
    from configs import service
    import subprocess

    preflight = read(SCOPE / "preflight.json")
    require(sha((SCOPE / "scope.json").read_bytes()) == preflight["scope"])
    tree = WORK / ".local/task-29-source/general-rollout"
    require(
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tree).decode().strip()
        == preflight["source"]
    )
    require(
        not subprocess.check_output(
            ["git", "status", "--porcelain", "--", "."], cwd=tree
        )
    )
    for name in (
        "core/grade.py",
        "core/decisions.py",
        "core/replay.py",
        "core/archive.py",
        "training/post_rollout.py",
    ):
        require((tree / name).read_bytes() == (campaign.BASE / name).read_bytes())
    for b, s, x, meta in cases:
        c = read(b / "config.json")
        require(c["source_commit"] == preflight["source"])
        provider = service.model_config(
            c["service"],
            c["model"],
            specs=tree / "configs/models.json",
            profile=c.get("model_profile"),
        )
        require(abra.provider(c) == provider["providers"][c["service"]])
    require(
        {rid for b, _, x, _ in cases for rid in controller.receipts(directory(b, x))}
        == read(SCOPE / "terminal-runs.json")["runs"].keys()
    )
    process(cases, results(cases))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        configure()
        with ledger.locked(CLAIMS):
            cases = list(samples())
            if sys.argv[1:] == ["close"]:
                audit(cases)
                close_attempts(cases)
            else:
                require(sys.argv[1:] == ["archive"])
                archived(cases)
    except Exception as e:
        failure(e)
        sys.exit(1)
