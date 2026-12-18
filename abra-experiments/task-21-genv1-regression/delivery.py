"""Re-encode the released Parquet in memory with the pinned 1214 reference and compare to sealed K3 spans."""

import ast
import base64
import io
import json
import math
import os
import sys
from collections import Counter
from functools import lru_cache
from types import SimpleNamespace

from behavior import (
    BASE,
    action_features,
    digest,
    lexical,
    need,
    surface,
    tokenizer,
    visible,
)

CAPS = (8192, 16384, 32768, 65536, 131072, 262144, 320000, 400000)


@lru_cache(None)
def vision():
    names = {
        "num_image_tokens",
        "llm_grid",
        "safe_resize",
        "solve_resize_ratio",
        "plan_image_grid",
    }
    tree = ast.parse((BASE / "image_processor.py").read_bytes())
    tree.body = [s for s in tree.body if getattr(s, "name", None) in names]
    need(len(tree.body) == len(names))
    env = {"math": math}
    exec(compile(tree, "image_processor.py", "exec"), env)  # noqa: S102  # Only five functions from the hash-pinned reference.
    args = SimpleNamespace(**json.loads((BASE / "config.json").read_bytes()))
    return lambda w, h: env["num_image_tokens"](*env["plan_image_grid"](w, h, args)[:2])


def image_cost(record):
    from PIL import Image

    value = record.get("url", "")
    need(value.startswith("data:image/") and ";base64," in value)
    with Image.open(
        io.BytesIO(base64.b64decode(value.split(",", 1)[1], validate=True))
    ) as im:
        size = im.size
    return vision()(*size)


def attach(msg, tools):
    result = msg[:]
    if tools:
        if result[0]["role"] == "system":
            result[0] = dict(result[0], tools=tools)
        else:
            result.insert(0, {"role": "system", "content": "", "tools": tools})
    return result


def rendered(messages, tools):
    import encoding as e

    p, media = e.encode_messages(
        attach(messages, tools),
        thinking_mode="thinking",
        reasoning_effort="max",
        drop_thinking=False,
        return_multi_modal_data=True,
    )
    seq = e.tokenize_prompt(p, tokenizer())
    images = media["images"]
    charges = list(map(image_cost, images))
    tok = tokenizer().backend_tokenizer
    a, b, c, d, i = [
        tok.token_to_id(name)
        for name in (
            e.ASSISTANT_SP_TOKEN,
            e.thinking_start_token,
            e.thinking_end_token,
            e.eos_token,
            e.IMAGE_PLACEHOLDER,
        )
    ]
    need(all(t is not None for t in (a, b, c, d, i)))
    need(len(charges) == seq.count(i))
    if charges:
        it = iter(charges)
        seq = [token for token in seq for _ in range(next(it) if token == i else 1)]
    starts = [j + 2 for j, x in enumerate(seq) if x == a and seq[j + 1] == b]
    ends = [j + 1 for j, x in enumerate(seq) if x == d]
    spans = [
        (lo, seq.index(c, lo, hi), hi) for lo, hi in zip(starts, ends, strict=True)
    ]
    need(seq.count(a) == len(spans) and spans[-1][-1] == len(seq))
    # Independently parse each rendered completion and check both channels and native argument types.
    raw = []
    open_at = None
    prev = None
    for start, stop in p.special_spans:
        token = p[start:stop]
        if token == e.thinking_start_token and prev == e.ASSISTANT_SP_TOKEN:
            need(open_at is None)
            open_at = stop
        if token == e.eos_token:
            need(open_at is not None)
            raw.append(p[open_at:stop])
            open_at = None
        prev = token
    assistant = [m for m in messages if m["role"] == "assistant"]
    need(len(raw) == len(spans) == len(assistant))
    failures = Counter()
    for m, text in zip(assistant, raw, strict=True):
        try:
            back = e.parse_message_from_completion_text(text, "thinking")
        except (AssertionError, ValueError, KeyError, IndexError, TypeError):
            failures["parser"] += 1
            continue
        if any(back[k] != m[k] for k in ("reasoning_content", "content")):
            failures["body"] += 1
        old = [
            (q["function"]["name"], q["function"]["arguments"])
            for q in m.get("tool_calls", [])
        ]
        new = [
            (q["function"]["name"], json.loads(q["function"]["arguments"]))
            for q in back["tool_calls"]
        ]
        if old != new:
            failures["arguments"] += 1
    # A literal token spelling is unsafe only if it falls outside a reference control span.
    special = {v.content for v in tok.get_added_tokens_decoder().values()}
    outside = Counter()
    if any(x in p for x in ("<think>", "｜", "</think>")):
        cursor = 0
        for start, stop in p.special_spans:
            text = p[cursor:start]
            if "｜" in text or "<think>" in text or "</think>" in text:
                for x in special:
                    if x in text:
                        outside[
                            "eos"
                            if x == e.eos_token
                            else "think"
                            if x in (e.thinking_start_token, e.thinking_end_token)
                            else "other"
                        ] += text.count(x)
            cursor = stop
    return seq, spans, charges, failures, outside


def inspected(row, *, calls_only=False):
    """Verify the stored row and pair tools. A call-only audit stops before tokenization."""
    messages, tools = json.loads(row["messages"]), json.loads(row["tools"])
    need(
        digest(
            json.dumps(
                [messages, tools], ensure_ascii=False, separators=(",", ":")
            ).encode()
        )
        == row["id"]
    )
    assistant = [m for m in messages if m["role"] == "assistant"]
    toolnames = {x["function"]["name"] for x in tools}
    need(messages[-1]["role"] == "assistant" and not messages[-1].get("tool_calls"))
    flat = []
    turns = parallel = empty = lead = 0
    pending = {}
    reorder = 0
    mixed = 0
    bytool = Counter()
    for m in messages:
        if m["role"] == "tool":
            key = m["tool_call_id"]
            if key != next(iter(pending)):
                reorder += 1
            slot = pending.pop(key)
            need(flat[slot][1] == m["name"])
            flat[slot][3] = visible(m)
            continue
        need(not pending)
        if m["role"] != "assistant":
            continue
        turns += 1
        calls = m.get("tool_calls", [])
        parallel += len(calls) > 1
        empty += not m["reasoning_content"].strip()
        lead += bool(calls and m["content"].strip())
        for q in calls:
            f = q["function"]
            need(
                q["id"] not in pending
                and f["name"] in toolnames
                and type(f["arguments"]) == dict
            )
            pending[q["id"]] = len(flat)
            flat.append([turns, f["name"], f["arguments"], "", False])
            if f["name"] in (
                "read",
                "edit",
                "bash",
                "write",
                "search",
                "webterminal",
                "stateful_python_code_exec",
            ):
                bytool[f["name"]] += 1
            else:
                bytool["other"] += 1
            mixed += any(type(v) != str for v in f["arguments"].values())
    need(not pending and len(assistant) == turns)
    if calls_only:
        return flat
    seq, spans, charges, fail, outside = rendered(messages, tools)
    thought = [t for lo, mid, hi in spans for t in seq[lo:mid]]
    actions, _ = action_features(flat)
    rr = "\n".join(m["reasoning_content"] for m in assistant)
    fin = assistant[-1]["content"]
    loss = sum(hi - lo for lo, mid, hi in spans)
    last = spans[-1]
    ends = [len(seq), loss, len(thought), last[2] - last[1] - 2, last[2] - last[0]]
    need(ends[3] >= 0)

    def clipped(cap):
        lost = sum(max(hi - max(lo, cap), 0) for lo, mid, hi in spans)
        return [
            lost,
            sum(hi > cap for lo, mid, hi in spans),
            int(last[0] >= cap),
            int(last[1] + 1 >= cap),
        ]

    cuts = {str(cap): clipped(cap) for cap in CAPS if cap < len(seq)}
    return {
        "key": row["id"],
        "dataset": row["dataset"],
        "full": ends[0],
        "loss": ends[1],
        "spans": [[lo, hi] for lo, mid, hi in spans],
        "reasoning": ends[2],
        "final_text": ends[3],
        "final_turn": ends[4],
        "nonlast_loss": loss - ends[4],
        "images": len(charges),
        "image_tokens": sum(charges),
        "no_system": messages[0]["role"] != "system",
        "tool_schema": bool(tools),
        "mixed_args": mixed,
        "reorder": reorder,
        "parallel": parallel,
        "empty_think": empty,
        "empty_final": not fin.strip(),
        "preamble": lead,
        "turns": turns,
        "tools": bytool,
        "actions": actions,
        "controls": outside,
        "roundtrip": fail,
        "cuts": cuts,
        "thought": lexical(rr, thought),
        "final": surface(fin),
        "max_think": max(mid - lo for lo, mid, hi in spans),
        "max_turn": max(hi - lo for lo, mid, hi in spans),
        "tool_only": sum(
            bool(m.get("tool_calls")) and not m["content"].strip() for m in assistant
        ),
        "tool_message_count": sum(m["role"] == "tool" for m in messages),
    }


def calibration():
    import encoding as e

    q = {
        "role": "user",
        "content": [{"type": "text", "text": "x</think>" + e.eos_token}],
    }
    fn = lambda name, args: {
        "id": name,
        "type": "function",
        "function": {"name": name, "arguments": args},
    }
    tools = [
        {
            "type": "function",
            "function": {
                "name": k,
                "description": "demo",
                "parameters": {"type": "object"},
            },
        }
        for k in ("a", "b")
    ]
    a = {
        "role": "assistant",
        "content": "",
        "reasoning_content": "x",
        "tool_calls": [fn("a", {"v": [1, "ok"]}), fn("b", {"j": False})],
    }

    def back(k):
        return {"role": "tool", "tool_call_id": k, "name": k, "content": "output " + k}

    end = {"role": "assistant", "reasoning_content": "y", "content": "result"}
    m = [q, a, back("b"), back("a"), end]
    seq, spans, imgs, errors, ctrl = rendered(m, tools)
    need(not errors and not imgs and len(spans) == 2 and ctrl == {"eos": 1, "think": 1})
    p = e.encode_messages(
        attach(m, tools), thinking_mode="thinking", reasoning_effort="max"
    )
    need(p.index("output a") < p.index("output b"))
    need(
        seq.count(1) == 2
        and tokenizer()
        .backend_tokenizer.encode(str(p), add_special_tokens=False)
        .ids.count(1)
        == 3
    )
    need(e.tokenize_prompt(p, tokenizer()) == seq)
    need(e.encode_messages(m, thinking_mode="thinking", reasoning_effort="max") != p)
    bad = [q, a, back("b"), back("b"), end]
    try:
        inspected(
            {
                "messages": json.dumps(bad),
                "tools": json.dumps(tools),
                "id": digest(
                    json.dumps(
                        [bad, tools], separators=(",", ":"), ensure_ascii=False
                    ).encode()
                ),
                "dataset": "control",
            }
        )
    except (ValueError, KeyError):
        pass
    else:
        raise ValueError("unpaired result accepted")
    return {
        "turns": len(spans),
        "control_eos": seq.count(1),
        "naive_eos": 3,
        "reordered": True,
        "unpaired_rejected": True,
    }


def run(payload):
    import traceback

    import pyarrow.parquet as pq

    status = calibration()
    cfg, raw = payload.split(b"\n", 1)
    cfg = json.loads(cfg)
    need(digest(raw) == cfg["hash"])
    out = []
    with pq.ParquetFile(io.BytesIO(raw), page_checksum_verification=True) as file:
        for batch in file.iter_batches(batch_size=8, use_threads=False):
            for row in batch.to_pylist():
                if cfg["take"] and row["dataset"] in {v["dataset"] for v in out}:
                    continue
                try:
                    out.append(inspected(row))
                except Exception as exc:  # noqa: BLE001  # Redact raw input and report only failure metadata.
                    out.append(
                        {
                            "key": row["id"],
                            "dataset": row["dataset"],
                            "err": type(exc).__name__,
                            "where": [
                                (x.name, x.lineno)
                                for x in traceback.extract_tb(exc.__traceback__)[-4:]
                            ],
                        }
                    )
    return {"calibration": status, "rows": out}


def main(smoke, workers):
    from concurrent import futures

    import remote
    from evidence import CACHE, DELIVERY, REPO, now, read, save

    previous = REPO / "abra-experiments/task-16-general-rollout"
    sys.path.insert(0, str(previous))
    import export_parquet as ex

    _manifest, parts = ex.inputs()
    checked = read(previous / "checks/2026-12-16-v1.json")
    need(ex.FINAL == DELIVERY and checked["manifest_sha256"] == ex.PIN)
    ex.protected(DELIVERY, 0o700)
    files = checked["files"]
    need(len(files) == len(parts) == 10)

    def process(item):
        name = item["name"]
        path = DELIVERY / name
        ex.protected(path, 0o600)
        data = path.read_bytes()
        need(len(data) == item["bytes"] and digest(data) == item["sha256"])
        cfg = {"take": smoke, "hash": item["sha256"]}
        result = remote.process("delivery", json.dumps(cfg).encode() + b"\n" + data)
        rows = result["rows"]
        ref = {r["projection_sha256"]: r for r in parts[name]}
        need(
            len(ref) == item["rows"]
            and (smoke or list(ref) == [r["key"] for r in rows])
        )
        errors = Counter()
        for d in rows:
            r = ref[d["key"]]
            need(ex.NAMES[r["item"]] == d["dataset"])
            if "err" in d:
                errors[(d["err"], str(d["where"]))] += 1
                continue
            k3 = r["k3"]
            need(d["turns"] == k3["assistant_turns"] and d["images"] == k3["images"])
            ds = d.pop("spans")
            ksp = r["spans"]
            need(len(ds) == len(ksp))
            overlap = 0
            cursor = 0
            for start, end in ksp:
                while cursor < len(ds) and ds[cursor][1] <= start:
                    cursor += 1
                for a, b in ds[cursor:]:
                    if a >= end:
                        break
                    overlap += max(0, min(end, b) - max(start, a))
            d.update(
                item=r["item"],
                k3_len=k3["full_tokens"],
                k3_loss=k3["supervision_tokens"],
                k3_image=k3["image_tokens"],
                k3_same=ksp == ds,
                k3_overlap=overlap,
                k3_overflow=sum(max(0, hi - max(lo, d["full"])) for lo, hi in ksp),
                k3_hit_eos=sum(
                    any(lo <= end - 1 < hi for lo, hi in ksp) for _, end in ds
                ),
                compacted=r["trace"].get("compactions", 0),
            )
        if errors:
            print(name, errors, flush=True)
            raise ValueError("projection errors")
        if not smoke:
            save(CACHE / "delivery" / (name + ".json"), result)
        print(
            now(),
            name,
            len(rows),
            sum(d["roundtrip"].get("parser", 0) for d in rows),
            "parser exceptions",
            flush=True,
        )
        return rows

    with futures.ThreadPoolExecutor(workers) as pool:
        rows = [
            d
            for batch in pool.map(process, files[:1] if smoke else files)
            for d in batch
        ]
    if not smoke:
        totals = checked["totals"]
        need(len(rows) == len({r["key"] for r in rows}) == 7146)
        for field, outfield in (
            ("k3_loss", "supervision_tokens"),
            ("k3_len", "full_tokens"),
            ("turns", "assistant"),
            ("images", "images"),
            ("tool_message_count", "tool"),
        ):
            need(sum(r[field] for r in rows) == totals[outfield])
    print(
        "rows,full,supervised",
        len(rows),
        sum(d["full"] for d in rows),
        sum(d["loss"] for d in rows),
    )


if __name__ == "__main__":
    import argparse

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()
    main(args.smoke, args.workers)
