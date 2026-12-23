"""Publish corrected releases from verified parents, scored deltas and sealed 1214 measurements."""

from delta import *
from collections import defaultdict
from core.files import write
from itertools import batched
from versions import d, publish, summary, CHECKS, PRIVATE, DOMAIN, V1
from pathlib import Path
import subprocess

V2 = v.V2
V3 = v.V3
MODEL = "deepseek-v4.1-flash-1214"
REV = "9f924cf54ada38653e7b678704fdbc1bcb47b708"
H = "projection_sha256"


def file_sha(p):
    return d.verify.file_hash(p)


def flat(parts):
    return [r for group in parts.values() for r in group]


def reconcile():
    require(
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=TREE).decode().strip()
        == REV
    )
    require(
        not subprocess.check_output(
            ["git", "status", "--porcelain", "--", "general-rollout"],
            cwd=TREE.parents[1],
        )
    )
    parents = read(OUT / "parents.json")
    require(file_sha(BASE / "parents.json") == parents["content"])
    prior = read(BASE / "parents.json")
    versions = prior["members"]
    stats = prior["results"]
    require(set(versions) == {V1, V2})
    for ver in versions:
        folder = CHECKS if ver == V1 else CHECKS / "before-json"
        receipt = folder / (ver + ".json")
        require(parents["versions"][ver] == file_sha(receipt))
        if ver == V1:
            v.validate_release(ver)
        else:
            # The sealed interim shards match the original V2 byte for byte.
            baseline = read(CHECKS / (v.effective.NAME + ".json"))
            require(read(receipt)["hashes"] == baseline["hashes"])
    prev = versions[v.V2]
    repl = read(CHECKS / "effective/replacements.json")
    membership = {}
    parts = {}
    changes = {}
    new_labels = {}
    for k in ALL:
        scores = read(OUT / (k + "-scores.json"))
        labels = Counter()
        for x in scores:
            h = x["sample_sha256"]
            row = read(BASE / "decisions" / k / (h + ".json"))
            require(h not in changes and sha(encoded(row)) == x["sha256"])
            require(
                x["prior"]["score"] == 0
                and row["result"] == x["result"]
                and row["stages"] == decisions.select(row)
            )
            require(
                row["evidence"]["parser"] == file_sha(TREE / "_answer_json.py")
                and row["evidence"]["adapter"] == file_sha(TREE / k / "__init__.py")
            )
            if k == "orbit" and "judge" in x["evidence"]:
                for file, hsh in x["evidence"]["judge"].items():
                    require(file_sha(BASE / "judge" / h / file) == hsh)
            ev = x["evidence"]
            affected = "parsed" in ev and not ev.get("bare")
            if not affected:
                require(x["prior"] == x["result"])
            labels["checked"] += 1
            if affected:
                labels[x["result"]["label"]] += 1
            changes[h] = dict(
                dataset=k,
                batch=x["batch"],
                affected=affected,
                prior=ev["prior"],
                decision=x["sha256"],
                score=row["score"],
                eligible=row["selected"],
                archive=row["archive_sha256"],
            )
        new_labels[k] = dict(labels)
    review = Counter()
    for n, (name, old) in enumerate(prev.items(), 1):
        base = v.root_for(n)
        index = PRIVATE / "effective" / base.name / "index.json"
        require(file_sha(index) == repl["indexes"][base.name])
        ids = [v.effective.key(x) for x in read(index)["rows"]]
        require(len(set(ids)) == len(ids) == 1000 and not set(ids) & membership.keys())
        membership.update({h: n for h in ids})
        rows = {r["sample_sha256"]: r for r in old}
        require(len(rows) == len(old))
        for k in ALL:
            folder = BASE / "screen" / k / post.VERSION / str(n)
            rep = read(folder / "report.json")
            review.update(rep["reasons"])
            review["requests"] += rep["requests"]
            for z in read(folder / "decisions.json"):
                x = changes[z["sample_sha256"]]
                require(
                    x["eligible"]
                    and "screen" not in x
                    and x["batch"] == n
                    and x["dataset"] == k
                )
                x.update(screen=z["action"], review=sha(encoded(z)))
            add = data(k, n)
            if not add:
                continue
            inspect(k, n)
            values = read(BASE / "measured" / f"{k}-{n}.parquet.json")["rows"]
            for r, m in zip(add, values, strict=True):
                h = r["sample_sha256"]
                x = changes[h]
                require(
                    h in ids
                    and h not in rows
                    and x["screen"] == "KEEP"
                    and x["score"] == 1
                    and x["eligible"]
                )
                require(
                    x["archive"] == r["archive_sha256"]
                    and x["decision"]
                    == sha(
                        encoded(
                            {key: value for key, value in r.items() if key != "source"}
                        )
                    )
                )
                require(m["original_id"] == r[H] and r[H] not in stats)
                stats[r[H]] = m
                x.update(added=True, supervision_tokens=sum(z[S] for z in m["parts"]))
                rows[h] = r
        parts[name] = [rows[h] for h in ids if h in rows]
        require(len(parts[name]) == len(rows))
    require(
        len(membership) == 10000
        and all(membership[h] == x["batch"] for h, x in changes.items())
    )
    require(
        all(
            x["eligible"] == ("screen" in x)
            and (x.get("screen") == "KEEP") == x.get("added", False)
            for x in changes.values()
        )
    )
    require(
        len(flat(parts))
        == len(flat(prev)) + sum(x.get("added", False) for x in changes.values())
    )
    require({x[H] for x in flat(prev)} <= {x[H] for x in flat(parts)})
    trace = dict(
        version=REV,
        denominator=len(membership),
        labels=new_labels,
        review=review,
        original_publication=parents["versions"][v.V2],
        replacements=file_sha(CHECKS / "effective/replacements.json"),
        originals=sha(encoded(sorted(membership))),
        changes=changes,
    )
    freeze(OUT / "corrections.json", trace)
    return versions, parts, stats, trace


def sample(old, new, stats):
    def tokens(x):
        return sum(z[S] for z in stats[x[H]]["parts"])

    pools = defaultdict(list)
    supply = defaultdict(Counter)
    for p in [old, new]:
        for r in flat(p):
            k = r["item"]
            if k in v.EXCLUDE:
                continue
            require((k in v.LEGACY) == (p is old))
            supply[k].update(tracks=1, supervision_tokens=tokens(r))
            pools[k].append(r)
    available = {k: s[S] for k, s in supply.items()}
    goal = {k: n for k, n in available.items() if k not in v.SAMPLED}
    # Allocate the old-source budget from the brief, keeping all 37 participating sources.
    remaining = 80000000 - sum(goal.values())
    weights = {k: round(v.LEGACY[k] * 100) for k in v.SAMPLED}
    goal["swe_rebench"] = round(
        remaining * weights["swe_rebench"] / sum(weights.values())
    )
    goal["tmax"] = remaining - goal["swe_rebench"]
    require(
        sum(goal.values()) == 80000000
        and all(0 < goal[k] <= available[k] for k in goal)
    )
    keep = set()
    boundaries = {}
    chosen = {}
    for k, group in pools.items():
        if k in v.SAMPLED:
            group.sort(key=lambda x: v.rank("sample", x[H]))
            prefix = [0]
            for x in group:
                prefix.append(prefix[-1] + tokens(x))
            size = min(range(len(prefix)), key=lambda i: abs(prefix[i] - goal[k]))
            boundaries[k] = dict(
                size=size,
                previous=prefix[size - 1] if size else None,
                chosen=prefix[size],
                following=prefix[size + 1] if size < len(group) else None,
            )
            group = group[:size]
        else:
            require(available[k] == goal[k])
        chosen[k] = dict(tracks=len(group), supervision_tokens=sum(map(tokens, group)))
        keep.update(x[H] for x in group)
    mixed = {}
    roster = []
    start = 0
    for name in old:
        take = []
        for ver, shards in [(V1, old), (V2, new)]:
            for i, x in enumerate(shards[name]):
                if x[H] in keep:
                    take.append((ver, i, x))
                else:
                    require(ver == V1 and x["item"] in v.EXCLUDE | set(v.SAMPLED))
        take.sort(key=lambda z: v.rank("order", z[2][H]))
        mixed[name] = [x for _, _, x in take]
        for j, (ver, i, x) in enumerate(take):
            count = len(stats[x[H]]["parts"])
            roster.append(
                dict(
                    version=ver,
                    part=name,
                    source_track=i,
                    target_track=j,
                    id=x[H],
                    dataset=d.names[x["item"]],
                    supervision_tokens=tokens(x),
                    segment_start=start,
                    segments=count,
                )
            )
            start += count
    require(len(keep) == len(roster) == sum(r["tracks"] for r in chosen.values()))
    require(
        set(chosen) == set(summary.TARGET)
        and all(x["tracks"] > 0 for x in chosen.values())
    )
    require(sum(r["version"] == V2 for r in roster) == len(flat(new)))
    receipt = CHECKS / (V3 + "-tracks.jsonl")
    write(receipt, b"".join((d.compact(x) + "\n").encode() for x in roster))
    manifest = dict(
        model=MODEL,
        seed=v.SEED,
        exclude=sorted(v.EXCLUDE),
        available=available,
        goal=goal,
        legacy_weights=weights,
        chosen=chosen,
        boundaries=boundaries,
        tracks=len(roster),
        segments=start,
        track_index=file_sha(receipt),
        parents={k: file_sha(CHECKS / (k + ".json")) for k in (V1, V2)},
        sampling="SHA256(seed/sample/id), nearest cumulative prefix, first minimum",
        order="SHA256(seed/order/id) within original part",
        identity_hashes=v.verify_unique(flat(mixed)),
    )
    freeze(CHECKS / (V3 + "-mix.json"), manifest)
    return mixed, manifest


def assemble(version, stage, parts, parents, stats):
    # Use only byte-checked source shards and preserve every complete segment sequence.
    roots = {}
    infos = {}
    for ver in parents:
        # V2 reads its pre-correction parent. V3 reads the corrected publication.
        source = v.effective.NAME if version == V2 and ver == V2 else ver
        root = (PRIVATE if source == v.effective.NAME else d.old.BASE) / source
        roots[ver] = root
        hashes = read(CHECKS / (source + ".json"))["hashes"]
        require(all(file_sha(root / f) == digest for f, digest in hashes.items()))
        infos[ver] = iter(
            map(json.loads, (root / d.SEGMENTS).read_bytes().splitlines())
        )
    meta = []
    for n, (name, group) in enumerate(parts.items(), 1):
        wanted = {x[H] for x in group}
        loaded = {}

        def get(rows, path, metadata):
            stream = v.records(path)
            for x in rows:
                h = x[H]
                found = []
                for z in stats[h]["parts"]:
                    m = next(metadata)
                    val = next(stream)
                    require(
                        m["original_id"] == h
                        and val["id"] == m["id"] == z["id"]
                        and val["dataset"] == d.names[x["item"]]
                    )
                    found.append((m, val))
                if h in wanted:
                    require(h not in loaded and found)
                    loaded[h] = found
            require(next(stream, None) is None)

        for ver, values in parents.items():
            get(values[name], roots[ver] / name, infos[ver])
        if version == V2:
            for k in ALL:
                rows = data(k, n)
                if not rows:
                    continue
                file = f"{k}-{n}.parquet"
                ref = read(BASE / "delta-proofs" / (file + ".json"))
                metadata = iter(p[0] for _, seq in ref["rows"] for p in seq)
                get(rows, BASE / "delta" / file, metadata)
                require(next(metadata, None) is None)
        require(loaded.keys() == wanted)
        values = []
        for r in group:
            for m, z in loaded[r[H]]:
                meta.append(m)
                values.append(z)
        path = stage / name
        if not os.path.lexists(path):
            tmp = stage / (name + ".partial")
            require(not tmp.is_symlink() and stage.parent == PRIVATE)
            with d.pq.ParquetWriter(
                tmp,
                d.old.SCHEMA,
                compression="zstd",
                compression_level=6,
                use_dictionary=["dataset"],
                write_statistics=["id", "dataset"],
                write_page_checksum=True,
            ) as writer:
                for chunk in batched(values, 48):
                    writer.write_table(
                        d.pa.Table.from_pylist(list(chunk), schema=d.old.SCHEMA),
                        row_group_size=48,
                    )
            d.protected(tmp, 0o600)
            require(not os.path.lexists(path))
            tmp.rename(path)
        require(all(z == w for z, w in zip(values, v.records(path), strict=True)))
    require(all(next(it, None) is None for it in infos.values()))
    for file, items in [
        (d.old.INDEX, [d.source(x) for x in flat(parts)]),
        (d.SEGMENTS, meta),
    ]:
        payload = b"".join((d.compact(x) + "\n").encode() for x in items)
        if stage.parent == PRIVATE:
            write(stage / file, payload)
        require((stage / file).read_bytes() == payload)


def readback(version, stage, parts, stats):
    unique = v.verify_unique(flat(parts))
    indexes = [d.old.INDEX, d.SEGMENTS]
    hashes = {name: file_sha(stage / name) for name in [*indexes, *parts]}
    originals = iter(map(json.loads, (stage / indexes[0]).read_bytes().splitlines()))
    segments = iter(map(json.loads, (stage / indexes[1]).read_bytes().splitlines()))
    sources = defaultdict(Counter)
    cats = defaultdict(Counter)
    checks = []
    digests = set()
    content = set()
    files = []
    longest = 0
    over = 0
    for name, group in parts.items():
        rows = v.records(stage / name)
        count = 0
        for x in group:
            h = x[H]
            require(d.source(x) == next(originals))
            m = stats[h]
            require(m["original_id"] == h)
            t = Counter(
                tracks=1,
                original_tokens=m["original_tokens"],
                segments=len(m["parts"]),
                unchanged=int(len(m["parts"]) == 1),
            )
            cur = 0
            for j, z in enumerate(m["parts"]):
                seg = next(segments)
                val = next(rows)
                require(
                    val["id"]
                    == z["id"]
                    == seg["id"]
                    == d.old.fingerprint(
                        [json.loads(val["messages"]), json.loads(val["tools"])]
                    )
                )
                require(
                    val["dataset"] == d.names[x["item"]]
                    and seg["original_id"] == h
                    and seg["segment"] == j
                )
                require(
                    all(
                        seg[key] == z[key]
                        for key in (
                            "segment",
                            "retained_from",
                            "target_start",
                            "target_end",
                        )
                    )
                )
                require(
                    0
                    <= z["retained_from"]
                    <= cur
                    == z["target_start"]
                    < z["target_end"]
                )
                cur += z["turns"]
                require(
                    cur == z["target_end"]
                    and z["id"] not in content
                    and z["digest"] not in digests
                )
                content.add(z["id"])
                digests.add(z["digest"])
                checks.append([h, z["id"], z["digest"], z[F], z[S]])
                t.update(
                    {k: z[k] for k in (F, S, "images", "truncated", "turns", "thought")}
                )
                longest = max(longest, z[F])
                over += int(z[F] > 400000)
                count += 1
            require(cur == x["k3"]["assistant_turns"])
            sources[x["item"]].update(t)
            cats[DOMAIN[x["item"]]].update(t)
        require(next(rows, None) is None)
        files.append(dict(name=name, sha256=hashes[name], rows=count))
    total = sum(sources.values(), Counter())
    require(
        total == sum(cats.values(), Counter())
        and len(digests) == len(content) == total["segments"]
    )
    require(next(segments, None) is None and next(originals, None) is None)
    require(all(file_sha(stage / key) == z for key, z in hashes.items()))
    require(len(files) == 10 and len(hashes) == 12 and 0 < total[S] < total[F])
    return dict(
        version=version,
        reader=d.version(),
        model=MODEL,
        totals=total,
        categories=cats,
        sources=sources,
        files=files,
        hashes=hashes,
        max_segment=longest,
        over_400k=over,
        segment_checks=sha(encoded(checks)),
        identity_hashes=unique,
        corrected=file_sha(OUT / "corrections.json"),
        parent_measurement=file_sha(OUT / "parents.json"),
        delta_measurements=sha(
            encoded(
                {
                    p.name: file_sha(p)
                    for p in sorted((BASE / "measured").glob("*.json"))
                }
            )
        ),
        checks=dict(
            originals=total["tracks"],
            segments=total["segments"],
            unique_tokens=len(digests),
            unique_content=len(content),
            source_row_equality=True,
            loss_ranges_contiguous=True,
            read_all=True,
        ),
        script=file_sha(Path(__file__)),
    )


def deliver(version, parts, parents, stats, description):
    stage = d.old.BASE / version
    if not os.path.lexists(stage):
        stage = PRIVATE / version
        stage.mkdir(mode=0o700, exist_ok=True)
    d.protected(stage, 0o700)
    assemble(version, stage, parts, parents, stats)
    proof = readback(version, stage, parts, stats)
    print(version, proof["totals"], flush=True)
    if version == V2:
        before = read(CHECKS / "flash-1214.json")["versions"][v.V2]
        corrections = read(OUT / "corrections.json")
        require(
            proof["totals"][S]
            == before["totals"][S]
            + sum(x.get(S, 0) for x in corrections["changes"].values())
        )
        for k, g in before["sources"].items():
            if k not in ALL:
                require(Counter(proof["sources"][k]) == Counter(g))
    else:
        manifest = read(CHECKS / (V3 + "-mix.json"))
        for key, group in manifest["chosen"].items():
            require(
                all(
                    proof["sources"].get(key, {}).get(field, 0) == value
                    for field, value in group.items()
                )
            )
        for k, g in read(CHECKS / (V2 + ".json"))["sources"].items():
            require(Counter(proof["sources"][k]) == Counter(g))
        require(
            proof["totals"]["tracks"] == manifest["tracks"]
            and proof["totals"]["segments"] == manifest["segments"]
        )
        proof["mix"] = sha(encoded(manifest))
    freeze(CHECKS / (version + ".json"), proof)
    description += f" 独立段最长 {proof['max_segment']:,} tokens，超过 400,000 tokens 的有 {proof['over_400k']} 段。"
    doc = (
        publish.doc(proof, DOMAIN, d.names, description)
        .decode()
        .replace(
            "按 原始发布验收 计算",
            f"按 `{MODEL}` 参考模板（保留思考，`reasoning_effort=max`）计算",
        )
    )
    if version == V3:
        doc = doc.replace("每个分片对应一批。", "分片沿用父版序号，片内混排。")
    require(MODEL in doc)
    publish.publish(proof, doc.encode())
    require(v.validate_release(version) == proof)
    return proof


def main():
    setup()
    lock = d.protect()
    originals, parts, stats, trace = reconcile()
    proof = deliver(
        V2,
        parts,
        {v.V2: originals[v.V2]},
        stats,
        "本轮 V2 包含十批 10,000 个位置经 SWE 替换、服务恢复、SWE-Gym 复判和 JSON 提取修复后的全部入选原轨。沿用原始 Gemini 4 Carbon 作答与整轨筛选策略。",
    )
    mixed, manifest = sample(originals[V1], parts, stats)
    counts = manifest["chosen"]
    desc = (
        f"V3 独立包含全部 {V2} 和按原轨选取的 {V1}。保留 Arena，排除 DocVQA、InfographicVQA、ChartQA、TextVQA。"
        "目标约 80M 有效监督 tokens。其余六类采用全部可用轨迹，保留全部新增轨迹。按旧版来源的参考监督量 3.60M 比 4.00M 将余量分给 SWE-rebench 和 TMax，保留全部 37 个来源。"
        f"旧 SWE-rebench 取 {counts['swe_rebench']['tracks']} 条，TMax 取 {counts['tmax']['tracks']} 条。"
        f"种子为 {v.SEED}。两来源分别按 SHA-256(`{v.SEED}/sample/原轨指纹`) 升序取累计有效监督量最接近目标的前缀，等距取短。片内按 SHA-256(`{v.SEED}/order/原轨指纹`) 升序混排。"
    )
    mix = deliver(V3, mixed, {V1: originals[V1], V2: parts}, stats, desc)
    views = {V1: read(CHECKS / "flash-1214.json")["versions"][V1], V2: proof, V3: mix}
    freeze(
        OUT / "releases.json",
        dict(
            model=MODEL,
            versions=views,
            reader=sha(Path(fp.__file__).read_bytes()),
            pins=pack()[2],
        ),
    )
    for ver in (V1, v.V2, v.V3):
        v.validate_release(ver)
    print("release verified", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
