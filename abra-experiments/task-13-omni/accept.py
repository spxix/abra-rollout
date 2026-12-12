"""Cross-check scored samples, actual tool declarations, export coverage and source identities."""

from live import D, G, archive, ledger, grade, read, need, sha, encoded, freeze
from core import trajectories
import os, sys, json, hashlib


def training_review(dataset, score, subset, tokens, *, protocol=None):
    # Only the agreed filters are applied. Final mixing and tokenization are deferred.
    if dataset == "dr_tulu2":
        from benchmarks.dr_tulu2 import enabled

        if not enabled(subset):
            return "suspended"
    if (protocol == grade.TASK13_ROUND5 or dataset == "ifevalg") and score != 1:
        return "exclude_partial_or_zero"
    if tokens is None:
        return "length_pending"
    if tokens > 400000:
        return "exclude_length"
    partial = dataset == "vqa" and subset in ("docvqa", "infographicvqa", "textvqa")
    if score == 1 or (partial and score > 0):
        return "candidate"
    return "retain_score"


def science_wire(source, tool):
    import shlex

    # Compare the actual Chat Completions projection on the analysis host.
    code = r"""
import json,sys,pathlib,hashlib
ref,tool=json.load(sys.stdin)
expected=dict(type=tool.pop("type"),function=tool)
count=0
for p in (pathlib.Path(ref["path"])/"state").glob("*.jsonl"):
    raw=p.read_bytes()
    entries=[json.loads(x) for x in raw.splitlines() if x.strip()]
    if not entries or entries[0].get("type")!="session":continue
    assert hashlib.sha256(raw).hexdigest() in ref["sources"].values()
    for x in entries:
        if x.get("customType")!="abra.context":continue
        d=x["data"]
        assert not d.get("instructions")
        assert all(not m["content"] for m in d["messages"] if m["role"] in ("system","developer"))
        assert d["tools"]==[expected]
        count+=1
assert count>0
print(count)
"""
    return int(archive.ssh("python3 -c " + shlex.quote(code), encoded([source, tool])))


def sample(root, s, meta=None):
    folder = root / s.path
    a = read(folder / "answer.json")
    raw, files = grade.original(root, s, a["artifacts"], "answer")
    r = raw["receipt"]
    row = trajectories.scored(root, s)
    spec = read(archive.material(root, s) / "inputs/task_spec.json")
    tools = sorted(r["active_tools"])
    requests = [v for k, v in raw["wire"] if k == "abra.request"]
    need(requests and all(v["tools"] == len(tools) for v in requests))
    source = row.get("source")
    if source:
        need(source["verified"] and source["contexts"])
        need(all(ctx["tools"] == tools for ctx in source["contexts"]))
    for ctx in row.get("contexts", []):
        names = sorted(t.get("function", t)["name"] for t in ctx.get("tools", []))
        need(names == tools)
    need(raw["images"] == [x["sha256"] for x in spec.get("images", [])])
    need(r.get("system_prompt_sha256") == spec.get("system_prompt_sha256"))
    result = read(folder / "score.json")["result"]
    protocol = read(root / "config.json").get("score_protocol")
    revised = protocol == grade.TASK13_ROUND5
    checks = {}
    if root.name.startswith("round4-") or revised:
        need(meta is not None and source)
        checks.update(expansion_check(root, s, meta, raw, a, result, spec))
    if source or root.name.startswith("alignment-"):
        need(raw["users"] == [spec["prompt_sha256"]])
        checks.update(answer_chars=len(raw["answer"]), image_sha256=raw["images"])
        if s.dataset == "science_python" and root.name != "round3-python-control":
            (tool,) = read(archive.material(root, s) / "inputs/tools.json")
            need(spec["system_prompt_sha256"] == sha(b""))
            checks["exact_science_contexts"] = science_wire(source, tool)
            if revised:
                python_ids = {
                    call["id"] for call in raw["calls"]
                    if call["name"] == "stateful_python_code_exec"
                }
                checks["python_requests"] = len(python_ids)
                checks["python_calls"] = sum(
                    result["id"] in python_ids and result["name"] == "stateful_python_code_exec"
                    for result in raw["tools"]
                )
            if root.name == "round3-python-strict":
                need(
                    result["score"] == 1
                    and len(raw["calls"])
                    == {"direct": 0, "state": 2, "isolation": 1}[s.case]
                )
        if s.dataset == "workplace" and not result.get("incomplete"):
            from benchmarks import adapter

            mod, lock, _ = adapter(s.dataset)
            ref = read(archive.material(root, s) / "reference.json")
            actions = json.loads(files["actions.json"])["actions"]
            actual = [
                dict(name=c["name"], arguments=c["arguments"])
                for m in row.get("messages", [])
                if m["role"] == "assistant"
                for c in m["content"]
                if c["type"] == "toolCall"
            ]
            for action in actions:
                if isinstance(action["arguments"], str):
                    action["arguments"] = json.loads(action["arguments"])
            if source:
                digest = sha(
                    json.dumps(
                        actions,
                        sort_keys=True,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode()
                )
                need(digest == source["actions_sha256"])
                actual = actions
            else:
                need(actual == actions)
            replay = mod.grade(
                ref, raw, {"actions.json": files["actions.json"]}, src=None, lock=lock
            )
            need(replay["score"] == result["score"])
            checks.update(action_count=len(actual), replayed_score=replay["score"])
        if s.dataset == "vqa":
            need(len(raw["images"]) == 1 and not tools)
            ref = read(archive.material(root, s) / "reference.json")
            checks.update(source=ref["kind"], annotations=len(ref["answers"]))
        if s.dataset == "dr_tulu2":
            from benchmarks import dr_tulu2 as dr

            material = archive.material(root, s)
            ref = read(material / "reference.json")
            folder = material / s.path.name / "judge"
            replies = [
                read(f)
                for f in sorted(folder.glob("[0-9]*.json"), key=lambda p: int(p.stem))
                if f.stem.isdigit()
            ]
            replies = [r for r in replies if "finish" in r]
            checks.update(
                source=ref["split"],
                judge_replies=len(replies),
                judge_calls=sum(len(v.get("tool_calls", [])) for v in replies),
            )
            if root.name.startswith("round4-") or revised:
                # The recorded parser already checked retries and early extraction failure.
                need(ref["split"] in ("web", "finance"))
            elif not raw["answer"].strip():
                need(
                    r["budget_exhausted"]
                    and not replies
                    and result == dict(score=0, label="empty")
                )
            elif ref["split"] == "science":
                need(replies)
                judgments = {}
                for reply in replies:
                    if not source and reply["finish"] == "length":
                        continue
                    try:
                        replay, missing = dr.tool_verdict(ref, reply, judgments)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        if reply is replies[-1]:
                            raise
                need(not missing and replay == result and checks["judge_calls"])
                pairs = list(zip(result["weights"], result["matched"], strict=True))
                earned = sum(w for w, passed in pairs if passed)
                possible = sum(w for w, _ in pairs if w > 0)
                need(earned / possible == result["score"])
                checks.update(
                    rubrics=len(pairs), earned=earned, positive_weight=possible
                )
            else:
                need(len(replies) >= 2)
                extracted, following = dr.next_judgment(
                    ref, replies[-2]["content"], replies[-2]["model"], 0
                )
                verdict, _ = dr.next_judgment(
                    ref, replies[-1]["content"], replies[-1]["model"], 1
                )
                need(extracted is None and following and verdict == result)
        if s.dataset == "aa_lcr":
            need(
                not tools
                and 0 < requests[0]["output_limit"] <= (131072 if source else 262144)
            )
        if s.dataset == "browsecomp":
            need(tools == ["search"])
    if source and not root.name.startswith("round3-continuation-"):
        responses = [v for k, v in raw["wire"] if k == "abra.response"]
        totals = [v.get("total_tokens") for v in responses]
        maximum = 320000 if tools else 400000
        checks["window_review"] = (
            "exceeded"
            if any(isinstance(n, int) and n > maximum for n in totals)
            else "missing"
            if len(totals) != len(requests)
            or not all(type(n) is int and n > 0 for n in totals)
            else "within"
        )
        checks["request_total_tokens"] = totals
        if (D / "data/round3" / (s.dataset + "-verified.json")).exists():
            # A compacted or interrupted conversation needs independent retokenization.
            tokens = (
                totals[-1]
                if (
                    totals
                    and not source["compactions"]
                    and row["clean"]
                    and len(source["sources"]) == 1
                    and len(responses) == len(requests)
                    and all(type(n) is int and n > 0 for n in totals)
                )
                else None
            )
            checks["uncompressed_final_request_tokens"] = tokens
            checks["training_review"] = training_review(
                s.dataset, result["score"], checks.get("source"), tokens,
                protocol=protocol,
            )
    return dict(
        **checks,
        case=s.case,
        sample=s.index,
        dataset=s.dataset,
        identity=a["identity"],
        termination=a["termination"],
        score=result["score"],
        metrics={k: v for k, v in result.items() if type(v) in (int, float)},
        peak_prompt_tokens=max(
            (
                v["prompt_tokens"]
                for k, v in raw["wire"]
                if k == "abra.response" and isinstance(v.get("prompt_tokens"), int)
            ),
            default=None,
        ),
        guest_minimum_bytes=(r.get("guest_disk_free_bytes") or {}).get("minimum"),
        memory_peak_bytes=r.get("memory_peak_bytes"),
        budget_exhausted=r.get("budget_exhausted"),
        step_limit_reached=r.get("step_limit_reached"),
        label=result.get("label"),
        tools=len(tools),
        tools_sha256=sha(encoded(tools)),
        requests=len(requests),
        output_limits=[v.get("output_limit") for v in requests],
        prompt_tokens=[
            v.get("prompt_tokens") for k, v in raw["wire"] if k == "abra.response"
        ],
        compactions=sum(k == "abra.compaction" for k, _ in raw["wire"]),
        context_boundaries=source["contexts"]
        if source
        else [
            dict(at=c["at"], sha256=sha(encoded(c["messages"])))
            for c in row["contexts"]
        ],
        wire_sha256=sha(encoded(requests)),
        history_requests=sum(bool(v.get("replay")) for v in requests),
        tool_results=len(raw["tools"]),
        images=len(raw["images"]),
        prompt_sha256=spec["prompt_sha256"],
        started_ms=r.get("started_ms"),
        finished_ms=r.get("answer_finished_ms"),
    )


def batch(root):
    rows = ledger.manifest(root, G, historical=True)
    report = read(root / "report.json")
    x = read(root / "checks/export.json")
    source = read(root / "checks" / (x["sha256"] + "-source.json"))
    need(
        source["remote"]
        and source["file"] == x["file"]
        and len(rows) == source["verified"] == x["exported"] == x["planned"]
    )
    need(
        read(root / "retirement.json")["readback"]
        and not report["holds"]
        and not report["quarantined"]
    )
    exported = (
        archive.material(root, next(iter(rows))).parents[1] / "exports" / x["file"]
    )
    need(
        exported.resolve() == exported
        and exported.stat().st_mode & 0o777 == 0o600
        and exported.parent.stat().st_mode & 0o777 == 0o700
    )
    with exported.open("rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == x["sha256"])
    if root.name.startswith("round4-"):
        audit_ready([root.name])
        samples = [checked_sample(root, s, rows[s]) for s in rows]
    elif read(root / "config.json").get("score_protocol") == grade.TASK13_ROUND5:
        samples = [checked_sample(root, s, meta) for s, meta in rows.items()]
    else:
        samples = [sample(root, s) for s in rows]
    groups = report["groups"]
    for k, v in groups.items():
        selected = [s for s in samples if s["dataset"] == k]
        need(len(selected) == v["planned"] == v["scored"] and not v["pending"])
        for metric, total in v["totals"].items():
            need(abs(sum(s["metrics"][metric] for s in selected) - total) < 1e-8)
    snaps = [
        v["snapshot"]
        for v in map(json.loads, (root / "events.jsonl").read_text().splitlines())
        if v["kind"] == "snapshot"
    ]
    peak = max(snaps, key=lambda x: len(x["reserved_by_dataset"]))
    return dict(
        runtime=read(root / "runtime.json")["sha256"],
        manifest=read(root / "manifest.sha256"),
        commit=read(root / "config.json")["commit"],
        groups=groups,
        source=source,
        samples=samples,
        timing=report["timing"],
        concurrent={
            k: peak[k] for k in ("at", "reserved_by_dataset", "states", "free", "trace")
        },
        diagnostics={
            k: dict(
                answer=v["seconds"].get("answer", dict(n=0)),
                run=v["seconds"].get("run", dict(n=0)),
                anomalies={
                    a: t["count"] for a, t in v["anomalies"].items() if t["count"]
                },
            )
            for k, v in report["diagnostics"].items()
        },
        diagnostics_sha256=sha(encoded(report["diagnostics"])),
    )


def replacement(root):
    incident = read(root / "checks/pre-model-failure.json")
    other = D / incident["replacement"]
    old = ledger.manifest(root, G, historical=True)
    new = ledger.manifest(other, G, historical=True)
    (s,) = old
    need(old.keys() == new.keys() and incident["denominator"] == 1)
    need(
        not (root / s.path / "answer.json").exists()
        and (other / "retirement.json").exists()
    )
    need(
        all(
            not any(x[k] for k in ("requests", "responses", "assistant"))
            for x in incident["logs"]
        )
    )
    need(
        read(root / "runs" / incident["run"] / "observed.json")["status"] == "COMPLETED"
    )
    for k in ("reference", "image"):
        need(old[s][k] == new[s][k])
    for k in ("instruction.md", "tools.json"):
        need(old[s]["files"][k] == new[s]["files"][k])
    specs = [
        read(archive.material(b, s) / "inputs/task_spec.json") for b in (root, other)
    ]
    need(
        [spec.pop("system_prompt_sha256") for spec in specs]
        == [sha(b""), sha(bytes([10]))]
        and specs[0] == specs[1]
    )
    freeze(
        root / "checks/reconciled.json",
        dict(
            failed_run=incident["run"],
            replacement=other.name,
            replacement_export=read(other / "checks/export.json"),
            generation_requests=0,
            denominator=1,
        ),
    )


def pool_coverage(version="alignment"):
    from benchmarks._closed import selected_pool

    folder = D / "data" / version
    schedules = [
        read(f)["ids"]
        for f in D.glob(version + "-*/schedule.json")
        if not f.parent.name.startswith((version + "-continuation-", "round3-python-"))
    ]
    result = {}
    for f in sorted(folder.glob("*-verified.json")):
        name = f.name.removesuffix("-verified.json")
        proof = read(f)
        decision = read(folder / (name + "-accepted.json"))
        lock = read(G / "benchmarks" / name / "source.json")
        # This audit reproduces the original cohort, including suspended rows.
        if name == "dr_tulu2":
            lock = dict(lock, pool_version=version, accepted_sha256=proof["sha256"])
        need(proof["sha256"] == decision["sha256"] == lock["accepted_sha256"])
        wanted = {k for schedule in schedules for k in schedule.get(name, [])}
        found = set()
        with selected_pool(name, lock).open() as stream:
            for row in map(json.loads, stream):
                if row["id"] in wanted:
                    found.add(row["id"])
        result[name] = dict(
            sha256=proof["sha256"],
            accepted=proof["accepted"],
            labels=decision["counts"],
            parse_excluded=proof["parse_excluded"],
            representatives=len(wanted),
            matched=len(found),
            rescan_hits=proof["rescan_hits"],
        )
        if version == "round3":
            need(wanted and found == wanted and not proof["rescan_hits"])
        print(name, len(found), len(wanted))
    need(len(result) == 12)
    if version == "round3":
        need(sum(v["matched"] for v in result.values()) == 24)
    freeze(D / "checks" / (version + "-pools.json"), result)


def pending_batch(root):
    """Check scored exports independently of unresolved rubric judgments."""
    from benchmarks import dr_tulu2 as dr

    rows = ledger.manifest(root, G, historical=True)
    (export,) = (root / "checks").glob("*-export.json")
    x = read(export)
    verified = read(root / "checks" / (x["sha256"] + "-source.json"))
    scored = []
    pending = []
    for s in rows:
        folder = root / s.path
        if (folder / "score.json").exists():
            scored.append(sample(root, s))
            continue
        need((root / "quarantine" / s.path / "incident.json").exists())
        answer = read(folder / "answer.json")
        raw, _ = grade.original(root, s, answer["artifacts"], "answer")
        need(
            raw["source"]["verified"]
            and raw["answer"].strip()
            and raw["receipt"]["kill_ok"]
        )
        material = archive.material(root, s)
        ref = read(material / "reference.json")
        need(s.dataset == "dr_tulu2" and ref["split"] == "science")
        judge = material / s.path.name / "judge"
        replies = [
            read(p.with_suffix(".json")) for p in sorted(judge.glob("*.request"))
        ]
        need(
            len(replies) == 3
            and all(v["finish"] in ("length", "max_tokens") for v in replies)
        )
        valid = {}
        for reply in replies:
            try:
                dr.tool_verdict(ref, reply, valid)
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        need(len(valid) < len(ref["rubrics"]))
        pending.append(
            dict(
                **vars(s),
                identity=answer["identity"],
                termination=answer["termination"],
                answer_chars=len(raw["answer"]),
                rubrics=len(ref["rubrics"]),
                valid=len(valid),
                finishes=[v["finish"] for v in replies],
                tool_calls=[len(v.get("tool_calls", [])) for v in replies],
                score=None,
                reason="judge_exhausted",
            )
        )
    need(
        verified["verified"] == x["exported"] == len(scored)
        and x["planned"] == len(scored) + len(pending)
    )
    freeze(
        root / "checks/partial.json", dict(export=x, samples=scored, pending=pending)
    )


def round3_results():
    """Account for the fixed representatives independently of diagnostic runs."""
    from live import abra

    samples = {}
    batches = {}
    public = read(D / "round3-eval/schedule.json")["ids"]
    expected = {(b, c, 1) for b, ids in public.items() for c in ids}
    need(len(expected) == 12)
    for root in sorted(D.glob("round3-*")):
        if root.name == "round3-eval" or root.name.startswith(
            ("round3-python-", "round3-continuation-")
        ):
            continue
        if not (root / "runtime.json").exists():
            continue
        proof = root / "checks/acceptance.json"
        accepted = read(proof) if proof.exists() else None
        partial = root / "checks/partial.json"
        checked = accepted or (read(partial) if partial.exists() else None)
        controller = read(root / "status.json")
        batches[root.name] = dict(
            accepted=bool(accepted),
            planned=controller["planned"],
            scored=controller["scored"],
            quarantined=controller["quarantined"],
            timing=read(root / "report.json")["timing"] if checked else None,
            config_sha256=sha((root / "config.json").read_bytes()),
        )
        for s in ledger.manifest(root, G, historical=True):
            key = (s.dataset, s.case, s.index)
            need(key not in samples and (s.dataset not in public or key in expected))
            folder = root / s.path
            incident = root / "quarantine" / s.path / "incident.json"
            answer = folder / "answer.json"
            score = folder / "score.json"
            row = dict(
                batch=root.name, **vars(s), pending=True, incident=incident.exists()
            )
            if answer.exists():
                a = read(answer)
                row.update(identity=a["identity"], termination=a["termination"])
            if score.exists() and not incident.exists():
                record = read(score)
                need(record["answer_sha256"] == sha(answer.read_bytes()))
                row.update(pending=False, result=record["result"])
                if checked:
                    (item,) = [
                        v
                        for v in checked["samples"]
                        if (v["dataset"], v["case"], v["sample"]) == key
                    ]
                    need(
                        item["identity"] == row["identity"]
                        and item["score"] == row["result"]["score"]
                    )
            samples[key] = row
    seen = set(samples)
    need(len(seen - expected) <= 24)
    out = dict(
        at=abra.now(),
        public_denominator=12,
        training_denominator=24,
        public_scheduled=len(seen & expected),
        training_scheduled=len(seen - expected),
        batches=batches,
        samples=list(samples.values()),
    )
    path = (
        D
        / "checks/round3"
        / ("representatives-" + out["at"].replace(":", "-") + ".json")
    )
    freeze(path, out)
    print(path.name, len(seen), sum(not r["pending"] for r in samples.values()))


def combined_index():
    """Reopen every original before freezing the cohort index, including pending locators."""
    from live import private, write

    summary = read(sorted((D / "checks/round3").glob("representatives-*.json"))[-1])
    need(summary["public_scheduled"] == 12 and summary["training_scheduled"] == 24)
    groups = {"scored": [], "pending": []}
    for row in summary["samples"]:
        root = D / row["batch"]
        s = ledger.Sample(**{k: row[k] for k in ("dataset", "case", "index")})
        a = read(root / s.path / "answer.json")
        need(
            a["identity"] == row["identity"] and a["termination"] == row["termination"]
        )
        if row["pending"]:
            need(row["incident"] and not (root / s.path / "score.json").exists())
            raw, _ = grade.original(root, s, a["artifacts"], "answer")
            need(raw["source"]["verified"])
            source = raw["source"]
            result = {"score": None}
            entry = dict(
                sample=vars(s),
                identity=a["identity"],
                termination=a["termination"],
                source=source,
                result=result,
            )
        else:
            entry = trajectories.scored(root, s)
            need(entry["result"] == row["result"])
        groups["pending" if row["pending"] else "scored"].append(
            trajectories.index_row(entry)
        )
    out = {}
    for kind, rows in groups.items():
        raw = b"".join(trajectories.line(v) for v in rows)
        path = private / "round3-index" / (kind + "-" + sha(raw) + ".jsonl")
        write(path, raw)
        need(
            path.stat().st_mode & 0o777 == 0o600
            and path.parent.stat().st_mode & 0o777 == 0o700
        )
        need(list(map(json.loads, path.read_bytes().splitlines())) == rows)
        out[kind] = dict(count=len(rows), file=path.name, sha256=sha(raw))
    freeze(D / "checks/round3/index.json", out)
    print({k: v["count"] for k, v in out.items()})


def expansion():
    from live import private

    raw = (private / "round4/manifest.json").read_bytes()
    digest = sha(raw)
    need(digest == read(D / "data/round4.json")["manifest_sha256"])
    rows = json.loads(raw)["rows"]
    keys = {(r["dataset"], r["id"]) for r in rows}
    need(rows and len(keys) == len(rows))
    return digest, rows


def selections(digest, rows):
    """Join batches by the frozen source membership. Reject duplicates before counting."""
    order = {
        (r["dataset"], r["id"]): (r["item"], i)
        for i, r in enumerate(rows)
        if r["reuse"] is None
    }
    allocated = {}
    for root in sorted(p for p in D.glob("round4-*") if p.is_dir()):
        record = read(root / "selection.json")
        need(record["manifest_sha256"] == digest and record["units"])
        for item, unit in record["units"].items():
            last = -1
            need(unit["ids"])
            for cid in unit["ids"]:
                key = unit["dataset"], cid
                owner, i = order[key]
                need(owner == item and key not in allocated and i > last)
                last = i
                allocated[key] = root
    return allocated


def expansion_batch(root):
    from core.units import partition
    from round4 import COMMIT, SERVICE

    cfg = read(root / "config.json")
    schedule = read(root / "schedule.json")
    build = read(D / "g1" / COMMIT[:12] / "build.json")
    need(cfg["commit"] == build["commit"] == COMMIT and cfg["image"] == build["image"])
    need(cfg["service"] == SERVICE and cfg["quota"] == "suwen-metagross")
    need(cfg["solve_timeout_sec"] == 10800 and cfg["trajectory_storage"] == "agenticfs")
    need(schedule["judge"] == {k: cfg[k] for k in ("model", "service", "quota")})
    need(schedule["units"] == read(root / "selection.json")["units"])
    groups = partition(schedule)
    rows = ledger.manifest(root, G, historical=True)
    need(set(rows) == {s for jobs in groups.values() for s in jobs})
    for b, ids in schedule["ids"].items():
        inputs = {cid: rows[ledger.Sample(b, cid, 1)] for cid in ids}
        proof = read(root / "checks" / ("inputs-" + b + ".json"))[b]
        need(
            proof["count"] == len(ids)
            and proof["inputs"] == sha(encoded(dict(sorted(inputs.items()))))
        )
    return groups, rows


def approved_units(root, groups):
    from core.units import decision

    isolated = {}

    for unit, samples in groups.items():
        for s in samples:
            path = root / s.path / "pilot.json"
            if not path.exists():
                continue
            record = read(path)
            need(
                record == decision(root, unit, s, record["evidence"], record["advance"])
            )
            if not record["advance"]:
                proof = read(root / record["evidence"])
                need(
                    proof["unit"] == unit
                    and proof["manifest_sha256"]
                    == read(root / "selection.json")["manifest_sha256"]
                )
                need(proof["checks"] == checked_sample(root, s, None))
                break
        else:
            # A single isolated pilot can settle without granting bulk approval.
            # Keep the frozen dispatcher decision and validate the actual Run size.
            need(len(samples) == 1)
            (s,) = samples
            path = root / s.path / "pilot.json"
            if path.exists():
                need(read(path)["advance"] is True)
                record = read(path)
                evidence = read(root / record["evidence"])
                if "proof" in evidence:
                    need(
                        sha((root / evidence["proof"]).read_bytes())
                        == evidence["sha256"]
                    )
                binding = dict(pilot_sha256=sha(path.read_bytes()))
            else:
                from datetime import datetime

                need(unit == s.dataset == "swe_rebench")
                hold_path = D / "checks/round4/swe-hold.json"
                hold = read(hold_path)
                scan = hold_path.parent / hold["evidence"]
                need(scan.resolve() == scan and scan.parent == hold_path.parent)
                need(sha(scan.read_bytes()) == hold["evidence_sha256"])
                need(read(scan)["manifest_sha256"] == hold["manifest_sha256"])
                need(
                    hold["manifest_sha256"]
                    == read(root / "selection.json")["manifest_sha256"]
                )
                need(
                    hold["commit"] == read(root / "config.json")["commit"]
                    and hold["reason"]
                )
                answer = root / s.path / "answer.json"
                evidence = read(answer)
                run = root / "runs" / evidence["identity"]["run"]
                need(
                    datetime.fromisoformat(read(run / "receipt.json")["prepared"])
                    <= datetime.fromisoformat(hold["at"])
                    <= datetime.fromisoformat(read(run / "settled.json")["at"])
                )
                binding = dict(
                    pilot_sha256=None,
                    hold=str(hold_path.relative_to(D)),
                    hold_sha256=sha(hold_path.read_bytes()),
                    answer_sha256=sha(answer.read_bytes()),
                )
            rid = evidence["identity"]["run"]
            receipt = read(root / "runs" / rid / "receipt.json")
            (sent,) = receipt["inputs"].values()
            need(receipt["kind"] == "answer" and sent["sample"] == vars(s))
            need(checked_sample(root, s, None)["identity"] == evidence["identity"])
            isolated[unit] = dict(bulk_approved=False, run=rid, **binding)
    return isolated


def expansion_wire(root, s, meta, raw, answer, spec, *, independent=False):
    from backends import abra
    from backends.audit import check_params

    cfg = read(root / "config.json")
    rec = read(root / "runs" / answer["identity"]["run"] / "receipt.json")
    need(
        all(
            rec[k] == cfg[k] for k in ("commit", "image", "revision", "owner", "tenant")
        )
    )
    need(rec["kind"] == "answer" and rec["run_id"] == answer["identity"]["run"])
    (cid,) = [cid for cid, item in rec["inputs"].items() if item["sample"] == vars(s)]
    sent = rec["inputs"][cid]
    need(sent["files"] == meta["files"] and sent["backend"] == meta["backend"])
    validated = root / "runs" / rec["run_id"] / (cid + ".validated.json")
    source = validated.with_name(cid + ".archive.json") if independent else validated
    need(read(source) == answer["artifacts"])
    endpoint = abra.provider(cfg, sandbox=True)["baseUrl"].rstrip("/")
    need(
        rec["endpoint_sha256"]
        == read(root / "answer-endpoint.sha256")
        == sha(endpoint.encode())
    )
    need(
        answer["artifacts"]["source"]["verified"]
        and answer["termination"] == answer["artifacts"]["stop"]
    )
    need(raw["receipt"]["timeout_sec"] == spec["timeout_sec"] == 10800)
    folder = archive.material(root, s)
    for name, digest in meta["files"].items():
        need(sha((folder / "inputs" / name).read_bytes()) == digest)
    model = abra.entry(
        cfg, read(root / "schedule.json"), s.dataset, tools=abra.agentic(spec)
    )
    need(set(model["thinkingLevelMap"]) == {"max"} and model["id"] == cfg["model"])
    for tag, request in raw["wire"]:
        if tag == "abra.request":
            check_params(request["params"], model, request["output_limit"])


def expansion_check(root, s, meta, raw, answer, result, spec):
    from rescore import recorded_score

    expansion_wire(root, s, meta, raw, answer, spec)
    need(recorded_score(root, s, meta) == result)
    return dict(
        replayed=True, score_sha256=sha((root / s.path / "score.json").read_bytes())
    )


def audit_path(root, s):
    return root / "checks/verified" / (sha(encoded(vars(s))) + ".json")


def checked_sample(root, s, meta):
    """Keep successful checks across partial batches and retries."""
    path = audit_path(root, s)
    if not path.exists():
        evidence = sample(root, s, meta)
        freeze(
            path,
            dict(
                manifest=read(root / "manifest.sha256"), sample=vars(s), checks=evidence
            ),
        )
    proof = read(path)
    need(
        proof["manifest"] == read(root / "manifest.sha256")
        and proof["sample"] == vars(s)
    )
    checks = proof["checks"]
    answer = root / s.path / "answer.json"
    score = root / s.path / "score.json"
    need(
        checks["replayed"]
        and checks["score_sha256"] == sha(score.read_bytes())
        and checks["identity"] == read(answer)["identity"]
        and read(score)["answer_sha256"] == sha(answer.read_bytes())
    )
    return checks


def audit_ready(names):
    from concurrent.futures import ThreadPoolExecutor
    from live import abra
    import traceback

    allocated = selections(*expansion())
    roots = sorted(set(allocated.values()))
    need(set(names) <= {r.name for r in roots})
    jobs = []
    for root in roots:
        if (names and root.name not in names) or not (root / "runtime.json").exists():
            continue
        for s, meta in expansion_batch(root)[1].items():
            if (root / s.path / "score.json").exists():
                jobs.append((root, s, meta))

    def audit(job):
        root, s, meta = job
        try:
            checked_sample(root, s, meta)
        except Exception as exc:
            return dict(
                batch=root.name,
                sample_sha256=sha(encoded(vars(s))),
                error=type(exc).__name__,
                location=[
                    (os.path.basename(t.filename), t.lineno)
                    for t in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
            )

    with ThreadPoolExecutor(4) as pool:
        failed = [x for x in pool.map(audit, jobs) if x]
    path = D / "checks/round4" / ("audit-" + abra.now().replace(":", "-") + ".json")
    freeze(path, dict(checked=len(jobs), failed=failed))
    print(path.name, len(jobs), len(failed))
    need(not failed)


def pilot(root, unit, case=None):
    digest, rows = expansion()
    allocated = selections(digest, rows)
    groups, meta = expansion_batch(root)
    s = next(
        s
        for s in groups[unit]
        if (case is None or s.case == case)
        and (root / s.path / "score.json").exists()
        and not (root / s.path / "pilot.json").exists()
    )
    need(allocated[s.dataset, s.case] == root)
    evidence = checked_sample(root, s, meta[s])
    need(evidence["replayed"] and evidence["window_review"] != "exceeded")
    path = root / "checks/pilots" / (sha(encoded(vars(s))) + ".json")
    freeze(
        path,
        dict(
            sample=vars(s),
            identity=evidence["identity"],
            unit=unit,
            manifest_sha256=digest,
            checks=evidence,
            request_ok=True,
            termination_ok=True,
            artifact_ok=True,
            score_ok=True,
            trajectory_ok=True,
        ),
    )
    return path


def unresolved(root, s, *, reread=False):
    incident = root / "quarantine" / s.path / "incident.json"
    if not incident.exists():
        return None
    note = read(incident)
    need(note["sample"] == vars(s) and not (root / s.path / "score.json").exists())
    issue = note["incident"]
    row = dict(
        sample=vars(s),
        incident_sha256=sha(incident.read_bytes()),
        stage=issue["stage"],
        error=issue["error"],
        score=None,
    )
    path = root / s.path / "answer.json"
    if path.exists():
        a = read(path)
        proof = a["artifacts"]
        need(a["sample"] == vars(s) and a["identity"] == proof["identity"])
        row.update(
            identity=a["identity"],
            archive_sha256=proof["archive_sha256"],
            answer_sha256=sha(path.read_bytes()),
        )
        if reread:
            raw, files = grade.original(root, s, proof, "answer")
            need(proof["source"]["verified"])
    elif issue["stage"] == "audit":
        rid, cid = issue["target"].split("/")
        folder = root / "runs" / rid
        need(
            folder.resolve() == folder
            and folder.parent == root / "runs"
            and "/" not in cid
        )
        receipt = read(folder / "receipt.json")
        need(receipt["run_id"] == rid and receipt["inputs"][cid]["sample"] == vars(s))
        path = folder / (cid + ".archive.json")
        if receipt["kind"] == "answer" and path.exists():
            proof = read(path)
            need(proof["identity"]["run"] == rid)
            row.update(
                identity=proof["identity"],
                archive_sha256=proof["archive_sha256"],
                unvalidated_archive=str(path.relative_to(root)),
                archive_record_sha256=sha(path.read_bytes()),
            )
            if reread:
                raw, files = grade.original(root, s, proof, "answer")
    evidence = root / "checks/errors" / (sha(encoded(vars(s))) + ".json")
    if evidence.exists():
        audit = read(evidence)
        need(
            all(audit[k] == row[k] for k in ("sample", "identity", "archive_sha256"))
            and audit["incident_sha256"] in (None, row["incident_sha256"])
        )
        row.update(
            diagnosis=str(evidence.relative_to(root)),
            diagnosis_sha256=sha(evidence.read_bytes()),
        )
        if audit.get("security_rejection"):
            if reread:
                need(
                    len(raw["answer"].strip()) == audit["answer_chars"]
                    and len(files) == audit["files"]
                )
            row["reason"] = (
                "security_rejection_without_delivery"
                if audit["answer_chars"] == audit["files"] == 0
                else "security_rejection_with_artifacts"
            )
    return row


def security_link(root, s):
    return root / "checks/security-replay" / (sha(encoded(vars(s))) + ".json")


def answer_path(root, s):
    original = root / s.path / "answer.json"
    pointer = security_link(root, s)
    if not pointer.exists():
        return original
    link = read(pointer)
    path = D / link["evidence"]
    need(path.resolve() == path and not original.exists())
    need(
        path == pointer.parent / path.parent.parent.name / pointer.stem / "result.json"
    )
    need(sha(path.read_bytes()) == link["sha256"])
    answer = path.with_name("answer.json")
    need(
        answer.resolve() == answer and sha(answer.read_bytes()) == link["answer_sha256"]
    )
    return answer


def security_adjudication(root, s, issue):
    path = answer_path(root, s)
    link = read(security_link(root, s))
    proof = read(path.with_name("result.json"))
    need(proof["issue"] == issue and issue["stage"] == "audit")
    need(proof["manifest"] == read(root / "manifest.sha256"))
    version = path.parent.parent
    need(
        sha((version / "version.json").read_bytes()) == proof["version"] == version.name
    )
    original = read(root / issue["unvalidated_archive"])
    need(
        read(path)
        == dict(
            sample=vars(s),
            identity=issue["identity"],
            artifacts=original,
            termination=original["stop"],
        )
    )
    need(
        all(
            proof[k] == link[k]
            for k in ("reason", "executed", "rejected_turns", "answer_sha256")
        )
    )
    need(
        proof["reason"] == "security_rejection_empty_turn"
        and proof["additional_generation"] == 0
    )
    need(
        proof["wire_rechecked"]
        and len(proof["empty_errors"]) == link["rejected_turns"] > 0
    )
    need(proof["result"]["score"] == proof["original_reward"] in (0, 1))
    return dict(issue, independent_replay=link, replay_result=proof["result"])


def adjudication(root, s, *, reread=False):
    issue = unresolved(root, s, reread=reread)
    if security_link(root, s).exists():
        return security_adjudication(root, s, issue)
    if not issue or s.dataset != "workplace":
        return issue
    key = sha(encoded(vars(s))) + ".json"
    base = root / "checks/workplace"
    if not (base / key).exists():
        return issue
    link = read(base / key)
    path = D / link["evidence"]
    need(path == base / path.parent.name / key and path.resolve() == path)
    need(sha(path.read_bytes()) == link["sha256"])
    proof = read(path)
    need(
        sha((path.parent / "version.json").read_bytes())
        == proof["version"]
        == path.parent.name
    )
    need(proof["manifest"] == read(root / "manifest.sha256"))
    need(
        all(
            proof[k] == issue[k]
            for k in (
                "sample",
                "incident_sha256",
                "identity",
                "archive_sha256",
                "answer_sha256",
            )
        )
    )
    need(
        all(
            proof[k] == link[k] for k in ("reason", "attempted", "executed", "rejected")
        )
    )
    need(proof["returns_verified"] and proof["additional_generation"] == 0)
    need(proof["result"]["score"] == proof["original_reward"] in (0, 1))
    need(
        link["executed"] + link["rejected"] == link["attempted"]
        and link["rejected"] > 0
    )
    return dict(issue, independent_replay=link, replay_result=proof["result"])


def partial_path(root, pending):
    return root / "checks" / ("partial-" + sha(encoded(pending)) + ".json")


def partial_export(root, rows, export):
    need(not (root / "retirement.json").exists())
    state = read(root / "status.json")
    need(not state["reserved"])
    pending = [p for s in rows if (p := adjudication(root, s, reread=True))]
    scored = [s for s in rows if (root / s.path / "score.json").exists()]
    need(pending and len(pending) == state["quarantined"])
    need(len(scored) == export["exported"] == state["scored"])
    need(len(scored) + len(pending) == len(rows) == export["planned"])
    if scored:
        source = read(root / "checks" / (export["sha256"] + "-source.json"))
        need(
            source["remote"]
            and source["verified"] == len(scored)
            and source["file"] == export["file"]
        )
    audit_ready([root.name])
    samples = [checked_sample(root, s, rows[s]) for s in scored]
    report = read(root / "report.json")
    need(report["quarantined"] == len(pending) and not report["retired"])
    for dataset, group in report["groups"].items():
        selected = [r for r in samples if r["dataset"] == dataset]
        need(len(selected) == group["scored"])
        need(
            group["pending"] == sum(p["sample"]["dataset"] == dataset for p in pending)
        )
        for metric, total in group["totals"].items():
            need(abs(sum(r["metrics"][metric] for r in selected) - total) < 1e-8)
    freeze(
        partial_path(root, pending),
        dict(
            manifest=read(root / "manifest.sha256"),
            runtime=read(root / "runtime.json")["sha256"],
            export=export,
            verified_scored=len(scored),
            independent_replays=sum("independent_replay" in p for p in pending),
            effective_pending=sum("independent_replay" not in p for p in pending),
            pending=pending,
            retired=False,
        ),
    )


def verified_partial(root, rows):
    pending = [p for s in rows if (p := adjudication(root, s))]
    path = partial_path(root, pending)
    if not pending or not path.exists():
        return None
    proof = read(path)
    x = proof["export"]
    need(not proof["retired"] and not (root / "retirement.json").exists())
    need(
        proof["manifest"] == read(root / "manifest.sha256")
        and proof["pending"] == pending
    )
    need(proof["runtime"] == read(root / "runtime.json")["sha256"])
    need(x["planned"] == len(rows) == x["exported"] + len(pending))
    need(
        x["exported"]
        == proof["verified_scored"]
        == sum((root / s.path / "score.json").exists() for s in rows)
    )
    path_export = (
        archive.material(root, next(iter(rows))).parents[1] / "exports" / x["file"]
    )
    need(
        path_export.resolve() == path_export
        and path_export.stat().st_mode & 0o777 == 0o600
    )
    need(sha(path_export.read_bytes()) == x["sha256"])
    return dict(
        evidence=str(path.relative_to(root)),
        exported=x["exported"],
        isolated=len(pending),
        independent_replays=proof["independent_replays"],
        pending=proof["effective_pending"],
    )


def expansion_results():
    import collections
    from core.files import write
    from live import private, abra
    from round4_sample import JUDGE, hashobj

    digest, rows = expansion()
    allocated = selections(digest, rows)
    judgments = {}
    if any("comparison_sha256" in (r["reuse"] or {}) for r in rows):
        comparison = sha(JUDGE.read_bytes())
        judgments = {hashobj(r): r for r in read(JUDGE)["rows"]}
    batches = {}
    checked = {}
    for root in sorted(set(allocated.values())):
        state = batches[root.name] = dict(prepared=False, accepted=False, retired=False)
        if not (root / "runtime.json").exists():
            continue
        groups, meta = expansion_batch(root)
        state.update(
            prepared=True,
            manifest=read(root / "manifest.sha256"),
            runtime=read(root / "runtime.json")["sha256"],
            planned=len(meta),
        )
        retirement = root / "retirement.json"
        if retirement.exists():
            record = read(retirement)
            need(record["readback"] and record.get("cloud_delete_calls") == 0)
            state["retired"] = True
        proof = root / "checks/acceptance.json"
        if proof.exists():
            if isolated := approved_units(root, groups):
                need(read(root / "checks/isolated-pilots.json") == isolated)
                state["isolated_pilots"] = isolated
            check = read(proof)
            need(
                state["retired"]
                and check["manifest"] == state["manifest"]
                and check["runtime"] == state["runtime"]
            )
            verified = {}
            for row in check["samples"]:
                s = ledger.Sample(row["dataset"], row["case"], row["sample"])
                need(s not in verified and row["replayed"])
                need(
                    row["score_sha256"]
                    == sha((root / s.path / "score.json").read_bytes())
                )
                verified[s] = row
            need(verified.keys() == meta.keys())
            checked[root] = verified
            state.update(accepted=True, acceptance_sha256=sha(proof.read_bytes()))
        elif partial := verified_partial(root, meta):
            state["partial"] = partial
    totals = {}
    index = []
    for row in rows:
        key = row["dataset"], row["id"]
        reuse = row["reuse"]
        root = D / reuse["batch"] if reuse else allocated.get(key)
        s = ledger.Sample(*key, 1)
        item = row["item"]
        stats = totals.setdefault(
            item, dict(reused=collections.Counter(), new=collections.Counter())
        )
        group = stats["reused" if reuse else "new"]
        group["planned"] += 1
        record = dict(
            item=item,
            stratum=row["stratum"],
            sample=vars(s),
            reused=bool(reuse),
            batch=root.name if root else None,
            identity=None,
            result=None,
            verified=False,
        )
        index.append(record)
        if root is not None and not reuse and (issue := adjudication(root, s)):
            record["pending_evidence"] = issue
            group["quarantined"] += 1
            if "independent_replay" in issue:
                record.update(
                    independent_replay=issue["independent_replay"],
                    result=issue["replay_result"],
                    verified=True,
                )
                group["independent_replays"] += 1
        if root is not None and (answer_file := answer_path(root, s)).exists():
            folder = root / s.path
            answer = read(answer_file)
            need(
                answer["sample"] == vars(s)
                and answer["identity"] == answer["artifacts"]["identity"]
            )
            record.update(
                identity=answer["identity"],
                termination=answer["termination"],
                archive_sha256=answer["artifacts"]["archive_sha256"],
                answer_sha256=sha(answer_file.read_bytes()),
                source=answer["artifacts"]["source"],
            )
            group["answered"] += 1
            if (folder / "score.json").exists():
                score = read(folder / "score.json")
                need(
                    score["sample"] == vars(s)
                    and score["answer_sha256"] == record["answer_sha256"]
                )
                record.update(
                    result=score["result"],
                    score_sha256=sha((folder / "score.json").read_bytes()),
                )
                if reuse:
                    need(
                        reuse["sample"] == vars(s)
                        and reuse["identity"] == record["identity"]
                        and reuse["score_sha256"] == record["score_sha256"]
                        and reuse["manifest_sha256"]
                        == sha((root / "manifest.json").read_bytes())
                    )
                    if "comparison_sha256" in reuse:
                        j = judgments[reuse["comparison_row_sha256"]]
                        need(
                            reuse["comparison_sha256"] == comparison
                            and j["batch"] == root.name
                            and j["sample"] == vars(s)
                            and j["identity"] == record["identity"]
                            and j["archive_sha256"] == record["archive_sha256"]
                        )
                        record.update(
                            result=j["result"],
                            comparison_sha256=comparison,
                            comparison_row_sha256=reuse["comparison_row_sha256"],
                        )
                    record["verified"] = bool(record["source"]["verified"])
                elif root in checked or audit_path(root, s).exists():
                    audit = (
                        checked[root][s]
                        if root in checked
                        else checked_sample(root, s, None)
                    )
                    need(
                        audit["identity"] == record["identity"]
                        and audit["score"] == record["result"]["score"]
                    )
                    record["verified"] = True
                    record["training_review"] = audit.get("training_review")
            if record["result"] is not None:
                need(record["result"].get("score") is not None)
                group["scored"] += 1
                group["score_sum"] += record["result"]["score"]
                group["verified"] += int(record["verified"])
        need(not reuse or record["verified"])
        group["pending"] += int(record["result"] is None)
    raw = b"".join(trajectories.line(x) for x in index)
    file = private / "round4/index" / (sha(raw) + ".jsonl")
    write(file, raw)
    need(file.resolve() == file and file.stat().st_mode & 0o777 == 0o600)
    summary = dict(
        observed_at=abra.now(),
        manifest_sha256=digest,
        planned=len(rows),
        reused=sum(bool(r["reuse"]) for r in rows),
        allocated=len(allocated),
        scored=sum(r["result"] is not None for r in index),
        independent_replays=sum("independent_replay" in r for r in index),
        verified=sum(r["verified"] for r in index),
        index_sha256=sha(raw),
        batches=batches,
        items=totals,
    )
    path = (
        D
        / "checks/round4"
        / ("coverage-" + summary["observed_at"].replace(":", "-") + ".json")
    )
    freeze(path, summary)
    return path, summary


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] in (["--pilot"], ["--round4"], ["--audit-ready"]):
        try:
            if sys.argv[1] == "--audit-ready":
                audit_ready(sys.argv[2:])
            elif sys.argv[1] == "--pilot":
                print(pilot(D / sys.argv[2], *sys.argv[3:]))
            else:
                path, result = expansion_results()
                print(
                    path.name,
                    *(
                        result[k]
                        for k in ("planned", "allocated", "scored", "verified")
                    ),
                )
        except Exception as exc:
            import traceback

            print(
                type(exc).__name__,
                [
                    (os.path.basename(t.filename), t.lineno)
                    for t in traceback.extract_tb(exc.__traceback__)[-6:]
                ],
            )
            sys.exit(1)
        sys.exit()
    if sys.argv[1:] == ["--index"]:
        combined_index()
        sys.exit()
    if sys.argv[1:2] == ["--pending"]:
        pending_batch(D / sys.argv[2])
        sys.exit()
    if sys.argv[1:] == ["--round3-pools"]:
        pool_coverage("round3")
        sys.exit()
    if sys.argv[1:] == ["--round3"]:
        round3_results()
        sys.exit()
    if sys.argv[1:] == ["--pools"]:
        pool_coverage()
        sys.exit()
    roots = [D / n for n in sys.argv[1:]] or sorted(
        p.parent for p in D.glob("omni-*/runtime.json")
    )
    result = {}
    for root in roots:
        if (root / "checks/pre-model-failure.json").exists():
            replacement(root)
            continue
        result[root.name] = batch(root)
        if root.name.startswith(("alignment-", "round3-", "round4-")):
            if root.name.startswith("alignment-continuation-"):
                (r,) = result[root.name]["samples"]
                need(r["score"] == 1)
                if not root.name.endswith("-155000"):
                    need(
                        r["compactions"] >= 1
                        and len(r["context_boundaries"]) >= 2
                        and r["prompt_tokens"][-1] < r["prompt_tokens"][0]
                    )
            path = root / "checks/acceptance.json"
            current = result[root.name]
            if path.exists():
                # Early receipts predate the two descriptive fields. Preserve their bytes.
                old = read(path)
                for prior, now in zip(old["samples"], current["samples"], strict=True):
                    for field in ("answer_chars", "image_sha256"):
                        if field not in prior and field in now:
                            prior[field] = now[field]
                need(old == current)
            else:
                freeze(path, current)
        print(root.name, len(result[root.name]["samples"]), flush=True)
    if not sys.argv[1:]:
        freeze(D / "checks/acceptance.json", result)
