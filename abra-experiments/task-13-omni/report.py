"""Join the frozen rosters, assessed results, platform receipts and timing observations."""

import json, sys, os, traceback
from pathlib import Path
from collections import Counter, defaultdict
from experiment import D, G, read, sha, encoded, freeze, ledger, manifest, require
from experiment import batch_roots, is_pilot, pilot_receipt
from core import archive, timing
from core.files import write
from core.trajectories import line
from sample import TRAIN, PUBLIC
from selection import POLICY


def digest(s):
    return sha(encoded(vars(s)))


def charges(folder):
    requests = list(folder.glob("*.request"))
    entries = [
        read(p.with_suffix(".json")) if p.with_suffix(".json").exists() else {}
        for p in requests
    ]
    usage = [v.get("usage") or {} for v in entries]
    available = [
        u
        for u in usage
        if type(u.get("prompt_tokens")) is int
        and type(u.get("completion_tokens")) is int
    ]
    return dict(
        judge_requests=len(requests),
        judge_billed=len(available),
        judge_input=sum(u["prompt_tokens"] for u in available),
        judge_output=sum(u["completion_tokens"] for u in available),
        judge_transport=sum(bool(r.get("transport") or r.get("http")) for r in entries),
    )


def attempt(root, proof, s, kind):
    ident = proof["identity"]
    p = archive.packet(root, s, kind) / ident["run"] / "archive.json"
    require(sha(p.read_bytes()) == proof["archive_sha256"])
    packet = read(p)
    receipt = packet["receipt"]
    usage = proof["usage"]
    span = proof["timing"]
    obs = proof.get("observation") or {}
    waits = obs.get("waits_ms") or []
    start = obs.get("initialization_finished_ms")
    guest = type(start) is int
    if not guest:
        start = waits[0][0] if waits else None
    return dict(
        identity=ident,
        platform=proof["platform"],
        usage=usage,
        run_ms=span["runMs"],
        start=start,
        start_kind="guest" if guest else "first_request",
        end=receipt.get("answer_finished_ms"),
        stop=receipt.get("stop_reason"),
        backend=receipt["execution_env"],
        kill_ok=receipt.get("kill_ok"),
        compactions=sum(k == "abra.compaction" for k, _ in packet.get("wire", [])),
        http=Counter(
            str(v.get("status")) for k, v in packet.get("wire", []) if k == "abra.http"
        ),
        timeout=receipt.get("timeout_sec"),
        output_limits=sorted(
            set(
                v["output_limit"]
                for k, v in packet.get("wire", [])
                if k == "abra.request" and v.get("output_limit")
            )
        ),
        archive=proof["archive_sha256"],
    )


def batches(cfg, model, final, summary, cache=None):
    seen = {}
    times = {}
    runs = set()
    for root in batch_roots(summary):
        path = root / "manifest.sha256"
        c = read(root / "config.json")
        require(
            all(
                c[k] == cfg[model][k]
                for k in ("commit", "model", "service", "thinking_level", "quota")
            )
        )
        require(read(root / "schedule.json")["judge"] == cfg["judge"])
        pilot = is_pilot(root)
        if final and pilot:
            require(pilot_receipt(summary, cfg[model]).parents[1] == root)
        indexed = {}
        report = root / "checks" / ("accepted.json" if pilot else "assessment.json")
        if cache is not None:
            from assess import check, offline_export, verify_export

            rows, results = check(root, pilot, cache=cache)
            indexed = {r["sample_sha256"]: r for r in results}
            require(len(indexed) == len(results))
            export = offline_export(root, rows, cache)
            verify_export(root, rows, results, export)
        else:
            rows = ledger.manifest(root, G)
        if report.exists():
            doc = read(report)
            raw = (root / "checks" / doc["index"]).read_bytes()
            require(
                doc["index"] == "index-" + sha(raw) + ".jsonl"
                and doc["commit"] == c["commit"]
            )
            original = {
                r["sample_sha256"]: r for r in map(json.loads, raw.splitlines())
            }
            require(len(original) == len(raw.splitlines()))
            if cache is None:
                indexed = original
            else:
                require(original.keys() == indexed.keys())
                for key, r in indexed.items():
                    before = original[key]
                    if before.get("selected") != r.get("selected"):
                        require(
                            before["selected"] is False
                            and r["selected"] is True
                            and {k for k, ok in before["stages"].items() if not ok}
                            == {"thinking"}
                            and r["attempts"][0]["trace"]["normal_missing"] > 0
                        )
                    require(
                        all(
                            r.get(k) == before.get(k)
                            for k in (
                                "identity",
                                "archive_sha256",
                                "score",
                                "k3",
                                "adjudication_sha256",
                            )
                        )
                    )
        elif final:
            raise ValueError("unfinished assessment")
        recs = defaultdict(list)
        terminal = Counter()
        for p in root.glob("runs/*/receipt.json"):
            rec = read(p)
            require(rec["run_id"] == p.parent.name and rec["run_id"] not in runs)
            runs.add(rec["run_id"])
            observed = p.parent / "observed.json"
            if (p.parent / "settled.json").exists():
                terminal[read(observed)["status"]] += 1
            elif final:
                raise ValueError("unsettled")
            for cid, meta in rec["inputs"].items():
                s = ledger.Sample(**meta["sample"])
                require(s in rows)
                folder = p.parent
                evidence = folder / (cid + ".archive.json")
                v = (
                    attempt(root, read(evidence), s, rec["kind"])
                    if evidence.exists()
                    else {}
                )
                recs[s].append(
                    dict(
                        kind=rec["kind"],
                        run=rec["run_id"],
                        prepared=rec["prepared"],
                        **v,
                    )
                )
        for s, meta in rows.items():
            key = digest(s)
            require(key not in seen)
            item = indexed.get(key)
            folder = root / s.path
            score = (
                read(folder / "score.json")["result"]
                if (folder / "score.json").exists()
                else {}
            )
            separate = folder / "adjudication.json"
            if separate.exists():
                require(not score and read(separate)["sample"] == vars(s))
                if item:
                    require(item["adjudication_sha256"] == sha(separate.read_bytes()))
                score = read(separate)["result"]
            identities = recs[s]
            answers = [a for a in identities if a["kind"] == "answer"]
            attempt_data = dict(
                assigned=bool(answers),
                runs=identities,
                batch=root.name,
                inputs=sha(encoded(meta)),
                score=score.get("score"),
                raw=score.get("raw_score"),
                content_filter=score.get("label") == "content_filter",
                incomplete=score.get("incomplete"),
                **charges(archive.material(root, s) / s.path.name / "judge"),
            )
            if item:
                require(
                    item["score"] == score.get("score")
                    and item["replay_verified"]
                    == (bool(score) and not item.get("verification_issue"))
                )
                if item.get("verification_issue"):
                    attempt_data["recorded_score"] = attempt_data["score"]
                    attempt_data["score"] = None
                require(any(v.get("identity") == item["identity"] for v in answers))
                if item["item"] in TRAIN:
                    require(isinstance(item["selected"], bool))
                    attempt_data.update(
                        selected=item["selected"], stages=item["stages"]
                    )
                attempt_data.update(
                    identity=item["identity"],
                    complete=item["complete"],
                    replay_verified=item["replay_verified"],
                    verification_issue=item.get("verification_issue"),
                    trace=item["attempts"][0]["trace"],
                    k3=item["k3"],
                    original=item["original"],
                    termination=item["termination"],
                )
            elif final:
                require(not score)
            seen[key] = attempt_data
        times[root.name] = dict(
            timing=timing.timeline(root),
            terminal=terminal,
            manifest=read(path),
            planned=len(rows),
            batch_commit=c["source_commit"],
            **({"export": export} if cache is not None else {}),
        )
    # A replaced pilot can have a Session but no Task. Preserve its Run and reservation
    # against the same sample without treating it as a model answer.
    for note in (D / "checks" / cfg["name"] / "unstarted").glob(
        "*/checks/no-task.json"
    ):
        root = note.parents[1]
        if (
            read(root / "selection.json")["manifest_sha256"]
            != summary["manifest_sha256"]
        ):
            continue
        proof = read(note)
        rid = proof["run"]
        receipt = root / "runs" / rid / "receipt.json"
        rec = read(receipt)
        (release,) = receipt.parent.glob("*.released.json")
        (meta,) = rec["inputs"].values()
        key = digest(ledger.Sample(**meta["sample"]))
        require(
            rid not in runs
            and rec["run_id"] == rid
            and proof["receipt"] == sha(receipt.read_bytes())
            and read(release)["sha256"] == sha(note.read_bytes())
            and proof["status"] == "CANCELED"
            and proof["cleanup"] == "completed"
            and proof["task"] is None
            and proof["no_journal"]
            and proof["model_stats"] is None
            and not list(root.rglob("answer.json"))
        )
        if key in seen:
            require(
                read(D / seen[key]["batch"] / "selection.json")
                == read(root / "selection.json")
            )
            seen[key]["unstarted"] = dict(
                batch=str(root.relative_to(D)),
                run=rid,
                session=proof["session"],
                prepared=rec["prepared"],
                commit=rec["commit"],
                cause=proof["cause"],
            )
            runs.add(rid)
        else:
            require(not final)
    return seen, times, runs


def counts(rows):
    scores = [r["score"] for r in rows if r.get("score") is not None]
    answers = [a for r in rows for a in r.get("runs", []) if a["kind"] == "answer"]
    verified = [a for r in rows for a in r.get("runs", []) if a["kind"] == "verify"]
    traces = [r["trace"] for r in rows if "trace" in r]
    usage = [a["usage"] for a in answers if "calls" in (a.get("usage") or {})]
    tokens = [
        u
        for u in usage
        if all(type(u.get(k)) is int for k in ("inputTokens", "outputTokens"))
    ]
    chosen = [r for r in rows if r.get("selected")]
    stages = Counter()
    for r in rows:
        for k, v in r.get("stages", {}).items():
            if not v:
                stages[k] += 1
                break
    return dict(
        planned=len(rows),
        assigned=sum(bool(r.get("assigned")) for r in rows),
        archived=sum(
            any("archive" in a for a in r.get("runs", []) if a["kind"] == "answer")
            for r in rows
        ),
        completed=sum(r.get("complete") is True for r in rows),
        replay_verified=sum(r.get("replay_verified") is True for r in rows),
        verification_issues=Counter(
            r["verification_issue"] for r in rows if r.get("verification_issue")
        ),
        content_filter=sum(bool(r.get("content_filter")) for r in rows),
        valid=len(scores),
        pending=sum(bool(r.get("assigned")) and r.get("score") is None for r in rows),
        undispatched=sum(not r.get("assigned") for r in rows),
        full=scores.count(1),
        zero=scores.count(0),
        negative=sum(s < 0 for s in scores),
        mean=sum(scores) / len(scores) if scores else None,
        partial_binarized=sum(
            0 < r["raw"] < 1 and r["score"] == 0
            for r in rows
            if r.get("raw") is not None
        ),
        raw_count=sum(r.get("raw") is not None for r in rows),
        raw_sum=sum(r.get("raw") or 0 for r in rows),
        incomplete=Counter(r.get("incomplete") for r in rows if r.get("incomplete")),
        selected=len(chosen),
        selection_losses=stages,
        missing_thinking=sum(bool(r.get("missing")) for r in traces),
        thinking_by_turn={
            kind: {
                "turns": sum(t.get(kind + "_turns", 0) for t in traces),
                "missing": sum(t.get(kind + "_missing", 0) for t in traces),
                "affected": sum(bool(t.get(kind + "_missing")) for t in traces),
            }
            for kind in ("normal", "error", "length")
        },
        thinking_mismatch=sum(t.get("thinking_mismatch", 0) for t in traces),
        selected_partial_thinking=sum(bool(r["trace"].get("missing")) for r in chosen),
        redacted=sum(bool(r.get("redacted")) for r in traces),
        unpaired=sum(bool(r.get("unpaired")) for r in traces),
        python_calls=sum(t.get("python_calls", 0) for t in traces),
        python_cases=sum(bool(t.get("python_calls")) for t in traces),
        actual_python=sum(
            bool(r["trace"].get("python_calls"))
            for r in chosen
            if r["item"] == "science_python"
        ),
        selected_full=sum(r["k3"]["full_tokens"] for r in chosen),
        selected_supervision=sum(r["k3"]["supervision_tokens"] for r in chosen),
        unstarted=sum("unstarted" in r for r in rows),
        attempts=len(answers),
        platform_usage=len(usage),
        token_coverage=len(tokens),
        complete_token_coverage=sum(
            bool(t.get("requests")) and not t.get("missing_usage") for t in traces
        ),
        calls_without_token_report=sum(t.get("missing_usage", 0) for t in traces),
        upstream_timeouts=sum(t.get("upstream_timeouts", 0) for t in traces),
        stream_errors=sum(t.get("stream_errors", 0) for t in traces),
        duplicate_responses=sum(t.get("duplicate_responses", 0) for t in traces),
        calls=sum(a["calls"] for a in usage),
        model_errors=sum(a.get("errors", 0) for a in usage),
        compactions=sum(a.get("compactions", 0) for a in answers),
        http=sum(sum(a.get("http", {}).values()) for a in answers),
        input_tokens=sum(a["inputTokens"] for a in tokens),
        output_tokens=sum(a["outputTokens"] for a in tokens),
        wire_requests=sum(r.get("requests", 0) for r in traces),
        cost_entries=sum(r.get("cost_entries", 0) for r in traces),
        wrapper_cost=sum(r["wrapper_cost"] for r in traces if "wrapper_cost" in r)
        if any("wrapper_cost" in r for r in traces)
        else None,
        **answer_intervals(rows),
        run_ms=sum(a.get("run_ms") or 0 for a in answers),
        verify_ms=sum(a.get("run_ms") or 0 for a in verified),
        verifications=len(verified),
        **{
            k: sum(r.get(k, 0) for r in rows)
            for k in (
                "judge_requests",
                "judge_billed",
                "judge_input",
                "judge_output",
                "judge_transport",
            )
        },
    )


def paired(pairs):
    valid = [
        (a["score"], b["score"])
        for a, b in pairs
        if a.get("score") is not None and b.get("score") is not None
    ]
    return dict(
        planned=len(pairs),
        both_valid=len(valid),
        deepseek_higher=sum(a > b for a, b in valid),
        equal=sum(a == b for a, b in valid),
        gemini_higher=sum(b > a for a, b in valid),
        missing=len(pairs) - len(valid),
        both_chosen=sum(
            bool(a.get("selected") and b.get("selected")) for a, b in pairs
        ),
        deepseek_chosen=sum(bool(a.get("selected")) for a, b in pairs),
        gemini_chosen=sum(bool(b.get("selected")) for a, b in pairs),
    )


def answer_intervals(records):
    sessions = []
    missing = 0
    for r in records:
        for a in r.get("runs", []):
            if a["kind"] != "answer":
                continue
            start, end = a.get("start"), a.get("end")
            if start is None or end is None or end < start:
                missing += 1
            else:
                sessions.extend([(start / 1000, 1), (end / 1000, -1)])
    concurrency = peak = 0
    for t, delta in sorted(sessions):
        concurrency += delta
        peak = max(peak, concurrency)
    return dict(
        answer_peak=peak,
        answer_slot_seconds=-sum(t * d for t, d in sessions),
        missing_intervals=missing,
    )


def occupancy(records, shared=False, *, coverage=False):
    """Compare controller reservations with reconstructed answer intervals, in slot-seconds."""
    from itertools import pairwise
    from datetime import datetime, timezone

    def stamp(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    events = []
    batches = {r["batch"] for r in records if "batch" in r}
    batches.update(r["unstarted"]["batch"] for r in records if "unstarted" in r)
    for name in sorted(batches):
        p = D / name / "events.jsonl"
        if not p.exists():
            continue
        with p.open("rb") as stream:
            snapshots = list(timing.snapshots(stream, stream.seek(0, 2)))
        if len(snapshots) < 2:
            continue
        times = [timing.seconds(x["at"]) for x in snapshots]
        stale = 180  # Use the same observation gap as the previous round.
        for i, x in enumerate(snapshots[:-1]):
            n = x["reserved"].get("answer", 0)
            trace = x.get("trace") or {}
            events.append(
                (
                    times[i],
                    name,
                    dict(
                        n=n,
                        limit=x["limits"][0],
                        queued=x["states_by_lane"].get("answer", {}).get("queued", 0),
                        observed=trace.get("visible"),
                        unknown=x["unobserved"],
                        ready=x["dispatchable"],
                        idle=x["idle_slots"],
                        waiting=sum(x["waiting"].values()),
                        trace_time=timing.seconds(trace["at"])
                        if "at" in trace
                        else None,
                        trace_missing=trace.get("missing"),
                        stale=times[i + 1] - times[i] > stale,
                    ),
                )
            )
        events.append((times[-1], name, None))
    events.sort(key=lambda x: x[0])
    if not events:
        return {}
    states = {}
    totals = Counter()
    high = Counter()
    first_full = None
    last = max(
        (
            timing.seconds(a["prepared"])
            for r in records
            for a in r.get("runs", [])
            if a["kind"] == "answer"
        ),
        default=None,
    )
    for (at, name, record), (until, _, _) in pairwise(events):
        if record is None:
            states.pop(name, None)
        else:
            states[name] = record
        dt = until - at
        if not dt:
            continue
        values = {
            k: sum(v[k] or 0 for v in states.values())
            for k in ("n", "queued", "observed", "unknown", "ready")
        }
        for k, n in values.items():
            high[k] = max(high[k], n)
        if values["n"] == 128 and not first_full:
            first_full = stamp(at)
        if any(r["stale"] for r in states.values()):
            totals["missing_seconds"] += dt
            continue
        totals["seconds"] += dt
        if coverage:
            if not states:
                totals["between_batches_seconds"] += dt
            for v in states.values():
                if v["trace_time"] is None or until - v["trace_time"] > 120:
                    totals["unobserved_trace_slot_seconds"] += v["n"] * dt
                elif v["trace_missing"] is not None:
                    totals["unidentified_trace_slot_seconds"] += v["trace_missing"] * dt
        for k, n in values.items():
            totals[k] += n * dt
        # A lower cap only affects new admissions. A retained slot stays allocated until release.
        capacity = (
            128 if shared else sum(max(v["limit"], v["n"]) for v in states.values())
        )
        idle = capacity - values["n"]
        if last and at >= last:
            totals["after_last_dispatch_idle"] += idle * dt
        if idle < 0:
            totals["overlap_seconds"] += dt
        for v in states.values():
            for reason, n in v["idle"].items():
                totals[reason + "_idle"] += n * dt
                idle -= n
        totals["unallocated_idle"] += idle * dt
    return dict(
        start=stamp(events[0][0]),
        end=stamp(events[-1][0]),
        first_full=first_full,
        last_dispatch=stamp(last) if last else None,
        peak=dict(high),
        integral=dict(totals),
        **answer_intervals(records),
    )


def spot_checks(groups, extra=()):
    panel = []
    for unit, items in groups.items():
        categories = set()
        for r in items:
            if not r.get("identity"):
                continue
            category = (
                r.get("verification_issue")
                or r.get("incomplete")
                or (
                    "unresolved"
                    if r["score"] is None
                    else "full"
                    if r["score"] == 1
                    else "loss"
                )
            )
            if category in categories:
                continue
            panel.append(
                {
                    k: r[k]
                    for k in (
                        "item",
                        "case_sha256",
                        "sample",
                        "identity",
                        "score",
                        "batch",
                        "sample_sha256",
                    )
                }
                | dict(category=category)
                | {k: r.get(k) for k in extra}
            )
            categories.add(category)
    return panel


def assess(cfg, final, *, cache=None):
    dest = D / "checks" / cfg["name"]
    if cache is not None:
        dest = dest / "offline" / POLICY
    docs = {}
    groups = {}
    runs = set()
    for model in ("deepseek", "gemini"):
        summary, roster = manifest(cfg, model)
        active, times, ids = batches(cfg, model, final, summary, cache)
        require(not runs.intersection(ids))
        runs.update(ids)
        group = defaultdict(list)
        ordered = []
        for x in roster:
            s = ledger.Sample(x["dataset"], x["id"], 1)
            key = digest(s)
            record = dict(
                item=x["item"],
                sample_sha256=key,
                case_sha256=sha(s.case.encode()),
                sample=1,
                historical=x["historical"],
                **active.pop(key, {}),
            )
            group[x["item"]].append(record)
            ordered.append(record)
        require(not active)
        if cache is not None:
            require(all(r.get("assigned") and "identity" in r for r in ordered))
        docs[model] = dict(
            manifest=summary["manifest_sha256"],
            batches=times,
            timing=occupancy(ordered),
            all=counts(ordered),
            public=counts([r for r in ordered if r["item"] in PUBLIC]),
            training=counts([r for r in ordered if r["item"] in TRAIN]),
            items={k: counts(group[k]) for k in cfg["order"]},
        )
        groups[model] = {r["sample_sha256"]: r for r in ordered}
        if final:
            raw = b"".join(map(line, ordered))
            name = model + "-" + sha(raw) + ".jsonl"
            write(dest / name, raw)
            docs[model]["index"] = name
            raw = b"".join(line(r) for r in ordered if r.get("selected"))
            selected = model + "-selected-" + sha(raw) + ".jsonl"
            write(dest / selected, raw)
            docs[model]["selected_index"] = selected
            panel = spot_checks(group)
            freeze(dest / (model + "-panel.json"), panel)
    byitem = defaultdict(list)
    for key, b in groups["gemini"].items():
        a = groups["deepseek"][key]
        require(a["item"] == b["item"])
        if "inputs" in a and "inputs" in b:
            require(a["inputs"] == b["inputs"])
        byitem[a["item"]].append((a, b))
    docs["paired"] = {k: paired(v) for k, v in byitem.items()}
    for kind, items in (("public", PUBLIC), ("training", TRAIN), ("all", cfg["order"])):
        docs["paired"][kind] = paired([pair for k in items for pair in byitem[k]])
    docs["timing"] = occupancy(
        [r for rows in groups.values() for r in rows.values()], shared=True
    )
    print("runs", len(runs))
    for model in groups:
        print(
            model,
            {
                k: v
                for k, v in docs[model]["all"].items()
                if k
                in (
                    "planned",
                    "assigned",
                    "archived",
                    "valid",
                    "attempts",
                    "selected",
                    "calls",
                    "input_tokens",
                    "output_tokens",
                    "judge_requests",
                    "cost_entries",
                    "wrapper_cost",
                )
            },
        )
    if final:
        freeze(dest / ("assessment-" + sha(encoded(docs)) + ".json"), docs)
    return docs


def readback(cfg):
    """Bind one platform terminal-state observation to the exact receipt set."""
    from backends import abra
    from core import campaign, controller, dispatch

    root = D / cfg["name"]
    require(campaign.experiment(root)["config"] == cfg)
    abra.preflight(read(root / "runtime.json"))
    expected = {read(root / "build.json")["run"]: "build"}
    for name in campaign.experiment(root)["shards"]:
        for rid, rec in controller.receipts(root / name).items():
            require(rid not in expected)
            expected[rid] = rec["kind"]
    runs = abra.cli("list", "--all")
    at = abra.now()
    states = {r["runId"]: r["status"] for r in runs}
    require(len(states) == len(runs) and expected.keys() <= states.keys())
    require(all(states[rid] in dispatch.TERMINAL for rid in expected))
    result = dict(
        at=at,
        active=sum(x not in dispatch.TERMINAL for x in states.values()),
        totals={
            kind: Counter(states[rid] for rid, k in expected.items() if k == kind)
            for kind in sorted(set(expected.values()))
        },
        runs={rid: states[rid] for rid in sorted(expected)},
    )
    digest = sha(encoded(result))
    freeze(D / "checks" / cfg["name"] / ("readback-" + digest + ".json"), result)
    print(at, result["active"], result["totals"], digest)


def compare(cfg):
    """Task-specific comparison. All scores and membership come from certified evidence."""
    from core import campaign, decisions, trajectories, controller

    root = D / cfg["name"]
    protocol = campaign.experiment(root)
    require(protocol["config"] == cfg)
    raw = (campaign.private(root) / "index.json").read_bytes()
    require(sha(raw) == cfg["index_sha256"])
    new = {}
    ids = set()
    wire = Counter()
    dispatched = Counter()
    released = []
    for name in protocol["shards"]:
        batch = root / name
        rows = ledger.manifest(batch, G, historical=True)
        final = decisions.effective(batch, rows)
        trajectories.verify_index(batch, rows, read(batch / "evaluation.json"))
        runs = controller.receipts(batch)
        require(not ids.intersection(runs))
        ids.update(runs)
        owner = controller.owners(batch, runs, rows)
        for rid, rec in runs.items():
            dispatched[rec["kind"]] += len(rec["inputs"])
            for cid, meta in rec["inputs"].items():
                release = batch / "runs" / rid / (cid + ".released.json")
                if release.exists():
                    proof = read(release)
                    s = ledger.Sample(**meta["sample"])
                    require(owner[rec["kind"], s] != rid)
                    require(
                        sha((batch / proof["proof"]).read_bytes()) == proof["sha256"]
                    )
                    released.append(
                        dict(
                            run=rid,
                            kind=rec["kind"],
                            reason=proof["failure"],
                            sample_sha256=digest(s),
                            replacement=owner[rec["kind"], s],
                        )
                    )
        for s, r in final.items():
            key = digest(s)
            require(key not in new and key == r["sample_sha256"])
            score = r["result"] or {}
            completed = []
            for kind in ("answer", "verify"):
                if (kind, s) not in owner:
                    continue
                rid = owner[kind, s]
                proof = read(
                    batch
                    / s.path
                    / ("answer.json" if kind == "answer" else "verification.json")
                )
                if kind == "answer":
                    proof = proof["artifacts"]
                require(rid == proof["identity"]["run"])
                completed.append(
                    dict(
                        kind=kind,
                        run=rid,
                        prepared=runs[rid]["prepared"],
                        **attempt(batch, proof, s, kind),
                    )
                )
            require(
                any(
                    a["identity"] == r["identity"] and a["kind"] == "answer"
                    for a in completed
                )
            )
            for kind, attempts in r["http"].items():
                keys = {(a["call"], a["attempt"]) for a in attempts}
                require(len(keys) == len(attempts))
                calls = Counter(call for call, _ in keys)
                require(
                    keys == {(k, i) for k, n in calls.items() for i in range(1, n + 1)}
                )
                wire[kind + "_logical_calls"] += len(calls)
                wire[kind + "_retried_calls"] += sum(n > 1 for n in calls.values())
                if kind == "answer":
                    require(
                        len(calls)
                        == r["trace"]["requests"] + r["trace"].get("compactions", 0)
                    )
                else:
                    require(
                        len(attempts)
                        == sum(k.endswith(".request") for k in r["evidence"])
                    )
                for a in attempts:
                    wire[kind + "_attempts"] += 1
                    wire[kind + "_with_id"] += int(bool(a["request_id"]))
                    wire[kind + "_status_" + str(a["status"])] += 1
                    if a.get("route"):
                        wire[kind + "_" + a["route"]] += 1
            new[key] = dict(
                r,
                batch=str(batch.relative_to(D)),
                assigned=True,
                runs=completed,
                content_filter=score.get("label") == "content_filter",
                incomplete=score.get("incomplete"),
                verification_issue=r["review"].get("issue"),
                **charges(archive.material(batch, s) / s.path.name / "judge"),
            )
    current = []
    for x in json.loads(raw)["rows"]:
        s = ledger.Sample(x["dataset"], x["id"], 1)
        r = new.pop(digest(s))
        require(x["item"] == r["item"])
        current.append(dict(r, historical=x["historical"]))
    require(not new)
    (baseline,) = (D / "checks/round6/offline/partial-thinking").glob(
        "deepseek-[0-9a-f]*.jsonl"
    )
    previous = baseline.read_bytes()
    require(baseline.stem == "deepseek-" + sha(previous))
    old = list(map(json.loads, previous.splitlines()))
    require(Counter(x["item"] for x in old) == Counter(x["item"] for x in current))
    index = read(root / "training.json")
    from core.prepare import PRIVATE

    training = (
        PRIVATE / "experiments" / root.name / "exports" / index["file"]
    ).read_bytes()
    require(
        sha(training) == index["sha256"]
        and [x["sample_sha256"] for x in map(json.loads, training.splitlines())]
        == [x["sample_sha256"] for x in current if x.get("selected")]
    )

    def metrics(rows):
        data = counts(rows)
        for k in (
            "thinking_by_turn",
            "upstream_timeouts",
            "stream_errors",
            "wrapper_cost",
            "cost_entries",
        ):
            data.pop(k, None)
        data.update(
            platform=Counter(
                a["platform"]
                for row in rows
                for a in row["runs"]
                if a["kind"] == "answer"
            ),
            termination=Counter(r.get("termination") for r in rows),
        )
        return data

    def panel(rows):
        by = defaultdict(list)
        for row in rows:
            by[row["item"]].append(row)
        return dict(
            all=metrics(rows),
            public=metrics([r for r in rows if r["item"] not in cfg["training"]]),
            training=metrics([r for r in rows if r["item"] in cfg["training"]]),
            items={k: metrics(by[k]) for k in cfg["order"]},
            occupancy=occupancy(rows, shared=True, coverage=True),
        )

    common = {r["sample_sha256"]: r for r in old}
    pairs = [
        (common[r["sample_sha256"]], r) for r in current if r["sample_sha256"] in common
    ]
    require(all(a["item"] == b["item"] for a, b in pairs))
    paired_valid = [(a, b) for a, b in pairs if None not in (a["score"], b["score"])]
    groups = defaultdict(list)
    for r in current:
        groups[r["item"]].append(r)
    checks = spot_checks(groups, ("raw", "termination", "selected"))
    limits = read(root / "limits.json")["limits"]
    from core import allocation

    peak = Counter()
    with (root / "allocations.jsonl").open("rb") as stream:
        for line_bytes in stream:
            event = json.loads(line_bytes)
            require(event["occupied"] == allocation.totals(event["batches"]))
            for k, n in event["occupied"].items():
                require(0 <= n <= limits[k])
                peak[k] = max(peak[k], n)
    doc = dict(
        baseline=sha(previous),
        index=cfg["index_sha256"],
        http=wire,
        runs=len(ids),
        dispatched=dispatched,
        released=released,
        peak_granted_or_retained=peak,
        paired=dict(
            cases=len(pairs),
            valid=len(paired_valid),
            higher=sum(a["score"] < b["score"] for a, b in paired_valid),
            lower=sum(a["score"] > b["score"] for a, b in paired_valid),
            both_selected=sum(
                bool(a.get("selected") and b.get("selected")) for a, b in pairs
            ),
        ),
        previous=panel(old),
        current=panel(current),
    )
    out = D / "checks" / cfg["name"]
    freeze(out / "panel.json", checks)
    freeze(out / "comparison.json", doc)
    print("comparison", sha(encoded(doc)), len(current), len(ids))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        import tempfile

        cfg = read(Path(sys.argv[1]))
        if sys.argv[2:] == ["compare"]:
            compare(cfg)
        elif sys.argv[2:] == ["readback"]:
            readback(cfg)
        elif sys.argv[2:] == ["offline"]:
            with tempfile.TemporaryDirectory() as cache:
                from regression import renamed

                docs = assess(cfg, True, cache=Path(cache))
                renamed(cfg, Path(cache), docs)
        else:
            require(sys.argv[2:] in ([], ["final"]))
            assess(cfg, bool(sys.argv[2:]))
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
