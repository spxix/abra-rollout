"""Reconcile first grades with original deliveries. Never sample or contact a judge."""

import json
from concurrent.futures import ThreadPoolExecutor

from backends import abra, analysis_host
from backends.audit import audit_wire, check_users, skipped_turns
from benchmarks._gym import AmbiguousGymVerdict
from benchmarks._llm_judge import JudgeExhausted, TransportExhausted
from . import archive, grade, ledger, replay
from .errors import InconclusiveVerifier
from .files import encoded, read, sha, freeze, write
from .prepare import BASE, PRIVATE


def select(row):
    from training import counts

    t, k = row["trace"], counts(row)
    n = k.get("full_tokens")
    return dict(
        complete=bool(row["complete"] and not t.get("error_turns")),
        full_score=row["score"] == 1,
        original=bool(row["replay_verified"] and row["archive_verified"] and k),
        length=type(n) is int and n <= 400000,
        thinking=bool(
            type(t.get("turns")) is int
            and type(t.get("missing")) is int
            and t["turns"] > t["missing"] >= 0
            and t.get("normal_missing", 0) == t["missing"]
            and t.get("pi_missing", t["missing"])
            == t.get("projection_missing", t["missing"])
            == t["missing"]
            and not t.get("thinking_mismatch")
            and t.get("redacted") == 0
            and k.get("missing_thinking_turns") == t["missing"]
            and k.get("assistant_turns", t["turns"]) == t["turns"]
            and k.get("redacted") == 0
        ),
        tools=t.get("unpaired") == 0,
    )


def evidence(root, s):
    folder = root / s.path
    files = [
        folder / k
        for k in ("answer.json", "score.json", "adjudication.json", "verification.json")
    ]
    files.append(root / "quarantine" / s.path / "incident.json")
    files.append(archive.repair_path(root, s))
    judge = archive.material(root, s) / s.path.name / "judge"
    files.extend(
        sorted(f for f in judge.glob("*") if f.suffix in (".json", ".request", ".http"))
    )
    return {f.name: sha(f.read_bytes()) for f in files if f.is_file()}


def independent(root, s, meta, proof, measurement):
    raw, files = grade.original(root, s, proof, "answer")
    abra.require(not raw.get("ready_conflict") and not grade.incomplete_reason(raw))
    if s.dataset == "workplace":
        from benchmarks.workplace.replay import adjudicate

        abra.require(
            raw["ready_matches"] and not grade.stop(raw, require_complete=True)
        )
        return adjudicate(archive.material(root, s), raw, files, meta["reference"])
    finishes = [v.get("finish_reason") for k, v in raw["wire"] if k == "abra.response"]
    if s.dataset == "traj2task" and finishes[-1:] == ["content_filter"] and files:
        from benchmarks.traj2task.replay import filtered

        return filtered(raw, files, proof, finishes, measurement)
    if proof["stop"] == "error" and not raw["ready_matches"] and not files:
        if finishes[-1:] == ["content_filter"]:
            if len(finishes) == 1:
                abra.require(not raw["calls"] and not raw["tools"])
            else:
                # A filtered fragment after tool use is still not a submitted answer.
                calls = {x["id"]: x["name"] for x in raw["calls"]}
                results = {x["id"]: x["name"] for x in raw["tools"]}
                abra.require(
                    s.dataset in ("science_python", "dr_tulu2")
                    and all(x == "tool_calls" for x in finishes[:-1])
                    and [m.get("stopReason") for m in raw["assistants"]]
                    == ["toolUse"] * (len(finishes) - 1) + ["error"]
                    and calls == results
                    and len(calls) == len(raw["calls"]) == len(raw["tools"])
                    and len(calls) >= len(finishes) - 1
                    and measurement["trace"]["turns"] == len(finishes)
                    and measurement["trace"]["calls"] == len(calls)
                    and measurement["trace"]["unpaired"] == 0
                )
            abra.require(
                not raw["stops"]
                and proof["platform"] == "failed"
                and measurement["delivery"] == ["run.started", "run.failed"]
            )
            abra.require(
                not list(
                    (archive.material(root, s) / s.path.name / "judge").glob(
                        "*.request"
                    )
                )
            )
            return dict(
                origin="independent_replay", score=0, label="content_filter"
            ), dict(
                fragment_sha256=raw["answer_sha256"], events=measurement["delivery"]
            )
        if not any(finishes[-1:]) and "answer" not in measurement["delivery"]:
            return None, dict(issue="no_delivery")
    raise ValueError("requires audit")


def resolve(root, s, meta, measurement, unit, c, schedule):
    folder = root / s.path
    answer = read(folder / "answer.json")
    identity = answer["identity"]
    proof = answer["artifacts"]
    abra.require(
        answer["sample"] == vars(s)
        and identity == proof["identity"]
        and proof["stop"] == answer["termination"]
    )
    run = root / "runs" / identity["run"]
    rec = read(run / "receipt.json")
    (cid,) = [cid for cid, i in rec["inputs"].items() if i["sample"] == vars(s)]
    abra.require(
        rec["inputs"][cid]["files"] == meta["files"]
        and read(run / (cid + ".validated.json")) == proof
        and all(rec[k] == c[k] for k in ("commit", "image", "owner", "tenant"))
    )
    raw = (
        archive.packet(root, s, "answer") / identity["run"] / "archive.json"
    ).read_bytes()
    a = json.loads(raw)
    source = proof["source"]
    abra.require(
        sha(raw) == proof["archive_sha256"]
        and a["source"] == source
        and source["verified"]
        and measurement["source_sha256"] == sha(encoded(source))
    )
    inputs = archive.inputs(root, s, "answer", meta["backend"])
    spec = read(inputs / "task_spec.json")
    abra.require(
        all(sha((inputs / n).read_bytes()) == v for n, v in meta["files"].items())
    )
    abra.require(
        sha((archive.material(root, s) / "reference.json").read_bytes())
        == meta["reference"]
    )
    abra.require(
        check_users(a, spec)
        and a["images"] == [x["sha256"] for x in spec.get("images", [])]
    )
    tools = spec["tools"]
    if spec.get("guest", {}).get("custom_tools"):
        tools = [
            x["name"] for x in read(inputs / spec["guest"]["custom_tools"]["file"])
        ]
    abra.require(
        set(a["receipt"]["active_tools"]) == set(tools)
        and a["receipt"]["stop_reason"] == proof["stop"]
    )
    entry = abra.entry(c, schedule, s.dataset, tools=abra.agentic(spec))
    if abra.harness(c) == "abralite":
        # Lite multi-turn profiles inherit the built-in limits. Apply the same
        # defaults and runtime checks used by archive.validate before wire replay.
        expected = c["lite_defaults"] | abra.lite_settings(c, abra.agentic(spec))
        for key in ("contextWindow", "maxTokens"):
            abra.require(a["receipt"]["runtime"][key] == expected[key])
            entry[key] = expected[key]
    archive.supplement(root, s, proof, a)
    audit_wire(
        a["wire"],
        entry,
        tools,
        skipped_turns(a),
        a.get("context_estimates"),
    )
    links = evidence(root, s)
    http = {}
    if "campaign" in c:
        service = c["service"]
        http["answer"] = [
            dict(service=service, **attempt) for attempt in a["http_attempts"]
        ]
        aliases = {k: identity[k] for k in ("run", "session", "task")}
        judge = archive.material(root, s) / s.path.name / "judge"
        attempts = sorted(
            (read(p) for p in judge.glob("*.http")), key=lambda v: v["started_ms"]
        )
        abra.require(
            all(
                v["service"] == schedule["judge"]["service"]
                and all(v[k] == x for k, x in aliases.items())
                for v in attempts
            )
        )
        http["judge"] = attempts
    original = None
    for key in ("score.json", "adjudication.json"):
        if key in links:
            record = read(folder / key)
            abra.require(
                original is None
                and record["sample"] == vars(s)
                and record["answer_sha256"] == links["answer.json"]
            )
            original = record["result"]
            if key == "adjudication.json":
                abra.require(
                    record["identity"] == identity
                    and record["archive_sha256"] == proof["archive_sha256"]
                    and record["incident_sha256"] == links["incident.json"]
                    and record["reference"] == meta["reference"]
                    and record["manifest"] == read(root / "manifest.sha256")
                    and record["additional_generation"] == 0
                )
    detail = {}
    try:
        if "incident.json" in links:
            incident = read(root / "quarantine" / s.path / "incident.json")
            abra.require(incident["sample"] == vars(s) and "score.json" not in links)
            info = incident["incident"]
            if s.dataset == "traj2task" and info["stage"] == "audit":
                # archive.validate has now written the fully verified proof.
                abra.require(
                    info["target"] == identity["run"] + "/" + cid
                    and proof["platform"] == "completed"
                    and proof["stop"] == "stop" and a["ready_matches"]
                )
                result = replay.recorded_score(root, s, meta)
                detail = dict(recovered="profile_audit", additional_generation=0)
            elif info["stage"] != "grade":
                raise ValueError("unresolved collection incident")
            elif s.dataset == "workplace" or proof["stop"] == "error":
                result, detail = independent(root, s, meta, proof, measurement)
            else:
                result = replay.recorded_score(root, s, meta)
        else:
            abra.require(original is not None)
            result = replay.recorded_score(root, s, meta)
        abra.require(
            (original is None or original == result)
            and (result is not None or detail.get("issue"))
        )
    except AmbiguousGymVerdict as exc:
        abra.require(
            s.dataset == "nemotron_if"
            and original == exc.first
            and original["score"] == 1
            and "score.json" in links
        )
        result = original
        detail = dict(ambiguous_paragraph=exc.evidence)
    except InconclusiveVerifier as exc:
        result = None
        detail = dict(issue=exc.tag)
    except (JudgeExhausted, TransportExhausted) as exc:
        # Only accept the exact exhaustion reproduced by the recorded requests.
        abra.require(
            "incident.json" in links
            and original is None
            and incident["incident"]["error"] == type(exc).__name__
        )
        result = None
        detail = dict(
            issue="judge_exhausted"
            if isinstance(exc, JudgeExhausted)
            else "judge_transport_exhausted"
        )
    complete = bool(
        proof["stop"] in ("stop", "end_turn")
        and a["ready_matches"]
        and not a.get("ready_conflict")
        and not grade.incomplete_reason(a)
    )
    transport = [data for kind, data in a["wire"] if kind == "abra.transport"]
    returned = {}
    if schedule.get("require_thinking"):
        returned["reasoning_responses"] = sum(
            any(
                key in ("reasoning", "reasoning_text", "reasoning_content")
                and isinstance(h, str)
                and len(h) == 64
                and h != sha(b"")
                for key, h in (data.get("reasoning") or {}).items()
            )
            for kind, data in a["wire"]
            if kind == "abra.response"
        )
    return dict(
        **returned,
        **({"harness": c["harness"]} if "harness" in c else {}),
        **({"transport": transport} if transport else {}),
        sample_sha256=sha(encoded(vars(s))),
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        batch=root.name,
        item=unit,
        identity=identity,
        termination=proof["stop"],
        complete=complete,
        teacher=dict(service=c["service"], model=c["model"]),
        protocol=read(root / "manifest.sha256"),
        evidence=links,
        archive_sha256=proof["archive_sha256"],
        archive_verified=True,
        replay_verified=result is not None and "ambiguous_paragraph" not in detail,
        recorded_score=original and original["score"],
        result=result,
        score=result and result["score"],
        raw=result and result.get("raw_score"),
        state="scored" if result else "audited_pending",
        review=detail,
        usage=proof.get("usage"),
        timing=proof.get("timing"),
        **({"http": http} if http else {}),
        **measurement,
    )


def _pending_row(root, s, unit, c, review_detail, *, answer=None):
    return dict(
        sample_sha256=sha(encoded(vars(s))),
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        batch=root.name,
        item=unit,
        identity=answer.get("identity") if answer else None,
        termination=answer.get("termination") if answer else None,
        complete=False,
        teacher=dict(service=c["service"], model=c["model"]),
        protocol=read(root / "manifest.sha256"),
        evidence=evidence(root, s),
        archive_sha256=answer.get("artifacts", {}).get("archive_sha256")
        if answer
        else None,
        archive_verified=False,
        replay_verified=False,
        recorded_score=None,
        result=None,
        score=None,
        raw=None,
        state="audited_pending",
        review=review_detail,
        usage=answer.get("artifacts", {}).get("usage") if answer else None,
        timing=answer.get("artifacts", {}).get("timing") if answer else None,
        trace={},
        k3={},
    )


def assess(root, cache, training_units, *, historical=False):
    from training import measure

    c = read(root / "config.json")
    analysis_host.configure(c)
    rows = ledger.manifest(root, BASE, historical=historical, archived=True)
    schedule = read(root / "schedule.json")
    units = {
        (v["dataset"], cid): u for u, v in schedule["units"].items() for cid in v["ids"]
    }
    sources = {}
    unverified_answers = {}
    quarantined_missing = {}
    for s in rows:
        ap = root / s.path / "answer.json"
        if ap.is_file():
            ans = read(ap)
            src = ans["artifacts"]["source"]
            if src.get("verified"):
                sources[s] = src
            else:
                unverified_answers[s] = ans
        else:
            qpath = root / "quarantine" / s.path / "incident.json"
            abra.require(qpath.is_file())
            quarantined_missing[s] = read(qpath)
    if c.get("training_tokenizer") is not None:
        from training import version
        from training.flash import counts as measure

        version(c["training_tokenizer"])
    stamps = {}
    if c.get("training_tokenizer") and "traj2task" in training_units:
        from benchmarks.traj2task.replay import interrupted

        stamps.update(interrupted(root, sources))
    remaining = {s: src for s, src in sources.items() if s not in stamps}
    if remaining:
        stamps.update(measure(remaining, cache / "counts"))

    def review(s):
        import traceback

        key = sha(encoded(vars(s)))
        path = cache / "decisions" / root.name / (key + ".json")
        try:
            unit = units[s.dataset, s.case]
            if s in unverified_answers:
                row = _pending_row(
                    root,
                    s,
                    unit,
                    c,
                    dict(issue="unverified_source"),
                    answer=unverified_answers[s],
                )
            elif s in quarantined_missing:
                detail = quarantined_missing[s].get("incident", {})
                reason = dict(
                    issue=f"quarantined_{detail.get('stage', 'unknown')}",
                    error=detail.get("error"),
                    verifier_failure=detail.get("verifier_failure"),
                )
                if s.dataset == "traj2task" and detail.get("stage") == "archive":
                    from benchmarks.traj2task.replay import missing_export

                    reason = missing_export(root, s, detail)
                row = _pending_row(
                    root, s, unit, c, reason,
                )
            elif path.exists():
                row = read(path)
                abra.require(
                    row["protocol"] == read(root / "manifest.sha256")
                    and row["sample_sha256"] == key
                    and row["evidence"] == evidence(root, s)
                    and all(row[k] == v for k, v in stamps[s].items())
                )
            else:
                row = resolve(root, s, rows[s], stamps[s], unit, c, schedule)
                freeze(path, row)
            if unit in training_units:
                row["stages"] = select(row)
                row["selected"] = all(row["stages"].values())
            return row
        except Exception as exc:
            qpath = root / "quarantine" / s.path / "incident.json"
            if (
                s not in unverified_answers
                and s not in quarantined_missing
                and qpath.is_file()
                and not (root / s.path / "score.json").exists()
            ):
                detail = read(qpath).get("incident", {})
                row = _pending_row(
                    root,
                    s,
                    units[s.dataset, s.case],
                    c,
                    dict(
                        issue=f"quarantined_{detail.get('stage', 'unknown')}",
                        error=detail.get("error"),
                        verifier_failure=detail.get("verifier_failure"),
                    ),
                )
                if units[s.dataset, s.case] in training_units:
                    row["stages"] = select(row)
                    row["selected"] = all(row["stages"].values())
                return row
            return dict(
                error=type(exc).__name__,
                sample_sha256=key,
                item=s.dataset,
                lines=[
                    (f.filename.rsplit("/", 1)[-1], f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
            )

    with ThreadPoolExecutor(6) as pool:
        values = list(pool.map(review, rows))
    errors = [v for v in values if "error" in v]
    if errors:
        write(cache / (root.name + "-errors.json"), encoded(errors), replace=True)
        raise ValueError("audit incomplete", len(errors))
    if not historical:
        freeze(root / "decisions.json", values)
        freeze(root / "decisions.sha256", sha(encoded(values)))
    return dict(zip(rows, values, strict=True))


def delivery(root, ordered, *, destination=None):
    from .trajectories import line

    out = destination or PRIVATE / "experiments" / root.name / "exports"
    payload = bytearray()
    seen = set()
    for batch, s, row in ordered:
        if not row.get("selected"):
            continue
        key = (row["teacher"]["service"], row["teacher"]["model"], s)
        abra.require(
            key not in seen
            and row["sample_sha256"] == sha(encoded(vars(s)))
            and all(select(row).values())
        )
        seen.add(key)
        source = read(batch / s.path / "answer.json")["artifacts"]["source"]
        abra.require(sha(encoded(source)) == row["source_sha256"])
        payload.extend(line(dict(row, source=source)))
    target = out / ("training-" + sha(payload) + ".jsonl")
    write(target, payload)
    return target


def effective(root, rows):
    """Validate the publication and its immutable inputs before consuming any grade."""
    path = root / "decisions.json"
    seal = root / "decisions.sha256"
    if not path.exists() and not seal.exists():
        return None
    raw = path.read_bytes()
    abra.require(sha(raw) == read(seal))
    protocol = read(root / "manifest.sha256")
    result = dict(zip(rows, json.loads(raw), strict=True))
    for s, row in result.items():
        abra.require(
            row["protocol"] == protocol
            and row["sample_sha256"] == sha(encoded(vars(s)))
            and row["evidence"] == evidence(root, s)
            and row["state"] == ("scored" if row["result"] else "audited_pending")
            and row["score"] == (row["result"] and row["result"]["score"])
        )
        if "stages" in row:
            abra.require(
                row["stages"] == select(row)
                and row["selected"] == all(row["stages"].values())
            )
    return result


def entry(root, s, row):
    proof = read(root / s.path / "answer.json")["artifacts"]
    source = proof["source"]
    abra.require(
        row["identity"] == proof["identity"]
        and sha(encoded(source)) == row["source_sha256"]
    )
    return dict(
        sample=vars(s),
        identity=row["identity"],
        source=source,
        termination=row["termination"],
        clean=row["complete"],
        result=row["result"],
        decision={
            k: row[k]
            for k in (
                "protocol",
                "teacher",
                "raw",
                "recorded_score",
                "evidence",
                "review",
                "archive_sha256",
                "source_sha256",
            )
        },
    )
