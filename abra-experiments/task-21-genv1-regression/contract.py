"""Independent loader compatibility gate on the exact delivery. No text is persisted."""

import io
import json
import re
from functools import lru_cache

from behavior import BASE, digest, need, tokenizer
from delivery import attach, image_cost


def stable(seq):
    return digest(json.dumps(seq, separators=(",", ":"), ensure_ascii=False).encode())


def raise_template_error(_):
    raise ValueError("template")


@lru_cache(None)
def jinja():
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    env = ImmutableSandboxedEnvironment(
        trim_blocks=True, lstrip_blocks=True, extensions=["jinja2.ext.loopcontrols"]
    )
    env.filters["tojson"] = lambda x, ensure_ascii=False, **kwargs: json.dumps(
        x, ensure_ascii=ensure_ascii, **kwargs
    )
    env.globals["raise_exception"] = raise_template_error
    return env.from_string((BASE / "chat_template.jinja").read_text())


def render(messages, tools, **kw):
    return jinja().render(
        messages=messages, tools=tools, add_generation_prompt=False, **kw
    )


def vector(row, gate=None):
    import encoding as e

    ms = json.loads(row["messages"])
    tools = json.loads(row["tools"])
    need(stable([ms, tools]) == row["id"])
    args = {
        "thinking_mode": "thinking",
        "reasoning_effort": "max",
        "drop_thinking": False,
    }
    prompt, media = e.encode_messages(
        attach(ms, tools), return_multi_modal_data=True, **args
    )
    tok = tokenizer().backend_tokenizer
    seq = e.tokenize_prompt(prompt, tokenizer())
    exact = render(ms, tools, **args)
    default = render(ms, tools)
    changed = default.replace("Reasoning Effort: 75 ", "Reasoning Effort: 100 ", 1)
    raw_ids = tok.encode(exact, add_special_tokens=False).ids
    plain_match = raw_ids == seq
    control_tokens = [
        e.ASSISTANT_SP_TOKEN,
        e.thinking_start_token,
        e.thinking_end_token,
        e.eos_token,
        e.IMAGE_PLACEHOLDER,
    ]
    a, b, c, d, i = (tok.token_to_id(s) for s in control_tokens)
    charges = list(map(image_cost, media["images"]))
    expanded = seq
    if charges:
        it = iter(charges)
        expanded = [x for x in seq for _ in range(next(it) if x == i else 1)]
        need(sum(charges) == expanded.count(i))
    starts = [j + 2 for j, x in enumerate(expanded) if x == a and expanded[j + 1] == b]
    ends = [j + 1 for j, x in enumerate(expanded) if x == d]
    # The template itself uses real think control IDs in its tool instructions.
    prefix = expanded[: starts[0] - 2]
    mids = [j for j, x in enumerate(expanded) if x == c and j >= starts[0]]
    runs = list(zip(starts, mids, ends, strict=True))
    calls = [m for m in ms if m["role"] == "assistant"]
    need(
        len(calls) == len(runs)
        and ends[-1] == len(expanded)
        and max(ends) == ends[-1]
        and all(lo <= mid < hi for lo, mid, hi in runs)
    )
    # The two labels are independent. Emit a text-free reference suitable for a trainer-side first-batch diff.
    target = [x for lo, mid, hi in runs for x in expanded[lo:hi]]
    if gate:
        from loader_gate import compare, fingerprint, verified_turns

        mask = [False] * len(expanded)
        for lo, mid, hi in runs:
            mask[lo:hi] = [True] * (hi - lo)
        base = fingerprint(expanded, mask)
        need(base == fingerprint(expanded, mask[1:] + [False], next_token=True))
        checked = verified_turns(expanded, mask)
        need(checked == runs)
        negative = row["id"] in gate["negative"]
        if negative:
            no_eos = mask[:]
            for hi in ends:
                no_eos[hi - 1] = False
            shifted = [False] + mask[:-1]
            leak = mask[:]
            leak[starts[0] - 1] = True
            for wrong in (no_eos, shifted, leak):
                need(
                    compare({"sample": base}, {"sample": fingerprint(expanded, wrong)})
                )
                try:
                    verified_turns(expanded, wrong)
                except ValueError:
                    pass
                else:
                    raise AssertionError("corrupted supervision admitted to weighting")
        from ablation import spans

        domain = gate["datasets"][row["dataset"]]
        need(domain == gate["keys"][row["id"]])
        mass = {}
        for name, arm in gate["arms"].items():
            windows = list(spans(checked, arm["domains"][domain]))
            need(sum(j - i for i, j, w in windows) == len(target))
            need(
                all(
                    0 <= i < j <= len(expanded) and mask[i] and mask[j - 1] and w > 0
                    for i, j, w in windows
                )
            )
            mass[name] = sum((j - i) * w for i, j, w in windows)
        return dict(negative_cases=3 if negative else 0, mass=mass, **base)
    has_tool = [bool(q.get("tool_calls")) for q in calls]
    seen_think = sum(mid - lo for lo, mid, hi in runs)
    counts = {
        "eos": len(runs),
        "reasoning": seen_think,
        "call_body": sum(
            hi - mid - 2 for flag, (lo, mid, hi) in zip(has_tool, runs) if flag
        ),
        "tool_turns": sum(has_tool),
        "response": ends[-1] - mids[-1] - 2,
    }
    mismatch = None
    if str(prompt) != exact:
        idx = next(
            (idx for idx, (x, y) in enumerate(zip(str(prompt), exact)) if x != y),
            min(len(prompt), len(exact)),
        )
        mismatch = {
            "first": idx,
            "in_assistant": prompt[:idx].count(e.ASSISTANT_SP_TOKEN)
            > prompt[:idx].count(e.eos_token),
            "delta": len(exact) - len(prompt),
        }
    # Match explicit diagnostics in tool returns. Text matches are only proxies for an actual error.
    terminal = re.compile(
        r"(?im)^(?:command exited with code [1-9]\d*|traceback \(most recent call last\):|(?:bash: )?.*: command not found\b|(?:file)?notfounderror:|(?:module|file)notfounderror:|(?:key|syntax|type|attribute|index|value)error:|could not find the exact text\b|error: .*no such file or directory)"
    )
    recover = []
    index = 0
    tool_img = False
    for message in ms:
        if message["role"] == "assistant":
            index += 1
        if message["role"] == "tool":
            content = message["content"]
            if type(content) == list:
                tool_img |= any(
                    b.get("type") in ("image", "image_url") for b in content
                )
                content = "\n".join(b.get("text", "") for b in content)
            if terminal.search(content):
                recover.append(index - 1)
    return {
        "key": row["id"],
        "full": len(expanded),
        "loss": len(target),
        "mismatch": mismatch,
        "plain_match": plain_match,
        "default_effort_only": changed == exact,
        "control_totals": counts,
        "tool_image": tool_img,
        "tool_decl": bool(tools),
        "header_open": prefix.count(b),
        "header_close": prefix.count(c),
        "header_dsml": prefix.count(tok.token_to_id(e.dsml_token)),
        "masked_before": starts[0],
        "error_mark_turns": len(set(recover)),
        "error_mark_loss": sum(ends[x] - starts[x] for x in set(recover)),
        "after_error_steps": len({x + 1 for x in recover if x + 1 < len(calls)}),
        "ids_sha256": stable(expanded),
        "unexpanded_ids_sha256": stable(seq),
        "targets_sha256": stable(target),
        "spans_sha256": stable(runs),
        "last": runs[-1],
        "turns": len(runs),
        "image_counts": charges,
        "system": ms[0]["role"] == "system",
        "users": sum(m["role"] == "user" for m in ms),
        "tools_empty_body": sum(
            f and not m["content"] for f, m in zip(has_tool, calls)
        ),
    }


def sanity():
    import encoding as e

    ms = [
        {"role": "user", "content": "x"},
        {"role": "assistant", "content": "a", "reasoning_content": "r"},
    ]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "f",
                "description": "demo",
                "parameters": {"type": "object"},
            },
        }
    ]
    good = render(ms, tools, reasoning_effort="max")
    need(
        good
        == e.encode_messages(
            attach(ms, tools), thinking_mode="thinking", reasoning_effort="max"
        )
    )
    need(
        "r</think>a" in good
        and "r</think>a" not in render(ms, tools, thinking_mode="chat")
    )
    need("## Tools" in good and "## Tools" not in render(ms, None))
    f = {"name": "f", "arguments": '{"x": 1}'}
    wrong = [
        ms[0],
        dict(ms[1], tool_calls=[{"type": "function", "id": "t", "function": f}]),
    ]
    try:
        render(wrong, tools)
    except ValueError:
        pass
    else:
        raise AssertionError("String arguments accepted")
    return {
        "tool_drop_detected": True,
        "reasoning_drop_detected": True,
        "string_args_rejected": True,
    }


def run(payload):
    import pyarrow.parquet as pq

    cfg, raw = payload.split(b"\n", 1)
    cfg = json.loads(cfg)
    need(digest(raw) == cfg["hash"])
    out = []
    tests = sanity()
    with pq.ParquetFile(io.BytesIO(raw), page_checksum_verification=True) as file:
        for batch in file.iter_batches(batch_size=12, use_threads=False):
            for row in batch.to_pylist():
                if row["id"] in cfg["keys"]:
                    out.append(
                        (row["id"], vector(row, cfg if cfg.get("gate") else None))
                    )
    if cfg.get("gate"):
        return dict(out)
    out = [obj for _, obj in out]
    return {"rows": out, "checks": tests}


def driver(smoke, workers):
    from concurrent import futures

    from evidence import CACHE, DELIVERY, REPO, now, read, save
    from remote import process

    manifest = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )

    def one(item):
        name = item["name"]
        src = DELIVERY / name
        need(src.stat().st_mode & 0o777 == 0o600)
        raw = src.read_bytes()
        need(len(raw) == item["bytes"] and digest(raw) == item["sha256"])
        rows = read(CACHE / "delivery" / (name + ".json"))["rows"]
        if smoke:
            ids = {}
            for r in rows:
                ids.setdefault(r["item"], r)
            rows = list(ids.values())
        cfg = {"hash": item["sha256"], "keys": [r["key"] for r in rows]}
        res = process("contract", json.dumps(cfg).encode() + b"\n" + raw)
        for a, b in zip(rows, res["rows"], strict=True):
            need(all(a[k] == b[k] for k in ("key", "full", "loss", "turns")))
            need(
                a["reasoning"] == b["control_totals"]["reasoning"]
                and a["final_text"] == b["control_totals"]["response"]
            )
        if not smoke:
            save(CACHE / "contract" / (name + ".json"), res)
        print(
            now(),
            name,
            len(rows),
            sum(x["mismatch"] is not None for x in res["rows"]),
            sum(not x["plain_match"] for x in res["rows"]),
            flush=True,
        )

    files = manifest["files"]
    with futures.ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, files[:1] if smoke else files))


if __name__ == "__main__":
    import argparse
    import os

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    driver(a.smoke, a.workers)
