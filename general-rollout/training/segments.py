"""Post-selection Compact repair. Never used to change whole-trajectory eligibility."""

from collections import Counter
from itertools import groupby
import json

if __package__:
    from .reader import check, digest, fingerprint, encode, project, lite_requests
else:  # analysis host bundle
    from reader import check, digest, fingerprint, encode, project, lite_requests


def blocks(m):
    c = m["content"]
    return c if isinstance(c, list) else [{"type": "text", "text": c}]


def pictures(m):
    return [p["image_url"]["url"] for p in blocks(m) if p["type"] == "image_url"]


def visible(history, context):
    """The wire represents tool images as extra user blocks, K3 keeps them on tools."""
    it = iter(context)
    for role, messages in groupby(history, key=lambda m: m["role"]):
        if role in ("user", "system"):
            for m in messages:
                actual = next(it)
                check(actual["role"] == role and blocks(m) == blocks(actual))
        elif role == "tool":
            # A single user image block can carry several parallel call results.
            images = [url for m in messages for url in pictures(m)]
            got = []
            while len(got) < len(images):
                actual = next(it)
                check(actual["role"] == "user" and pictures(actual))
                got.extend(pictures(actual))
            check(got == images)
    check(next(it, None) is None)


def validate_pairing(messages, tools, additional=()):
    names = {t["function"]["name"] for t in tools if t["type"] == "function"}
    check(len(names) == len(tools))
    # The whole conversation can span tool changes. Each individual segment
    # is also checked against its own declaration.
    for offered in additional:
        names.update(t["function"]["name"] for t in offered)
    pending = {}
    user = False
    for m in messages:
        role = m["role"]
        if role == "tool":
            check(pending.pop(m["tool_call_id"]) == m["name"])
            continue
        check(not pending)
        if role == "assistant":
            check(user and isinstance(m["reasoning_content"], str))
            for c in m.get("tool_calls", []):
                f = c["function"]
                check(c["type"] == "function" and f["name"] in names)
                check(c["id"] not in pending and isinstance(f["arguments"], dict))
                pending[c["id"]] = f["name"]
        elif role == "user":
            user = True
        else:
            check(role == "system" and not user)
    check(not pending and messages[-1]["role"] in ("assistant", "tool"))


def lite_split(rows, original, tools, trace):
    """Cut when the next provider prefix diverges. Only new answers are targets."""
    targets = [i for i, m in enumerate(original) if m["role"] == "assistant"]
    check(len(targets) == trace["requests"] == trace["turns"])
    requests = (v for kind, v in lite_requests(rows) if kind == "answer")
    # Pi sends tool text (or an image placeholder) plus a grouped user attachment.
    # K3 keeps both the caption and images on the original tool call.
    images = {}
    empty_results = set()
    turn = 0
    for m in original:
        if m["role"] == "assistant":
            turn += 1
        elif m["role"] == "tool" and m["content"] == "":
            empty_results.add((turn, m["tool_call_id"]))
        elif m["role"] == "tool" and pictures(m):
            text = "\n".join(b["text"] for b in blocks(m) if b["type"] == "text")
            images[turn, m["tool_call_id"]] = (
                text or "(see attached image)",
                m["content"],
            )
    parts = []
    stats = Counter(compactions=trace["compactions"])
    history = []
    current = tools
    lo = start = 0

    def finish(end):
        # A follow-up belongs to the request after the boundary.
        segment = history[:-1] if history[-1]["role"] == "user" else history
        validate_pairing(segment, current)
        parts.append(
            (segment, lo, start, end, *([current] if current != tools else []))
        )

    for n, (idx, request) in enumerate(zip(targets, requests, strict=True)):
        visible = []
        names = {}
        attached = []
        retained_from = n - sum(m["role"] == "assistant" for m in request["messages"])
        turn = retained_from
        for msg in request["messages"]:
            m = dict(msg)
            if attached and m["role"] != "tool":
                label = {"type": "text", "text": "Attached image(s) from tool result:"}
                check(m == {"role": "user", "content": [label, *attached]})
                attached.clear()
                continue
            if m["role"] == "assistant":
                turn += 1
                m["content"] = m["content"] or ""
                fields = ("reasoning_content", "reasoning", "reasoning_text")
                thought = next((m[k] for k in fields if m.get(k)), "")
                # Pi can replay signed details without the text mirror.
                # Decode the wire itself so genuinely changed text still splits.
                if m.get("reasoning_details"):
                    blocks_sent = m["reasoning_details"]
                    check(isinstance(blocks_sent, list))
                    text = "".join(
                        b["text"] for b in blocks_sent if b["type"] == "reasoning.text"
                    )
                    if text:
                        check(all(m[k] in ("", text) for k in fields if k in m))
                        thought = text
                m["reasoning_content"] = thought
                for k in ("reasoning", "reasoning_text", "reasoning_details"):
                    m.pop(k, None)
                if "tool_calls" in m:
                    calls = []
                    for call in m["tool_calls"]:
                        f = call["function"]
                        names[call["id"]] = f["name"]
                        calls.append(
                            dict(
                                id=call["id"],
                                type=call["type"],
                                function=dict(f, arguments=json.loads(f["arguments"])),
                            )
                        )
                    m["tool_calls"] = calls
            elif m["role"] == "tool":
                m.setdefault("name", names[m["tool_call_id"]])
                key = turn, m["tool_call_id"]
                if key in images and m["content"] == images[key][0]:
                    m["content"] = images[key][1]
                    attached.extend(b for b in blocks(m) if b["type"] == "image_url")
                elif m["content"] == "(no tool output)" and key in empty_results:
                    # Pi serializes an empty text result using this placeholder.
                    m["content"] = ""
            elif (
                m["role"] == "user"
                and any(v["role"] == "assistant" for v in visible)
                and isinstance(m["content"], list)
                and all(b["type"] == "text" for b in m["content"])
            ):
                m["content"] = "".join(b["text"] for b in m["content"])
            visible.append(m)
        check(not attached)
        offered = request.get("tools", [])
        changed = visible != history
        if n and (changed or current != offered):
            if history[-1]["role"] == "user":
                check(visible[-1] == history[-1])
            finish(n)
            start = n
            lo = retained_from
            check(lo >= 0)
            stats.update(splits=1, replayed=n - lo, removed=lo)
        current = offered
        stop = targets[n + 1] if n + 1 < len(targets) else len(original)
        history = (visible if changed else history) + original[idx:stop]
    finish(len(targets))
    stats["requests"] = len(targets)
    return parts, stats


def split(rows, original, tools, trace):
    """Map every request to its retained history before adding its own target."""
    if trace.get("error_turns"):
        raise ValueError("corrupted_error_turn")
    if trace.get("lite"):
        return lite_split(rows, original, tools, trace)
    first = next(x["data"] for x in rows if x.get("customType") == "abra.context")
    initial = first["messages"]
    check(original[: len(initial)] == initial)
    index = {x["id"]: i for i, x in enumerate(rows) if x.get("id")}
    history = list(initial)
    positions, replies, parts = [], [], []
    cursor = len(initial)
    start = removed = 0
    cut = pending = response = None
    stats = Counter()

    def finish():
        check(len(replies) > start >= removed)
        validate_pairing(history, tools)
        parts.append((history, removed, start, len(replies)))

    for i, e in enumerate(rows):
        tag = e.get("customType")
        data = e.get("data") or {}
        if tag == "abra.context":
            ctx = data
            check(ctx["tools"] == tools)
        if e["type"] == "compaction":
            check(pending is None and index[e["firstKeptEntryId"]] < i)
            cut = e
            stats["compactions"] += 1
        if tag == "abra.request":
            check(
                pending is None
                and ctx["hash"] == data["context"]
                and len(tools) == data["tools"]
            )
            pending = data
            if cut:
                at = index[cut["firstKeptEntryId"]]
                offset = sum(j < at for j in positions)
                keep = original[len(initial) + offset : cursor]
                check(not keep or keep[0]["role"] != "tool")
                if len(replies) > start:
                    finish()
                start = len(replies)
                removed = start - sum(m["role"] == "assistant" for m in keep)
                wire = ctx["messages"]
                # The first user message after the system prefix must contain the real summary.
                u = next(j for j, m in enumerate(wire) if m["role"] == "user")
                check(wire[:u] == [m for m in initial if m["role"] == "system"])
                summary = cut["summary"]
                check(
                    summary
                    and any(summary in p.get("text", "") for p in blocks(wire[u]))
                )
                check(
                    not any(
                        summary in p.get("text", "")
                        for m in original[:cursor]
                        for p in blocks(m)
                    )
                )
                history = wire[: u + 1] + keep
                stats.update(splits=1, removed=removed, replayed=start - removed)
                cut = None
            visible(history, ctx["messages"])
            expected_replies = replies[removed:]
            if len(data["replay"]) != len(expected_replies):
                raise ValueError("replay_turn_count_mismatch")
            for replay, (thought, details) in zip(
                data["replay"], expected_replies, strict=True
            ):
                hashes = {
                    v
                    for k, v in replay.items()
                    if k in ("reasoning", "reasoning_text", "reasoning_content")
                }
                check((hashes or {digest(b"")}) == {thought})
                check(replay.get("reasoning_details") == details)
            stats["requests"] += 1
            stats["replay_checks"] += len(data["replay"])
            stats["continuations"] += bool(parts)
        elif tag == "abra.response" and pending is not None:
            response = data
        role = (e.get("message") or {}).get("role")
        if role not in ("assistant", "toolResult", "user") or (
            role == "user" and not replies
        ):
            continue
        m = original[cursor]
        check(m["role"] == ("tool" if role == "toolResult" else role))
        if role == "assistant":
            check(pending is not None and response is not None)
            replies.append(
                (
                    digest(m["reasoning_content"].encode()),
                    response["reasoning"].get("reasoning_details"),
                )
            )
            stats["continuation_calls"] += len(m.get("tool_calls", [])) if parts else 0
            pending = response = None
        elif role == "user":
            stats["followups"] += 1
        positions.append(i)
        cursor += 1
        history.append(m)
    check(
        cursor == len(original) and len(replies) == trace["requests"] == trace["turns"]
    )
    check(pending is None and original[-1]["role"] == "assistant")
    stats["terminal_cuts"] = int(cut is not None)
    finish()
    return parts, stats


def measure(tok, messages, tools):
    ids, images, spans, counts = encode(tok, messages, tools, verify=True)
    return dict(
        token_sha256=digest(ids.tobytes()),
        spans=spans,
        k3=counts,
        images=list(map(digest, images)),
        targets=[digest(ids[a:b].tobytes()) for a, b in spans],
    )


def prepare(tok, rows, ref, legacy=None):
    messages, tools, trace = project(rows)
    check(not any(trace[k] for k in ("unpaired", "redacted", "thinking_mismatch")))
    pair = [messages, tools]
    check(fingerprint(pair) == ref["projection_sha256"])
    if legacy:
        old, definitions, _ = legacy.project(rows)
        check(fingerprint([old, definitions]) == ref["projection_sha256"])
    parts, stats = split(rows, messages, tools, trace)
    check(stats["compactions"] == ref["source"]["compactions"])
    before = {k: ref[k] for k in ("token_sha256", "spans", "k3")}
    if len(parts) > 1:
        base = measure(tok, *pair)
        check(all(base[k] == v for k, v in before.items()))
    output = []
    for n, (ms, lo, start, end,*override) in enumerate(parts):
        offered=override[0] if override else tools
        meta = dict(
            id=fingerprint([ms, offered]),
            **({"tools":offered} if override else {}),
            original_id=ref["projection_sha256"],
            segment=n,
            retained_from=lo,
            target_start=start,
            target_end=end,
        )
        proof = before
        if len(parts) > 1:
            proof = measure(tok, ms, offered)
            if trace.get("lite"):
                check(proof["targets"][start-lo:] == base["targets"][start:end])
            else:
                check(proof["targets"] == base["targets"][lo:end])
            meta["original_position"] = before["spans"][start][0]
            meta["position"] = proof["spans"][start - lo][0]
        check(len(proof["spans"]) == end - lo)
        output.append([meta, ms, proof])
    return [stats, tools, output]


def read_segment(tok, messages, tools, index):
    """Zero-based half-open assistant ordinals. The retained prefix is input only."""
    tools = index.get("tools", tools)
    check(fingerprint([messages, tools]) == index["id"])
    validate_pairing(messages, tools)
    proof = measure(tok, messages, tools)
    lo, start, end = (index[k] for k in ("retained_from", "target_start", "target_end"))
    check(0 <= lo <= start < end and len(proof["spans"]) == end - lo)
    proof["supervision"] = proof["spans"][start - lo :]
    return proof
