"""Measure loss on actual normalized messages with the pinned DeepSeek 1214 reference."""

import ast
import base64
import importlib.util
import io
import json
import math
import os
import sys
from array import array
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from training.reader import digest

from . import MODEL, ROOT, check, private, read, save, sha

PINS = {
    "tokenizer.json": "c90dfa01249db1be4245780a052ede752e1361c612ac6d08e2bdada7d599476b",
    "encoding/encoding.py": "bd194ea0bb5f65f0ceb16d9c7264edcc78e7abfee39b3722d943813626c5487f",
    "chat_template.jinja": "fdcec095c496ddd4f7bf5272d906814a2f59c781a9a5075feefa6eae337b9910",
    "inference/image_processor.py": "a7879f4e2459d35f23f6aa61d6eaa8d287e8a7c501bfe304864237b18ed2efe6",
    "inference/config.json": "2e84f45cf1dac8c7fcbb200e96667d4b913275690668ed496f24c7747207a809",
}
ABI = "ceb9ccd6aaa1223b1345827064142aaf9d35a1786ac44c3277bf0a72ff32ea49"


@lru_cache
def model():
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    path = Path(
        os.environ.get("OCC_MODEL_PATH", "/SPXvePFS/model/DeepSeek-V4.1-Flash-1214")
    )
    check(all(sha(path / f) == expected for f, expected in PINS.items()))
    local = ROOT / ".local/omni/search-env/lib/python3.12/site-packages"
    if local.is_dir():
        sys.path.insert(0, str(local))
    import tokenizers

    check(sha(Path(tokenizers.tokenizers.__file__)) == ABI)
    tok = SimpleNamespace(
        backend_tokenizer=tokenizers.Tokenizer.from_file(str(path / "tokenizer.json"))
    )
    spec = importlib.util.spec_from_file_location(
        "occ_flash_encoding", path / "encoding/encoding.py"
    )
    ref = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ref)
    # Only run the pinned dimension arithmetic. No inference engine or model weights.
    names = {
        "num_image_tokens",
        "llm_grid",
        "safe_resize",
        "solve_resize_ratio",
        "plan_image_grid",
    }
    tree = ast.parse((path / "inference/image_processor.py").read_bytes())
    tree.body = [s for s in tree.body if getattr(s, "name", None) in names]
    check(len(tree.body) == len(names))
    env = {"math": math}
    exec(compile(tree, "image_processor.py", "exec"), env)  # noqa: S102 - five dimension functions from the pinned reference only.
    cfg = SimpleNamespace(**read(path / "inference/config.json"))
    return (
        ref,
        tok,
        lambda w, h: env["num_image_tokens"](*env["plan_image_grid"](w, h, cfg)[:2]),
    )


def measure(row, *, details=False):
    from PIL import Image

    ref, tok, vision = model()
    ms = [{k: v for k, v in m.items() if k != "mask"} for m in row["messages"]]
    mask = [x.get("mask", False) for x in row["messages"] if x["role"] == "assistant"]
    if row.get("tools"):
        if ms[0]["role"] != "system":
            ms.insert(0, {"role": "system", "content": ""})
        ms[0]["tools"] = row["tools"]
    prompt, media = ref.encode_messages(
        ms,
        thinking_mode="thinking",
        reasoning_effort="max",
        drop_thinking=False,
        return_multi_modal_data=True,
    )
    ids = ref.tokenize_prompt(prompt, tok)
    a, b, c, d, i = [
        tok.backend_tokenizer.token_to_id(token)
        for token in (
            ref.ASSISTANT_SP_TOKEN,
            ref.thinking_start_token,
            ref.thinking_end_token,
            ref.eos_token,
            ref.IMAGE_PLACEHOLDER,
        )
    ]
    costs = []
    for rec in media["images"]:
        with Image.open(
            io.BytesIO(base64.b64decode(rec["url"].split(",", 1)[1], validate=True))
        ) as im:
            costs.append(vision(*im.size))
    check(ids.count(i) == len(costs))
    if costs:
        it = iter(costs)
        ids = [z for z in ids for _ in range(next(it) if z == i else 1)]
    if ms[-1]["role"] == "tool":
        check(ids[-2:] == [a, b])
        del ids[-2:]
    starts = [j + 2 for j, t in enumerate(ids) if t == a and ids[j + 1] == b]
    ends = [j + 1 for j, t in enumerate(ids) if t == d]
    check(
        len(starts) == ids.count(a) == len(ends) == len(mask)
        and (ms[-1]["role"] == "tool" or ends[-1] == len(ids))
    )
    spans = [(x, y) for x, y, m in zip(starts, ends, mask, strict=True) if not m]
    check(all(x < y and c in ids[x:y] for x, y in spans))
    return {
        **(
            {"spans": [list(pair) for pair in spans], "image_tokens": sum(costs)}
            if details
            else {}
        ),
        "full_tokens": len(ids),
        "supervision_tokens": sum(y - x for x, y in spans),
        "turns": len(spans),
        "images": len(costs),
        "thought": sum(ids.index(c, x, y) - x for x, y in spans),
        "digest": digest(array("I", ids).tobytes()),
    }


def process(root, entry):
    source = root / "stage" / entry["file"]
    results = root / "measured" / source.name
    spec = read(source)
    check(
        spec["input"] == entry["sha256"]
        and spec["output"] == sha(source.with_suffix(".jsonl"))
    )
    if results.exists():
        cached = read(results)
        check(
            cached["data"] == spec["output"]
            and cached["model"] == MODEL
            and cached["pins"] == PINS
        )
        return len(cached["rows"])
    records = []
    with source.with_suffix(".jsonl").open("rb") as stream:
        for t in spec["tracks"]:
            raw = stream.read(t["size"])
            check(
                digest(raw) == t["digest"]
                and len(raw.split(b"\n")) == t["segments"] + 1
            )
            measures = []
            for l in raw.split(b"\n")[:-1]:
                r = json.loads(l)
                check(r["trajectory_id"] == t["id"])
                values = measure(r)
                check(
                    values["turns"]
                    == r["metadata"]["target_end"] - r["metadata"]["target_start"]
                )
                measures.append(dict(id=r["id"], **values))
            records.append({"id": t["id"], "parts": measures})
        check(not stream.read())
    save(
        results,
        {
            "model": MODEL,
            "data": spec["output"],
            "pins": PINS,
            "abi": ABI,
            "rows": records,
        },
    )
    return len(records)


def run(root, workers):
    private(root / "measured")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [
            pool.submit(process, root, e)
            for e in read(root / "inputs/manifest.json")["parts"]
        ]
        for future in as_completed(jobs):
            print(MODEL, future.result(), flush=True)
