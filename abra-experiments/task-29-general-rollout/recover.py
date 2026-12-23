"""Recover a failed simulator startup with a partial journal, preserving it in place."""

from pathlib import Path
import os, sys, time, traceback
from batch import root_for, read, freeze, sha, encoded, ledger, campaign, require
from core import controller, archive, allocation, scheduler, grade
from core.dispatch import TERMINAL
from backends import abra, analysis_host


def evidence(b, s, rows, recs, *, exhausted=False):
    incident = b / "quarantine" / s.path / "incident.json"
    rec = read(incident)
    require(rec["sample"] == vars(s))
    stage, target, dataset = rec["incident"]["key"]
    require(stage == "archive" and dataset == s.dataset == "scienceworld")
    rid, cid = target.split("/")
    run = b / "runs" / rid
    require(controller.owners(b, recs, rows)["answer", s] == rid)
    attempts = [
        k
        for k, v in recs.items()
        if v["kind"] == "answer"
        and any(x["sample"] == vars(s) for x in v["inputs"].values())
    ]
    require(
        rid in attempts
        and (len(attempts) == 3 if exhausted else 1 <= len(attempts) <= 2)
    )
    require(recs[rid]["inputs"][cid]["files"] == rows[s]["files"])
    require((run / "settled.json").is_file())
    require(
        not any(
            (b / k).exists()
            for k in [
                "decisions.json",
                "retirement.json",
                s.path / "answer.json",
                s.path / "score.json",
                s.path / "verification.json",
                "answer-holds/" + s.dataset,
                "holds/" + s.dataset,
                run / (cid + ".archive.json"),
                run / (cid + ".validated.json"),
            ]
        )
    )
    x = abra.cli("status", rid, "--json")
    require(
        x["runId"] == rid
        and x["status"] in TERMINAL
        and x["cleanup"]["state"] == "completed"
    )
    (item,) = [u for u in x["result"] if u["id"] == cid]
    require(
        item["state"] == "failed"
        and item["failure"] == {"source": "sandbox", "code": "harness_error"}
    )
    require(
        "bridge.py" in item["error"]
        and "RuntimeError: simulator unavailable" in item["error"]
    )
    require(item["stats"]["model"]["calls"] == item["stats"]["tools"]["calls"] == 0)
    folder = archive.packet(b, s, "answer") / rid
    path = folder / "archive.json"
    a = read(path)
    require(
        not any(
            a.get(k)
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
    )
    require(
        a["answer_sha256"] == sha(b"")
        and [kind for kind, _ in a["wire"]] == ["abra.transport"]
    )
    require(not a["receipt"]["exports"] and not any((folder / "files").glob("*")))
    require(a["receipt"]["kill_ok"] and a["receipt"]["stop_reason"] == "unknown")
    require(
        a["source"]["session"] == item["sessionId"]
        and a["source"]["task"] == item["taskId"]
    )
    proof = dict(
        run=rid,
        session=item["sessionId"],
        task=item["taskId"],
        case_sha256=sha(s.case.encode()),
        sample_sha256=sha(encoded(vars(s))),
        attempt=len(attempts),
        failure="simulator_unavailable",
        stage="guest_init",
        model_calls=0,
        tools=0,
        answer_bytes=0,
        exports=0,
        cleanup=True,
        archive=sha(path.read_bytes()),
        error_sha256=sha(item["error"].encode()),
        incident=sha(incident.read_bytes()),
    )
    return proof, cid, incident


def release(b, proof, cid, inc):
    require(proof["attempt"] in (1, 2))
    run = b / "runs" / proof["run"]
    path = run / (cid + ".guest-init.json")
    freeze(path, proof)
    freeze(run / (cid + ".quarantine.json"), read(inc))
    freeze(
        run / (cid + ".released.json"),
        dict(
            run=proof["run"],
            id=cid,
            failure="unrecoverable_guest",
            infra_confirmed=True,
            no_valid_answer=True,
            proof=str(path.relative_to(b)),
            sha256=sha(encoded(proof)),
        ),
    )
    require(sha(inc.read_bytes()) == proof["incident"])
    inc.unlink()


def room(b):
    with allocation.transaction(b.parent) as (state, limits):
        active = allocation.totals(state)
        return min(limits[k] - active[k] for k in ("slots", "sandbox_slots"))


def retry(b):
    with ledger.locked(b):
        r = b.parent
        require(
            scheduler.finished(scheduler.snapshot(b))
            and not (b / "report.json").exists()
        )
        require(
            allocation.charge(read(r / "allocation.json")[b.name]) == allocation.ZERO
        )
        rows = ledger.manifest(b, campaign.BASE)
        c = read(b / "config.json")
        schedule = read(b / "schedule.json")
        q = grade.quota(c)
        campaign.verify_batch(b, c, schedule)
        for unit, proof in schedule.get("validated_units", {}).items():
            campaign.verify_approval(b, unit, proof)
        analysis_host.configure(c)
        recs = controller.receipts(b)
        failed = {
            s: evidence(b, s, rows, recs)
            for s in rows
            if s.dataset == "scienceworld"
            and (b / "quarantine" / s.path / "incident.json").exists()
            and read(b / "quarantine" / s.path / "incident.json")["incident"]["stage"]
            == "archive"
        }
        require(bool(failed))
        while room(b) < len(failed):
            if q.paused():
                return
            time.sleep(15)
        clear = abra.preflight(c)
        require(not q.paused() and not (b / "pause-controller").exists())
        requests = {
            s: controller.request(b, rows, [s], "answer", c, schedule, clear)
            for s in failed
        }
        with allocation.transaction(r) as (state, limits):
            require(allocation.charge(state[b.name]) == allocation.ZERO)
            state[b.name]["retained"] = dict(
                allocation.ZERO, slots=len(failed), sandbox_slots=len(failed)
            )
            require(all(v <= limits[k] for k, v in allocation.totals(state).items()))
        for s, (meta, payload) in requests.items():
            if q.paused():
                break
            require(not (b / s.path / "answer.json").exists())
            release(b, *failed[s])
            rec = abra.reserve(b, c, "answer", meta, payload)
            print(
                abra.now(),
                b.name,
                failed[s][0]["sample_sha256"][:12],
                rec["run_id"],
                flush=True,
            )
            require(abra.send(b, rec, payload, q))
        controller.run(b)
    if (
        scheduler.finished(scheduler.snapshot(b))
        and not scheduler.snapshot(b)["quarantined"]
    ):
        scheduler.call(b, "certify")
        scheduler.call(b, "report")


def audit_missing(b):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from core import decisions, trajectories
    import training

    with ledger.locked(b):
        require(scheduler.finished(scheduler.snapshot(b)))
        require(
            allocation.charge(read(b.parent / "allocation.json")[b.name])
            == allocation.ZERO
        )
        c = read(b / "config.json")
        analysis_host.configure(c)
        abra.preflight(c)
        schedule = read(b / "schedule.json")
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        recs = controller.receipts(b)
        absent = [s for s in rows if not (b / s.path / "answer.json").exists()]
        require(absent and all(s.dataset == "scienceworld" for s in absent))
        require(set(schedule["units"]) == {"mechanics", "scienceworld"})
        if not (b / "decisions.json").exists():
            missing = {}
            for s in absent:
                proof, cid, _ = evidence(b, s, rows, recs, exhausted=True)
                prior = []
                for rid, v in recs.items():
                    for key, meta in v["inputs"].items():
                        if meta["sample"] != vars(s) or rid == proof["run"]:
                            continue
                        path = b / "runs" / rid
                        entry = read(path / (key + ".released.json"))
                        raw = (b / entry["proof"]).read_bytes()
                        part = read(path / (key + ".guest-init.json"))
                        require(
                            entry["no_valid_answer"]
                            and entry["infra_confirmed"]
                            and sha(raw) == entry["sha256"]
                            and raw == encoded(part)
                        )
                        require(
                            part["archive"]
                            == sha(
                                (
                                    archive.packet(b, s, "answer")
                                    / rid
                                    / "archive.json"
                                ).read_bytes()
                            )
                        )
                        require(
                            part["sample_sha256"] == proof["sample_sha256"]
                            and part["model_calls"]
                            == part["tools"]
                            == part["exports"]
                            == 0
                            and part["cleanup"]
                        )
                        prior.append(part)
                require(sorted(v["attempt"] for v in prior) == [1, 2])
                missing[s] = dict(
                    attempts=sorted(prior, key=lambda x: x["attempt"]) + [proof]
                )
            stamp = {sha(encoded(vars(s))): v for s, v in missing.items()}
            freeze(b / "checks/unanswered.json", stamp)
            sources = {
                s: read(b / s.path / "answer.json")["artifacts"]["source"]
                for s in rows
                if s not in absent
            }
            counts = dict(training.measure(sources, b / "checks/counts"))

            def resolve(s):
                if s not in missing:
                    row = decisions.resolve(
                        b, s, rows[s], counts[s], s.dataset, c, schedule
                    )
                else:
                    proof = missing[s]["attempts"][-1]
                    row = dict(
                        item=s.dataset,
                        batch=b.name,
                        sample=s.index,
                        case_sha256=proof["case_sha256"],
                        sample_sha256=proof["sample_sha256"],
                        identity={k: proof[k] for k in ("run", "session", "task")},
                        teacher=dict(service=c["service"], model=c["model"]),
                        protocol=read(b / "manifest.sha256"),
                        evidence=decisions.evidence(b, s),
                        state="audited_pending",
                        termination="unknown",
                        review=dict(
                            issue="simulator_unavailable",
                            attempts=3,
                            proof=sha(encoded(missing[s])),
                        ),
                        archive_sha256=proof["archive"],
                        archive_verified=False,
                        replay_verified=False,
                        complete=False,
                        selected=False,
                        score=None,
                        result=None,
                        recorded_score=None,
                        usage=dict(calls=0, outputTokens=0, inputTokens=0),
                        http=dict(answer=[], judge=[]),
                        trace={},
                        k3={},
                    )
                row["stages"] = decisions.select(row)
                row["selected"] = all(row["stages"].values())
                return row

            with ThreadPoolExecutor(6) as pool:
                results = list(pool.map(resolve, rows))
            freeze(b / "decisions.json", results)
        freeze(b / "decisions.sha256", sha((b / "decisions.json").read_bytes()))
        final = decisions.effective(b, rows)
        require(
            all(final[s]["score"] is None and not final[s]["selected"] for s in absent)
        )
        export = trajectories.export(
            b,
            rows,
            {},
            SimpleNamespace(
                quarantine=False,
                dataset=None,
                clean=False,
                min_variance=None,
                min_score=-float("inf"),
                max_score=float("inf"),
            ),
        )
        require(
            trajectories.verify_index(b, rows, export)
            == sum(x["score"] is not None for x in final.values())
        )
        freeze(b / "evaluation.json", export)
        print("science", len(rows), len(absent), export["exported"], flush=True)
    scheduler.call(b, "report")


def retire_science(b):
    """Only non-FC, answer-only guests. Unanswered attempts lack normal answer receipts."""
    from core import decisions
    from benchmarks import adapter

    with ledger.locked(b):
        require(
            allocation.totals(read(b.parent / "allocation.json")) == allocation.ZERO
        )
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        require(all(m["backend"] == "dind" for m in rows.values()))
        c = read(b / "config.json")
        analysis_host.configure(c)
        abra.preflight(c)
        require(
            not any(
                list((b / k).glob("*")) for k in ("unit-holds", "holds", "answer-holds")
            )
        )
        require(
            not list(b.glob("resources/*/templates.json"))
            and not list(b.rglob("sandbox.json"))
        )
        final = decisions.effective(b, rows)
        require(all(x["result"] or x["review"].get("issue") for x in final.values()))
        ledger.summary(
            b,
            campaign.BASE,
            {
                s.dataset: getattr(adapter(s.dataset)[0], "metrics", {"score": (0, 1)})
                for s in rows
            },
            rows=rows,
        )
        recs = controller.receipts(b)
        active = controller.owners(b, recs, rows)
        missing = read(b / "checks/unanswered.json")
        checked = set()
        for rid, rec in recs.items():
            path = b / "runs" / rid
            require(rec["kind"] == "answer" and (path / "settled.json").exists())
            state = abra.cli("status", rid, "--json")
            require(
                state["runId"] == rid
                and state["status"] in TERMINAL
                and state["cleanup"]["state"] == "completed"
            )
            for cid, meta in rec["inputs"].items():
                s = ledger.Sample(**meta["sample"])
                row = final[s]
                if row["sample_sha256"] in missing:
                    history = missing[row["sample_sha256"]]
                    require(
                        not row["selected"]
                        and row["score"] is None
                        and row["review"]["proof"] == sha(encoded(history))
                    )
                    (attempt,) = [a for a in history["attempts"] if a["run"] == rid]
                    raw = (
                        archive.packet(b, s, "answer") / rid / "archive.json"
                    ).read_bytes()
                    require(
                        sha(raw) == attempt["archive"]
                        and attempt["cleanup"]
                        and attempt["model_calls"] == 0
                    )
                    require(
                        (path / (cid + ".released.json")).exists()
                        or rid == active["answer", s] == row["identity"]["run"]
                    )
                    checked.add((s, rid))
                else:
                    proof = read(b / s.path / "answer.json")["artifacts"]
                    require(
                        active["answer", s] == rid
                        and read(path / (cid + ".validated.json")) == proof
                    )
                    data, _ = grade.original(b, s, proof, "answer")
                    require(data["receipt"]["kill_ok"] is True)
        require(len(checked) == 3 * len(missing))
        freeze(
            b / "retirement.json",
            dict(
                at=abra.now(),
                readback=True,
                readback_at=abra.now(),
                terminal_runs=len(recs),
                empty_attempts=len(checked),
                cloud_delete_calls=0,
                unanswered=sha(encoded(missing)),
            ),
        )


def main(n):
    r = root_for(n)
    b = r / (r.name + "-science")
    if sys.argv[-1] == "audit":
        return audit_missing(b)
    if sys.argv[-1] == "check":
        records = controller.receipts(b)
        rows = ledger.manifest(b, campaign.BASE)
        for s in rows:
            if (b / "quarantine" / s.path / "incident.json").exists():
                proof = evidence(b, s, rows, records)[0]
                print(
                    proof["run"],
                    proof["failure"],
                    proof["attempt"],
                    proof["model_calls"],
                )
        return
    while not scheduler.finished(scheduler.snapshot(b)):
        time.sleep(20)
    time.sleep(8)
    if scheduler.snapshot(b)["quarantined"]:
        retry(b)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(int(sys.argv[1]))
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(x.filename).name, x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)
            ],
            flush=True,
        )
        sys.exit(1)
