"""Materialize the accepted projections only. Run with the rollout data environment."""

import fcntl
import gzip
import json
import os
import shlex
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import batches
import pyarrow as pa
import pyarrow.parquet as pq
import training
from backends import analysis_host
from batches import HERE, PRIVATE, WORK, checked, encoded, need, sha
from training.reader import fingerprint

VERSION = "2026-12-16-v1"
INDEX = "agenticfs-index.jsonl"
NAMES = {
    "swe_rebench": "SWE-rebench",
    "tmax": "TMax",
    "science_open": "Nemotron Science（无工具）",
    "science_python": "Nemotron Science（可用 Python）",
    "dr_tulu2_web": "DR Tulu 2 Web",
    "dr_tulu2_finance": "DR Tulu 2 Finance",
    "deepmath": "DeepMath",
    "nemotron_if": "Nemotron IF",
    "ifevalg": "IFEvalG",
    "arena": "Arena",
    "deepcoder": "DeepCoder",
    "workplace": "Nemotron Workplace",
    "docvqa": "DocVQA",
    "infographicvqa": "InfographicVQA",
    "chartqa": "ChartQA",
    "textvqa": "TextVQA",
}
BASE = WORK.parent / "general-rollout-traj" / "legacy"
STAGE = PRIVATE / VERSION
FINAL = BASE / VERSION
MANIFEST = HERE / "t16-b05/checks/cumulative.json"
PIN = "15af104a0470c4a1b83f4854cb329ff114b236dd91553fd45d3562e51b9a3cb7"
SCHEMA = pa.schema(
    [
        pa.field(name, typ, nullable=False)
        for name, typ in zip(
            ("id", "dataset", "messages", "tools"),
            (pa.string(), pa.string(), pa.json_(), pa.json_()),
            strict=True,
        )
    ]
)
GROUP = 48


def protected(path, mode):
    need(
        path.resolve() == path
        and path.stat().st_uid == os.getuid()
        and path.stat().st_mode & 0o777 == mode,
        "permissions",
    )


@contextmanager
def exclusive():
    os.umask(0o077)
    batches.protect()
    protected(PRIVATE, 0o700)
    with (PRIVATE / (VERSION + ".lock")).open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def inputs(version=None):
    manifest = json.loads(checked(MANIFEST, PIN))
    roster = checked(HERE / "checks/frozen.jsonl", manifest["roster_sha256"])
    frozen = list(map(json.loads, roster.splitlines()))
    need(len({r[2] for r in frozen}) == len(frozen) == 10000)
    expected = [r for r in frozen if r[-1] is not None]
    version = version or training.version()
    parts, actual = {}, []
    for n, b in enumerate(manifest["batches"]):
        root = (batches.HISTORY + [HERE / k for k in batches.NAMES])[n]
        checks = root.parent / "checks/whole-v1" if not n else root / "checks"
        delivery = json.loads(checked(checks / "delivery.json", b["delivery_sha256"]))
        receipt = json.loads(checked(checks / "readback.json", b["readback_sha256"]))
        need(
            root.name == b["campaign"] and delivery["screen"]["version"] == b["screen"]
        )
        need(
            dict(
                **delivery["batches"][0],
                screen=b["screen"],
                delivery_sha256=b["delivery_sha256"],
            )
            == b
        )
        path = WORK / b["path"]
        protected(path, 0o600)
        raw = checked(path, b["sha256"])
        rows = []
        for i, r in enumerate(map(json.loads, raw.splitlines()), 1):
            need(
                r["selected"]
                and r["complete"]
                and r["archive_verified"]
                and r["replay_verified"]
            )
            need(
                r["version"] == version
                and r["teacher"]["model"] == "google/gemini-4-carbon"
            )
            need(sha(encoded(r["source"])) == r["source_sha256"])
            actual.append([root.name, b["screen"], r["sample_sha256"], r["item"], i])
            rows.append(
                {
                    k: r[k]
                    for k in (
                        "source",
                        "projection_sha256",
                        "item",
                        "token_sha256",
                        "spans",
                        "k3",
                        "trace",
                        "case_sha256",
                    )
                }
            )
        need(sha(encoded([r[2] for r in actual[-len(rows) :]])) == b["selected_order"])
        need(
            receipt
            == dict(
                sha256=b["sha256"],
                rows=len(rows),
                **{
                    k: sum(r["k3"][k] for r in rows)
                    for k in ("full_tokens", "supervision_tokens", "images")
                },
            )
        )
        parts[f"part-{n:05d}.parquet"] = rows
    need(len(parts) == 10 and actual == expected and len(actual) == 7146)
    for key in ("case_sha256", "projection_sha256", "token_sha256"):
        need(len({r[key] for rows in parts.values() for r in rows}) == len(actual))
    return manifest, parts


# Only the journal reader and join code are needed for export. The other mode
# accepts decoded Parquet values only, without source paths or reference labels.
REMOTE = """
import base64, gzip, io, json, pathlib, sys, tempfile, zipfile
with tempfile.TemporaryDirectory() as folder:
    bundle = base64.b64decode(sys.stdin.buffer.readline())
    with zipfile.ZipFile(io.BytesIO(bundle)) as z:
        z.extractall(folder)
    sys.path.insert(0, folder)
    import reader
    project = sys.argv[1] == "project"
    if not project:
        tok = reader.tokenizer(pathlib.Path(folder))
    with gzip.GzipFile(fileobj=sys.stdout.buffer, mode="wb", compresslevel=2) as out:
        for line in gzip.GzipFile(fileobj=sys.stdin.buffer, mode="rb"):
            if project:
                rows, _ = reader.source_rows(json.loads(line))
                messages, tools, trace = reader.project(rows)
                reader.check(not any(trace[k] for k in ("unpaired","redacted","thinking_mismatch")))
                result = [messages, tools]
            else:
                messages, tools = json.loads(line)
                ids, _, spans, counts = reader.encode(tok, messages, tools, verify=True)
                result = [reader.digest(ids.tobytes()), spans, counts]
            out.write((json.dumps(result, ensure_ascii=False, allow_nan=False,
                                  separators=(",",":")) + "\\n").encode())
"""


def compact(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def remote(values, *, project):
    bundle = training.bundle(screen=project).encode()
    data = "\n".join(map(compact, values)).encode()
    reply = analysis_host.ssh(
        "umask 077; python3 -B -c "
        + shlex.quote(REMOTE)
        + " "
        + ("project" if project else "encode"),
        bundle + b"\n" + gzip.compress(data, compresslevel=2),
    )
    return map(json.loads, gzip.decompress(reply).splitlines())


def agenticfs_index(parts):
    """One direct link per accepted state file, in Parquet row order."""
    entries = []
    for rows in parts.values():
        for row in rows:
            source = row["source"]
            root = Path(source["path"])
            # The pinned release has a single state file per session.
            (name,) = source["sources"]
            need(source["verified"] and root.is_relative_to("/mnt/agenticfs/eval-pre"))
            need(root.parent.name == "sessions" and root.name == source["session"])
            need(
                ".." not in root.parts
                and Path(name).name == name
                and name.endswith(".jsonl")
            )
            entries.append(
                {
                    "id": row["projection_sha256"],
                    "dataset": NAMES[row["item"]],
                    "session_id": source["session"],
                    "task_id": source["task"],
                    "agenticfs_path": str(root / "state" / name),
                }
            )
    for key in ("id", "session_id", "task_id", "agenticfs_path"):
        need(len({x[key] for x in entries}) == len(entries) == 7146)
    return "".join(compact(x) + "\n" for x in entries).encode()


def materialize(group):
    pairs = remote((r["source"] for r in group), project=True)
    for row, (messages, tools) in zip(group, pairs, strict=True):
        need(isinstance(messages, list) and isinstance(tools, list))
        key = fingerprint([messages, tools])
        need(key == row["projection_sha256"])
        yield {
            "id": key,
            "dataset": NAMES[row["item"]],
            "messages": compact(messages),
            "tools": compact(tools),
        }


def export(part):
    name, rows = part
    path = STAGE / name
    # Acceptance rechecks every value, including resumed shards.
    if path.exists():
        protected(path, 0o600)
        return
    tmp = path.with_suffix(".partial")
    with pq.ParquetWriter(
        tmp,
        SCHEMA,
        compression="zstd",
        compression_level=6,
        use_dictionary=["dataset"],
        write_statistics=["id", "dataset"],
        write_page_checksum=True,
    ) as writer:
        for start in range(0, len(rows), GROUP):
            data = list(materialize(rows[start : start + GROUP]))
            writer.write_table(pa.Table.from_pylist(data, schema=SCHEMA))
    protected(tmp, 0o600)
    tmp.rename(path)
    print(name, len(rows), path.stat().st_size, flush=True)


def run(main):
    try:
        with exclusive():
            main()
    except Exception as exc:  # noqa: BLE001 - never expose private payloads on failure
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        raise SystemExit(1) from None


def main():
    need(not os.path.lexists(FINAL))
    STAGE.mkdir(mode=0o700, exist_ok=True)
    protected(STAGE, 0o700)
    manifest, parts = inputs()
    print(
        "verified indexes", len(parts), manifest["cumulative"]["readback"], flush=True
    )
    training.bundle(screen=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(export, parts.items()))


if __name__ == "__main__":
    run(main)
