"""Independent, ordered K3 readback of four columns plus the loss-mask index."""

import base64, io, json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from PIL import Image
from core.files import freeze, sha
from export_parquet import need, pq, SCHEMA, protected, fingerprint
from verify_parquet import file_hash


def inspect_images(messages):
    hashes = []
    for msg in messages:
        if isinstance(msg["content"], str):
            continue
        for b in msg["content"]:
            if b["type"] == "text":
                need(isinstance(b["text"], str))
                continue
            need(msg["role"] in ("user", "tool") and b["type"] == "image_url")
            header, uri = b["image_url"]["url"].split(",", 1)
            data = base64.b64decode(uri, validate=True)
            with Image.open(io.BytesIO(data)) as im:
                need(header == f"data:{Image.MIME[im.format]};base64")
                im.verify()
            with Image.open(io.BytesIO(data)) as im:
                im.load()
            hashes.append(sha(data))
    return hashes


def labeled(proof, meta, cursor):
    start = meta["target_start"]
    end = meta["target_end"]
    lo = meta["retained_from"]
    need(0 <= lo <= start == cursor < end)
    need(len(proof["spans"]) == end - lo)
    labels = proof["supervision"]
    need(labels == proof["spans"][start - lo :] and len(labels) == end - start)
    need(all(0 <= a < b <= proof["k3"]["full_tokens"] for a, b in labels))
    return sum(b - a for a, b in labels)


def verify_part(d, path, rows, refs, index):
    protected(path, 0o600)
    need(file_hash(path) == refs["sha256"])
    track = iter(zip(rows, refs["rows"], strict=True))
    cursor = n = offset = 0
    groups = defaultdict(Counter)
    stats = Counter()
    cuts = []
    digests = []
    with pq.ParquetFile(path, page_checksum_verification=True) as p:
        need(p.schema_arrow == SCHEMA and p.metadata.num_rows == len(index))
        for b in p.iter_batches(batch_size=96, use_threads=False):
            values = []
            for row in b.to_pylist():
                meta = index[offset]
                offset += 1
                pair = [json.loads(row["messages"]), json.loads(row["tools"])]
                need(row["id"] == meta["id"] == fingerprint(pair))
                values.append([*pair, meta])
            for (ms, tools, meta), got, row in zip(
                values, d.remote("verify", values), b.to_pylist(), strict=True
            ):
                if n == 0:
                    ref, (audit, parts) = next(track)
                    stats.update(audit)
                    sums = Counter(tracks=1, original_tokens=ref["k3"]["full_tokens"])
                    steps = []
                need(meta["original_id"] == ref["projection_sha256"])
                need(row["dataset"] == d.names[ref["item"]])
                expected, proof = parts[n]
                need(meta == expected and meta["segment"] == n)
                need(all(got[k] == v for k, v in proof.items()))
                need(got["images"] == inspect_images(ms))
                digests.append(got["token_sha256"])
                count = labeled(got, meta, cursor)
                sums.update(
                    segments=1,
                    full_tokens=got["k3"]["full_tokens"],
                    supervision_tokens=count,
                    turns=len(got["supervision"]),
                    images=len(got["images"]),
                )
                if len(parts) > 1:
                    steps.append(
                        dict(
                            **meta,
                            full_tokens=got["k3"]["full_tokens"],
                            supervision_tokens=count,
                        )
                    )
                else:
                    need(
                        meta["id"] == meta["original_id"]
                        and got["spans"] == ref["spans"]
                        and got["token_sha256"] == ref["token_sha256"]
                        and got["k3"] == ref["k3"]
                    )
                    sums["unchanged"] += 1
                cursor = meta["target_end"]
                n += 1
                if n == len(parts):
                    need(cursor == sums["turns"] == ref["k3"]["assistant_turns"])
                    need(sums["supervision_tokens"] == ref["k3"]["supervision_tokens"])
                    groups[ref["item"]].update(sums)
                    if steps:
                        cuts.append(
                            dict(
                                item=ref["item"],
                                before=sums["original_tokens"],
                                after=sums["full_tokens"],
                                steps=steps,
                            )
                        )
                    n = cursor = 0
            print("verified", path.name, offset, flush=True)
    need(n == cursor == 0 and next(track, None) is None and offset == len(index))
    need(file_hash(path) == refs["sha256"])
    return dict(
        name=path.name,
        sha256=refs["sha256"],
        rows=offset,
        sources=groups,
        checks=stats,
        cuts=cuts,
    ), digests


def readback(d, stage, parts, evidence, verified=None):
    for key in (d.old.INDEX, d.SEGMENTS):
        protected(stage / key, 0o600)
    originals = [d.source(r) for group in parts.values() for r in group]
    need(
        originals
        == list(map(json.loads, (stage / d.old.INDEX).read_bytes().splitlines()))
    )
    index = list(map(json.loads, (stage / d.SEGMENTS).read_bytes().splitlines()))
    need(len(index) == len({r["id"] for r in index}))
    jobs = []
    offset = 0
    for name, rows in parts.items():
        refs = evidence[name]
        size = sum(len(seq) for _, seq in refs["rows"])
        jobs.append((d, stage / name, rows, refs, index[offset : offset + size]))
        offset += size
    need(offset == len(index))
    files = []
    counts = Counter()
    groups = defaultdict(Counter)
    hashes = set()
    with ThreadPoolExecutor(3) as pool:
        for result, tokens in (
            verified
            if verified is not None
            else pool.map(lambda args: verify_part(*args), jobs)
        ):
            files.append(result)
            counts.update(result["checks"])
            hashes.update(tokens)
            for k, v in result["sources"].items():
                groups[k].update(v)
    totals = sum(groups.values(), Counter())
    need(len(hashes) == len(index) == totals["segments"])
    if stage.name == d.V1:
        need(
            totals["tracks"] == 7146
            and totals["segments"] == 7155
            and totals["unchanged"] == 7137
        )
        need(
            totals["turns"] == 38120
            and totals["images"] == 448
            and counts["continuations"] == 194
        )
        need(
            totals["original_tokens"] == 120564672
            and totals["supervision_tokens"] == 52213797
        )
        need(len(groups) == 16)
        for k, v in groups.items():
            base = d.BASE["datasets"][d.names[k]]
            need(
                (v["tracks"], v["original_tokens"], v["supervision_tokens"])
                == (base["rows"], base["full_tokens"], base["supervision_tokens"])
            )
        d.original()
    proof = dict(
        version=stage.name,
        reader=d.version(),
        totals=totals,
        checks=counts,
        files=files,
        sources=groups,
        hashes={
            p.name: file_hash(p)
            for p in stage.iterdir()
            if p.is_file() and p.name != "README.md"
        },
    )
    freeze(d.HERE / "checks" / (stage.name + ".json"), proof)
    print("verified", totals, counts, flush=True)
    return proof
