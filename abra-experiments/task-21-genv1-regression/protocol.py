"""Compare server counts with the pinned model encoding. No context or response text leaves the reader."""

import json
import re
from collections import Counter

from behavior import digest, need, tokenize, tokenizer, visible
from delivery import attach, image_cost
from traces import load, thoughts


def prompt_check(events, r):
    import encoding as e

    context = next(z["data"] for z in events if z.get("customType") == "abra.context")
    request = next(z["data"] for z in events if z.get("customType") == "abra.request")
    need(context["hash"] == request["context"] == r["request_context"])
    need(request["params"].get("reasoning_effort") == digest(b"max"))
    need(len(context["tools"]) == request["tools"] == r["request_tools"])
    need(not context.get("instructions"))
    msg = attach(context["messages"], context["tools"])
    p, media = e.encode_messages(
        msg,
        thinking_mode="thinking",
        reasoning_effort="max",
        return_multi_modal_data=True,
    )
    seq = e.tokenize_prompt(p, tokenizer())
    sizes = [image_cost(image) for image in media["images"]]
    n = len(seq) + sum(sizes) - len(sizes)
    need(len(sizes) == r["images"])
    return {
        "reference": n,
        "prompt_tokens": r["prompt_tokens"],
        "delta": r["prompt_tokens"] - n,
        "context": r["request_context"],
        "images": len(sizes),
        "image_tokens": sum(sizes),
    }


def schema_check(events, r):
    import encoding as e

    context = next(z["data"] for z in events if z.get("customType") == "abra.context")
    need(context["hash"] == r["request_context"])
    tools = context["tools"]

    def sort(x):
        return json.loads(json.dumps(x, sort_keys=True))

    def fn_sorted(t):
        return dict(
            t,
            function={**t["function"], "parameters": sort(t["function"]["parameters"])},
        )

    variants = {
        "original": tools,
        "sort_schemas": list(map(fn_sorted, tools)),
        "sort_all": sort(tools),
    }
    offsets = {}
    for name, v in variants.items():
        p = e.encode_messages(
            attach(context["messages"], v),
            thinking_mode="thinking",
            reasoning_effort="max",
        )
        offsets[name] = r["prompt_tokens"] - len(e.tokenize_prompt(p, tokenizer()))
    return {
        "sha": digest(
            json.dumps(tools, ensure_ascii=False, separators=(",", ":")).encode()
        ),
        "offsets": offsets,
    }


def stop_check(events, a, r):
    import encoding as e

    last = a[-1]
    t = thoughts(last)
    v = visible(last)
    wire = next(
        z["data"] for z in reversed(events) if z.get("customType") == "abra.response"
    )
    native = len(tokenizer().backend_tokenizer.encode(t, add_special_tokens=False).ids)
    slots = ["<" + e.dsml_token, "</" + e.dsml_token]
    toks = {k: t.count(x) for k, x in zip(("dsml_open", "dsml_close"), slots)}
    special = dict(
        call=t.count("<" + e.dsml_token + " calls>"),
        invoke=t.count("<" + e.dsml_token + " invoke"),
        param=t.count("<" + e.dsml_token + " parameter"),
        end=t.rstrip().endswith("</" + e.dsml_token + " calls>"),
        **toks,
    )
    need(wire.get("finish_reason") == r["finish"])
    only = bool(
        t
        and not v.strip()
        and not any(c.get("type") == "toolCall" for c in last.get("content", []))
    )
    # A counterfactual reconstruction, not the actual private token stream.
    accepts = None
    if only:
        try:
            e.parse_message_from_completion_text(
                t + e.thinking_end_token + e.eos_token, "thinking"
            )
        except (AssertionError, ValueError):
            accepts = False
        else:
            accepts = True
    return {
        "channel_match": (wire.get("reasoning") or {}).get("reasoning_content")
        == digest(t.encode()),
        "only": only,
        "wire_out": wire.get("completion_tokens"),
        "reported": r["last_out"],
        "max_tokens": r["last_limit"],
        "literal": len(tokenize(t)),
        "native": native,
        "extra": r["last_out"] - native if r["last_out"] else None,
        "visible": len(v),
        "tags": special,
        "would_parse": accepts,
        "archive": r["archive"],
    }


def marker_check(messages, specials):
    """Check assistant reasoning and plain replies only. Tool results only indicate a possible earlier source."""
    import unicodedata

    counts = Counter()
    history = []
    for msg in messages:
        if msg["role"] == "toolResult":
            history.append(msg)
            continue
        need(msg["role"] == "assistant")
        for name, text in (("thought", thoughts(msg)), ("reply", visible(msg))):
            if not text:
                continue
            if "<" in text or "[" in text:
                for i, tag in enumerate(specials):
                    n = text.count(tag)
                    if n:
                        counts["k3_" + name] += n
                        counts[f"spelling_{i}"] += n
                        if any(tag in visible(x) for x in history):
                            counts["same_prior_tool"] += n
                counts["foreign_end_" + name] += text.count("<|endoftext|>")
                counts["thought_like_" + name] += text.count("<thought>") + text.count(
                    "</thought>"
                )
    text = thoughts(
        next(x for x in reversed(messages) if x["role"] == "assistant")
    ).rstrip()
    if text.endswith("</｜DSML｜ calls>") and "<｜DSML｜ calls>" not in text:
        seq = unicodedata.normalize("NFKC", text)
        where = seq.find("</|DSML| parameter>")
        tail = seq[max(0, where - 512) : where] if where >= 0 else ""
        counts.update(
            dangling=1,
            full_triplet=int(
                bool(
                    re.search(
                        r"</\|DSML\| parameter>\s*</\|DSML\| invoke>\s*</\|DSML\| calls>$",
                        seq,
                    )
                )
            ),
            loose_open=int(
                bool(
                    re.search(
                        r"(?i)<\s*(?:\|?\s*DSML\s*\|?\s*)?(?:calls|invoke)\b", seq
                    )
                )
            ),
            tail_commit=int(
                bool(re.search(r"(?i)\bgit\s+(?:-\S+\s+\S+\s+)*commit\b", tail))
            ),
            has_think_end=int("</think>" in text),
        )
    return +counts


def text_cost(assistants, tok):
    """Channel by channel, with no control tokens, template or concatenation across turns."""
    out = Counter()
    for m in assistants:
        for name, text in (("thought", thoughts(m)), ("reply", visible(m))):
            tokens = tok._encode_text_piece(text, allow_special_tokens=False)
            need(tok.model.decode(tokens) == text)
            out[name + "_chars"] += len(text)
            out[name + "_bytes"] += len(text.encode())
            out[name + "_k3"] += len(tokens)
    return out


def channel_audit(events, records, assistants, r):
    """Scan both text channels on every turn, not just the final anomalous stop."""

    def status(text):
        start = "<｜DSML｜ calls>"
        end = "</｜DSML｜ calls>"
        return {
            "any_dsml": "｜DSML｜" in text,
            "balanced": start in text and text.count(start) == text.count(end),
            "suffix": text.rstrip().endswith(end) and start not in text,
            "unmatched": text.count(end) > text.count(start),
            "boundary": "</think>" in text,
        }

    hits = Counter()
    calls = 0
    for t, m in enumerate(assistants, 1):
        tool = any(c["type"] == "toolCall" for c in m.get("content", []))
        calls += tool
        for channel, s in (("thought", thoughts(m)), ("answer", visible(m))):
            if "｜DSML｜" not in s and "</think>" not in s:
                continue
            for kind, flag in status(s).items():
                if flag:
                    hits[f"{channel}_{kind}"] += 1
                    if t == len(assistants):
                        hits[f"terminal_{channel}_{kind}"] += 1
                    if tool:
                        hits[f"called_{channel}_{kind}"] += 1

    final = thoughts(assistants[-1])
    tail = {}
    if status(final)["suffix"]:
        wire = next(
            e["data"]
            for e in reversed(events)
            if e.get("customType") == "abra.response"
        )
        need(wire["reasoning"]["reasoning_content"] == digest(final.encode()))
        previous = [m for m in records[:-1] if m["role"] == "toolResult"]
        last_cut = sum(
            e.get("message", {}).get("role") == "assistant"
            for e in events[
                : max(
                    (j for j, e in enumerate(events) if e["type"] == "compaction"),
                    default=0,
                )
            ]
        )
        frag = (
            final[
                final.rfind("</｜DSML｜ parameter>") - 500 : final.rfind(
                    "</｜DSML｜ parameter>"
                )
            ]
            if final.rfind("</｜DSML｜ parameter>") >= 500
            else final.split("</｜DSML｜ parameter>")[0]
        )
        tail = {
            "stop": wire.get("finish_reason") == "stop",
            "earlier_tool_has_dsml": any("｜DSML｜" in visible(m) for m in previous),
            "previous_tool_error": bool(previous and previous[-1].get("isError")),
            "earlier_tool": bool(previous),
            "gap_after_cut": len(assistants) - last_cut if last_cut else None,
            "commit": bool(re.search(r"(?i)\bgit\s+(?:add|commit)\b", frag)),
            "last_thought_length": len(final),
            "open_variants": bool(
                re.search(
                    r"(?i)<\s*(?:[\|｜]?DSML[\|｜]?\s*)?(?:calls|invoke)(?:\b|>)", final
                )
            ),
        }
    return {
        "archive": r["archive"],
        "turns": len(assistants),
        "called": calls,
        "hits": hits,
        "tail": tail,
    }


def run(payload):
    root, mode, items, *extra = json.loads(payload)
    out = {}
    if mode == "k3":
        from pathlib import Path

        import reader

        tok = reader.tokenizer(Path(reader.__file__).parent)
    for r in items:
        events, ms, a = load(root, r)
        if mode == "prompts":
            result = prompt_check(events, r)
        elif mode == "schema":
            result = schema_check(events, r)
        elif mode == "markers":
            result = marker_check(ms, extra[0])
        elif mode == "channels":
            result = channel_audit(events, ms, a, r)
        elif mode == "k3":
            result = text_cost(a, tok)
        else:
            need(mode == "stops")
            result = stop_check(events, a, r)
        out[r["identity"]["session"]] = result
    return out


def main(mode, workers, smoke):
    from concurrent import futures

    from evidence import CACHE, HOST_ROOT, ORDER, by_lane, now, read, save
    from remote import process

    d = by_lane(("genv1", "kd", "genbio"))
    extras = []
    if mode in ("k3", "channels"):
        rows = [r for group in d.values() for r in group.values()]
        if smoke:
            rows = [next(r for r in rows if r["unit"] == u) for u in ORDER]
    elif mode == "markers":
        from pathlib import Path

        from evidence import REPO

        raw = (
            Path("/SPXvePFS/model/Kimi-K3.1-Pro") / "tokenizer_config.json"
        ).read_bytes()
        need(
            digest(raw)
            == read(REPO / "general-rollout/training/tokenizer.json")["assets"][
                "tokenizer_config.json"
            ]
        )
        names = [v["content"] for v in json.loads(raw)["added_tokens_decoder"].values()]
        need(len(names) == len(set(names)) == 16)
        need(all(x.startswith(("<", "[")) for x in names))
        extras.append(names)
        rows = [r for group in d.values() for r in group.values()]
        if smoke:
            rows = [next(r for r in rows if r["unit"] == u) for u in ORDER]
    elif mode == "schema":
        rows = [r for r in d["kd"].values() if r["request_tools"]]
        if smoke:
            rows = [next(r for r in rows if r["unit"] == u) for u in ORDER[:4]]
    elif mode == "prompts":
        # The same context is rendered once. Compare counts across all lanes in the final aggregate.
        rows = list(d["kd"].values())
        if smoke:
            rows = [next(r for r in rows if r["unit"] == unit) for unit in ORDER]
    else:
        rows = [
            r
            for x in d.values()
            for r in x.values()
            if r["term"] == "stop"
            and (not r["ready"] or r["conflict"] or r["label"] == "empty_patch")
        ]
    dest = CACHE / "probes" / (mode + ".json")
    prev = read(dest) if dest.exists() and not smoke else {}
    rows = [r for r in rows if r["identity"]["session"] not in prev]

    def batch(block):
        return process(
            "protocol",
            json.dumps([HOST_ROOT, mode, block, *extras]).encode(),
            tokenize=mode not in ("markers", "k3", "channels"),
            k3=mode == "k3",
        )

    with futures.ThreadPoolExecutor(workers) as pool:
        result = pool.map(batch, [rows[i : i + 120] for i in range(0, len(rows), 120)])
        for data in result:
            prev.update(data)
            if not smoke:
                save(dest, prev)
            print(
                now(),
                mode,
                len(prev),
                Counter(
                    x.get("delta", x.get("extra")) for x in data.values()
                ).most_common(4),
                flush=True,
            )
    if smoke and mode == "prompts":
        for r in rows:
            print(r["unit"], prev[r["identity"]["session"]]["delta"])
    if smoke and mode == "schema":
        for r in rows:
            print(r["unit"], prev[r["identity"]["session"]]["offsets"])


if __name__ == "__main__":
    import argparse
    import os

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--mode",
        choices=["prompts", "stops", "schema", "markers", "k3", "channels"],
        default="prompts",
    )
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    main(a.mode, a.workers, a.smoke)
