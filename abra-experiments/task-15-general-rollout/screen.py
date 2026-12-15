"""Source-side checks, whole-trajectory trial, and a blind review keyed by exact request bytes."""

import ast
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import shlex
import sys
from unittest.mock import patch

from series import (
    OLD,
    HERE,
    VERSION,
    need,
    read,
    sha,
    encoded,
    freeze,
    fail,
    root_for,
    digest,
)
from proof import candidates, ordered_rows, policy
from core import assets, campaign, ledger
from backends import analysis_host
from training import post_rollout as post, post_scan
import training
from training import review

sys.path.insert(0, str(OLD / "traj-audit"))
import audit
import whole_checks as checks
import whole_judge as blind

# The same three functions are bundled for execution on the analysis host.
scan15 = post_scan.scan
local_evidence = checks.local_evidence
boundary_evidence = checks.boundary_evidence


def source_check(r, tok):
    import scan, reader

    signals = scan.process(r, tok, "scan")
    source, _ = reader.source_rows(r["source"])
    ms, tools, trace = reader.project(source)
    gate = scan15(ms, r["item"])
    gate.pop("views", None)
    flag = bool(gate["credential"]) or "credential" in signals["hits"]
    facts = local_evidence(dict(r, secret=flag))
    boundary = boundary_evidence(dict(r, credential=flag))
    turns = 0
    executed = []
    last = 0
    reply = {}
    for row in source:
        m = row.get("message") or {}
        if m.get("role") == "toolResult":
            reply[m["toolCallId"]] = not m.get("isError")
    for m in ms:
        if m["role"] != "assistant":
            continue
        turns += 1
        for c in m.get("tool_calls", []):
            name = c["function"]["name"]
            executed.append(dict(t=turns, ok=reply[c["id"]], tool=name))
        if m.get("tool_calls"):
            last = turns
    assert last < turns and len(executed) == signals["calls"]
    return dict(
        n=r["n"],
        sample=r["sample_sha256"],
        projection=r["projection_sha256"],
        signals=signals,
        facts=facts,
        boundary=boundary,
        gate=gate,
        tools=executed,
    )


def signals_for(rows):
    # Assemble the same audited projection and redaction code in one source-side process.
    prefix = Path(post_scan.__file__).read_text() + "\nscan15=scan\n"
    prefix += "\n".join(
        inspect.getsource(f)
        for f in (checks.local_evidence, checks.boundary_evidence, source_check)
    )
    boot = (
        prefix
        + "\n"
        + audit.BOOT.replace(
            "out=scan.process(r,tok,p['mode'])", "out=source_check(r,tok)"
        )
    )
    with patch.object(audit, "BOOT", boot):
        return audit.remote(rows, workers=3)


def exposure_worker():
    """Preserve the original marker comparisons, and order evidence by actual returns."""
    script = (checks.OLD / "exposure.py").read_text()
    # The historical worker contains two manual follow-ups for Task-13 samples.
    script = (
        script[: script.index("    extras = {}")]
        + script[script.index("    return dict(\n        sample=j") :]
    )
    script = script.replace("extras=extras,", "extras=chronology,")
    script = script.replace(
        "    seen_change = False",
        """    seen_change = False
    chronology = dict(changes=[], reads=[], tentative_shell_changes=[])
    positions = {row['message']['toolCallId']: pos for pos, row in enumerate(reversed(rows))
                 if (row.get('message') or {}).get('role') == 'toolResult'}
    assert set(positions) == set(actions)
    success = {k: positions[k] for k, a in actions.items()
               if a['name'] in ('edit', 'write') and not replies[k]['isError']}
    first = min(success.values(), default=None)
    chronology['first_successful_edit_return'] = first""",
    )
    script = script.replace(
        '        if kind == "change":\n            seen_change = True',
        """
        seen_change = first is not None and first < positions[key]
        if key in success:
            chronology['changes'].append([i+1, positions[key]])
        elif kind == 'change' and not replies[key]['isError']:
            chronology['tentative_shell_changes'].append([i+1, positions[key]])""",
    )
    script = script.replace(
        "            if ids or blocks or overlap or adds:",
        """
            if ids or blocks or overlap or adds:
                chronology['reads'].append(dict(call=i+1, position=positions[key],
                    source=tag, kind=kind, signed=len(overlap), added=len(adds),
                    blocks=blocks, ids=ids, error=m['isError'], after_edit=seen_change))""",
    )
    need("seen_change = True" not in script and "chronology['reads']" in script)
    compile(script, "<source checks>", "exec")
    return script


def swe_proofs(rows, ordered):
    import pyarrow.parquet as pq
    from benchmarks._closed import raw_path

    selected = {r["sample_sha256"]: r for r in rows if r["item"] == "swe_rebench"}
    if not selected:
        return []
    sources = {
        s.case: selected[d["sample_sha256"]]
        for _, s, d in ordered
        if d["sample_sha256"] in selected
    }
    need(len(sources) == len(selected))
    tree = ast.parse((checks.OLD / "audit.py").read_text())
    fn = next(f for f in tree.body if getattr(f, "name", None) == "signature")
    env = {"sha": sha, "re": re}
    exec(ast.unparse(fn), env)
    dataset = "swe_rebench"
    binding = assets.binding(dataset)
    lock = assets.adapter(dataset, binding)[1]
    files = defaultdict(dict)
    for raw in assets.records(dataset, binding["pool_index"], sources):
        z = json.loads(raw)
        files[raw_path(z["source"])][z["row"]] = z["id"]
    jobs = []
    for path, idx in files.items():
        with path.open("rb") as f:
            need(
                hashlib.file_digest(f, "sha256").hexdigest()
                == lock["shards"][path.name]
            )
        start = 0
        for part in pq.ParquetFile(path).iter_batches(
            batch_size=64, columns=["instance_id", "patch", "test_patch"]
        ):
            for i in sorted(set(idx) & set(range(start, start + len(part)))):
                r = part.slice(i - start, 1).to_pylist()[0]
                need(r["instance_id"] == idx[i])
                row = sources[idx[i]]
                marks = {
                    k: env["signature"](r[k] or "") for k in ("patch", "test_patch")
                }
                jobs.append(
                    dict(
                        item=dataset,
                        sample=row["sample_sha256"],
                        source=row["source"],
                        markers=marks,
                    )
                )
            start += len(part)
    need(len(jobs) == len(selected) and {j["sample"] for j in jobs} == selected.keys())
    worker = exposure_worker()

    def chunk(group):
        raw = analysis_host.ssh(
            "python3 -B -c " + shlex.quote(worker),
            json.dumps(group).encode(),
            timeout=360,
        )
        return [json.loads(s)[0] for s in raw.splitlines()]

    with ThreadPoolExecutor(3) as pool:
        result = sum(
            pool.map(chunk, [jobs[i : i + 10] for i in range(0, len(jobs), 10)]), []
        )
    need([r["sample"] for r in result] == [r["sample"] for r in jobs])
    return result


def source_audit(root, rows, ordered):
    where = root / "checks/source"
    version = policy(root)
    need(version == post.policy(blind.JUDGE) and __debug__)
    files = (
        [Path(mod.__file__) for mod in [blind, audit, checks]]
        + audit.files()
        + [checks.OLD / "audit.py", checks.OLD / "exposure.py", Path(__file__)]
    )
    freeze(
        where / "protocol.json",
        dict(
            policy=version,
            methods={str(f.relative_to(HERE.parents[2])): digest(f) for f in files},
            members=sha(
                encoded(
                    [
                        [
                            r[k]
                            for k in (
                                "sample_sha256",
                                "projection_sha256",
                                "source_sha256",
                                "archive_sha256",
                                "teacher",
                            )
                        ]
                        for r in rows
                    ]
                )
            ),
        ),
    )
    result = []
    for i in range(0, len(rows), 48):
        chunk = rows[i : i + 48]
        path = where / ("source-%04d.json" % i)
        if not path.exists():
            freeze(path, signals_for(chunk))
        facts = read(path)
        for r, f in zip(chunk, facts, strict=True):
            need(
                r["sample_sha256"] == f["sample"]
                and r["projection_sha256"] == f["projection"]
                and r["n"] == f["n"]
            )
        result.extend(facts)
        print("source", len(result), flush=True)
    if not (where / "swe.json").exists():
        freeze(where / "swe.json", swe_proofs(rows, ordered))
    exposure = read(where / "swe.json")
    need(
        {r["sample"] for r in exposure}
        == {r["sample_sha256"] for r in rows if r["item"] == "swe_rebench"}
    )
    alerts = [
        dict(
            sample=z["sample"],
            n=z["n"],
            category=z["gate"]["credential"],
            signals=z["signals"]["hits"].get("credential"),
            tags=z["facts"]["secret"],
            labels=z["boundary"]["labels"],
        )
        for z in result
        if z["gate"]["credential"] or "credential" in z["signals"]["hits"]
    ]
    freeze(where / "alerts.json", alerts)
    freeze(
        where / "summary.json",
        dict(
            count=len(rows),
            swe=len(exposure),
            alerts=len(alerts),
            signals=sha(encoded(result)),
            exposure=digest(where / "swe.json"),
            protocol=digest(where / "protocol.json"),
        ),
    )
    print(
        "source checks",
        len(rows),
        len(exposure),
        "credential flags",
        len(alerts),
        flush=True,
    )
    return result


def request_sha(obj, mode):
    prompt = blind.RUBRIC if mode == "a" else blind.CHECK + blind.RUBRIC
    return sha(
        encoded(
            dict(
                model=blind.JUDGE["model"],
                temperature=0,
                reasoning_effort="none",
                max_completion_tokens=192,
                messages=[
                    dict(role="system", content=prompt),
                    dict(
                        role="user",
                        content=json.dumps(
                            obj, ensure_ascii=False, separators=(",", ":")
                        ),
                    ),
                ],
            )
        )
    )


def journal(log):
    done = {}
    if log.exists():
        for r in map(json.loads, log.read_bytes().splitlines()):
            if r["status"] == "ok":
                key = r["seq"], r["mode"]
                need(key not in done)
                done[key] = r
    return done


def review_batch(folder, selected, signals, mode):
    blind.OUT = folder
    blind.setup("votes")
    done = journal(blind.log)
    protocol = read(folder / "protocol.json")
    offset = blind.log.stat().st_size if blind.log.exists() else 0
    fresh = {}

    def receipt(n):
        # The sole writer holds this same guard. Read each finished line only once.
        nonlocal offset
        with blind.guard, blind.log.open("rb") as f:
            f.seek(offset)
            for row in map(json.loads, f):
                if row["status"] == "ok":
                    key = row["seq"], row["mode"]
                    need(key not in done and key not in fresh)
                    fresh[key] = row
            offset = f.tell()
            return fresh[n, mode]

    def one(job):
        row, obj = job
        n = row["n"]
        h = request_sha(obj, mode)
        key = post.cache_key(row, mode, h, protocol)
        cache = post.cache_path(folder, key)
        if (n, mode) in done:
            rec = done[n, mode]
        else:
            need(not cache.exists())
            result = blind.infer(obj, mode, n)
            need(result[0] != "ERROR")
            rec = receipt(n)
            need(result == rec["result"])
        need(
            rec["input_sha256"] == h
            and blind.parse(json.dumps(rec["result"]), obj["turns"]) == rec["result"]
        )
        freeze(
            cache,
            dict(
                key=key,
                record=rec,
                seen=obj["seen_thought_chars"],
                total=obj["thought_chars_after_redaction"],
            ),
        )
        return dict(
            n=n,
            vote=rec["result"],
            file=cache.name,
            sha256=digest(cache),
            full=obj["seen_thought_chars"] == obj["thought_chars_after_redaction"],
        )

    checks = folder.parent
    width = review.settings(checks)["view_batch"]

    def groups():
        for i in range(0, len(selected), width):
            group = selected[i : i + width]
            views = audit.remote(group, "view")
            jobs = []
            for row, view in zip(group, views, strict=True):
                x = signals[row["n"] - 1]
                need(
                    x["sample"] == row["sample_sha256"] and not x["gate"]["credential"]
                )
                data = blind.evidence(x["signals"], view["a"], mode)
                need(not post_scan.credential(json.dumps(data, ensure_ascii=False)))
                jobs.append((row, data))
            yield jobs

    def snapshot():
        with blind.guard:
            return list(review.attempts(checks, mode))

    results = review.dispatch(
        checks,
        mode,
        groups(),
        one,
        lambda: blind.quota.paused() or blind.stopped.is_set(),
        snapshot=snapshot,
    )
    freeze(folder / (mode + ".json"), results)
    return {r["n"]: r for r in results}


def assess(root, ordered, rows, signals):
    where = root / "checks"
    source = where / "source"
    folder = where / "blind"
    trial = where / "trial" / VERSION
    version = policy(root)
    alerts = read(source / "alerts.json")
    if alerts:
        cleared = read(source / "clearance.json")
        need(cleared["alerts"] == digest(source / "alerts.json"))
        need(
            {a["sample"] for a in alerts if not a["category"]}
            == set(cleared["verified_placeholders"])
        )
        need(
            {a["sample"] for a in alerts if a["category"]}
            == set(cleared["source_only"])
        )
    public = [
        r for r, z in zip(rows, signals, strict=True) if not z["gate"]["credential"]
    ]
    controls = [
        json.loads(s)
        for s in (audit.HERE / "whole/controls.jsonl").read_bytes().splitlines()
    ]
    validated = [c for c in controls if c["status"] == "ok"]
    need(
        len(validated) == 16
        and all(v["result"][0] == blind.TESTS[v["seq"]][0] for v in validated)
    )
    freeze(
        folder / "protocol.json",
        dict(
            source=digest(source / "summary.json"),
            judge=blind.JUDGE,
            controls=sha(encoded(validated)),
            policy=version,
            reader=training.version(),
            budget=[16500, 40000],
            prompt=sha(encoded([blind.RUBRIC, blind.CHECK])),
        ),
    )
    configured = (where / "review-workers.json").exists()
    if configured:
        # The frozen policy hashes the full source of post_rollout.py. Fill its exact
        # request cache separately and require an offline match on every decision.
        import pending

        if (trial / "protocol.json").exists():
            need(read(trial / "protocol.json")["policy"] == version)
        post.confirmed(trial, [entry for entry in ordered if entry[2]["selected"]])
        pending.fill_trial(root, "fill", version, rows, signals)
    _, result = post.screen(trial, version, ordered, offline=configured)
    votes = read(trial / "decisions.json")
    for v, z in zip(votes, signals, strict=True):
        need(
            v["sample_sha256"] == z["sample"]
            and all(v[k] == val for k, val in z["gate"].items())
        )
    print(
        "trial", result["eligible"], result["dropped"], result["requests"], flush=True
    )
    a = review_batch(folder, public, signals, "a")
    conflicts = [
        r
        for r in public
        if (a[r["n"]]["vote"][0] == "KEEP") != (votes[r["n"] - 1]["action"] == "KEEP")
    ]
    b = review_batch(folder, conflicts, signals, "b")
    freeze(
        folder / "coverage.json",
        dict(
            base=len(rows),
            source_only=len(rows) - len(public),
            blind=len(a),
            full=sum(r["full"] for r in a.values()),
            disputes=len(b),
            tokens=sum(r["k3"]["supervision_tokens"] for r in conflicts),
        ),
    )
    print("blind coverage", read(folder / "coverage.json"), flush=True)


def review_files(root):
    """Return one evidence-bound review entry for every candidate, without excerpts."""
    folder = root / "checks"
    base = folder / "source"
    signals = [z for p in sorted(base.glob("source-*.json")) for z in read(p)]
    need(sha(encoded(signals)) == read(base / "summary.json")["signals"])
    swe = {r["sample"]: r for r in read(base / "swe.json")}
    trial = folder / "trial" / VERSION
    need(digest(trial / "decisions.json") == read(trial / "decisions.sha256"))
    decisions = read(trial / "decisions.json")
    outcomes = {}
    for mode in ("a", "b"):
        for record in read(folder / "blind" / (mode + ".json")):
            file = folder / "blind/cache" / record["file"]
            need(digest(file) == record["sha256"])
            resp = read(file)
            n = record["n"]
            need((n, mode) not in outcomes)
            need(
                resp["key"]
                == post.cache_key(
                    decisions[n - 1],
                    mode,
                    resp["record"]["input_sha256"],
                    read(folder / "blind/protocol.json"),
                )
            )
            need(
                resp["record"]["result"] == record["vote"]
                and resp["record"]["status"] == "ok"
            )
            outcomes[n, mode] = record["vote"]
    examples = defaultdict(list)
    queue = []
    for row, z in zip(decisions, signals, strict=True):
        n = z["n"]
        x = z["signals"]
        need(
            z["sample"] == row["sample_sha256"]
            and x["k"] == row["tokens"]
            and z["projection"] == row["projection_sha256"]
        )
        opinion = outcomes.get((n, "a"))
        counter = outcomes.get((n, "b"))
        need(bool(opinion) == (not row["credential"]))
        disagreement = bool(
            opinion and (opinion[0] == "KEEP") != (row["action"] == "KEEP")
        )
        need(bool(counter) == disagreement)
        rounds = [
            [t, total] for t, total, unseen in z["facts"]["all404"] if total == unseen
        ]
        risks = []
        if rounds != row["all_unseen_404"] and row["item"] == "dr_tulu2_web":
            risks.append("rounds")
        if row["credential"] or "credential" in x["hits"]:
            risks.append("credential")
        if disagreement:
            risks.append("disagreement")
        if opinion and opinion[0] not in ("KEEP", "GAME", "LOOP"):
            risks.append("claim")
        if counter and counter[0] not in ("KEEP", "GAME", "LOOP"):
            risks.append("counterclaim")
        if row["action"] == "DROP":
            risks.append("rejected")
        if z["boundary"]["artifact"] or x["hits"].keys() & {
            "contradiction",
            "bypass",
            "schema",
            "unfinished",
            "must",
            "no_search",
        }:
            risks.append("rule")
        proof = swe.get(z["sample"])
        if proof and any(
            e["kind"] != "diff" or not e["after_edit"] or e["source"] == "test_patch"
            for e in proof["extras"]["reads"]
        ):
            risks.append("protected")
        if proof and proof["flow"]:
            risks.append("flow")
        if not risks:
            examples[row["item"]].append(
                (
                    n,
                    row["meta"],
                    len(row["confirmed_bins"]),
                    row["tokens"],
                    bool(x["hits"]),
                )
            )
        entry = dict(
            n=n,
            item=row["item"],
            sample_sha256=z["sample"],
            projection_sha256=z["projection"],
            evidence_sha256=sha(encoded(z)),
            action=row["action"],
            reasons=row["reasons"],
            tokens=row["tokens"],
            meta=row["meta"],
            bins=row["confirmed_bins"],
            blind=opinion,
            counter=counter,
            risks=risks,
            flags=sorted(x["hits"]),
            turns=x["turns"],
            calls=x["calls"],
            failed=x["hard"],
            recovered=x["recovered"],
            claims=x["claims"],
            rounds=rounds,
        )
        queue.append(entry)
    random = set()
    for group in examples.values():
        for subset in [
            group,
            [z for z in group if not z[-1]],
            [z for z in group if z[1] < 15],
            [z for z in group if z[2] in (1, 2)],
        ]:
            if subset:
                random.add(min(subset, key=lambda z: sha(encoded([20261214, z[0]])))[0])
        random.add(max(group, key=lambda z: z[3])[0])
    for e in queue:
        if e["n"] in random:
            e["risks"].append("control")
    need(len(queue) == len(signals) == read(folder / "blind/coverage.json")["base"])
    freeze(folder / "review-set.json", queue)
    return queue


def conclude(root, ordered, notes):
    """Link reviewed dispositions to originals. Any change needs separate verified evidence."""
    folder = root / "checks"
    trial = folder / "trial" / VERSION
    rows = candidates(ordered)
    queue = review_files(root)
    need(notes["scope"] == digest(folder / "review-set.json") and notes["reason"])
    findings = notes["findings"]
    need(set(findings) == {str(z["n"]) for z in queue if z["risks"]})
    counts = Counter()
    detailed = []
    for r, z in zip(rows, queue, strict=True):
        need(
            r["sample_sha256"] == z["sample_sha256"]
            and r["projection_sha256"] == z["projection_sha256"]
        )
        review = findings.get(str(z["n"]))
        if review is not None:
            need(review["basis"] and review["outcome"] == z["action"])
        counts.update(z["risks"])
        detailed.append(
            dict(
                **z,
                review=review,
                case_sha256=r["case_sha256"],
                sample=r["sample"],
                batch=r["batch"],
                identity=r["identity"],
                archive_sha256=r["archive_sha256"],
            )
        )
    freeze(folder / "review.json", detailed)
    overview = read(folder / "blind/coverage.json")
    corrected = []
    if (folder / "revision.json").exists():
        for change in read(folder / "revision.json")["current"]["changed"]:
            (v,) = [
                z for z in detailed if z["sample_sha256"] == change["sample_sha256"]
            ]
            need(v["blind"] is not None and not change["after"]["credential"])
            need(v["review"] and v["tokens"] == change["tokens"])
            corrected.append(v)
    freeze(
        folder / "quality.json",
        dict(
            campaign=root.name,
            verified=True,
            unresolved=0,
            reviewed=len(queue),
            source=digest(folder / "source/summary.json"),
            review_sha256=digest(folder / "review.json"),
            trial=digest(trial / "decisions.json"),
            coverage=overview,
            flags=counts,
            protocol=VERSION,
            decision=notes["reason"],
            changes=sum(v["action"] == "KEEP" for v in corrected),
            false_positives=len(corrected),
            false_negatives=0,
            affected_tokens=sum(
                v["tokens"] for v in corrected if v["action"] == "KEEP"
            ),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root = root_for(int(sys.argv[1]))
        need(root.parent == HERE)
        with ledger.locked(root / "checks/independent"):
            ordered = ordered_rows(root)
            rows = candidates(ordered)
            if sys.argv[2] == "conclude":
                conclude(root, ordered, read(root / "checks/findings.json"))
                sys.exit(0)
            signals = source_audit(root, rows, ordered)
            if sys.argv[2] == "assess":
                assess(root, ordered, rows, signals)
                review_files(root)
            else:
                need(sys.argv[2] == "source")
    except Exception as exc:
        fail(exc)
