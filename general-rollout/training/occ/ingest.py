"""Translate accepted projections. Check segmentation by reconstructing every original."""

import base64
import io
import json
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from training.reader import digest, fingerprint
from training.segments import validate_pairing

from . import PIN, check, compact, line, private, read, save, sha, upstream


def image_url(url):
    from PIL import Image

    header, data = url.split(",", 1)
    check(header.startswith("data:image/") and header.endswith(";base64"))
    raw = base64.b64decode(data, validate=True)
    with Image.open(io.BytesIO(raw)) as im:
        im.load()
        kind = im.format
        if im.mode.startswith("I;16") or im.mode == "I":
            im = im.convert("F").point(lambda x: x / 257).convert("L").convert("RGB")
            kind = None
        if kind not in ("PNG", "JPEG", "WEBP") or getattr(im, "is_animated", False):
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "PNG")
            kind, raw = "PNG", buf.getvalue()
    return f"data:image/{kind.lower()};base64," + base64.b64encode(raw).decode()


def message(m, masked):
    z = dict(m)
    content = m["content"]
    if isinstance(content, list):
        if all(x["type"] == "text" for x in content):
            z["content"] = "".join(x["text"] for x in content)
        else:
            z["content"] = [
                dict(
                    x,
                    image_url=dict(
                        x["image_url"], url=image_url(x["image_url"]["url"])
                    ),
                )
                if x["type"] == "image_url"
                else x
                for x in content
            ]
    if m["role"] == "assistant":
        if masked:
            z["mask"] = True
        z["content"] = z["content"] or ""
        reason = m.get("reasoning_content") or ""
        outer = re.fullmatch(
            r"\s*<(think|thinking)>(.*)</\1>\s*", reason, re.DOTALL | re.IGNORECASE
        )
        z["reasoning_content"] = outer[2] if outer else reason
        if not z.get("tool_calls"):
            z.pop("tool_calls", None)
        else:
            calls = []
            for call in z["tool_calls"]:
                fn = call["function"]
                args = fn["arguments"]
                if isinstance(args, str):
                    args = json.loads(args)
                check(isinstance(args, dict))
                calls.append(dict(call, function=dict(fn, arguments=compact(args))))
            z["tool_calls"] = calls
    return z


def project(ms, tools, meta, info):
    check(fingerprint([ms, tools]) == meta["id"])
    start = meta["retained_from"]
    check(0 <= start <= meta["target_start"] < meta["target_end"])
    messages = []
    for m in ms:
        messages.append(message(m, start < meta["target_start"]))
        start += int(m["role"] == "assistant")
    check(start == meta["target_end"])
    row = {
        "id": meta["id"],
        "question_id": info["question"],
        "trajectory_id": meta["original_id"],
        "messages": messages,
        "metadata": {k: info[k] for k in ("item", "batch", "policy")},
    }
    row["metadata"].update(
        {k: meta[k] for k in ("segment", "retained_from", "target_start", "target_end")}
    )
    if tools:
        row["tools"] = [
            dict(
                t,
                function={
                    k: w
                    for k, w in t["function"].items()
                    if k in {"name", "description", "parameters", "namespace"}
                },
            )
            for t in tools
        ]
    return row


def tracks(spec):
    path = Path(spec["file"])
    check(sha(path) == spec["sha256"])
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq

        def iterator():
            with pq.ParquetFile(path, page_checksum_verification=True) as stream:
                for batch in stream.iter_batches(batch_size=16, use_threads=False):
                    for row in batch.to_pylist():
                        yield (
                            row["id"],
                            row["dataset"],
                            json.loads(row["messages"]),
                            json.loads(row["tools"]),
                        )
    else:

        def iterator():
            with path.open("rb") as stream:
                for raw in stream:
                    row = json.loads(raw)
                    yield row["id"], row["dataset"], row["messages"], row["tools"]

    it = iterator()
    for info in spec["records"]:
        h = info["source"]["id"]
        whole = []
        original_tools = None
        changes = []
        rows = []
        end = 0
        for i, meta in enumerate(info["segments"]):
            rid, dataset, ms, tools = next(it)
            check(
                rid == meta["id"]
                and dataset == info["name"]
                and meta["original_id"] == h
            )
            check(meta["segment"] == i and meta["target_start"] == end)
            validate_pairing(ms, tools)
            if i:
                check((tools != original_tools) == meta.get("tools_changed", False))
                if tools != original_tools:
                    changes.append(tools)
                skip = end - meta["retained_from"]
                offset = [j for j, m in enumerate(ms) if m["role"] == "assistant"][skip]
                if (
                    whole[-1]["role"] == "assistant"
                    and offset
                    and ms[offset - 1]["role"] == "user"
                ):
                    offset -= 1
                whole.extend(ms[offset:])
            else:
                original_tools = tools
                whole.extend(ms)
            end = meta["target_end"]
            rows.append(project(ms, tools, meta, info))
        tools = original_tools
        check(fingerprint([whole, tools]) == h and end == info["turns"])
        validate_pairing(whole, tools, changes)
        # Every visible assistant (including masked history) must match the original.
        expected = [message(m, False) for m in whole if m["role"] == "assistant"]
        for r in rows:
            a = r["metadata"]
            got = [
                {k: v for k, v in m.items() if k != "mask"}
                for m in r["messages"]
                if m["role"] == "assistant"
            ]
            check(got == expected[a["retained_from"] : a["target_end"]])
        yield info, whole, tools, rows
    check(next(it, None) is None)


def audit(info, whole, tools, events):
    loader, spot, _, _ = upstream()
    h = info["source"]["id"]
    errors, cuts = events.get(
        h, ([False] * sum(m["role"] == "tool" for m in whole), [])
    )
    check(sum(errors) == info["tool_errors"] and len(cuts) == info["compact"])
    flags = iter(errors)
    ms = [dict(m, is_error=next(flags)) if m["role"] == "tool" else m for m in whole]
    check(next(flags, None) is None)
    value = {
        "id": h,
        "tools": tools,
        "messages": ms,
        "stop_reason": info["stop"],
        "metadata": {"compact_turn_indices": cuts},
    }
    traj = loader._normalize_jsonl_row(value, Path("original.jsonl"), 1)
    turns = traj["turns"]
    check(
        len(turns) == len(whole) and not traj["parse_errors"] and traj["record_id"] == h
    )
    signals, metrics = spot.spot_check_trajectory(traj)
    # Details can contain arbitrary model text. Keep evidence positions and non-text context.
    reviews = []
    for x in signals:
        t = x["turn"]
        after = turns[t + 1 :] if t >= 0 else turns
        reviews.append(
            {
                "tag": x["tag"],
                "check": x["check"],
                "turn": t,
                "later_success": any(
                    w["role"] == "tool" and not w["is_error"] for w in after
                ),
                "later_calls": sum(len(w["tool_calls"]) for w in after),
                "later_answer": any(
                    w["role"] == "assistant"
                    and w["content"].strip()
                    and not w["tool_calls"]
                    for w in after
                ),
            }
        )
    return {
        "id": h,
        "item": info["item"],
        "turns": len(whole),
        "compact": cuts,
        "errors": sum(errors),
        "answer_chars": len(turns[-1]["content"].strip()),
        "end": turns[-1]["role"],
        "stats": metrics["top_stats"],
        "signals": reviews,
        "stop": info["stop"],
    }


def validate_rows(payload):
    # Per-track validation preserves all occurrences, including beyond the CLI's five examples.
    from tempfile import TemporaryFile

    with TemporaryFile(dir="/dev/shm") as stream:
        fd = stream.fileno()
        stream.write(payload)
        stream.flush()
        return upstream()[2].validate_occ_file(Path(f"/proc/self/fd/{fd}"))


def ingest_part(root, entry, perform_audit):
    source = root / "inputs" / entry["file"]
    check(source.parent == root / "inputs" and sha(source) == entry["sha256"])
    spec = read(source)
    stage = private(root / "stage")
    target = stage / source.name
    if target.exists():
        done = read(target)
        check(
            done["input"] == entry["sha256"]
            and done["pin"] == PIN
            and sha(target.with_suffix(".jsonl")) == done["output"]
        )
        return len(done["tracks"])
    events = read(root / "events.json") if perform_audit else {}
    report = []
    tmp = target.with_suffix(".partial")
    with tmp.open("wb") as fp:
        for info, whole, tools, rows in tracks(spec):
            raw = b"".join(map(line, rows))
            evidence = validate_rows(raw)
            check(evidence["rows"] == len(rows))
            item = {
                "id": info["source"]["id"],
                "item": info["item"],
                "start": fp.tell(),
                "size": len(raw),
                "digest": digest(raw),
                "errors": evidence["errors"],
                "segments": len(rows),
            }
            if item["id"] in perform_audit:
                item["audit"] = audit(info, whole, tools, events)
            report.append(item)
            fp.write(raw)
    check(len(report) == entry["count"])
    tmp.replace(target.with_suffix(".jsonl"))
    save(
        target,
        {
            "input": entry["sha256"],
            "output": sha(target.with_suffix(".jsonl")),
            "pin": PIN,
            "tracks": report,
        },
    )
    return len(report)


def run(root, workers):
    manifest = read(root / "inputs/manifest.json")
    check(manifest["pin"] == PIN)
    upstream()
    seen = set()
    tasks = []
    for entry in sorted(
        manifest["parts"],
        key=lambda e: (
            -sum(
                len(i["segments"]) for i in read(root / "inputs" / e["file"])["records"]
            )
        ),
    ):
        ids = {
            i["source"]["id"] for i in read(root / "inputs" / entry["file"])["records"]
        }
        check(len(ids) == entry["count"])
        tasks.append((root, entry, ids - seen))
        seen.update(ids)
    check(len(seen) == manifest["unique"])
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(ingest_part, *args) for args in tasks]
        for job in as_completed(jobs):
            print("OCC inputs checked", job.result(), flush=True)
    audit_rows = {}
    errors = Counter()
    for entry in manifest["parts"]:
        for row in read(root / "stage" / entry["file"])["tracks"]:
            errors.update(row["errors"])
            if "audit" in row:
                check(row["id"] not in audit_rows)
                audit_rows[row["id"]] = row["audit"]
    check(audit_rows.keys() == seen)
    save(root / "audit.json", audit_rows)
    print("unique originals", len(seen), "format flags", dict(errors), flush=True)
