"""Publish V2 from the verified ten shards and materialize the seeded V3 mixture."""

import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from wave import configure

import effective
import readback
import summary
from backends import analysis_host
from batch import HERE, PRIVATE, root_for
from core.files import encoded, freeze, read, sha, write
from forecast import CATEGORIES, DOMAIN, LEGACY
from settlement import d, publish, require
from subscription import failure

V1 = d.V1
V2 = "2026-12-23-v2"
V3 = "2026-12-23-v3"
SEED = 20261223
EXCLUDE = {"docvqa", "infographicvqa", "chartqa", "textvqa"}
CHECKS = HERE / "checks"
SUP = "supervision_tokens"
SAMPLED = ("swe_rebench", "tmax")


def rank(scope, identity):
    return sha(f"{SEED}/{scope}/{identity}".encode())


def validate_release(version):
    proof = read(CHECKS / (version + ".json"))
    lock = read(CHECKS / (version + "-published.json"))
    require(proof["version"] == version == lock["release"])
    require(lock["shared"] and proof["reader"] == d.version())
    require(lock["original"] == d.original())
    hashes = lock["verified"]
    require(proof["hashes"] == {k: v for k, v in hashes.items() if k != "README.md"})
    for folder in (d.old.BASE / version, publish.SHARED / version):
        publish.check(folder, hashes)
    return proof


def copy_v2(a):
    """The K3 readback was done on the exact staged Parquet and index bytes."""
    base = PRIVATE / effective.NAME
    receipt = CHECKS / (effective.NAME + ".json")
    proof = read(receipt)
    require(a["name"] == proof["version"] == base.name)
    require(
        a["readback"] == sha(receipt.read_bytes()) and proof["reader"] == d.version()
    )
    publish.check(base, a["checks"]["verified"])
    require(len(proof["files"]) == 10 and len(proof["hashes"]) == 12)
    totals = proof["totals"]
    require(
        all(a["totals"].get(k, 0) == v for k, v in totals.items() if k != "unchanged")
    )
    require(
        totals["unchanged"] + sum(len(f["cuts"]) for f in proof["files"])
        == totals["tracks"]
    )
    require(
        set(proof["sources"]) == set(a["sources"])
        and set(proof["sources"]).isdisjoint(LEGACY)
    )
    stage = PRIVATE / V2
    if not os.path.lexists(d.old.BASE / V2):
        stage.mkdir(mode=0o700, exist_ok=True)
        d.protected(stage, 0o700)
        for name, h in proof["hashes"].items():
            src = base / name
            require(sha(src.read_bytes()) == h)
            write(stage / name, src.read_bytes())
            require(d.verify.file_hash(stage / name) == h)
    result = dict(
        proof,
        version=V2,
        staged_readback=a["readback"],
        collection=sha(encoded(a)),
        replacement=a["replacement"],
    )
    freeze(CHECKS / (V2 + ".json"), result)
    description = (
        "V2 为截至 2026 年 12 月 23 日的独立新增数据，包含十批替换和复判后全部入选示范。"
        "教师为 Gemini 4 Carbon，高思考档，服务默认采样。按来源使用原版规则、独立测试或模型判分。"
        "仅收录完整、满分、可回放且通过整轨筛选的示范。已包含补采和恢复入选的轨迹。"
        "使用混合版 V3 时请勿重复叠加 V2。"
    )
    publish.publish(result, publish.doc(result, DOMAIN, d.names, description))
    return validate_release(V2)


def load_parts():
    # Read only final training indexes. The original scores and screening stay locked.
    v1 = d.inputs()
    _, v2, _, _ = effective.reconcile()
    require(list(v1) == list(v2) and len(v2) == 10)
    return {V1: v1, V2: v2}


def verify_unique(rows):
    ids = defaultdict(set)
    for x in rows:
        src = d.source(x)
        for key in (
            "id",
            "session_id",
            "task_id",
            "agenticfs_path",
            "case_sha256",
            "token_sha256",
        ):
            v = src[key] if key in src else x[key]
            require(v and v not in ids[key])
            ids[key].add(v)
    return {k: sha(encoded(sorted(v))) for k, v in ids.items()}


def allocation(parts):
    pools = defaultdict(list)
    old = {}
    new = {}
    for version, shards in parts.items():
        groups = defaultdict(Counter)
        rows = [x for values in shards.values() for x in values]
        verify_unique(rows)
        for x in rows:
            k = x["item"]
            if k in EXCLUDE:
                require(version == V1)
                continue
            require((k in LEGACY) == (version == V1) and k in DOMAIN)
            groups[k].update(tracks=1, supervision_tokens=x["k3"][SUP])
            pools[k].append(x)
        if version == V1:
            old = dict(groups)
        else:
            new = dict(groups)
    require(set(old) == set(LEGACY) and len(new) == 25)
    classes = defaultdict(Counter)
    for k, stats in new.items():
        classes[DOMAIN[k]].update(stats)
    available, goal = summary.mixture(dict(old=old, sources=new, classes=classes))
    require(sum(goal.values()) == 80000000)
    selected = set()
    chosen = {}
    boundaries = {}
    for k, group in pools.items():
        if k in SAMPLED:
            group.sort(key=lambda x: rank("sample", x["projection_sha256"]))
            prefix = [0]
            for x in group:
                prefix.append(prefix[-1] + x["k3"][SUP])
            n = min(range(len(prefix)), key=lambda i: abs(prefix[i] - goal[k]))
            require(0 < n < len(group))
            boundaries[k] = dict(
                tracks=n,
                previous=prefix[n - 1],
                chosen=prefix[n],
                following=prefix[n + 1],
            )
            group = group[:n]
        chosen[k] = dict(
            tracks=len(group), supervision_tokens=sum(x["k3"][SUP] for x in group)
        )
        require(k in SAMPLED or available[k] == chosen[k][SUP] == goal[k])
        selected.update(x["projection_sha256"] for x in group)
    require(len(selected) == sum(v["tracks"] for v in chosen.values()))
    mixed = {}
    metadata = []
    for name in parts[V1]:
        inputs = []
        for version, shards in parts.items():
            for i, x in enumerate(shards[name]):
                if x["projection_sha256"] in selected:
                    inputs.append((version, i, x))
                else:
                    require(version == V1 and x["item"] in EXCLUDE | set(SAMPLED))
        inputs.sort(key=lambda z: rank("order", z[2]["projection_sha256"]))
        mixed[name] = [x for _, _, x in inputs]
        for idx, (version, i, x) in enumerate(inputs):
            metadata.append(
                dict(
                    version=version,
                    part=name,
                    source_track=i,
                    target_track=idx,
                    id=x["projection_sha256"],
                    dataset=d.names[x["item"]],
                    supervision_tokens=x["k3"][SUP],
                )
            )
    unique = verify_unique([x for group in mixed.values() for x in group])
    require(len(metadata) == len(selected))
    return (
        mixed,
        metadata,
        dict(
            seed=SEED,
            sampling="SHA256(seed/sample/id), nearest cumulative prefix per source",
            order="SHA256(seed/order/id), stable within part, complete tracks",
            exclude=sorted(EXCLUDE),
            available=available,
            goal=goal,
            chosen=chosen,
            boundaries=boundaries,
            identity_hashes=unique,
        ),
    )


def records(file):
    with d.pq.ParquetFile(file, page_checksum_verification=True) as reader:
        require(reader.schema_arrow == d.old.SCHEMA)
        for group in reader.iter_batches(batch_size=48, use_threads=False):
            yield from group.to_pylist()


def combine(name, rows, parents, verified, stage):
    # Keep files small and retain the original shard number. Never split a track.
    wanted = {x["projection_sha256"] for x in rows}
    by_id = {}
    for version, shards in parents.items():
        code = V1 if version == V1 else effective.NAME
        receipt = PRIVATE / (code + "-proofs") / (name + ".json")
        d.protected(receipt, 0o600)
        src = d.old.BASE / version / name
        r = read(receipt)
        require(r["key"] == sha(d.compact([d.version(), shards[name]]).encode()))
        require(
            r["sha256"] == verified[version]["hashes"][name] == d.verify.file_hash(src)
        )
        stream = records(src)
        for x, entry in zip(shards[name], r["rows"], strict=True):
            identity = x["projection_sha256"]
            values = []
            for j, (meta, proof) in enumerate(entry[1]):
                row = next(stream)
                require(
                    row["id"] == meta["id"] and row["dataset"] == d.names[x["item"]]
                )
                require(meta["segment"] == j and meta["original_id"] == identity)
                values.append(row)
            if identity in wanted:
                require(identity not in by_id and values)
                by_id[identity] = (entry, values)
        require(next(stream, None) is None)
    require(by_id.keys() == wanted)
    out = stage / name

    def ordered():
        for x in rows:
            yield from by_id[x["projection_sha256"]][1]

    if not os.path.lexists(out):
        tmp = out.with_suffix(".partial")
        require(not tmp.is_symlink())
        with d.pq.ParquetWriter(
            tmp,
            d.old.SCHEMA,
            compression="zstd",
            compression_level=6,
            use_dictionary=["dataset"],
            write_statistics=["id", "dataset"],
            write_page_checksum=True,
        ) as writer:
            from itertools import batched

            for chunk in batched(ordered(), 48):
                writer.write_table(
                    d.pa.Table.from_pylist(list(chunk), schema=d.old.SCHEMA),
                    row_group_size=48,
                )
        d.protected(tmp, 0o600)
        require(not os.path.lexists(out))
        tmp.rename(out)
    d.protected(out, 0o600)
    for a, b in zip(ordered(), records(out), strict=True):
        require(a == b)
    return dict(
        rows=[by_id[x["projection_sha256"]][0] for x in rows],
        sha256=d.verify.file_hash(out),
    )


def mixture(parents, verified, selection):
    mixed, meta, distribution = selection
    stage = PRIVATE / V3
    if os.path.lexists(d.old.BASE / V3):
        stage = d.old.BASE / V3
    else:
        stage.mkdir(mode=0o700, exist_ok=True)
    d.protected(stage, 0o700)
    refs = {}
    for name, rows in mixed.items():
        refs[name] = combine(name, rows, parents, verified, stage)
        print("assembled", name, len(rows), flush=True)
    originals = [d.source(x) for rows in mixed.values() for x in rows]
    segments = []
    for record, (x, (audit, seq)) in zip(
        meta,
        (
            (x, entry)
            for name, rows in mixed.items()
            for x, entry in zip(rows, refs[name]["rows"], strict=True)
        ),
        strict=True,
    ):
        require(record["id"] == x["projection_sha256"])
        record.update(segment_start=len(segments), segments=len(seq))
        segments.extend(pair[0] for pair in seq)
    for name, records_ in [(d.old.INDEX, originals), (d.SEGMENTS, segments)]:
        data = b"".join((d.compact(z) + "\n").encode() for z in records_)
        if stage == PRIVATE / V3:
            write(stage / name, data)
        require((stage / name).read_bytes() == data)
    roster = CHECKS / (V3 + "-tracks.jsonl")
    write(roster, b"".join((d.compact(z) + "\n").encode() for z in meta))
    manifest = dict(
        distribution,
        parents={k: sha(encoded(v)) for k, v in verified.items()},
        tracks=len(originals),
        segments=len(segments),
        track_index=sha(roster.read_bytes()),
        generator=sha(Path(__file__).read_bytes()),
    )
    freeze(CHECKS / (V3 + "-mix.json"), manifest)
    d.bundle()
    proof = readback.readback(d, stage, mixed, refs)
    require(set(proof["sources"]) == set(distribution["chosen"]))
    for k, stat in distribution["chosen"].items():
        require(all(proof["sources"][k][m] == v for m, v in stat.items()))
    require(
        all(
            Counter(proof["sources"][k]) == Counter(v)
            for k, v in verified[V2]["sources"].items()
        )
    )
    desc = (
        f"V3 独立包含全部 {V2} 和按原轨选取的 {V1}，无需再叠加任一父版本。沿用两版的 Gemini 4 Carbon 轨迹、原判分与整轨筛选。"
        "旧版保留 Arena，排除 DocVQA、InfographicVQA、ChartQA、TextVQA。目标约 80M 有效监督 tokens。"
        "其余来源全量保留，仅对旧 SWE-rebench 与 TMax 无放回抽样，使软件工程与终端的合计预算在两类间按 14 比 13 分配。"
        f"以 {SEED} 为种子，各来源按 SHA-256(`{SEED}/sample/原轨指纹`) 升序取累计监督量最接近预算的前缀，同距时取较短前缀。"
        f"沿用父版本分片序号，片内按 SHA-256(`{SEED}/order/原轨指纹`) 升序混排，原轨内按段序排列。"
    )
    doc = publish.doc(proof, DOMAIN, d.names, desc).replace(
        "每个分片对应一批。".encode(), "每个分片混合两版对应批次的入选原轨。".encode()
    )
    publish.publish(proof, doc)
    return validate_release(V3)


def run():
    configure()
    analysis_host.configure(read(root_for(1) / "runtime.json"))
    old = validate_release(V1)
    if sys.argv[1:] == ["supply"]:
        parts = load_parts()
        _, _, s = allocation(parts)
        print(
            "expected",
            s["boundaries"],
            sum(x[SUP] for x in s["chosen"].values()),
            sum(x["tracks"] for x in s["chosen"].values()),
        )
        return
    require(not sys.argv[1:])
    a = read(effective.OUT / "collection.json")
    summary.validate(a)
    new = copy_v2(a)
    parts = load_parts()
    data = allocation(parts)
    require((data[2]["available"], data[2]["goal"]) == summary.mixture(a))
    mix = mixture(parts, {V1: old, V2: new}, data)
    require(validate_release(V1) == old and validate_release(V2) == new)
    report = {}
    for version, proof in [(V1, old), (V2, new), (V3, mix)]:
        groups = defaultdict(Counter)
        for k, c in proof["sources"].items():
            groups[DOMAIN.get(k, "多模态理解")].update(c)
        require(sum(groups.values(), Counter()) == proof["totals"])
        require(
            set(groups)
            == set(CATEGORIES) | ({"多模态理解"} if version == V1 else set())
        )
        report[version] = dict(
            totals=proof["totals"],
            categories=groups,
            sources=proof["sources"],
            readback=sha(encoded(proof)),
            published=sha((CHECKS / (version + "-published.json")).read_bytes()),
        )
    freeze(
        CHECKS / "versions.json",
        dict(
            versions=report,
            mixture=sha((CHECKS / (V3 + "-mix.json")).read_bytes()),
            training_started=False,
        ),
    )
    print(
        "verified releases",
        [(k, v["totals"]["tracks"], v["totals"][SUP]) for k, v in report.items()],
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:] == ["supply"]:
            run()
        else:
            with d.protect():
                run()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
