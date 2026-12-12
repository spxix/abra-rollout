"""Count K3.1 training scenarios on verified journals. No text leaves the host."""

import ast
import base64
import hashlib
import inspect
import io
import json
import math
import os
import sys
import zipfile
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
    pending = set()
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
            pending.remove(key)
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
                require(key not in pending)
                pending.add(key)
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
            messages, tools, redacted, unpaired = project(journal(source))
            if unpaired:
                rows.append(dict(unpaired=unpaired))
                continue
            rows.append(dict(**count_chat(tok, messages, tools), redacted=redacted))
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
    import round4_tokens
    try:
        print(json.dumps(round4_tokens.worker(pathlib.Path(root),data['jobs'])))
    except Exception as exc:
        import traceback
        print(json.dumps(dict(error=type(exc).__name__,module=getattr(exc,'name',None),lines=[(pathlib.Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])))
"""


def main(snapshot, wheels):
    import shlex

    import round4_analysis as a
    from round4_trace import analysis_host, collect

    bundle = io.BytesIO()
    hashes = {name: a.sha((MODEL / name).read_bytes()) for name in FILES}
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            z.write(MODEL / name, name)
        z.write(__file__, "round4_tokens.py")
        joined = "import json,hashlib\nfrom pathlib import Path\n" + "\n".join(
            inspect.getsource(f)
            for f in (collect.require, collect.sha, collect.join_sessions)
        )
        z.writestr("joined.py", joined)
        for lib in ("tiktoken", "regex"):
            (whl,) = wheels.glob(lib + "-*.whl")
            hashes[whl.name] = a.sha(whl.read_bytes())
            with zipfile.ZipFile(whl) as dep:
                for name in dep.namelist():
                    if name.startswith((lib + "/", "tiktoken_ext/")) and name.endswith(
                        (".py", ".so")
                    ):
                        z.writestr(name, dep.read(name))
    meta = dict(
        model=MODEL.name,
        assets=hashes,
        script=a.sha(Path(__file__).read_bytes()),
        join=a.sha(joined.encode()),
        template="K3 XTML thinking=max, no generation prompt or truncation. Initial wire context and tools once, then original assistant and paired tool results in journal order, retaining pre-compaction history. Replace one image pad by native resized patch count. Tool images retain journal order. No length for unmatched actions.",
        mask="Assistant generated suffix after opening think, including reasoning, calls, response, closing tags and end-of-turn. Exclude role prefix, system, user, tool returns and image inputs. Scenario only. Missing or redacted reasoning is never imputed.",
    )
    digest = a.hashobj(meta)
    a.freeze(a.D / "checks/round4" / ("tokenizer-" + digest + ".json"), meta)
    pending = []
    for r in a.snapshot_rows(snapshot):
        if r["item"] in a.PUBLIC or not r["identity"]:
            continue
        s = a.ledger.Sample(**r["sample"])
        path = a.accept.answer_path(a.D / r["batch"], s)
        h = a.sha(path.read_bytes())
        proof = a.read(path)["artifacts"]
        require(proof["identity"] == r["identity"] and proof["source"]["verified"])
        target = a.BASE / "k3" / (h + ".json")
        if target.exists():
            require(a.read(target)["tokenizer"] == digest)
            continue
        pending.append((target, proof["source"], r["item"]))
    print(digest, len(pending), flush=True)
    code = base64.b64encode(bundle.getvalue()).decode()
    status = Counter()
    for i in range(0, len(pending), 64):
        chunk = pending[i : i + 64]
        raw = analysis_host.ssh(
            "umask 077; python3 -B -c " + shlex.quote(BOOT),
            a.encoded(dict(code=code, jobs=[s for _, s, _ in chunk])),
        )
        if isinstance(json.loads(raw), dict):
            raise ValueError(json.loads(raw))
        for (path, _, item), v in zip(chunk, json.loads(raw), strict=True):
            if "error" in v:
                status[(item, v["error"], tuple(v["lines"]))] += 1
                continue
            require(all(type(x) is int and x >= 0 for x in v.values()))
            a.freeze(path, dict(tokenizer=digest, **v))
            status["unpaired" if v.get("unpaired") else "counted"] += 1
        print(status, flush=True)
    require(not any(type(k) is tuple for k in status))


if __name__ == "__main__":
    os.umask(0o077)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
