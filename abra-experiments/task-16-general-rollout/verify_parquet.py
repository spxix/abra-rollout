"""Check the four-column dataset against the sealed training rows. No grading."""

import argparse
import base64
import hashlib
import io
import json
import shlex
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import export_parquet as ex
import pyarrow.parquet as pq
from core.files import freeze
from export_parquet import fingerprint, need, sha
from PIL import Image

RESULT = ex.HERE / "checks" / (ex.VERSION + ".json")
INDEX_RESULT = ex.HERE / "checks/agenticfs-index.json"


def inspect(messages, tools, ref, originals):
    need(isinstance(tools, list) and isinstance(messages, list))
    names = {t["function"]["name"] for t in tools if t["type"] == "function"}
    need(len(names) == len(tools))
    counts = Counter(rows=1, messages=len(messages), with_tools=int(bool(tools)))
    pending = {}
    need(messages[-1]["role"] == "assistant")
    for msg in messages:
        role, content = msg["role"], msg["content"]
        need(role in ("system", "user", "assistant", "tool"))
        counts[role] += 1
        if role == "tool":
            need(pending.pop(msg["tool_call_id"]) == msg["name"])
        else:
            need(not pending)
            if role == "assistant":
                need(counts["user"] and isinstance(content, str))
                counts["empty_thinking"] += int(not msg["reasoning_content"].strip())
                for call in msg.get("tool_calls", []):
                    fn = call["function"]
                    need(call["type"] == "function" and fn["name"] in names)
                    need(
                        isinstance(fn["arguments"], dict) and call["id"] not in pending
                    )
                    pending[call["id"]] = fn["name"]
                    counts["calls"] += 1
            else:
                need(not counts["assistant"])
        if isinstance(content, str):
            continue
        need(isinstance(content, list))
        for block in content:
            if block["type"] == "text":
                need(isinstance(block["text"], str))
                continue
            need(block["type"] == "image_url" and role in ("user", "tool"))
            header, data = block["image_url"]["url"].split(",", 1)
            raw = base64.b64decode(data, validate=True)
            with Image.open(io.BytesIO(raw)) as im:
                need(header == f"data:{Image.MIME[im.format]};base64")
                im.verify()
            with Image.open(io.BytesIO(raw)) as im:
                im.load()
            counts[role + "_images"] += 1
            if role == "user":
                originals.append(sha(raw))
    need(
        not pending
        and counts["calls"] == counts["tool"] == ref["trace"].get("calls", 0)
    )
    need(counts["assistant"] == ref["k3"]["assistant_turns"] > counts["empty_thinking"])
    need(counts["empty_thinking"] == ref["k3"]["missing_thinking_turns"])
    need(counts["tool_images"] + counts["user_images"] == ref["k3"]["images"])
    counts["with_calls"] = int(bool(counts["calls"]))
    return counts


def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_part(job):
    path, refs = job
    ex.protected(path, 0o600)
    digest = file_hash(path)
    totals, groups, originals, ids = Counter(), defaultdict(Counter), [], []
    with pq.ParquetFile(path, page_checksum_verification=True) as p:
        need(p.schema_arrow == ex.SCHEMA and p.metadata.num_rows == len(refs))
        need(
            all(
                p.metadata.row_group(i).column(j).compression == "ZSTD"
                for i in range(p.num_row_groups)
                for j in range(4)
            )
        )
        for batch in p.iter_batches(batch_size=ex.GROUP, use_threads=False):
            group = refs[len(ids) : len(ids) + batch.num_rows]
            values = []
            for row, ref in zip(batch.to_pylist(), group, strict=True):
                pair = [json.loads(row["messages"]), json.loads(row["tools"])]
                need(fingerprint(pair) == row["id"] == ref["projection_sha256"])
                need(row["dataset"] == ex.NAMES[ref["item"]])
                ids.append(row["id"])
                totals.update(inspect(*pair, ref, originals))
                values.append(pair)
            # The encoder never receives the row ID, dataset, reference or journal.
            for ref, (token_hash, spans, k3) in zip(
                group, ex.remote(values, project=False), strict=True
            ):
                need(
                    token_hash == ref["token_sha256"]
                    and spans == ref["spans"]
                    and k3 == ref["k3"]
                )
                totals.update(
                    {
                        k: k3[k]
                        for k in (
                            "full_tokens",
                            "supervision_tokens",
                            "image_tokens",
                            "images",
                        )
                    }
                )
                groups[ref["item"]].update(
                    rows=1,
                    full_tokens=k3["full_tokens"],
                    supervision_tokens=k3["supervision_tokens"],
                )
    need(len(ids) == len(refs) and file_hash(path) == digest)
    print("verified", path.name, len(ids), flush=True)
    return (
        {
            "name": path.name,
            "bytes": path.stat().st_size,
            "sha256": digest,
            "rows": len(ids),
        },
        totals,
        groups,
        originals,
        ids,
    )


def verify_sources(parts, index):
    # Only paths and expected digests go to the analysis host. No journal text leaves it.
    code = """
import hashlib, json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def matches(job):
    path, expected = job
    p = Path(path)
    if p.resolve() != p or not p.is_file():
        return False
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected

with ThreadPoolExecutor(3) as pool:
    print(sum(pool.map(matches, json.load(sys.stdin))))
"""
    need(index == ex.agenticfs_index(parts))
    rows = (row for group in parts.values() for row in group)
    jobs = []
    for line, row in zip(index.splitlines(), rows, strict=True):
        path = json.loads(line)["agenticfs_path"]
        jobs.append([path, row["source"]["sources"][Path(path).name]])
    matched = int(
        ex.analysis_host.ssh(
            "python3 -B -c " + shlex.quote(code), ex.compact(jobs).encode()
        )
    )
    need(matched == len(jobs) == 7146)
    return {
        "version": ex.VERSION,
        "manifest_sha256": ex.PIN,
        "name": ex.INDEX,
        "sha256": sha(index),
        "bytes": len(index),
        "verified_state_files": matched,
    }


def verify(folder):
    manifest, parts = ex.inputs()
    ex.protected(folder, 0o700)
    extra = set() if folder == ex.STAGE else {"README.md", ex.INDEX}
    need({p.name for p in folder.iterdir()} == set(parts) | extra)
    if extra:
        ex.protected(folder / ex.INDEX, 0o600)
        need((folder / ex.INDEX).read_bytes() == ex.agenticfs_index(parts))
    ex.training.bundle()
    jobs = [(folder / name, refs) for name, refs in parts.items()]
    files, totals, groups, images, ids = [], Counter(), defaultdict(Counter), [], []
    with ThreadPoolExecutor(3) as pool:
        for file, counts, items, originals, keys in pool.map(verify_part, jobs):
            files.append(file)
            totals.update(counts)
            for item, count in items.items():
                groups[item].update(count)
            images.extend(originals)
            ids.extend(keys)
    goal = manifest["cumulative"]
    need(len(ids) == len(set(ids)) == totals["rows"] == 7146)
    need(len(images) == len(set(images)) == goal["original_images"] == 361)
    need(totals["tool_images"] == goal["tool_images"] == 87)
    need({k: totals[k] for k in goal["readback"]} == goal["readback"])
    need(len(groups) == 16 and groups.keys() == goal["groups"].keys())
    for key, values in groups.items():
        ref = goal["groups"][key]["retained"]
        need(
            values
            == {
                "rows": ref["rows"],
                "full_tokens": ref["full_tokens"]["total"],
                "supervision_tokens": ref["supervision_tokens"]["total"],
            }
        )
    return {
        "version": ex.VERSION,
        "manifest_sha256": ex.PIN,
        "reader": ex.training.version(),
        "files": files,
        "totals": totals,
        "datasets": {ex.NAMES[k]: v for k, v in groups.items()},
        "unique_ids": len(set(ids)),
        "distinct_user_images": len(set(images)),
        "id_order_sha256": sha(ex.encoded(ids)),
        "matched_rows": {
            k: len(ids)
            for k in (
                "message_tool_projection",
                "input_ids_sha256",
                "supervision_spans",
                "k3_counts",
            )
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--index-only",
        action="store_true",
        help="Verify the AgenticFS state files against the accepted training indexes.",
    )
    if parser.parse_args().index_only:
        _, parts = ex.inputs()
        index = ex.agenticfs_index(parts)
        if (ex.FINAL / ex.INDEX).exists():
            need((ex.FINAL / ex.INDEX).read_bytes() == index)
        proof = verify_sources(parts, index)
        freeze(INDEX_RESULT, proof)
        print(proof["verified_state_files"], "verified AgenticFS files")
        return
    result = verify(ex.FINAL if ex.FINAL.exists() else ex.STAGE)
    freeze(RESULT, result)
    print(result["totals"])


if __name__ == "__main__":
    ex.run(main)
