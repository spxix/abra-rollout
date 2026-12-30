"""Preserve submitted records and sample uniformly from complete eligible populations."""

from collections import Counter
import fcntl, json, random, sys
from pathlib import Path
from sources import OUT, HERE, POOL, ROOT, secure, sha, save, read
from selection import Selection, DATASETS
from math_scope import objective, NAMES, BUILD, LEGACY
from core import campaign, ledger, allocation, controller, pool
from core.files import encoded, sha as digest, write
from rank import files, scan
from science import SENSITIVE
from backends.abra import require, now
from contextlib import ExitStack
from isolate import digest as text_hash

SEED = 39


def locked_snapshot():
    BUILD.mkdir(mode=0o700, exist_ok=True)
    secure(BUILD)
    with ExitStack() as stack:
        stack.enter_context(ledger.locked(HERE / "balance"))
        stack.enter_context(campaign.reservation_lock())
        lock = stack.enter_context((POOL / ".lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX)
        held = {}
        for key, name in NAMES.items():
            r = HERE / name
            b = r / (name + "-carbon")
            stack.enter_context(ledger.locked(r))
            allocations, _ = stack.enter_context(allocation.transaction(r))
            s = read(b / "status.json")
            (ds,) = s["holds"]
            require(read(b / "holds" / ds)["reason"] == "math_redraw")
            submitted = controller.receipts(b)
            rows = read(POOL / (name + ".index"))["rows"]
            require(
                sha(POOL / (name + ".index")) == sha(campaign.private(r) / "index.json")
            )
            used = [
                v["sample"]["case"]
                for x in submitted.values()
                for v in x["inputs"].values()
            ]
            require(len(used) == len(set(used)) == 800 - sum(s["waiting"].values()))
            require(set(used) <= {row["id"] for row in rows})
            marked = [row["id"] in used for row in rows]
            hashes = {rid: sha(b / "runs" / rid / "receipt.json") for rid in submitted}
            held[key] = dict(
                at=now(),
                index=sha(POOL / (name + ".index")),
                kept=len(used),
                pending=800 - len(used),
                manifest=read(b / "manifest.sha256"),
                receipts=digest(encoded(sorted(hashes.items()))),
                new_submissions_unconfirmed=s["unobserved"],
                slots=allocation.totals(allocations)["slots"],
            )
            save(
                BUILD / (key + ".snapshot"),
                dict(meta=held[key], marked=marked, receipts=hashes, rows=rows),
            )
        save(HERE / "math-hold.json", held)
        print(held, flush=True)


def evidence(m):
    return sum(
        bool(
            isinstance(t, str)
            and t.strip()
            and t.strip().lower() not in ("none", "nan", "null", "n/a")
        )
        for t in (m["oss_20b_medium_answer"] or [])
    )


def prior():
    keys = {
        tuple(r["input_key"])
        for p in (
            POOL / "t39-01-dr.index",
            POOL / "t39-04-sci266.index",
            POOL / "t39-05-spark.index",
            (
                OUT / "superseded-uniform" / ".data/pools" / HERE.name
                if (HERE / "uniform-release.json").exists()
                else POOL
            )
            / "t39-06-envfactory.index",
        )
        for r in read(p)["rows"]
    }
    for key in NAMES:
        snap = read(BUILD / (key + ".snapshot"))
        keys.update(
            tuple(r["input_key"])
            for r, keep in zip(snap["rows"], snap["marked"], strict=True)
            if keep
        )
    return keys


def source_group(source):
    if "stackexchange" in source.lower():
        return "Math StackExchange"
    if "aops" in source.lower() or "artofproblemsolving" in source.lower():
        return "AoPS"
    return "other"


def inventory(key):
    poly = key == "poly"
    paths, src = files(
        key, "normal/*.parquet" if poly else "data/*.parquet", 1 if poly else 12
    )
    c = Counter()
    stats = Counter()
    sel = Selection(key)
    sel.seen = prior()
    initial = sel.seen.copy()
    out = BUILD / (key + ".eligible")
    cols = None if poly else ["uuid", "problem", "expected_answer", "source", "subset"]
    with out.with_suffix(".part").open("wb") as dest:
        for path, i, r in scan(paths, cols, batch=256):
            c["raw"] += 1
            if i == 0:
                print(key, path.stem, c["raw"], flush=True)
            q = r["problem"]
            a = r["answer" if poly else "expected_answer"]
            original = []
            tier = 0
            if poly:
                m = r["metadata"]
                source_id = "polymath:" + str(r["id"])
                n = evidence(m)
                zero = m["oss_20b_medium_pass_rate"] == 0
                intact = bool(
                    (m["original_problem"] or "").strip()
                    and (m["original_solution"] or "").strip()
                    and not m["converted"]
                )
                stats["oss_zero"] += zero
                stats["oss_zero_empty"] += zero and n == 0
                stats["oss_zero_one_record"] += zero and n == 1
                stats["oss_zero_two_records"] += zero and n == 2
                stats["oss_zero_with_record_original"] += bool(zero and n and intact)
                stats["gemini_low_zero"] += m["gemini_3_flash_low_pass_rate"] == 0
                tier = 0 if zero and n and intact else 1 if zero and n else 2
                original = [m["original_problem"]] if m["original_problem"] else []
            else:
                source_id = r["uuid"]
                stats[source_group(r["source"])] += 1
                stats[r["subset"]] += 1
            if not (source_id and (q or "").strip() and (a or "").strip()):
                c["incomplete"] += 1
                continue
            if SENSITIVE.search(q):
                c["safety"] += 1
                continue
            goal = objective(q, a)
            if goal == "proof_only":
                c[goal] += 1
                continue
            # Both old waiting sets are open. The only active math exclusions are real submissions.
            checked = sel.screen(dict(prompt=q, source_id=source_id), original=original)
            if not checked:
                (reason,) = sel.c
                if (
                    reason == "same_input"
                    and (text_hash(q), text_hash("{}")) in initial
                ):
                    reason = "already_reserved_input"
                c[reason] += 1
                sel.c.clear()
                continue
            _, k = checked
            c["eligible"] += 1
            stats["tier_" + str(tier)] += 1
            stats["objective_" + goal] += 1
            dest.write(f"{paths.index(path)} {i} {tier} {k[0]}\n".encode())
    out.with_suffix(".part").rename(out)
    require(c["raw"] == (5897 if poly else 545431) and sum(c.values()) == 2 * c["raw"])
    save(
        BUILD / (key + ".inventory"),
        dict(
            source=src,
            counts=c,
            breakdown=stats,
            population=sha(out),
            reserved=digest(encoded(sorted(initial))),
            evaluation=sha(OUT / "eval.keys"),
            history=sha(OUT / "carbon-history.json"),
        ),
    )
    print(key, c, stats, flush=True)


def chosen(key, excluded):
    path = BUILD / (key + ".eligible")
    info = read(BUILD / (key + ".inventory"))
    require(
        sha(path) == info["population"]
        and info["reserved"] == digest(encoded(sorted(prior())))
    )
    n = read(BUILD / (key + ".snapshot"))["meta"]["pending"]
    candidates = []
    blocked = 0
    with path.open() as stream:
        for line in stream:
            j, i, t, h = line.split()
            if t != "0":
                continue
            if h in excluded:
                blocked += 1
                continue
            candidates.append((int(j), int(i)))
    require(len(candidates) >= n)
    return random.Random(SEED).sample(candidates, n), len(candidates), blocked


def draw(key):
    from core import assets

    poly = key == "poly"
    ds = DATASETS[key]
    wire = ds if poly else LEGACY
    name = NAMES[key]
    snap = read(BUILD / (key + ".snapshot"))
    old = snap["rows"]
    keep = snap["marked"]
    submitted = {r["id"] for r, yes in zip(old, keep) if yes}
    original = read(BUILD / (key + ".inventory"))
    src = original["source"]
    dest = BUILD / key
    dest.mkdir(mode=0o700, exist_ok=True)
    secure(dest)
    other = set()
    if not poly:
        other = {r["input_key"][0] for r in read(BUILD / "poly/index.json")["rows"]}
    order, n, blocked = chosen(key, other)
    wanted = set(order)
    paths, ref = files(
        key, "normal/*.parquet" if poly else "data/*.parquet", 1 if poly else 12
    )
    require(src == ref)
    c = Counter()
    waiting = {}
    groups = {}
    domain = {}
    lookup = {
        json.loads(line)["source_id"]: json.loads(line)["id"]
        for line in pool.records(ds, assets.binding(ds)["pool_index"])
        if json.loads(line)["id"] in submitted
    }
    require(len(lookup) == len(submitted))
    columns = (
        None
        if poly
        else ["uuid", "problem", "expected_answer", "source", "subset", "license"]
    )
    for path, i, r in scan(paths, columns, batch=512):
        where = (paths.index(path), i)
        ident = "polymath:" + str(r["id"]) if poly else r["uuid"]
        if ident not in lookup and where not in wanted:
            continue
        if poly:
            m = r["metadata"]
            topic = (
                m["problem_type"]
                .replace("\\text{", "")
                .replace("}", "")
                .replace("\\ ", " ")
                .strip()
            )
            group = ("normal", topic)
        else:
            group = (source_group(r["source"]), r["subset"])
        if ident in lookup:
            groups[lookup[ident]] = group
        if where not in wanted:
            continue
        q = r["problem"]
        a = r["answer" if poly else "expected_answer"]
        row = dict(prompt=q, reference=dict(question=q, answer=a), source_id=ident)
        orig = []
        if poly:
            require(
                evidence(m) > 0
                and m["oss_20b_medium_pass_rate"] == 0
                and not m["converted"]
                and m["original_problem"]
                and m["original_solution"]
            )
            orig = [m["original_problem"]]
            row.update(subject=m["problem_type"])
            row["reference"]["solution"] = r["solution"]
            c["actual_oss_records_" + str(evidence(m))] += 1
        else:
            row.update(
                offset=i, shard=path.name, license=r["license"], subset=r["subset"]
            )
        obj = objective(q, a)
        require(obj != "proof_only" and not SENSITIVE.search(q))
        c[obj] += 1
        waiting[where] = row, orig, group
    require(len(waiting) == len(order))
    sel = Selection(key)
    sel.seen = prior()
    for where in order:
        row, orig, group = waiting[where]
        require(sel.add(row, original=orig))
        groups[sel.meta[-1]["id"]] = group
    before = read(HERE / (key + ".json"))
    save(dest / "before.json", before)
    store = ROOT / ".data/processed/records" / (ds + ".bin")
    ix = ROOT / ".data/pools" / ds / (before["pool_sha256"] + ".idx")
    require(sha(ix) == before["index_sha256"])
    data = store.read_bytes()
    entries = list(pool.ENTRY.iter_unpack(ix.read_bytes()))
    first = len(data)
    blob = bytearray()
    idx = bytearray()
    total = 0
    h = __import__("hashlib").sha256()
    records = []
    distributions = {}
    seq = iter(zip(sel.rows, sel.meta, strict=True))
    signatures = {}
    for existing, issued, entry in zip(old, keep, entries, strict=True):
        if issued:
            offset, size, mat, identity = entry
            raw = data[offset : offset + size]
            meta = existing
            require(digest(raw) == existing["material_sha256"] == mat.hex())
        else:
            raw, r = next(seq)
            meta = dict(r, dataset=wire, item=wire)
            offset = first + len(blob)
            blob.extend(raw)
        cid = meta["id"]
        idx.extend(
            pool.ENTRY.pack(
                offset,
                len(raw),
                bytes.fromhex(meta["material_sha256"]),
                bytes.fromhex(text_hash(cid)),
            )
        )
        h.update(raw)
        total += len(raw)
        records.append(meta)
        cohort = "submitted" if issued else "random"
        signatures[cid] = cohort
        for label in (cohort, "all"):
            buckets = distributions.setdefault(
                label, dict(source=Counter(), branch_or_subset=Counter())
            )
            u, t = groups[cid]
            buckets["source"][u] += 1
            buckets["branch_or_subset"][t] += 1
    require(
        len(groups)
        == len(records)
        == len(signatures)
        == len({r["input_key"][0] for r in records})
        == 800
    )
    require(set(groups) == set(signatures))
    overlap = len(
        {r["input_key"][0] for r in old} & {r["input_key"][0] for r in records}
    )
    info = dict(
        **original,
        selection=800,
        seed=SEED,
        algorithm="Python random.Random(39).sample, publisher row order",
        submitted=len(submitted),
        sampled=len(order),
        overlap=overlap,
        waiting_overlap=overlap - len(submitted),
        prior_index=snap["meta"]["index"],
        candidate_count=n,
        cross_pool_overlap=blocked,
        objective_checks=c,
        distribution=distributions,
        sampled_order=digest(encoded(order)),
        input_sha256=digest(encoded(sorted(tuple(r["input_key"]) for r in records))),
        pool_sha256=h.hexdigest(),
        index_sha256=digest(idx),
    )
    save(dest / "audit.json", info)
    save(dest / "cohorts.json", dict(cohorts=signatures, groups=groups))
    save(
        dest / "offsets.json",
        dict(before=first, digest=digest(data), append=digest(blob)),
    )
    write(dest / "append.bin", blob)
    write(dest / "pool.idx", idx)
    audit = sha(dest / "audit.json")
    doc = read(POOL / (name + ".index"))
    doc["rows"] = records
    doc["sources"][wire] = audit
    save(dest / "index.json", doc)
    for label in {ds, wire}:
        source = dict(pool=label, revision=src["revision"], audit_sha256=audit)
        write(dest / (label + ".json"), encoded(source))
        save(
            dest / (label + ".entry"),
            dict(
                sha256=h.hexdigest(),
                index_sha256=digest(idx),
                count=800,
                bytes=total,
                source_sha256=digest(encoded(source)),
                audit_sha256=audit,
            ),
        )
    print(
        key,
        info["submitted"],
        info["sampled"],
        n,
        overlap,
        c,
        distributions["all"],
        flush=True,
    )


def install(key):
    ds = DATASETS[key]
    path = BUILD / key
    store = ROOT / ".data/processed/records" / (ds + ".bin")
    prev = read(path / "offsets.json")
    blob = (path / "append.bin").read_bytes()
    require(digest(blob) == prev["append"])
    with campaign.reservation_lock(), (POOL / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        secure(store)
        if store.stat().st_size == prev["before"]:
            require(sha(store) == prev["digest"])
            with store.open("ab") as f:
                f.write(blob)
        require(store.read_bytes()[prev["before"] :] == blob)
        audit = read(path / "audit.json")
        for label in {ds} if key == "poly" else {ds, LEGACY}:
            require(store.samefile(store.with_name(label + ".bin")))
            idx = ROOT / ".data/pools" / label / (audit["pool_sha256"] + ".idx")
            write(idx, (path / "pool.idx").read_bytes())
            secure(idx)
            require(
                sum(1 for _ in pool.records(label, read(path / (label + ".entry"))))
                == 800
            )
        print(key, "verified", audit["pool_sha256"], flush=True)


def verify():
    from core import assets

    excluded = set()
    for key in ("poly", "mathv4"):
        name = NAMES[key]
        order, count, blocked = chosen(key, excluded)
        audit = read(HERE / (key + ".json"))
        require(
            digest(encoded(order)) == audit["sampled_order"]
            and count == audit["candidate_count"]
            and blocked == audit["cross_pool_overlap"]
        )
        require(sha(BUILD / key / "index.json") == sha(POOL / (name + ".index")))
        raw = read(POOL / (name + ".index"))["rows"]
        snap = read(BUILD / (key + ".snapshot"))
        signed = {r["input_key"][0] for r in raw}
        require(len(signed) == 800 and not signed & excluded)
        expected = {}
        for line in (BUILD / (key + ".eligible")).read_text().splitlines():
            j, i, t, h = line.split()
            if h in signed and t == "0":
                expected[int(j), int(i)] = h
        require(
            [
                r["input_key"][0]
                for r, keep in zip(raw, snap["marked"], strict=True)
                if not keep
            ]
            == [expected[o] for o in order]
        )
        require(
            all(
                r == old
                for r, old, keep in zip(raw, snap["rows"], snap["marked"], strict=True)
                if keep
            )
        )
        ds = DATASETS[key]
        refs = {}
        for item in pool.records(ds, assets.binding(ds)["pool_index"]):
            r = json.loads(item)
            require(
                r["prompt"] == r["reference"]["question"]
                and r["reference"]["answer"].strip()
            )
            refs[r["source_id"]] = r["reference"]
        poly = key == "poly"
        paths, source = files(
            key, "normal/*.parquet" if poly else "data/*.parquet", 1 if poly else 12
        )
        require(source == audit["source"] and len(refs) == 800)
        cols = (
            ["id", "problem", "answer"]
            if poly
            else ["uuid", "problem", "expected_answer"]
        )
        for _, _, r in scan(paths, cols, batch=1024):
            source_id = "polymath:" + str(r["id"]) if poly else r["uuid"]
            if source_id in refs:
                ref = refs.pop(source_id)
                require(
                    ref["question"] == r["problem"]
                    and ref["answer"] == r["answer" if poly else "expected_answer"]
                )
                require(objective(ref["question"], ref["answer"]) != "proof_only")
        require(not refs)
        excluded.update(signed)
        print(key, "verified", count, len(order), len(signed), flush=True)


if __name__ == "__main__":
    dict(
        hold=locked_snapshot,
        inventory=inventory,
        draw=draw,
        install=install,
        verify=verify,
    )[sys.argv[1]](*sys.argv[2:])
