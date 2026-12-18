"""Run on the analysis host. Verify one stationary Pi file per sample, emit no user or model text."""

import json
import re
from collections import Counter
from pathlib import Path

from behavior import (
    action_features,
    digest,
    lexical,
    need,
    repeat,
    surface,
    tokenize,
    visible,
)


def load(root, r):
    ident = r["identity"]
    need(ident["layout"] == "session" and ident["execution"] is None)
    sid = ident["session"]
    need(
        re.fullmatch(r"ses_[a-zA-Z0-9_-]+", sid)
        and re.fullmatch(r"run_[a-zA-Z0-9_-]+", ident["task"])
    )
    (file,) = r["sources"]
    need(Path(file).name == file and file.endswith(".jsonl"))
    path = Path(root) / sid / "state" / file
    need(path.resolve() == path)
    data = path.read_bytes()
    need(digest(data) == r["sources"][file])
    events = [json.loads(line) for line in data.splitlines() if line.strip()]
    need(events[0]["type"] == "session" and not events[0].get("parentSession"))
    starts = [
        e["data"]["id"] for e in events if e.get("customType") == "runner_request_start"
    ]
    need(starts == [ident["task"]])
    ms = [
        e["message"]
        for e in events
        if e.get("message", {}).get("role") in ("assistant", "toolResult")
    ]
    assistants = [m for m in ms if m["role"] == "assistant"]
    need(
        len(assistants) == r["turns"]
        and all(m.get("model") == r["model"] for m in assistants)
    )
    need(digest(visible(assistants[-1]).encode()) == r["answer_hash"])
    return events, ms, assistants


def thoughts(m):
    return "".join(
        b.get("thinking", "")
        for b in m.get("content") or []
        if b.get("type") == "thinking"
    )


def paired(ms):
    pending = {}
    calls = []
    turn = 0
    for m in ms:
        if m["role"] == "assistant":
            turn += 1
            for c in m.get("content") or []:
                if c.get("type") != "toolCall":
                    continue
                cid = c["id"]
                need(cid not in pending)
                pending[cid] = len(calls)
                calls.append([turn, c["name"], c["arguments"], "", None])
        elif m["role"] == "toolResult":
            a = calls[pending.pop(m["toolCallId"])]
            need(a[1] == m["toolName"])
            a[3:] = [visible(m), bool(m.get("isError"))]
    return calls


def boxed(text):
    boxes = []
    for m in re.finditer(r"\\boxed\s*\{", text):
        level = 1
        for i in range(m.end(), min(len(text), m.end() + 2048)):
            if text[i] not in "{}" or text[i - 1] == "\\":
                continue
            level += 1 if text[i] == "{" else -1
            if level == 0:
                boxes.append((m.start(), text[m.start() : i + 1]))
                break
    return boxes


def outcomes(r, records, ans):
    t = "\n".join(thoughts(m) for m in ans)
    final = visible(ans[-1])
    unit = r["unit"]
    out = {}
    if unit in ("arxivmath", "apex", "hle_diamond", "mmmu_pro", "aa_lcr", "aa"):
        positions = boxed(t)
        out["boxes"] = len(positions)
        out["n_box_values"] = len({b for p, b in positions})
        out["last_box_at"] = positions[-1][0] if positions else None
        out["visible_boxes"] = len(boxed(final))
        out["answer_marker"] = bool(
            re.search(r"(?i)\b(?:answer|confidence|exact answer)\s*[:=]", final)
        )
        out["certainty_marker"] = bool(re.search(r"(?i)\bconfidence\s*:", final))
        out["option_marker"] = bool(
            re.search(r"(?i)\b(?:answer|option|choice)\b.{0,25}\b[A-L]\b", final)
        )
    if unit == "office":
        marks = re.findall(r"(?is)<FINAL_ANSWER>\s*(.*?)\s*</FINAL_ANSWER>", final)
        out["xml"] = len(marks)
        out["multi_line"] = "\n" in (marks[-1] if marks else final).strip()
        out["too_long"] = len((marks[-1] if marks else final).strip()) > 250
    if unit == "browsecomp":
        out["exact_field"] = bool(re.search(r"(?i)exact answer\s*:", final))
        out["confidence_field"] = bool(re.search(r"(?i)confidence\s*:", final))
    return out


def one(root, r):
    events, ms, ans = load(root, r)
    parts = [thoughts(m) for m in ans]
    texts = [visible(m) for m in ans]
    ids = [tokenize(t) for t in parts]
    v = [tokenize(f) for f in texts]
    acts = paired(ms)
    need(len(acts) == r["calls"] and sum(c[-1] is None for c in acts) == r["unpaired"])
    steps, seq = action_features(acts)
    act_turns = Counter(c[0] for c in acts)
    total = [a for g in ids for a in g]
    body = lexical("\n".join(parts), total)
    vt = [j for vs in v for j in vs]
    result = {
        "key": r["key"],
        "archive": r["archive"],
        "thought": body,
        "final": surface(texts[-1]),
        "final_chars": len(texts[-1]),
        "final_tokens": len(v[-1]),
        "final_repeat": repeat(v[-1]),
        "first_tokens": len(ids[0]),
        "visible_tokens": len(vt),
        "max_think": max(map(len, ids)),
        "empty_think": sum(not g for g in ids),
        "redacted": sum(
            bool(c.get("redacted")) for m in ans for c in m.get("content") or []
        ),
        "preamble": sum(bool(texts[i - 1].strip()) for i in act_turns),
        "n_act_turns": len(act_turns),
        "max_parallel": max(act_turns.values(), default=0),
        "outcome": outcomes(r, acts, ans),
        "actions": steps,
    }
    if acts or len(ans) > 1:
        result["seq"] = seq
        result["turn_sizes"] = [
            [len(i), len(j), (m.get("usage") or {}).get("output")]
            for i, j, m in zip(ids, v, ans)
        ]
        n = 0
        comp = []
        for row in events:
            if row.get("message", {}).get("role") == "assistant":
                n += 1
            if row.get("type") == "compaction":
                comp.append(n)
        result["compact_at"] = comp
    return result


def run(payload):
    root, rows = json.loads(payload)
    out = []
    need(root.startswith("/mnt/agenticfs/eval-pre/") and root.endswith("/sessions"))
    for r in rows:
        try:
            out.append(one(root, r))
        except Exception as exc:  # noqa: BLE001  # Redact raw input and report only failure metadata.
            import traceback

            out.append(
                {
                    "key": r["key"],
                    "error": type(exc).__name__,
                    "line": traceback.extract_tb(exc.__traceback__)[-2:][0].lineno,
                }
            )
    return out


def scan(lanes, units, workers, take):
    from concurrent import futures

    from evidence import CACHE, HOST_ROOT, by_lane, now, read, save
    from remote import process

    data = by_lane(lanes)
    chunks = []
    for u in units:
        for l in lanes:
            dest = CACHE / "traces" / l / (u + ".json")
            existing = read(dest) if dest.is_file() else {}
            rows = [
                r for k, r in data[l].items() if r["unit"] == u and k not in existing
            ]
            if take:
                rows = rows[:take]
            for r in existing.values():
                need(r["archive"] == data[l][r["key"]]["archive"])
            if not rows:
                continue
            n = (
                50
                if u in ("deepswe", "arxivmath", "hle_diamond", "browsecomp")
                else 100
            )
            chunks.extend((l, u, dest, rows[i : i + n]) for i in range(0, len(rows), n))

    def runchunk(item):
        _l, _u, _dest, rows = item
        payload = json.dumps([HOST_ROOT, rows], separators=(",", ":")).encode()
        return process("traces", payload)

    counts = Counter()
    with futures.ThreadPoolExecutor(workers) as pool:
        tasks = {pool.submit(runchunk, c): c for c in chunks}
        for f in futures.as_completed(tasks):
            l, u, dest, rows = tasks[f]
            try:
                results = f.result()
            except Exception as exc:  # noqa: BLE001  # Redact raw input and report only failure metadata.
                print(
                    "batch",
                    l,
                    u,
                    type(exc).__name__,
                    str(exc)[:160] if isinstance(exc, RuntimeError) else "",
                    flush=True,
                )
                counts["batch"] += len(rows)
                continue
            existing = read(dest) if dest.exists() else {}
            failures = Counter()
            for r, a in zip(rows, results, strict=True):
                need(r["key"] == a["key"])
                if "error" in a:
                    failures[a["error"], a["line"]] += 1
                else:
                    existing[r["key"]] = a
            save(dest, existing)
            print(now(), u, l, len(existing), "missing", dict(failures), flush=True)
            counts.update(failures)
    if counts:
        raise SystemExit("missing sources")


if __name__ == "__main__":
    import argparse
    import os

    from evidence import LANES, ORDER

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lanes", nargs="+", default=LANES[:3], choices=LANES)
    p.add_argument("--units", nargs="+", default=ORDER, choices=ORDER)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--take", type=int)
    args = p.parse_args()
    scan(args.lanes, args.units, args.workers, args.take)
