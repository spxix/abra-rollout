"""Post-selection Compact repair. Never used to change whole-trajectory eligibility."""

from collections import Counter
from itertools import groupby

if __package__:
    from .reader import check, digest, fingerprint, encode, project
else:  # analysis host bundle
    from reader import check, digest, fingerprint, encode, project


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


def validate_pairing(messages, tools):
    names = {t["function"]["name"] for t in tools if t["type"] == "function"}
    check(len(names) == len(tools))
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


def split(rows, original, tools, trace):
    """Map every request to its retained history before adding its own target."""
    if trace.get("error_turns"):
        raise ValueError("corrupted_error_turn")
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
    for n, (ms, lo, start, end) in enumerate(parts):
        meta = dict(
            id=fingerprint([ms, tools]),
            original_id=ref["projection_sha256"],
            segment=n,
            retained_from=lo,
            target_start=start,
            target_end=end,
        )
        proof = before
        if len(parts) > 1:
            proof = measure(tok, ms, tools)
            check(proof["targets"] == base["targets"][lo:end])
            meta["original_position"] = before["spans"][start][0]
            meta["position"] = proof["spans"][start - lo][0]
        check(len(proof["spans"]) == end - lo)
        output.append([meta, ms, proof])
    return [stats, tools, output]


def read_segment(tok, messages, tools, index):
    """Zero-based half-open assistant ordinals. The retained prefix is input only."""
    check(fingerprint([messages, tools]) == index["id"])
    validate_pairing(messages, tools)
    proof = measure(tok, messages, tools)
    lo, start, end = (index[k] for k in ("retained_from", "target_start", "target_end"))
    check(0 <= lo <= start < end and len(proof["spans"]) == end - lo)
    proof["supervision"] = proof["spans"][start - lo :]
    return proof
