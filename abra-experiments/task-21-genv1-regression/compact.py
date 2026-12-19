"""Read-only reconstruction of Pi checkpoints. Retain no prompts, summaries, code, or tool output."""

import json
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from behavior import digest, need, visible
from execution import GIT, commit_flag
from phases import compression, steps_profile
from protocol import channel_audit
from traces import load, paired, thoughts

HARNESS = "257a67623ee1cbf0bb98f15806075146bbacda28"
SPLIT = "\n\n---\n\n**Turn Context (split turn):**\n\n"
MISSING = "No prior history."
VARIANTS = ("200k", "380k", "high", "medium")
STUDENTS = ("genv1", *VARIANTS)
ARMS = ("kd", "genbio", *STUDENTS)
TOOLS = ("deepswe", "office", "browsecomp", "automation")


def authored(cut):
    """Peel only the exact suffix built from this checkpoint's two path arrays."""
    details = cut["details"]
    sections = []
    for key, tag in (("readFiles", "read-files"), ("modifiedFiles", "modified-files")):
        paths = details[key]
        if paths:
            sections.append(f"<{tag}>\n" + "\n".join(paths) + f"\n</{tag}>")
    suffix = "".join("\n\n" + s for s in sections)
    text = cut["summary"]
    need(not cut.get("fromHook") and text.endswith(suffix))
    raw = text.removesuffix(suffix)
    if SPLIT not in raw:
        return raw.strip(), False
    prior, tail = raw.split(SPLIT, 1)
    # For a split on the first conversation turn the "prior" text is supplied by Pi.
    return "\n".join(
        t for t in [prior if prior != MISSING else "", tail] if t.strip()
    ).strip(), True


def present(text, values):
    return bool(text) and any(text in visible(m) for m in values)


def declarations(events):
    contexts = [e["data"] for e in events if e.get("customType") == "abra.context"]

    def fingerprint(value):
        return digest(
            json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        )

    for ctx in contexts:
        need(
            fingerprint(
                {k: ctx[k] for k in ("instructions", "messages", "tools") if k in ctx}
            )
            == ctx["hash"]
        )
    return sorted({fingerprint(c["tools"]) for c in contexts})


def inspect_teacher(row):
    import reader

    events, _ = reader.source_rows(row["source"])
    msgs, tools, trace = reader.project(events)
    need(reader.fingerprint([msgs, tools]) == row["projection"])
    turns = [m for m in msgs if m["role"] == "assistant"]
    need(trace["turns"] == len(turns))
    positions = [
        [d.get("prompt_tokens"), d.get("completion_tokens")]
        for e in events
        if e.get("customType") == "abra.response"
        for d in [e["data"]]
    ]
    if row["stage"] == "retained" and row["item"] == "swe_rebench":
        need(len(positions) == len(turns) and all(p and q for p, q in positions))
    cuts = []
    index = {e["id"]: i for i, e in enumerate(events) if e.get("id")}

    def nt(seq):
        return sum(m.get("message", {}).get("role") == "assistant" for m in seq)

    def contains(x, text):
        if isinstance(x, dict):
            return any(contains(v, text) for v in x.values())
        if isinstance(x, list):
            return any(contains(v, text) for v in x)
        return isinstance(x, str) and text in x

    for i, e in enumerate(events):
        if e["type"] != "compaction":
            continue
        body, _ = authored(e)
        low = index[e["firstKeptEntryId"]]
        before = nt(events[:i])
        removed = nt(events[:low])
        need(low < i and before + nt(events[i + 1 :]) == len(turns))
        ctx = next(
            (
                m["data"]
                for m in events[i + 1 :]
                if m.get("customType") == "abra.context"
            ),
            None,
        )
        req = next(
            (
                m["data"]
                for m in events[i + 1 :]
                if m.get("customType") == "abra.request"
            ),
            None,
        )
        if req:
            need(
                ctx
                and ctx["hash"] == req["context"]
                and len(req["replay"]) == before - removed
            )
        remaining = turns[before:]
        cuts.append(
            {
                "at": before,
                "removed": removed,
                "replayed": len(req["replay"]) if req else None,
                "next": bool(req),
                "visible": bool(req and present(e["summary"], ctx["messages"])),
                "after": len(remaining),
                "calls": sum(len(m.get("tool_calls", [])) for m in remaining),
                "full_match": bool(e["summary"] and contains(msgs, e["summary"])),
                "body_match": bool(body and contains(msgs, body)),
                "body_chars": len(body),
                "summary_chars": len(e["summary"]),
                "summary_out": (e.get("usage") or {}).get("output"),
            }
        )
    need(len(cuts) == trace["compactions"] == row["source"]["compactions"])
    return {
        "projection": row["projection"],
        "stage": row["stage"],
        "item": row["item"],
        "tools": reader.fingerprint(tools),
        "turns": trace["turns"],
        "calls": trace["calls"],
        "cuts": cuts,
        "positions": positions if row["stage"] == "retained" else [],
        "platform": row.get("platform_output"),
    }


def teachers():
    import sys

    import pyarrow.parquet as pq
    from evidence import CACHE, DELIVERY, HOST_ROOT, REPO, now, read, save
    from phases import prescreen_batches
    from remote import process
    from training.reader import fingerprint

    root = REPO / "abra-experiments/task-16-general-rollout"
    sys.path.insert(0, str(root))
    import export_parquet as ex

    _, parts = ex.inputs()
    release = read(root / "checks/2026-12-16-v1.json")
    need(DELIVERY == ex.FINAL and release["manifest_sha256"] == ex.PIN)
    ex.protected(DELIVERY, 0o700)
    batches = ex.batches.HISTORY + [ex.HERE / k for k in ex.batches.NAMES]
    versions = [read(p / "build.json")["commit"] for p in batches]
    need(len(versions) == 10 and set(versions) == {HARNESS})
    items = {}
    for part in release["files"]:
        name = part["name"]
        path = DELIVERY / name
        ex.protected(path, 0o600)
        need(digest(path.read_bytes()) == part["sha256"])
        keep = {
            r["projection_sha256"]: r
            for r in parts[name]
            if r["item"] == "swe_rebench" or r["source"]["compactions"]
        }
        if not keep:
            continue
        with pq.ParquetFile(path, page_checksum_verification=True) as src:
            for batch in src.iter_batches(batch_size=8, use_threads=False):
                for row in batch.to_pylist():
                    key = row["id"]
                    if key not in keep:
                        continue
                    ref = keep.pop(key)
                    need(row["dataset"] == ex.NAMES[ref["item"]] and key not in items)
                    need(
                        fingerprint(
                            [json.loads(row["messages"]), json.loads(row["tools"])]
                        )
                        == key
                    )
                    need(ref["source"]["path"].startswith(HOST_ROOT + "/"))
                    items[key] = ref
        need(not keep)
    total = sum(len(v) for v in parts.values())
    affected = Counter(r["item"] for r in items.values() if r["source"]["compactions"])
    need(total == 7146 and affected["swe_rebench"] == 9)
    targets = [
        {"source": v["source"], "projection": k, "stage": "retained", "item": v["item"]}
        for k, v in items.items()
        if v["item"] != "swe_rebench"
    ]
    for _, rows in prescreen_batches():
        for row in rows:
            if row["item"] != "swe_rebench":
                continue
            if row["stage"] == "retained":
                need(items[row["projection"]]["source"] == row["source"])
            targets.append(row)
    found = []
    for lo in range(0, len(targets), 40):
        group = targets[lo : lo + 40]
        out = process(
            "compact", json.dumps(["teacher", group]).encode(), tokenize=False
        )
        need([q["projection"] for q in out] == [q["projection"] for q in group])
        found.extend(out)
        print(now(), "verified teacher sources", len(found), flush=True)
    need({r["projection"] for r in found if r["stage"] == "retained"} == set(items))
    save(
        CACHE / "probes/compact_train.json",
        {"n": total, "harness": versions, "affected": affected, "rows": found},
    )


def run(payload):
    mode, rows = json.loads(payload)
    if mode == "teacher":
        return [inspect_teacher(row) for row in rows]
    need(mode.startswith("/mnt/agenticfs/eval-pre/") and mode.endswith("/sessions"))
    return [inspect(mode, row) for row in rows]


def recoveries(ans, steps, checkpoints):
    """Study exact previous read requests (canonical arguments, untrimmed text) at each cut."""
    last = {}
    scans = []
    path_edits = defaultdict(list)
    same_ever = {}
    occurrences = Counter()
    counted = Counter()
    nonread = {t for t, name, *_ in steps if name != "read"}
    for index, (turn, name, args, reply, error) in enumerate(steps, 1):
        path = args.get("path", "")
        if name in ("edit", "write") and path:
            fragments = [args.get("oldText")]
            fragments.extend(
                m.get("oldText")
                for m in (args.get("edits") or [])
                if isinstance(m, dict)
            )
            path_edits[path].append(
                (turn, error, [s for s in fragments if isinstance(s, str) and s])
            )
        if name != "read":
            continue
        key = json.dumps(
            args, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        sig = digest(reply.encode()) if reply else None
        prev, old = last.get(key, (None, None))
        exact = bool(path and sig and old == sig and prev != turn)
        prior_match = same_ever.get((key, sig))
        occurrences[key, sig] += 1
        scans.append(
            (
                turn,
                index,
                path,
                reply,
                prev,
                exact,
                prior_match,
                error,
                occurrences[key, sig],
            )
        )
        if exact:
            counted["exact"] += 1
        elif prev and old and sig and old != sig:
            counted["changed"] += 1
        last[key] = turn, sig
        same_ever[key, sig] = turn
    counted["all"] = len(scans)
    details = []
    for i, c in enumerate(checkpoints):
        t, first = c["at"], c["first"]
        until = checkpoints[i + 1]["at"] if i + 1 < len(checkpoints) else len(ans)
        recent = [r for r in scans if t < r[0] <= until]
        c["next_reads"] = len(recent)
        c["next_calls"] = sum(t < r[0] <= until for r in steps)
        c["phase_turns"] = until - t
        c["first5_long"] = sum(len(z[3]) >= 200 for z in recent[:5])
        c["first5_old_path"] = sum(
            any(a[0] < first and a[2] == r[2] for a in scans) for r in recent[:5]
        )
        c["repeats"] = sum(r[5] and r[4] < first for r in recent)
        c["first5_old_match"] = sum(
            bool(r[6] and r[6] < first and len(r[3]) >= 200) for r in recent[:5]
        )
        c["first5_exact"] = sum(z[5] and z[4] < first for z in recent[:5])
        c["first5_changed"] = sum(
            bool(z[4] and z[4] < first and not z[5]) for z in recent[:5]
        )
        b = c["_body"]
        for n, (
            turn,
            idx,
            path,
            reply,
            prev,
            exact,
            matched,
            error,
            count,
        ) in enumerate(recent, 1):
            if exact and prev < first:
                counted["lost"] += 1
            # Search for the last identical argument+result pair, not just the last
            # identical argument. Mark any intervening different result explicitly.
            if n > 5 or len(reply) < 200 or not matched or matched == turn:
                continue
            base = PurePosixPath(path).name
            if not base:
                continue
            prior = [x for x in steps if first <= x[0] < turn]
            current = [z for z in prior if z[1] == "read" and z[2].get("path") == path]
            seen = [r[3] for r in prior]
            full_history = [
                thoughts(a) + " " + visible(a) for a in ans[first - 1 : turn - 1]
            ]
            seen.extend(
                [
                    b,
                    *full_history,
                    *[
                        json.dumps(z[2], ensure_ascii=False).replace("\\n", "\n")
                        for z in prior
                    ],
                ]
            )
            lines = {
                x
                for x in reply.splitlines()
                if len(x.strip()) >= 16 and not x.startswith(("[Showing", "[..."))
            }

            def covered(views, lines=lines):
                if not lines:
                    return None
                available = set()
                for text in views:
                    available.update(text.splitlines())
                return round(len(lines & available) / len(lines), 4)

            edits = [x for x in path_edits[path] if turn < x[0] <= until]
            # Keep only earlier text reused in a *later* edit on this exact path.
            uses = [
                (w, s)
                for w, err, old in edits
                if err is False
                for s in old
                if len(s.strip()) >= 16 and s in reply
            ]
            specific = [w for w, s in uses if not any(s in earlier for earlier in seen)]
            all_turns = [w for w, _ in uses]
            details.append(
                {
                    "cut": i + 1,
                    "read": n,
                    "turn": turn,
                    "call": idx,
                    "prev": matched,
                    "gone": matched < first,
                    "strict": exact,
                    "changed_between": matched != prev,
                    "seen": count,
                    "calls_until_next": sum(turn < r[0] <= until for r in steps),
                    "bytes": len(reply.encode()),
                    "chars": len(reply),
                    "error": bool(error),
                    "filename": base in b,
                    "path": path in b,
                    "file_list": path in c["_files"],
                    "whole_name": bool(
                        re.search(
                            r"(?<![\w.-])" + re.escape(base) + r"(?![\w-]|\.\w)", b
                        )
                    ),
                    "lines": len(lines),
                    "content_in_body": reply in b,
                    "prior_same_path": bool(current),
                    "retained_copy": any(reply in r[3] for r in prior),
                    "body_cover": covered([b]),
                    "retained_cover": covered([r[3] for r in current]),
                    "edit_in_5": any(w <= turn + 5 and not err for w, err, _ in edits),
                    "used_in_5": any(w <= turn + 5 for w in all_turns),
                    "used_in_10": any(w <= turn + 10 for w in all_turns),
                    "specific_5": any(w <= turn + 5 for w in specific),
                    "specific": bool(specific),
                    "first_use": min(all_turns, default=None),
                    "read_only": not any(matched <= u <= turn for u in nonread),
                    "prior_writes": sum(
                        matched <= w <= turn for w, _, _ in path_edits[path]
                    ),
                    "edits_after": sum(w > turn for w, _, _ in path_edits[path]),
                    "exact_again": any(
                        u > turn and z == turn for u, _, _, _, _, _, z, _, _ in scans
                    ),
                    "newer": any(
                        u > turn and orig == turn and not eq
                        for u, _, _, _, orig, eq, _, _, _ in scans
                    ),
                }
            )
    return {"reads": counted, "early": details}


def inspect(root, r):
    events, ms, ans = load(root, r)
    steps = paired(ms)
    need(len(steps) == r["calls"])
    profile = channel_audit(events, ms, ans, r)
    last = ans[-1]
    final = thoughts(last)
    end = {
        "reason": last.get("stopReason"),
        "thought": len(final),
        "text": len(visible(last).strip()),
        "tool": any(c.get("type") == "toolCall" for c in last.get("content", [])),
        "suffix": bool(profile["tail"]),
        "hits": profile["hits"],
        "submit_tail": profile["tail"].get("commit", False),
    }
    checkpoints = []
    markers = compression(events, ans, steps)
    n = 0
    for i, e in enumerate(events):
        if e.get("message", {}).get("role") == "assistant":
            n += 1
        if e["type"] != "compaction":
            continue
        body, split = authored(e)
        summary = e["summary"]
        after = events[i + 1 :]
        req = next(
            (v["data"] for v in after if v.get("customType") == "abra.request"), None
        )
        ctx = next(
            (v["data"] for v in after if v.get("customType") == "abra.context"), None
        )
        keep = next(
            j for j, q in enumerate(events) if q.get("id") == e["firstKeptEntryId"]
        )
        retained = sum(
            v.get("message", {}).get("role") == "assistant" for v in events[keep:i]
        )
        source = markers.pop(0) if req else {}
        need(not req or (source["at"] == n and source["first"] == n + 1 - retained))
        head = next(
            (
                j
                for j in range(i - 1, -1, -1)
                if events[j]["type"] in ("message", "compaction")
            ),
            0,
        )
        seg = events[head + 1 : i]
        statuses = [
            h["data"].get("status")
            for h in seg
            if h.get("customType") == "abra.http.headers"
        ]
        checkpoint = {
            **source,
            "at": n,
            "first": n + 1 - retained,
            "next": bool(req),
            "complete_context": bool(req and present(summary, ctx["messages"])),
            "before_tokens": e["tokensBefore"],
            "output": e["usage"]["output"],
            "headers": len(statuses),
            "http200": bool(statuses) and all(v == 200 for v in statuses),
            "stream_record": any(h.get("customType") == "abra.response" for h in seg),
            "split": split,
            "size": len(summary),
            "body": len(body),
            "body_cue": commit_flag(body),
            "cue": commit_flag(summary),
            "body_git": bool(GIT.search(body)),
            "read_files": len(e["details"]["readFiles"]),
            "modified": len(e["details"]["modifiedFiles"]),
            "_body": body,
            "_files": set(e["details"]["readFiles"] + e["details"]["modifiedFiles"]),
        }
        checkpoint["first_time"] = len(checkpoints) == 0
        checkpoints.append(checkpoint)
    need(not markers and len(checkpoints) == r["compact"])
    result = {"archive": r["archive"], "cuts": checkpoints, "end": end}
    if r["unit"] == "deepswe":
        result["tool_hashes"] = declarations(events)
        result.update(recoveries(ans, steps, checkpoints))
        stage = steps_profile(steps)
        marks = stage["marks"]
        result["marks"] = {
            key: marks.get(key, [])
            for key in (
                "write",
                "impl",
                "test_edit",
                "test",
                "red",
                "local_green",
                "commit",
                "write_error",
            )
        }
        calls = Counter(t for t, *_ in steps)
        reads = Counter(t for t, name, *_ in steps if name == "read")
        usage = [a.get("usage") or {} for a in ans]
        result["turns"] = [
            [v.get("output") or 0, calls[i], reads[i]] for i, v in enumerate(usage, 1)
        ]
        result["parallel"] = sum(v > 1 for v in calls.values())
        # Distinguish a transition to explicit hand-in from discussion of it.
        result["mentions"] = [
            t
            for t, a in enumerate(ans, 1)
            if commit_flag(thoughts(a) + " " + visible(a))
        ]
        result["mentions_git"] = [
            t
            for t, a in enumerate(ans, 1)
            if GIT.search(thoughts(a) + " " + visible(a))
        ]
        result["git"] = [
            t for t, _, args, *_ in steps if GIT.search(str(args.get("command", "")))
        ]
    for cut in checkpoints:
        del cut["_body"], cut["_files"]
    return result


def arm_rows(lane):
    from evidence import (
        HERE,
        HOST_ROOT,
        analysis_host,
        by_lane,
        campaign,
        decisions,
        ledger,
        read,
        sample_key,
    )

    if lane not in VARIANTS:
        records = by_lane((lane,))[lane]
        return {
            k: {**r, "compact": r["compactions"]}
            for k, r in records.items()
            if r["unit"] == "deepswe" or r["compactions"]
        }
    z = HERE.parent / "task-22-genv1-compact"
    batch = z / ("t22-" + lane) / ("t22-" + lane + "-main")
    cfg = read(batch / "config.json")
    need(analysis_host.sessions(cfg) == HOST_ROOT)
    need(cfg["thinking_level"] == (lane if lane in ("high", "medium") else "max"))
    need(
        cfg.get("compact_threshold", 303616)
        == {"200k": 200000, "380k": 380000}.get(lane, 303616)
    )
    original = ledger.manifest(batch, campaign.BASE, archived=True)
    final = decisions.effective(batch, original)
    payload = read(z / "derived" / lane / "samples.json")
    need(len(final) == len(original) == len(payload) == 113)
    result = {}
    for (s, v), r in zip(final.items(), payload, strict=True):
        need(
            v["score"] == v["recorded_score"] == r["score"]
            and v["identity"] == r["identity"]
        )
        need(r["key"] == sample_key(s) and v["archive_sha256"] == r["archive"])
        need(
            v["result"]["label"] == r["label"]
            and v["archive_verified"]
            and v["replay_verified"]
        )
        need(s.dataset == r["unit"] == "deepswe" and s.index == 1)
        result[r["key"]] = r
    return result


def evaluate(lanes):
    from evidence import CACHE, HOST_ROOT, now, save
    from remote import process

    fields = (
        "unit",
        "identity",
        "archive",
        "turns",
        "model",
        "answer_hash",
        "calls",
        "sources",
        "compact",
    )
    for lane in lanes:
        need(lane in ARMS)
        rows = arm_rows(lane)
        groups = sorted(rows, key=lambda k: rows[k]["unit"] != "deepswe")
        out = {}
        for offset in range(0, len(groups), 24):
            batch = groups[offset : offset + 24]
            data = [{a: rows[k][a] for a in fields} for k in batch]
            result = process(
                "compact", json.dumps([HOST_ROOT, data]).encode(), tokenize=False
            )
            for key, rec in zip(batch, result, strict=True):
                r = rows[key]
                need(r["archive"] == rec["archive"])
                if "turns" in rec:
                    need(sum(t[0] for t in rec["turns"]) == r["output"])
                    need(sum(t[1] for t in rec["turns"]) == r["calls"])
                out[key] = rec
        save(CACHE / "probes" / ("compact_" + lane + ".json"), out)
        print(
            now(),
            lane,
            len(rows),
            "cases",
            sum(len(r["cuts"]) for r in out.values()),
            "cuts",
            flush=True,
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", choices=["teacher", *ARMS], nargs="+")
    args = parser.parse_args()
    if "teacher" in args.sources:
        teachers()
    evaluate([v for v in args.sources if v != "teacher"])
