"""Pack admitted loose HF task trees privately, checking every pinned Git/LFS object."""

import collections
import concurrent.futures as cf
import fcntl
import hashlib
import io
import json
import os
import re
import tarfile
import threading
import time
from urllib.parse import quote

import requests

from blacklist import hf, require, rows
from filters import reject
from freeze import HERE, D, auth, digest, dump, metadata

REPO = "harness-hub/UltraTerminal"
LOCAL = threading.local()


def reason(row, blocked):
    if row["training_admissible"] is not True:
        return "not_admissible"
    if json.loads(row["source_record_json"]).get("split") != "train" or row[
        "usage"
    ] in ("held_out_eval", "quarantine_only"):
        return "held_out"
    if row["task_id"] in blocked:
        return "terminal_overlap"
    return reject(row["instruction"])


def admitted(stats):
    blocked = {r["id"] for r in rows(D / "blacklist/terminal.jsonl")}
    require(len(blocked) == 89)
    for split in ("knowledge_work", "hard", "cyber"):
        counts = stats[split] = collections.Counter()
        for row in rows(next(hf(REPO, "data/" + split, ".jsonl"))):
            counts["raw"] += 1
            why = reason(row, blocked)
            counts[why or "eligible"] += 1
            if not why:
                yield split, row


def body(sha, obj):
    if not hasattr(LOCAL, "session"):
        LOCAL.session = requests.Session()
    url = f"https://huggingface.co/datasets/{REPO}/resolve/{sha}/" + quote(
        obj["rfilename"]
    )
    for attempt in range(3):
        try:
            with LOCAL.session.get(url, headers=auth(), timeout=(12, 45)) as response:
                response.raise_for_status()
                data = response.content
            require(len(data) == obj["size"])
            if "lfs" in obj:
                require(hashlib.sha256(data).hexdigest() == obj["lfs"]["sha256"])
            else:
                require(
                    hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
                    == obj["blobId"]
                )
            return data
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def pack(row, sha, files, prior):
    task = row["task_id"]
    require(
        re.fullmatch(r"[a-zA-Z0-9_.-]+", task) and row["task_path"] == "tasks/" + task
    )
    require(
        row["task_repo"] == REPO
        and row["task_revision"] in (None, sha)
        and not row["bundle_archive"]
    )
    path = D / "ultra" / (task + ".tar")
    if path.exists() and prior and digest(path) == prior.get("sha256"):
        return prior
    tmp = path.with_suffix(".part")
    names = set()
    with tarfile.open(tmp, "w") as tar:
        for obj in sorted(files, key=lambda x: x["rfilename"]):
            n = obj["rfilename"].removeprefix(row["task_path"] + "/")
            require(
                not n.startswith("/") and ".." not in n.split("/") and n not in names
            )
            data = body(sha, obj)
            if n == "instruction.md":
                require(
                    data.decode().strip().splitlines()
                    == row["instruction"].strip().splitlines(),
                    "instruction",
                )
            entry = tarfile.TarInfo(n)
            entry.size = len(data)
            entry.mode = 0o755 if n.endswith(".sh") else 0o644
            tar.addfile(entry, io.BytesIO(data))
            names.add(n)
    require({"instruction.md", "task.toml", "tests/test.sh"} <= names)
    tmp.replace(path)
    return dict(sha256=digest(path), files=len(files))


def run():
    os.umask(0o077)
    (D / "ultra").mkdir(exist_ok=True)
    meta = metadata(REPO)
    by_task = collections.defaultdict(list)
    for obj in meta["siblings"]:
        parts = obj["rfilename"].split("/")
        if parts[0] == "tasks":
            by_task[parts[1]].append(obj)
    stats = {}
    eligible = [r for _, r in admitted(stats)]
    path = D / "ultra_manifest.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    for p in (D / "ultra_probes").glob("*.json"):
        item = json.loads(p.read_text())
        state.setdefault(item["id"], {k: item[k] for k in ("sha256", "files")})
    with cf.ThreadPoolExecutor(4) as ex:
        jobs = {
            ex.submit(
                pack, r, meta["sha"], by_task[r["task_id"]], state.get(r["task_id"])
            ): r["task_id"]
            for r in eligible
        }
        for future in cf.as_completed(jobs):
            task = jobs[future]
            try:
                state[task] = future.result()
            except Exception as exc:
                import traceback

                state[task] = dict(
                    error=type(exc).__name__,
                    line=traceback.extract_tb(exc.__traceback__)[-1].lineno,
                    reason="instruction_mismatch"
                    if isinstance(exc, ValueError) and str(exc) == "instruction"
                    else "archive_verification_failed",
                )
            dump(path, state)
            dump(
                HERE / "ultra.json",
                dict(
                    revision=meta["sha"],
                    splits=stats,
                    packed=sum("sha256" in v for v in state.values()),
                    errors=collections.Counter(
                        v["error"] for v in state.values() if "error" in v
                    ),
                    manifest_sha256=digest(path),
                ),
            )


if __name__ == "__main__":
    os.umask(0o077)
    with (D / "ultra.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run()
