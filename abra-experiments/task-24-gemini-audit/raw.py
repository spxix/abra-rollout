"""Analysis host worker. Return only positional diagnostics, counts and digests."""

import json
from collections import Counter


def repeated(seq, n=32):
    from array import array

    raw = array("I", seq).tobytes()
    seen = set()
    total = run = longest = 0
    for i in range(len(seq) - n + 1):
        key = raw[4 * i : 4 * (i + n)]
        if key in seen:
            total += 1
            run += 1
            longest = max(longest, run)
        else:
            seen.add(key)
            run = 0
    return [total, longest]


def contains(x, summary):
    if isinstance(x, list):
        return any(contains(a, summary) for a in x)
    if isinstance(x, dict):
        return contains(list(x.values()), summary)
    return isinstance(x, str) and summary in x


def images(ms):
    return [
        b["image_url"]["url"]
        for m in ms
        if isinstance(m["content"], list)
        for b in m["content"]
        if b.get("type") == "image_url"
    ]


def inspect(row):
    import reader
    from behavior import digest, need
    from delivery import rendered

    events, journal = reader.source_rows(row["source"])
    ms, tools, trace = reader.project(events)
    need(reader.fingerprint([ms, tools]) == row["id"])
    seq, spans, _charges, fail, outside = rendered(ms, tools)
    need(not fail and not outside)
    k = Counter()
    turns = []
    cuts = []
    history = []
    original = None
    pending = None
    idx = {e.get("id"): i for i, e in enumerate(events)}
    removed = 0
    image_history = []
    error = []
    details = []
    for i, e in enumerate(events):
        tag = e.get("customType")
        data = e.get("data") or {}
        msg = e.get("message", {})
        if e["type"] == "compaction":
            at = idx[e["firstKeptEntryId"]]
            removed = sum(
                x.get("message", {}).get("role") == "assistant" for x in events[:at]
            )
            need(at < i)
            summary = e["summary"]
            cuts.append(
                {
                    "at": len(turns),
                    "removed": removed,
                    "chars": len(summary),
                    "present": contains(ms, summary),
                }
            )
        if tag == "abra.context":
            ctx = data
            if original is None:
                original = ctx["messages"]
            need(ctx["tools"] == tools)
        if tag == "abra.request":
            need(
                not pending
                and ctx["hash"] == data["context"]
                and len(tools) == data["tools"]
            )
            need(data["params"]["model"] == digest(b"google/gemini-4-carbon"))
            k["high"] += data["params"].get("reasoning") == reader.fingerprint(
                {"effort": "high"}
            )
            replay = data["replay"]
            k["replays"] += len(replay)
            k["count_gap"] += len(replay) != len(history) - removed
            diff = 0
            for m, h, d in zip(replay, history[removed:], details[removed:]):
                diff += m.get("reasoning", digest(b"")) != h
                k["detail_replay"] += "reasoning_details" in m
                k["detail_diff"] += m.get("reasoning_details") != d
            k["text_diff"] += diff
            k["diff_turns"] += diff > 0
            if cuts:
                same = any(
                    summary in (b["text"] if isinstance(b, dict) else b)
                    for m in ctx["messages"]
                    for b in (
                        m["content"]
                        if isinstance(m["content"], list)
                        else [m["content"]]
                    )
                    if isinstance(b, str) or b.get("type") == "text"
                )
                k["summary_requests"] += same
                k["original_user_replaced"] += original[-1] not in ctx["messages"]
            else:
                need(ctx["messages"][: len(original)] == original)
                extra = ctx["messages"][len(original) :]
                k["image_requests"] += bool(extra)
                k["extra_gap"] += images(extra) != image_history or any(
                    not images([m]) for m in extra
                )
            pending = data
        if tag == "abra.response" and pending:
            reply = data
        if tag == "abra.http.start":
            k["http_retry"] += data["attempt"] > 1
        if msg.get("role") == "toolResult":
            error.append(int(bool(msg.get("isError"))))
            for b in msg["content"]:
                if isinstance(b, dict) and b["type"] == "image":
                    image_history.append(
                        "data:" + b["mimeType"] + ";base64," + b["data"]
                    )
        if msg.get("role") != "assistant":
            continue
        blocks = msg["content"]
        order = [{"thinking": 0, "text": 1, "toolCall": 2}[b["type"]] for b in blocks]
        k["order_changed"] += order != sorted(order)
        k["signed"] += any(b.get("thinkingSignature") for b in blocks)
        thought = "".join(b.get("thinking") or "" for b in blocks)
        h = digest(thought.encode())
        hashes = reply["reasoning"]
        k["wire_exact"] += h == hashes.get("reasoning")
        k["no_wire"] += "reasoning" not in hashes
        k["structured"] += "reasoning_details" in hashes
        history.append(h)
        details.append(hashes.get("reasoning_details"))
        lo, mid, hi = spans[len(turns)]
        turns.append(
            [
                lo,
                mid,
                hi,
                reply.get("prompt_tokens"),
                reply.get("completion_tokens"),
                pending.get("output_limit"),
                int(bool(cuts)),
                int(bool(image_history)),
                diff,
                *repeated(seq[lo:mid]),
            ]
        )
        pending = None
    need(len(history) == len(spans) == trace["requests"] == trace["responses"])
    need(len(cuts) == row["source"]["compactions"] and len(error) == trace["calls"])
    need(not any(trace[key] for key in ("redacted", "thinking_mismatch", "unpaired")))
    return {
        "id": row["id"],
        "k": k,
        "turns": turns,
        "cuts": cuts,
        "error": error,
        "ids": reader.fingerprint(seq),
        "targets": reader.fingerprint([v for a, b, c in spans for v in seq[a:c]]),
        "events": len(events),
        "journal": len(journal),
    }


def missing(rows):
    import reader

    (r,) = rows
    events, _ = reader.source_rows(r["source"])
    ms, tools, _trace = reader.project(events)
    assert reader.fingerprint([ms, tools]) == r["id"]
    keep = []
    for e in events:
        d = e.get("data") or {}
        if e.get("customType") == "abra.response":
            reply = d
        m = e.get("message") or {}
        if m.get("role") == "assistant":
            stop = m["stopReason"]
            assert stop in (
                "error",
                "aborted",
                "toolUse",
                "stop",
                "tool_use",
                "end_turn",
            )
            keep.append(
                {
                    "stop": stop,
                    "wire": reply.get("finish_reason"),
                    "wire_in": reply.get("prompt_tokens"),
                    "wire_out": reply.get("completion_tokens"),
                    "assistant_in": m["usage"]["input"],
                    "assistant_out": m["usage"]["output"],
                    "calls": sum(b["type"] == "toolCall" for b in m["content"]),
                    "thought": sum(len(b.get("thinking") or "") for b in m["content"]),
                    "body": sum(len(b.get("text") or "") for b in m["content"]),
                }
            )
    return keep


def run(payload):
    from concurrent.futures import ThreadPoolExecutor

    rows = json.loads(payload)
    if isinstance(rows, dict):
        return missing(rows["missing"])
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(inspect, rows))
