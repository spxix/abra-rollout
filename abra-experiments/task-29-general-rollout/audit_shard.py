"""Resolve only recorded post-run audit errors, using original artifacts and no new calls."""

import os, sys
from wave import (
    HERE,
    PRIVATE,
    read,
    sha,
    encoded,
    require,
    freeze,
    campaign,
    ledger,
    scheduler,
)
from sequence import busy, LOG
from backends import analysis_host
from core import decisions, archive, grade, replay
from subscription import failure


def dialogue(b, s, meta, error):
    rec = read(b / s.path / "score.json")
    a = b / s.path / "answer.json"
    require(rec["sample"] == vars(s) and rec["answer_sha256"] == sha(a.read_bytes()))
    initial = rec["result"]
    values = [replay.recorded_score(b, s, meta) for _ in range(2)]
    require(all(v == initial for v in values))
    freeze(
        b / "checks/replay" / (error["sample_sha256"] + ".json"),
        dict(
            identity=read(a)["identity"],
            error=sha(encoded(error)),
            initial=sha(encoded(initial)),
            sequential=[sha(encoded(x)) for x in values],
            score=initial["score"],
            additional_generation=0,
        ),
    )


def filtered(b, s, meta, proof, measurement):
    # Apply the existing rule for a filtered fragment after paired tools.
    raw, files = grade.original(b, s, proof, "answer")
    require(
        s.dataset in ("orbit", "mechanics")
        and proof["platform"] == "failed"
        and proof["stop"] == "error"
    )
    require(
        not files
        and not raw["ready_conflict"]
        and not raw["ready_matches"]
        and not raw["stops"]
    )
    require(
        not grade.incomplete_reason(raw)
        and raw["receipt"]["archive_verified"]
        and raw["receipt"]["kill_ok"]
    )
    require(
        not list((archive.material(b, s) / s.path.name / "judge").glob("*.request"))
    )
    reasons = [v.get("finish_reason") for k, v in raw["wire"] if k == "abra.response"]
    n = len(reasons)
    require(n > 1 and reasons == ["tool_calls"] * (n - 1) + ["content_filter"])
    require(
        len(raw["http_attempts"]) == n
        and all(h["status"] == 200 for h in raw["http_attempts"])
    )
    require(
        [u["stopReason"] for u in raw["assistants"]]
        == ["toolUse"] * (n - 1) + ["error"]
    )
    calls = {t["id"]: t["name"] for t in raw["calls"]}
    require(calls == {t["id"]: t["name"] for t in raw["tools"]})
    require(len(raw["calls"]) == len(calls) == len(raw["tools"]) >= n - 1)
    trace = measurement["trace"]
    require(
        trace["calls"] == len(calls) and trace["turns"] == n and trace["unpaired"] == 0
    )
    require(measurement["delivery"] == ["run.started", "run.failed"])
    details = dict(fragment_sha256=raw["answer_sha256"], events=measurement["delivery"])
    freeze(
        b / "checks/replay" / (sha(encoded(vars(s))) + ".json"),
        dict(
            identity=proof["identity"],
            archive=proof["archive_sha256"],
            finish="content_filter",
            paired=len(calls),
            turns=n,
            score=0,
            additional_generation=0,
            **details,
        ),
    )
    return dict(origin="independent_replay", score=0, label="content_filter"), details


def startup(b):
    """A failed guest setup with an archived transport stub remains unresolved."""
    import disk_queue
    from core import controller, allocation
    from core.dispatch import TERMINAL
    from backends import abra

    name = "finish-" + b.name
    require(name in read(HERE / "checks/sequence.json")["errors"])
    with (
        ledger.locked(PRIVATE / b.parent.name / "finish" / b.name),
        ledger.locked(PRIVATE / "disk-monitor"),
        ledger.locked(b),
    ):
        cfg = read(b / "config.json")
        abra.preflight(cfg)
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        recs = controller.receipts(b)
        owners = controller.owners(b, recs, rows)
        missing = [s for s in rows if not (b / s.path / "answer.json").exists()]
        require(missing)
        for s in missing:
            rid = owners["answer", s]
            r = recs[rid]
            p = b / "runs" / rid
            (cid,) = [i for i, w in r["inputs"].items() if w["sample"] == vars(s)]
            q = abra.cli("status", rid, "--json")
            (x,) = [t for t in q["result"] if t["id"] == cid]
            a = archive.packet(b, s, "answer") / rid / "archive.json"
            v = read(a)
            u = v["receipt"]
            h = p / (cid + ".archive.json")
            f = read(h)
            inc = b / "quarantine" / s.path / "incident.json"
            require(s.dataset == "swe_gym")
            require(
                scheduler.finished(scheduler.snapshot(b))
                and allocation.charge(read(b.parent / "allocation.json")[b.name])
                == allocation.ZERO
            )
            require(
                not any(
                    (b / path).exists()
                    for path in (
                        s.path / "answer.json",
                        s.path / "score.json",
                        s.path / "verification.json",
                        "decisions.json",
                        "retirement.json",
                        p / (cid + ".validated.json"),
                    )
                )
            )
            require(
                rid == controller.owners(b, recs, rows)["answer", s]
                and r["inputs"][cid]["sample"] == vars(s)
                and r["kind"] == "answer"
                and read(inc)["sample"] == vars(s)
                and read(inc)["incident"]["stage"] == "audit"
            )
            require(
                q["runId"] == rid
                and q["status"] in TERMINAL
                and q["cleanup"]["state"] == "completed"
                and x["state"] == "failed"
                and x["failure"] == {"source": "sandbox", "code": "harness_error"}
            )
            require(
                x["stats"]["model"]["calls"] == x["stats"]["tools"]["calls"] == 0
                and v["answer_sha256"] == sha(b"")
                and [k for k, w in v["wire"]] == ["abra.transport"]
            )
            require(
                not any(
                    v.get(k)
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
                and not u.get("exports")
                and not any((a.parent / "files").glob("*"))
            )
            require(
                f["identity"]["session"] == x["sessionId"] == v["source"]["session"]
                and f["identity"]["task"] == x["taskId"] == v["source"]["task"]
                and f["identity"]["run"] == rid
            )
            require(
                not f["files"]
                and f["source"] == v["source"]
                and f["archive_sha256"] == sha(a.read_bytes())
            )
            require(
                u["execution_env"] == "dind"
                and u["image"].rsplit("@", 1)[-1] == rows[s]["image"]["digest"]
                and u["kill_ok"] is True
                and u["pull_finished_ms"] > u["pull_started_ms"]
                and u["initialization"]["failed_stage"] == "setup"
            )
            require(
                u["guest_command_errors"] == 1
                and not u["oom_kill"]
                and u["guest_disk_free_bytes"]["minimum"] > 0
                and disk_queue.classify(x["error"], u) == ("initialization", None)
            )
            key = sha(encoded(vars(s)))
            proof = dict(
                batch=b.parent.name,
                shard=b.name,
                dataset=s.dataset,
                case_sha256=sha(s.case.encode()),
                sample_sha256=key,
                sample=s.index,
                digest=rows[s]["image"]["digest"],
                run=rid,
                cid=cid,
                session=x["sessionId"],
                task=x["taskId"],
                kind="answer",
                stage="initialization",
                failed_stage="setup",
                signal=None,
                status="startup_audit",
                action="answer",
                calls=0,
                tools=0,
                archive=sha(a.read_bytes()),
                error_sha256=sha(x["error"].encode()),
                answer_sha256=None,
                completed=read(p / "settled.json")["at"],
                kill_ok=u["kill_ok"],
                pull_ms=u["pull_finished_ms"] - u["pull_started_ms"],
                guest_minimum=u["guest_disk_free_bytes"]["minimum"],
                incident=sha(inc.read_bytes()),
                archive_record=sha(h.read_bytes()),
            )
            freeze(b / "checks/disk" / (rid + "-" + key + ".json"), proof)
        print(b.name, len(missing), disk_queue.summary())
    (LOG / (name + ".resume")).touch()


def review(b):
    if b.name.endswith("-gym"):
        return startup(b)
    r = b.parent
    key = "finish-" + b.name
    require(
        b.name in campaign.experiment(r)["shards"]
        and key in read(HERE / "checks/sequence.json")["errors"]
    )
    with ledger.locked(PRIVATE / r.name / "finish" / b.name), ledger.locked(b):
        require(
            scheduler.finished(scheduler.snapshot(b))
            and not (b / "decisions.json").exists()
        )
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        analysis_host.configure(read(b / "config.json"))
        errors = read(b / "checks" / (b.name + "-errors.json"))
        require(errors)
        allowed = set()
        for e in errors:
            require(e["error"] == "ValueError")
            (s,) = [x for x in rows if sha(encoded(vars(x))) == e["sample_sha256"]]
            require(s.dataset == e["item"])
            if s.dataset == "multi_if" and ["decisions.py", 225] in e["lines"]:
                dialogue(b, s, rows[s], e)
            else:
                require(s.dataset in ("orbit", "mechanics") and ["decisions.py", 76] in e["lines"])
                allowed.add(s)
        pool, rule = decisions.ThreadPoolExecutor, decisions.independent

        def independent(root, s, *args):
            if root == b and s in allowed:
                return filtered(root, s, *args)
            return rule(root, s, *args)

        decisions.ThreadPoolExecutor = lambda *args, **kw: pool(max_workers=1)
        decisions.independent = independent
        try:
            campaign.certify(b)
        finally:
            decisions.ThreadPoolExecutor, decisions.independent = pool, rule
        require((b / "evaluation.json").is_file())
    (LOG / (key + ".resume")).touch()
    print(b.name, len(errors), "verified")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        review(HERE / sys.argv[1] / sys.argv[2])
    except Exception as e:
        failure(e)
        sys.exit(1)
