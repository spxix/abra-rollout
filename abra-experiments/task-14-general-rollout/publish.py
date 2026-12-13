"""Verify the complete private classification ledger and publish one append-only view."""

import collections
import hashlib
import json
import os
import sqlite3
import traceback

from classify import criteria, eligible, labels, payload, prior, reuse
from core import assets, ledger
from core.files import encoded, freeze, read, sha, write
from core.pool import DATA, ENTRY, records
from deepmath import (
    BLACKLIST,
    CATALOG,
    DEST,
    JUDGE,
    OLD,
    OLD_POOL,
    PARSED,
    POLICY,
    SOURCE,
    WORK,
    band,
    blacklist,
    candidates,
    check,
    digest,
)


def decisions():
    check(
        read(WORK / "protocol.json")
        == dict(
            source=digest(SOURCE),
            parsed=digest(PARSED),
            judge=JUDGE,
            policy=POLICY,
            single=sha(criteria.encode()),
            effort="none",
            maximum=4096,
            temperature=0,
        )
    )
    review = dict(reuse())
    result = {k: v for k, (v, _) in prior().items()}
    calls = collections.Counter()
    usage = collections.Counter()
    evidence = hashlib.sha256()
    with sqlite3.connect(f"file:{WORK}/classify.db?mode=ro", uri=True) as db:
        by_seq = collections.defaultdict(dict)
        for k, v, seq in db.execute("select id,label,seq from labels"):
            check(k in review and v in labels and k not in result)
            by_seq[seq][k] = v
            result[k] = v
        for row in db.execute(
            "select seq,hash,ids,started,ended,state,stats from calls order by seq"
        ):
            seq, h, keys, start, end, state, stats = row
            check(state != "reserved")
            keys = json.loads(keys)
            g = [(k, review[k]) for k in keys]
            check(
                h == sha(payload(g, False))
                or (len(g) == 1 and h == sha(payload(g, True)))
            )
            found = by_seq.pop(seq, {})
            check(
                (set(found) == set(keys) and len(found) == len(keys))
                if state == "ok"
                else not found
            )
            calls[state] += 1
            for k, v in json.loads(stats or "{}").items():
                if k not in ("http", "request_sha256"):
                    usage[k] += v
                    usage[k + "_observations"] += 1
            evidence.update(encoded([row, sorted(found.items())]))
        check(not by_seq and result.keys() == eligible())
    return result, dict(
        reused=len(result) - len(review),
        new=len(review),
        calls=calls,
        usage=usage,
        requests_sha256=evidence.hexdigest(),
        policy=POLICY,
        single_policy=sha(criteria.encode()),
    )


def verify():
    result, audit = decisions()
    block = blacklist()
    from dedup import windows

    counts = collections.defaultdict(collections.Counter)
    prompts = set()
    old = hashlib.sha256()
    accepted = hashlib.sha256()
    n = 0
    for r, line in candidates():
        label = result.pop(r["id"], "unparseable")
        counts[band(r["difficulty"])][label] += 1
        if label != "KEEP":
            continue
        text = "\n" + r["prompt"]
        check(
            r["difficulty"] >= 3
            and not block.hits(text)
            and block.documents.isdisjoint(windows(text))
        )
        prompts.add(sha(r["prompt"].encode()))
        if r["difficulty"] >= 7:
            old.update(line)
        accepted.update(line)
        n += 1
    source = read(DEST / "source.json")
    parsed = read(DEST / "parse.json")
    for key, c in counts.items():
        check(
            sum(c.values()) == source["counts"][key]["indexed"]
            and c["unparseable"] == parsed["counts"][key]["unparseable"]
        )
    check(not result and old.hexdigest() == OLD_POOL["sha256"])
    proof = dict(
        **audit,
        accepted=n,
        source=digest(DEST / "source.json"),
        parse=digest(DEST / "parse.json"),
        prior_accepted=old.hexdigest(),
        counts=counts,
        distinct_prompt_hashes=len(prompts),
        rescan_hits=0,
        sha256=accepted.hexdigest(),
        blacklist=BLACKLIST,
    )
    freeze(DEST / "verified.json", proof)
    return proof


def publish(proof):
    # Never change any byte referenced by an older index. Incomplete tails block publication.
    store = DATA / "processed/records/deepmath.bin"
    folder = DATA / "pools/deepmath"
    check(
        all(
            not p.is_symlink() and p.stat().st_mode & 0o777 == mode
            for p, mode in [(folder, 0o700), (store.parent, 0o700), (store, 0o600)]
        )
    )
    known = {}
    with store.open("rb") as f:
        for raw in f:
            check(raw.endswith(b"\n"), "incomplete material store")
            known[sha(raw)] = f.tell() - len(raw)
    result, _ = decisions()
    view = bytearray()
    payload = bytearray()
    start = store.stat().st_size
    size = 0
    for r, raw in candidates():
        if result.get(r["id"]) != "KEEP":
            continue
        h = sha(raw)
        if h not in known:
            known[h] = start + len(payload)
            payload.extend(raw)
        view.extend(
            ENTRY.pack(
                known[h],
                len(raw),
                bytes.fromhex(h),
                hashlib.sha256(r["id"].encode()).digest(),
            )
        )
        size += len(raw)
    check(len(view) == proof["accepted"] * ENTRY.size)
    if payload:
        with store.open("ab") as f:
            check(f.tell() == start)
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    binding = dict(
        sha256=proof["sha256"],
        index_sha256=sha(view),
        count=proof["accepted"],
        bytes=size,
    )
    write(folder / (binding["sha256"] + ".idx"), bytes(view))
    for v in (OLD_POOL, binding):
        check(sum(len(line) for line in records("deepmath", v)) == v["bytes"])
    active = read(OLD / "active.json")
    cfg = read(CATALOG)
    check(active["blacklist_sha256"] == cfg["blacklist_sha256"] == BLACKLIST)
    for name, v in active["pools"].items():
        if name != "deepmath":
            check(
                cfg["pools"][name]["sha256"] == v["sha256"]
                and cfg["pools"][name]["count"] == v["accepted"]
            )
    count = proof["accepted"]
    active["accepted"] += count - OLD_POOL["count"]
    active["pools"]["deepmath"] = dict(
        accepted=count,
        sha256=proof["sha256"],
        coverage={"train": count},
        rescan_hits=0,
        proof_sha256=digest(DEST / "verified.json"),
    )
    freeze(DEST / "active.json", active)
    cfg["audit_sha256"] = digest(DEST / "active.json")
    cfg["pools"]["deepmath"].update(binding)
    lock = read(CATALOG.parents[1] / "benchmarks/deepmath/source.json")
    lock.update(accepted_sha256=proof["sha256"], pool_version="deepmath-3")
    cfg["sources"]["deepmath"] = sha(
        json.dumps(lock, sort_keys=True, separators=(",", ":")).encode()
    )
    write(CATALOG, encoded(cfg), replace=True)
    check(
        sum(1 for _ in records("deepmath", assets.binding("deepmath")["pool_index"]))
        == count
    )
    print(
        dict(accepted=count, pools=active["accepted"], audit=cfg["audit_sha256"]),
        flush=True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(WORK):
        try:
            publish(verify())
        except Exception as exc:
            print(
                type(exc).__name__,
                [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)],
            )
            raise SystemExit(1)
