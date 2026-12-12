"""Derive the active training inventory from immutable, verified round-three pools."""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
G = HERE.parents[2] / "general-rollout"
sys.path.insert(0, str(G))
from core.files import encoded, read, sha, write
from benchmarks._closed import digest, selected_pool


def require(ok):
    if not ok:
        raise ValueError("active pool evidence mismatch")


def restrict(path, coverage, enabled):
    require(
        enabled
        and len(set(enabled)) == len(enabled)
        and set(enabled) <= coverage.keys()
    )
    counts = Counter()
    seen = set()
    kept = bytearray()
    with path.open("rb") as stream:
        for line in stream:
            row = json.loads(line)
            require(row["id"] not in seen)
            seen.add(row["id"])
            counts[row["split"]] += 1
            if row["split"] in enabled:
                kept.extend(line)
    require(counts == coverage)
    return bytes(kept), {k: counts[k] for k in enabled}


def classification(old, enabled):
    source = old.parent / "dr_tulu2_candidates.jsonl"
    require(digest(source) == read(HERE / "round3/dr_tulu2.json")["sha256"])
    db = old.parents[2] / "data/round3-screen/dr_tulu2/labels.db"
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
        labels = dict(conn.execute("select id, status from labels"))
    counts = Counter()
    with source.open("rb") as stream:
        for row in map(json.loads, stream):
            status = labels.pop(row["id"])
            if row["split"] in enabled:
                counts[status] += 1
    require(not labels)
    return dict(counts)


def inventory(bind=False):
    blacklist = digest(HERE / "blacklist.json")
    pools = {}
    excluded = {}
    for proof in sorted((HERE / "round3").glob("*-verified.json")):
        name = proof.name.removesuffix("-verified.json")
        p = read(proof)
        source = G / "benchmarks" / name / "source.json"
        lock = read(source)
        require(lock.get("pool_version") == "round3" and "pilot_sha256" not in lock)
        require(p["blacklist_sha256"] == blacklist and p["rescan_hits"] == 0)
        entry = {k: p[k] for k in ("accepted", "sha256", "coverage", "rescan_hits")}
        if name == "dr_tulu2":
            old = selected_pool(name, dict(lock, accepted_sha256=p["sha256"]))
            data, coverage = restrict(old, p["coverage"], lock["active_splits"])
            h = sha(data)
            dest = old.with_name(f"{name}-accepted-{h}.jsonl")
            excluded[name] = {
                k: v for k, v in p["coverage"].items() if k not in coverage
            }
            entry.update(
                accepted=sum(coverage.values()),
                coverage=coverage,
                sha256=h,
                subset_of_sha256=p["sha256"],
                classification=classification(old, coverage),
            )
            require(entry["classification"]["KEEP"] == entry["accepted"])
            if bind:
                write(dest, data)
                lock["accepted_sha256"] = h
                binding = source, lock
            require(digest(dest) == h)
        else:
            selected_pool(name, lock)
        require(lock["accepted_sha256"] == entry["sha256"])
        pools[name] = entry
    require(len(pools) == 12 and "dr_tulu2" in pools)
    result = dict(
        accepted=sum(p["accepted"] for p in pools.values()),
        blacklist_sha256=blacklist,
        suspended=excluded,
        pools=pools,
    )
    target = HERE / "active.json"
    if bind:
        write(binding[0], encoded(binding[1]), replace=True)
        write(target, encoded(result), replace=True)
    require(read(target) == result)
    print(len(pools), result["accepted"], pools["dr_tulu2"]["coverage"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", action="store_true")
    inventory(parser.parse_args().bind)
