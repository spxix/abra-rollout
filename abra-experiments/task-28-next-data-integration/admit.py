"""Build immutable, evidence-bound Task-28 pools. Never expose publisher completions."""

import collections
import json
import os
import re
import sys
import tarfile
from pathlib import Path

from core import pool
from core.files import encoded, freeze, read, sha, write
import isolation as guard
from filters import reject
from freeze import digest
from blacklist import require

HERE = guard.HERE
RAW = guard.ROOT / ".data/raw" / HERE.name
DATA = guard.OUT.parent
SOURCE = HERE / "sources"
SEED = 20261221


def hf(key):
    meta = read(SOURCE / key / "data.json")
    repo = read(SOURCE / key / "hub.json")
    require(meta["revision"] == repo["revision"])
    for name, record in meta["files"].items():
        path = RAW / "hf" / repo["repo"] / name
        require(digest(path) == record["sha256"])
        yield path


def archive(key):
    meta = read(SOURCE / key / "git.json")
    path = RAW / key / (meta["revision"][:8] + ".tar.gz")
    require(digest(path) == meta["sha256"])
    return tarfile.open(path)


def release(key, suffix):
    with archive(key) as obj:
        (member,) = [x for x in obj if x.isfile() and x.name.endswith("/" + suffix)]
        return json.load(obj.extractfile(member))


def sand(*, full=False):
    (path,) = hf("sand")
    records = read(path)
    require(len(records) == 500)
    for item in records:
        text = item["problem"]
        solution = item["solution"]
        boxed = []
        for match in re.finditer(r"\\boxed\s*\{", solution):
            depth = 1
            for i in range(match.end(), len(solution)):
                if solution[i] == "{":
                    depth += 1
                if solution[i] == "}":
                    depth -= 1
                if not depth:
                    boxed.append(solution[match.end() : i].strip())
                    break
        if (
            not boxed
            or not all(boxed)
            or len(boxed) != solution.count(r"\boxed")
            or len(set(boxed)) != 1
            or not full
            and re.search(
                r"(?i)\b(?:prove|show that|give an example|all possible values|construct|proof)\b",
                text,
            )
        ):
            yield "missing_ambiguous_or_open"
            continue
        yield (
            dict(
                prompt=text,
                reference=dict(answer=boxed[0]),
                family=guard.normal(text),
                origin=str(item["id"]),
                stratum=item["branch"],
            ),
            [solution],
        )


def filter_rows(name, stream, *, matcher=None, defer_dedup=False, allow_empty=False):
    match = matcher or guard.matches
    excluded = collections.Counter()
    candidates = []
    seen = set()
    total = 0
    for record in stream:
        total += 1
        if isinstance(record, str):
            excluded[record] += 1
            continue
        row, extra = record
        prompt = row["prompt"]
        reason = reject(prompt)
        # Excel column labels can look like A/B answer options to the text-only gate.
        if (
            name == "sheetcopilot"
            and reason == "choice_or_ambiguous"
            and re.search(r"(?i)\bcolumns?\b", prompt)
        ):
            reason = reject(re.sub(r"\b([A-Z]):", r"column_\1:", prompt))
        aggregate = "\n".join([prompt, *extra])
        if not reason and (
            guard.CODE.search(aggregate)
            or re.search(
                r"(?i)\b(?:HLE[- ]Diamond|Humanity.s Last Exam|MMMU|DeepSWE|IFBench|BrowseComp|OfficeQA|AutomationBench|AA-LCR|AA-Omniscience|ArXivMath|Apex 2025|arxiv[: ]+\d{4}\.|Treasury Bulletin)\b",
                aggregate,
            )
        ):
            reason = "source_or_safety"
        if reason:
            excluded[reason] += 1
            continue
        identity = sha(encoded([name, row.pop("origin")]))
        row["id"] = name + "-" + identity[:24]
        row["family"] = sha(row["family"].encode())
        require(identity not in seen)
        seen.add(identity)
        # Original payment metadata is checked separately for topic and always included in matching.
        if name == "appworld" and "db_matches" in row:
            extra = [*extra, *row.pop("db_matches")]
        candidates.append((row, extra))
    pending = []
    for pos in range(0, len(candidates), 64):
        part = candidates[pos : pos + 64]
        flags = match([(x["prompt"], texts) for x, texts in part])
        for (row, extra), bits in zip(part, flags, strict=True):
            if any(bits):
                excluded[("old", "blacklist", "documents")[bits.index(1)]] += 1
            else:
                pending.append((row, extra))
    groups = set()
    retained = []
    for row, extra in sorted(pending, key=lambda x: sha(encoded([SEED, x[0]["id"]]))):
        identities = {row["family"], *guard.keys(row["prompt"])}
        if not defer_dedup and not groups.isdisjoint(identities):
            excluded["same_family"] += 1
            continue
        groups.update(identities)
        retained.append((row, extra))
    require(
        len(retained) + sum(excluded.values()) == total and (allow_empty or retained)
    )
    # Full second pass also binds the exact question material used at solve time.
    for pos in range(0, len(retained), 64):
        checks = match(
            [(row["prompt"], extra) for row, extra in retained[pos : pos + 64]]
        )
        require(not any(any(flags) for flags in checks))
    return [row for row, _ in retained], dict(
        raw=total, excluded=dict(excluded), accepted=len(retained), rescan_hits=0
    )


def pack(rows):
    data = bytearray()
    index = bytearray()
    for row in rows:
        raw = (
            json.dumps(
                row,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode()
        index.extend(
            pool.ENTRY.pack(
                len(data),
                len(raw),
                bytes.fromhex(sha(raw)),
                bytes.fromhex(sha(row["id"].encode())),
            )
        )
        data.extend(raw)
    return bytes(data), bytes(index)


def build(name, loader, key):
    guard.init()
    rows, summary = filter_rows(name, loader())
    data, index = pack(rows)
    again, proof = filter_rows(name, loader())
    require(pack(again) == (data, index) and proof == summary)
    receipt = (
        SOURCE
        / key
        / next(
            k
            for k in ("data.json", "git.json", "pypi.json")
            if (SOURCE / key / k).exists()
        )
    )
    summary.update(
        release=read(receipt)["revision"],
        source=digest(receipt),
        seed=SEED,
        blacklist=guard.CATALOG["blacklist_sha256"],
        historical=digest(HERE / "checks/historical.json"),
        comparison=digest(HERE / "checks/matching.json"),
        rebuild_equal=True,
        sha256=sha(data),
        index_sha256=sha(index),
        bytes=len(data),
        strata=dict(collections.Counter(x["stratum"] for x in rows)),
    )
    path = DATA / "prepared" / name
    write(path / "rows.bin", data)
    write(path / "index.idx", index)
    freeze(HERE / "checks" / (name + ".json"), summary)
    print(name, summary["raw"], summary["excluded"], summary["accepted"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    build("sand_math", sand, "sand")
