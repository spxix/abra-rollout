"""Count K3.1 training scenarios on verified journals. No text leaves the host."""

import ast
import base64
import hashlib
import io
import json
import math
from collections import Counter
from pathlib import Path

FILES = (
    "encoding_k3.py",
    "tokenization_kimi.py",
    "tokenizer_config.json",
    "tiktoken.model",
    "media_utils.py",
    "kimi_k3_vision_processing.py",
    "preprocessor_config.json",
    "kimi_k3_processor.py",
)
MODEL = Path("/SPXvePFS/model/Kimi-K3.1-Pro")


def require(ok):
    if not ok:
        raise ValueError("inconsistent evidence")


def codec(root):
    # Use the model's actual methods, dropping only HF/Torch imports and weight handling.
    import tiktoken

    cls = next(
        x
        for x in ast.parse((root / "tokenization_kimi.py").read_text()).body
        if isinstance(x, ast.ClassDef) and x.name == "TikTokenTokenizer"
    )
    cls.bases = []
    cls.body = [
        x
        for x in cls.body
        if (
            isinstance(x, ast.Assign)
            and isinstance(x.targets[0], ast.Name)
            and x.targets[0].id in ("pat_str", "num_reserved_special_tokens")
        )
        or getattr(x, "name", "")
        in (
            "_encode_text_piece",
            "_split_whitespaces_or_nonwhitespaces",
            "_encode_chat_segments",
        )
    ]
    resize = next(
        x
        for x in ast.parse((root / "media_utils.py").read_text()).body
        if getattr(x, "name", "") == "navit_resize_image"
    )
    vision = next(
        x
        for x in ast.parse((root / "kimi_k3_vision_processing.py").read_text()).body
        if isinstance(x, ast.ClassDef)
    )
    vision.bases = []
    vision.body = [
        x for x in vision.body if getattr(x, "name", "") == "make_image_prompt"
    ]
    ns = dict(math=math)
    exec(
        "from __future__ import annotations\n"
        + ast.unparse(ast.Module(body=[cls, resize, vision], type_ignores=[])),
        ns,
    )
    tok = ns[cls.name]()
    ranks = {
        base64.b64decode(k): int(v)
        for k, v in (
            line.split() for line in (root / "tiktoken.model").read_bytes().splitlines()
        )
    }
    config = json.loads((root / "tokenizer_config.json").read_text())[
        "added_tokens_decoder"
    ]
    special = {
        config.get(str(i), {}).get("content", f"<|reserved_token_{i}|>"): i
        for i in range(len(ranks), len(ranks) + tok.num_reserved_special_tokens)
    }
    tok.model = tiktoken.Encoding(
        name="K3.1", pat_str=tok.pat_str, mergeable_ranks=ranks, special_tokens=special
    )
    tok.media = json.loads((root / "preprocessor_config.json").read_text())[
        "media_proc_cfg"
    ]
    tok.resize = ns[resize.name]
    tok.placeholder = ns[vision.name].make_image_prompt
    tok.pad = special["<|media_pad|>"]
    return tok


def count_chat(tok, messages, tools):
    from encoding_k3 import build_chat_segments
    from PIL import Image

    prompts = []
    visual = 0
    for m in messages:
        if not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if b["type"] == "text":
                continue
            require(b["type"] == "image_url")
            url = b["image_url"]["url"]
            require(url.startswith("data:image/"))
            with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as img:
                w, h = img.size
            prompts.append(tok.placeholder(w, h))
            visual += tok.resize(
                w,
                h,
                **{
                    k: tok.media[k]
                    for k in (
                        "patch_size",
                        "merge_kernel_size",
                        "in_patch_limit",
                        "patch_limit_on_one_side",
                        "fixed_output_tokens",
                    )
                },
            )["num_tokens"]

    def ids(msgs, gen=False, **kw):
        return tok._encode_chat_segments(
            build_chat_segments(
                msgs,
                thinking=True,
                thinking_effort="max",
                add_generation_prompt=gen,
                **kw,
            )
        )

    full = ids(messages, tools=tools, image_prompts=prompts)
    require(full.count(tok.pad) == len(prompts))
    # Supervise generated suffix after the assistant/think opening, including
    # reasoning, action arguments, response and closing tags through end-of-turn.
    prefix = ids([], True)
    supervised = turns = missing = 0
    for m in messages:
        if m["role"] != "assistant":
            continue
        seq = ids([m])
        require(seq[: len(prefix)] == prefix)
        supervised += len(seq) - len(prefix)
        turns += 1
        missing += int(not m["reasoning_content"].strip())
    n = len(full) - len(prompts) + visual
    require(0 < supervised <= n)
    return dict(
        full_tokens=n,
        supervision_tokens=supervised,
        image_tokens=visual,
        images=len(prompts),
        assistant_turns=turns,
        missing_thinking_turns=missing,
    )


def project(rows):
    messages = None
    pending = {}
    redacted = 0
    unpaired = 0
    for row in rows:
        if row.get("customType") == "abra.context" and messages is None:
            d = row["data"]
            require(
                not d.get("instructions")
                and all(m["role"] in ("system", "user") for m in d["messages"])
            )
            messages = d["messages"].copy()
            tools = d.get("tools")
            continue
        m = row.get("message") or {}
        role = m.get("role")
        if role not in ("assistant", "toolResult"):
            continue
        require(messages is not None)
        blocks = m.get("content") or []
        if isinstance(blocks, str):
            blocks = [dict(type="text", text=blocks)]
        if role == "toolResult":
            key = m["toolCallId"]
            unpaired += int(pending.pop(key, None) != m.get("toolName"))
            require(all(b["type"] in ("text", "image") for b in blocks))
            content = (
                "\n".join(b["text"] for b in blocks)
                if all(b["type"] == "text" for b in blocks)
                else [
                    b
                    if b["type"] == "text"
                    else dict(
                        type="image_url",
                        image_url=dict(
                            url="data:" + b["mimeType"] + ";base64," + b["data"]
                        ),
                    )
                    for b in blocks
                ]
            )
            messages.append(
                dict(
                    role="tool",
                    tool_call_id=key,
                    name=m["toolName"],
                    content=content,
                )
            )
            continue
        unpaired += len(pending)
        pending.clear()
        text = []
        thinking = []
        calls = []
        for b in blocks:
            redacted += int(bool(b.get("redacted")))
            if b["type"] == "text":
                text.append(b["text"])
            elif b["type"] == "thinking":
                thinking.append(b.get("thinking") or "")
            elif b["type"] == "toolCall":
                key = b["id"]
                unpaired += int(key in pending)
                pending[key] = b["name"]
                calls.append(
                    dict(
                        id=key,
                        type="function",
                        function=dict(name=b["name"], arguments=b["arguments"]),
                    )
                )
            else:
                raise ValueError("block")
        out = dict(
            role="assistant", reasoning_content="".join(thinking), content="".join(text)
        )
        if calls:
            out["tool_calls"] = calls
        messages.append(out)
    require(messages)
    return messages, tools, redacted, unpaired + len(pending)


def journal(source):
    from joined import join_sessions

    paths = sorted(
        (Path(source["path"]) / "state" / name) for name in source["sources"]
    )
    require(all(p.resolve() == p for p in paths))
    if len(paths) == 1:
        p = paths[0]
        h = hashlib.sha256()
        with p.open("rb") as f:
            for line in f:
                h.update(line)
                if line.strip():
                    yield json.loads(line)
        require(h.hexdigest() == source["sources"][p.name])
    else:
        logs = []
        for p in paths:
            raw = p.read_bytes()
            logs.append(
                (
                    p,
                    hashlib.sha256(raw).hexdigest(),
                    [json.loads(x) for x in raw.splitlines() if x.strip()],
                )
            )
        actual = {}
        for p, h, rows, _ in join_sessions(logs):
            actual[p.name] = h
            yield from rows
        require(actual == source["sources"])


def worker(root, jobs):
    import traceback

    tok = codec(root)
    rows = []
    for source in jobs:
        try:
            stats = Counter()

            def observe():
                for row in journal(source):
                    data = row.get("data") or {}
                    kind = row.get("customType")
                    if kind == "abra.transport":
                        require(
                            data
                            == dict(
                                enabled=False,
                                maxRetries=0,
                                providerRetries=0,
                                timeoutMs=3600000,
                            )
                        )
                        stats["transport"] += 1
                    if kind == "abra.request":
                        stats["requests"] += 1
                    if kind == "abra.response":
                        stats["responses"] += 1
                        if type(data.get("cost")) in (float, int):
                            stats["wrapper_cost"] += data["cost"]
                            stats["cost_entries"] += 1
                    m = row.get("message") or {}
                    if m.get("role") == "assistant":
                        stats["turns"] += 1
                        blocks = [
                            b for b in m.get("content") or [] if isinstance(b, dict)
                        ]
                        stats["missing"] += int(
                            not any(
                                b.get("type") == "thinking"
                                and (b.get("thinking") or "").strip()
                                for b in blocks
                            )
                        )
                        stats["calls"] += sum(
                            b.get("type") == "toolCall" for b in blocks
                        )
                        stats["python_calls"] += sum(
                            b.get("type") == "toolCall" and b.get("name") == "python"
                            for b in blocks
                        )
                    yield row

            messages, tools, redacted, unpaired = project(observe())
            stats.update(dict(unpaired=unpaired, redacted=redacted))
            if unpaired:
                rows.append(dict(trace=stats, k3={}))
                continue
            rows.append(
                dict(
                    trace=stats,
                    k3=dict(**count_chat(tok, messages, tools), redacted=redacted),
                )
            )
        except Exception as exc:
            rows.append(
                dict(
                    error=type(exc).__name__,
                    lines=[
                        f.lineno for f in traceback.extract_tb(exc.__traceback__)[-4:]
                    ],
                )
            )
    return rows


BOOT = """
import io,json,sys,tempfile,zipfile,base64,pathlib
data=json.load(sys.stdin)
with tempfile.TemporaryDirectory(prefix='task13-k3-') as root:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(data['code']))) as z:z.extractall(root)
    sys.path.insert(0,root)
    import k3
    try:
        print(json.dumps(k3.worker(pathlib.Path(root),data['jobs'])))
    except Exception as exc:
        import traceback
        print(json.dumps(dict(error=type(exc).__name__,module=getattr(exc,'name',None),lines=[(pathlib.Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])))
"""
