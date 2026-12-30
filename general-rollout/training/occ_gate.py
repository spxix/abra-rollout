"""Shared front-loaded OCC structural gate and traj-filter quality audit for collection and native modes."""

import base64
import gzip
import io
import json
import re
import shlex
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import batched

from backends import analysis_host
from core.files import encoded, freeze, read, sha
from training import HERE, bundle
from training.occ import PIN, check, compact, ingest, line, upstream, verdict
from training import counts as token_counts
from training.reader import digest, fingerprint, project as project_rows
from training.segments import split as split_segments
from training.segments import validate_pairing

PASS_POLICIES = ("occ_ready", "post_rollout", "hard_gates")
STRUCTURAL_VERSION = "occ-structural-v1"
QUALITY_VERSION = "occ-quality-v1"

REMOTE_BOOT = """
import base64, gzip, io, json, sys, tempfile, zipfile
with tempfile.TemporaryDirectory() as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.buffer.readline()))) as z:
        z.extractall(folder)
    sys.path.insert(0,folder)
    import reader, segments
    result=[]
    for h, src in json.loads(gzip.decompress(sys.stdin.buffer.read())):
        try:
            rows, _ = reader.source_rows(src)
            ms, tools, trace = reader.project(rows)
            for flag in ('unpaired', 'redacted', 'thinking_mismatch', 'error_turns'):
                if trace.get(flag):
                    raise ValueError(flag)
            if reader.fingerprint([ms, tools]) != h:
                raise ValueError('projection_hash_mismatch')
            parts, _ = segments.split(rows, ms, tools, trace)
            flags, cuts = [], []
            pos = len(next(r['data']['messages'] for r in rows if r.get('customType') == 'abra.context'))
            replied = False
            for event in rows:
                msg = event.get('message') or {}
                if event['type'] == 'compaction':
                    cuts.append(pos)
                role = msg.get('role')
                if role == 'toolResult':
                    flags.append(bool(msg.get('isError')))
                if role == 'assistant':
                    replied = True
                if role in ('assistant', 'toolResult') or (role == 'user' and replied):
                    pos += 1
            if pos != len(ms):
                raise ValueError('event_position_mismatch')
            result.append([h, {'ok': True, 'tools': tools, 'parts': parts, 'flags': flags, 'cuts': cuts}])
        except Exception as exc:
            result.append([h, {'ok': False, 'error': type(exc).__name__, 'detail': str(exc)[:160]}])
    sys.stdout.buffer.write(gzip.compress(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode(), compresslevel=2))
"""


def _classify_pairing_error(messages, tools):
    """Distinguish undeclared tool names from other pairing errors for clear diagnostics."""
    names = {t["function"]["name"] for t in tools if t.get("type") == "function"}
    for m in messages:
        if m.get("role") == "assistant":
            for call in m.get("tool_calls") or []:
                fn = call.get("function") or {}
                if fn.get("name") not in names:
                    return "undeclared_tool_name"
    return "tool_pairing_invalid"


def _validate_projected(whole, tools, parts, *, info):
    """Project every segment into OCC JSONL and validate via validate_pairing + upstream validate_occ.py."""
    reasons = []
    errors = Counter()
    try:
        validate_pairing(whole, tools, (p[4] for p in parts if len(p) > 4))
    except ValueError:
        tag = _classify_pairing_error(whole, tools)
        errors[tag] += 1
        reasons.append(f"OCC_STRUCTURAL:{tag}")
        return dict(ok=False, errors=dict(errors), reasons=reasons, raw=b"", segments=0)

    h = info["source"]["id"]
    if fingerprint([whole, tools]) != h:
        return dict(
            ok=False,
            errors={"projection_hash_mismatch": 1},
            reasons=["OCC_STRUCTURAL:projection_hash_mismatch"],
            raw=b"",
            segments=0,
        )
    rows = []
    for i, (ms, lo, start, end, *override) in enumerate(parts):
        offered = override[0] if override else tools
        try:
            validate_pairing(ms, offered)
        except ValueError:
            tag = _classify_pairing_error(ms, offered)
            errors[tag] += 1
            reasons.append(f"OCC_STRUCTURAL:{tag}")
            return dict(
                ok=False, errors=dict(errors), reasons=reasons, raw=b"", segments=0
            )
        meta = {
            "id": fingerprint([ms, offered]),
            "original_id": h,
            "segment": i,
            "retained_from": lo,
            "target_start": start,
            "target_end": end,
        }
        try:
            rows.append(ingest.project(ms, offered, meta, info))
        except Exception as exc:
            tag = str(exc) or type(exc).__name__
            errors[tag] += 1
            reasons.append(f"OCC_STRUCTURAL:{tag}")
            return dict(
                ok=False, errors=dict(errors), reasons=reasons, raw=b"", segments=0
            )

    raw = b"".join(map(line, rows))
    evidence = ingest.validate_rows(raw)
    if not evidence.get("ok") or evidence.get("errors"):
        for k, v in (evidence.get("errors") or {}).items():
            errors[k] += v
            reasons.append(f"OCC_STRUCTURAL:{k}")
        if not reasons:
            reasons.append("OCC_STRUCTURAL:validate_occ_failed")
        return dict(
            ok=False,
            errors=dict(errors),
            reasons=sorted(set(reasons)),
            raw=raw,
            segments=len(rows),
        )
    return dict(
        ok=True,
        errors={},
        reasons=[],
        raw=raw,
        segments=len(rows),
    )


def check_structural_messages(
    messages,
    tools,
    *,
    item="demo",
    question="q",
    batch="batch",
    policy=STRUCTURAL_VERSION,
    stop="stop",
    flags=None,
    cuts=None,
):
    """Run deterministic OCC structural validation on an already-projected single-segment track."""
    h = fingerprint([messages, tools])
    turns = sum(m.get("role") == "assistant" for m in messages)
    tool_count = sum(m.get("role") == "tool" for m in messages)
    flags = list(flags) if flags is not None else [False] * tool_count
    cuts = list(cuts) if cuts is not None else []
    info = {
        "source": {"id": h},
        "item": item,
        "question": question,
        "batch": batch,
        "policy": policy,
        "stop": stop,
        "compact": len(cuts),
        "turns": turns,
        "tool_errors": sum(flags),
    }
    res = _validate_projected(
        messages, tools, [(messages, 0, 0, turns)], info=info
    )
    res.update(
        projection_sha256=h,
        info=info,
        whole=messages,
        tools=tools,
        events=(flags, cuts),
    )
    return res


def check_structural_track(
    rows,
    *,
    item="demo",
    question="q",
    batch="batch",
    policy=STRUCTURAL_VERSION,
    stop="stop",
):
    """Run deterministic OCC structural validation directly on raw Abra journal rows."""
    try:
        ms, tools, trace = project_rows(rows)
        for flag in (
            "unpaired",
            "redacted",
            "thinking_mismatch",
            "error_turns",
        ):
            if trace.get(flag):
                raise ValueError(flag)
        parts, _ = split_segments(rows, ms, tools, trace)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        tag = str(exc) if isinstance(exc, ValueError) else "segment_split_error"
        if tag == "trajectory integrity":
            try:
                ms2, tools2, _ = project_rows(rows)
                tag = _classify_pairing_error(ms2, tools2)
            except Exception:
                tag = "segment_split_error"
        return dict(
            ok=False,
            errors={tag: 1},
            reasons=[f"OCC_STRUCTURAL:{tag}"],
            raw=b"",
            segments=0,
            projection_sha256=None,
        )

    flags, cuts = [], []
    pos = len(
        next(
            r["data"]["messages"] for r in rows if r.get("customType") == "abra.context"
        )
    )
    replied = False
    for event in rows:
        msg = event.get("message") or {}
        if event.get("type") == "compaction":
            cuts.append(pos)
        role = msg.get("role")
        if role == "toolResult":
            flags.append(bool(msg.get("isError")))
        if role == "assistant":
            replied = True
        if role in ("assistant", "toolResult") or (role == "user" and replied):
            pos += 1

    h = fingerprint([ms, tools])
    info = {
        "source": {"id": h},
        "item": item,
        "question": question,
        "batch": batch,
        "policy": policy,
        "stop": stop,
        "compact": len(cuts),
        "turns": trace["turns"],
        "tool_errors": sum(flags),
    }
    res = _validate_projected(ms, tools, parts, info=info)
    res.update(
        projection_sha256=h,
        info=info,
        whole=ms,
        tools=tools,
        events=(flags, cuts),
    )
    return res


def remote_project(group):
    """Project and split a batch of (projection_sha256, source) pairs on the analysis host."""
    buf = io.BytesIO(base64.b64decode(bundle(screen=True)))
    with zipfile.ZipFile(buf, "a") as archive:
        archive.write(HERE / "segments.py", "segments.py")
    payload = base64.b64encode(buf.getvalue()) + b"\n" + gzip.compress(line(group))
    return json.loads(
        gzip.decompress(
            analysis_host.ssh(
                "umask 077; python3 -B -c " + shlex.quote(REMOTE_BOOT), payload
            )
        )
    )


def _whole_from_parts(parts):
    whole = []
    end = 0
    for i, (ms, lo, start, nxt, *_) in enumerate(parts):
        check(start == end)
        if i:
            skip = end - lo
            offset = [j for j, m in enumerate(ms) if m["role"] == "assistant"][skip]
            if (
                whole[-1]["role"] == "assistant"
                and offset
                and ms[offset - 1]["role"] == "user"
            ):
                offset -= 1
            whole.extend(ms[offset:])
        else:
            whole.extend(ms)
        end = nxt
    return whole


def _review_context(a, whole, flags):
    """Compute text-free review context matching training/occ/review.py for judge evidence."""
    _, spot, _, _ = upstream()
    signals = {s["check"] for s in a["signals"]}
    evidence = Counter()
    errors = iter(flags)
    failed = False
    for turn in whole:
        if turn["role"] == "tool":
            text = turn["content"]
            if isinstance(text, list):
                text = "".join(b.get("text", "") for b in text)
            bad = (
                next(errors)
                or spot._EXPLICIT_ERR_RE.search(text)
                or spot._SOFT_ERR_RE.search(text)
            )
            if bad:
                failed = True
            elif failed:
                evidence["tool_success_after_error"] = 1
        if "residual_secret_token" in signals:
            for match in spot._SECRET_RE.finditer(compact(turn)):
                tail = match.string[match.end() :]
                evidence[
                    "email_local_part"
                    if re.match(r"@[\w.-]+\.\w+", tail)
                    else "credential_review"
                ] += 1
        if turn["role"] != "assistant":
            continue
        rc = turn["reasoning_content"]
        if spot._FAKE_SUMMARY_RE.search(rc) and re.search(
            r"\b(i|we|my|our|let.s)\b", rc, re.IGNORECASE
        ):
            evidence["first_person_with_style_hit"] += 1
        for field in ("content", "reasoning_content"):
            if spot._RAW_WIRE_PROTO_RE.search(turn[field]):
                evidence["protocol_in_" + field] += 1
            if spot._PSEUDO_SHELL_RE.search(turn[field]):
                evidence["pseudo_in_" + field] += 1
    if (
        a["end"] == "assistant"
        and a["answer_chars"]
        and a["stop"] in ("stop", "end_turn")
    ):
        evidence["complete_answer"] = 1
    return {"checks": sorted(signals), "context": dict(evidence)}


def screen_structural(folder, ordered, *, offline=False, fetcher=None, workers=4):
    """Run zero-judge deterministic OCC structural checks on all selected entries BEFORE post-rollout."""
    upstream()
    candidates = [entry for entry in ordered if entry[2].get("selected")]
    staged_dir = folder / "staged"
    struct_dir = folder / "structural"
    pending = []
    cached = {}

    for batch, s, row in candidates:
        key = row["sample_sha256"]
        h = row["projection_sha256"]
        cache_file = struct_dir / (key + ".json")
        if cache_file.exists():
            rec = read(cache_file)
            if (
                rec.get("pin") == PIN
                and rec.get("projection_sha256") == h
                and rec.get("source_sha256") == row["source_sha256"]
            ):
                cached[key] = rec
                continue
        if offline:
            raise ValueError(
                f"missing structural OCC cache in offline mode for {key[:12]}"
            )
        source = read(batch / s.path / "answer.json")["artifacts"]["source"]
        check(sha(encoded(source)) == row["source_sha256"])
        pending.append((batch, s, row, source))

    if pending:
        fetch = fetcher or remote_project
        groups = list(batched(pending, 32))

        def fetch_group(grp):
            refs = [(r["projection_sha256"], src) for _, _, r, src in grp]
            return grp, fetch(refs)

        def fetched():
            # Save each validated group before waiting on later transfers. A
            # failed read can resume from the per-sample structural evidence.
            with ThreadPoolExecutor(max(1, min(workers, len(groups)))) as pool:
                yield from pool.map(fetch_group, groups)

        for grp, results in fetched():
            for (batch, s, row, _src), (h, payload) in zip(grp, results, strict=True):
                check(h == row["projection_sha256"])
                key = row["sample_sha256"]
                if not payload.get("ok"):
                    detail = payload.get("detail") or payload.get("error") or "split_error"
                    rec = dict(
                        pin=PIN,
                        sample_sha256=key,
                        projection_sha256=h,
                        source_sha256=row["source_sha256"],
                        item=row["item"],
                        tokens=token_counts(row)["supervision_tokens"],
                        action="DROP",
                        errors={detail: 1},
                        reasons=[f"OCC_STRUCTURAL:{detail}"],
                        segments=0,
                    )
                    freeze(struct_dir / (key + ".json"), rec)
                    cached[key] = rec
                    continue

                tools = payload["tools"]
                parts = payload["parts"]
                flags = payload["flags"]
                cuts = payload["cuts"]
                whole = _whole_from_parts(parts)
                info = {
                    "source": {"id": h},
                    "item": row["item"],
                    "question": s.case,
                    "batch": batch.name,
                    "policy": STRUCTURAL_VERSION,
                    "stop": row.get("termination") or "stop",
                    "compact": len(cuts),
                    "turns": token_counts(row)["assistant_turns"],
                    "tool_errors": sum(flags),
                }
                checked = _validate_projected(whole, tools, parts, info=info)
                rec = dict(
                    pin=PIN,
                    sample_sha256=key,
                    projection_sha256=h,
                    source_sha256=row["source_sha256"],
                    item=row["item"],
                    tokens=token_counts(row)["supervision_tokens"],
                    action="KEEP" if checked["ok"] else "DROP",
                    errors=checked["errors"],
                    reasons=checked["reasons"],
                    segments=checked["segments"],
                )
                if checked["ok"]:
                    raw_path = staged_dir / (h + ".jsonl")
                    meta_path = staged_dir / (h + ".json")
                    if not raw_path.exists():
                        raw_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        raw_path.write_bytes(checked["raw"])
                    if not meta_path.exists():
                        freeze(
                            meta_path,
                            dict(
                                info=info,
                                whole=whole,
                                tools=tools,
                                flags=flags,
                                cuts=cuts,
                                raw_sha256=digest(checked["raw"]),
                            ),
                        )
                freeze(struct_dir / (key + ".json"), rec)
                cached[key] = rec

    decisions = []
    kept_entries = []
    staged_map = {}
    counts = Counter()
    by_item = defaultdict(Counter)
    for _, _, row in ordered:
        by_item[row["item"]]["planned"] += 1
    for entry in candidates:
        row = entry[2]
        rec = cached[row["sample_sha256"]]
        decisions.append(rec)
        grp = by_item[row["item"]]
        grp["eligible"] += 1
        grp[rec["action"]] += 1
        if rec["action"] == "KEEP":
            kept_entries.append(entry)
            grp["supervision_tokens"] += rec["tokens"]
            h = row["projection_sha256"]
            staged_map[h] = staged_dir / (h + ".json")
        else:
            counts.update(rec["reasons"])

    freeze(folder / "structural.json", decisions)
    freeze(folder / "structural.sha256", sha(encoded(decisions)))
    report = dict(
        version=STRUCTURAL_VERSION,
        pin=PIN,
        planned=len(ordered),
        eligible=len(decisions),
        kept=len(kept_entries),
        dropped=len(decisions) - len(kept_entries),
        supervision_tokens=sum(
            r["tokens"] for r in decisions if r["action"] == "KEEP"
        ),
        dropped_tokens=sum(r["tokens"] for r in decisions if r["action"] != "KEEP"),
        reasons=dict(counts),
        by_item={k: dict(v) for k, v in sorted(by_item.items())},
        decisions_sha256=sha(encoded(decisions)),
    )
    freeze(folder / "structural-report.json", report)
    return kept_entries, report, staged_map


def screen_quality(
    folder,
    kept_entries,
    staged_map,
    judge_cfg,
    *,
    workers=64,
    offline=False,
    judge_fn=None,
    gaming_votes=None,
):
    """Run upstream traj-filter rule scan + 2-round quality judge on post-rollout-kept entries."""
    upstream()
    audit_dir = folder / "audit"
    audits = {}
    flagged_jobs = []

    for _batch, _s, row in kept_entries:
        h = row["projection_sha256"]
        meta_path = staged_map[h]
        staged = read(meta_path)
        raw_path = meta_path.with_suffix(".jsonl")
        raw_bytes = raw_path.read_bytes()
        check(digest(raw_bytes) == staged["raw_sha256"])

        audit_cache = audit_dir / (h + ".json")
        if audit_cache.exists():
            item = read(audit_cache)
            check(item["pin"] == PIN and item["id"] == h)
            a, ctx = item["audit"], item["ctx"]
        else:
            info = staged["info"]
            whole = staged["whole"]
            tools = staged["tools"]
            flags, cuts = staged["flags"], staged["cuts"]
            a = ingest.audit(info, whole, tools, {h: (flags, cuts)})
            ctx = _review_context(a, whole, flags)
            freeze(audit_cache, dict(pin=PIN, id=h, audit=a, ctx=ctx))
        audits[h] = (a, ctx)
        if a["signals"]:
            flagged_jobs.append(
                (a, ctx, raw_path, 0, len(raw_bytes), staged["raw_sha256"])
            )

    verdicts = {}
    if flagged_jobs:
        if judge_fn is not None:
            verdicts = judge_fn(
                flagged_jobs, folder / "judge", judge_cfg, offline=offline
            )
        else:
            verdicts, _ = verdict.screen(
                flagged_jobs,
                folder / "judge",
                judge_cfg,
                workers=workers,
                offline=offline,
                gaming=gaming_votes,
            )

    decisions = []
    occ_kept = []
    counts = Counter()
    by_item = defaultdict(Counter)
    for entry in kept_entries:
        row = entry[2]
        h = row["projection_sha256"]
        a, ctx = audits[h]
        v = verdicts.get(h)
        if v is None:
            action = "KEEP"
            source = "clean"
            reasons = []
            verdict_action = "KEEP"
        else:
            verdict_action = v["action"]
            source = v.get("source", "judge")
            if verdict_action == "KEEP":
                action = "KEEP"
                reasons = []
            elif verdict_action == "DROP":
                action = "DROP"
                reasons = [f"OCC_QUALITY:{r}" for r in v.get("reasons") or ["drop"]]
            else:
                action = "DROP"
                reasons = ["OCC_QUALITY:PENDING"]

        rec = dict(
            sample_sha256=row["sample_sha256"],
            projection_sha256=h,
            item=row["item"],
            tokens=token_counts(row)["supervision_tokens"],
            signals=ctx["checks"],
            action=action,
            verdict_action=verdict_action,
            source=source,
            reasons=reasons,
        )
        decisions.append(rec)
        grp = by_item[row["item"]]
        grp["eligible"] += 1
        grp[action] += 1
        if action == "KEEP":
            occ_kept.append(entry)
            grp["supervision_tokens"] += rec["tokens"]
        else:
            counts.update(reasons)

    freeze(folder / "quality.json", decisions)
    freeze(folder / "quality.sha256", sha(encoded(decisions)))
    freeze(folder / "decisions.json", decisions)
    freeze(folder / "decisions.sha256", sha(encoded(decisions)))
    report = dict(
        version=QUALITY_VERSION,
        pin=PIN,
        eligible=len(decisions),
        flagged=len(flagged_jobs),
        kept=len(occ_kept),
        dropped=len(decisions) - len(occ_kept),
        supervision_tokens=sum(
            r["tokens"] for r in decisions if r["action"] == "KEEP"
        ),
        dropped_tokens=sum(r["tokens"] for r in decisions if r["action"] != "KEEP"),
        reasons=dict(counts),
        by_item={k: dict(v) for k, v in sorted(by_item.items())},
        decisions_sha256=sha(encoded(decisions)),
    )
    freeze(folder / "quality-report.json", report)
    return occ_kept, report


def seed_cache(src_folders, dst_folder):
    """Copy verified structural, staged, audit, and judge cache entries into a unified gate folder."""
    for src in src_folders:
        if not src.is_dir():
            continue
        for sub in ("structural", "staged", "audit"):
            sdir = src / sub
            if not sdir.is_dir():
                continue
            ddir = dst_folder / sub
            ddir.mkdir(mode=0o700, parents=True, exist_ok=True)
            for p in sorted(sdir.iterdir()):
                if not p.is_file():
                    continue
                target = ddir / p.name
                if not target.exists():
                    target.write_bytes(p.read_bytes())
        judge_src = src / "judge"
        if judge_src.is_dir():
            for sub in ("cache", "context", "focused", "decisions"):
                sdir = judge_src / sub
                if not sdir.is_dir():
                    continue
                ddir = dst_folder / "judge" / sub
                ddir.mkdir(mode=0o700, parents=True, exist_ok=True)
                for p in sorted(sdir.glob("*.json")):
                    target = ddir / p.name
                    if not target.exists():
                        target.write_bytes(p.read_bytes())
