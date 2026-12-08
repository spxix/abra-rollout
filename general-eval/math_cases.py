"""Build the two MathArena evaluations from pinned publisher files."""

import hashlib
import io
import json
from pathlib import Path

import pyarrow.parquet as pq
import yaml


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def freeze(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("frozen file drift")
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("xb") as f:
        f.write(data)


def prepare(folder, cache):
    lock = json.loads(Path(__file__).with_name("math-sources.json").read_bytes())

    def source(name):
        path = (cache if name.startswith("matharena/") else folder / "sources") / name
        data = path.read_bytes()
        if sha(data) != lock[name]["sha256"]:
            raise ValueError("publisher digest mismatch")
        return data

    for name in lock:
        if name.startswith("matharena/"):
            source(name)
    rows = {}
    seen = set()
    for b, n in (("arxiv", 103), ("arxiv_june", 48), ("apex", 12)):
        config = yaml.safe_load(source(b + ".yaml"))
        data = pq.read_table(io.BytesIO(source(b + ".parquet"))).to_pylist()
        if len(data) != n:
            raise ValueError("coverage")
        for i, r in enumerate(data, 1):
            cid = b.replace("_", "-") + f"-{i:04}"
            prompt = (
                (config["instruction"] + "\n\n{problem}")
                .format(problem=r["problem"])
                .encode()
            )
            if r["problem"] in seen:
                raise ValueError("duplicate problem")
            seen.add(r["problem"])
            spec = dict(
                instance_id=cid,
                mode="solve",
                execution_env="local",
                artifact_mode="final_message",
                cwd="/workspace/work",
                tools=[],
                enable_subagent=False,
                prompt_sha256=sha(prompt),
            )
            files = {"instruction.md": prompt, "task_spec.json": encoded(spec)}
            for name, body in files.items():
                freeze(folder / "inputs" / cid / name, body)
            ref = encoded(dict(config=config, truth=str(r["answer"])))
            freeze(folder / "references" / (cid + ".json"), ref)
            rows[cid] = dict(
                benchmark="apex" if b == "apex" else "arxivmath",
                files={k: sha(v) for k, v in files.items()},
                reference=sha(ref),
            )
    freeze(folder / "manifest.json", encoded(rows))
    return rows
