"""Assemble self-contained search pages and BM25 postings in independent image layers."""

from image_worker import (
    BASE,
    OCI,
    BLOBS,
    CHUNKS,
    KINDS,
    check,
    digest,
    blob,
    load,
    encoded,
    freeze,
    sha,
)
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import gzip, hashlib, re, subprocess, tarfile
import numpy as np


class Archive:
    def __init__(self, stream):
        self.raw = hashlib.sha256()
        self.stream = stream

    def write(self, b):
        self.raw.update(b)
        return self.stream.write(b)


def layer(job):
    name, entries = job
    proof = Path("layers") / (name + ".json")
    dirs = sorted(
        {str(d) for _, s in entries for d in Path(s).parents if str(d) != "."}
    )
    manifest = sha(
        encoded(
            [(str(src), dst, src.stat().st_size, digest(src)) for src, dst in entries]
        )
    )
    if proof.is_file():
        row = load(proof)
        check(
            row["input"] == manifest
            and digest(blob(row["desc"]["digest"])) == row["desc"]["digest"][7:]
        )
        return row
    tmp = proof.with_suffix(".partial")
    with (
        tmp.open("wb") as out,
        gzip.GzipFile(
            filename="",
            mode="wb",
            fileobj=out,
            compresslevel=0 if name.startswith("pages") else 1,
            mtime=0,
        ) as z,
    ):
        writer = Archive(z)
        with tarfile.open(fileobj=writer, mode="w|", bufsize=1024 * 1024) as tar:
            for d in dirs:
                h = tarfile.TarInfo(d)
                h.type = tarfile.DIRTYPE
                h.mode = 0o755
                tar.addfile(h)
            for src, dst in entries:
                check(
                    not src.is_symlink()
                    and src.is_file()
                    and ".." not in Path(dst).parts
                    and dst.startswith("app/")
                )
                h = tarfile.TarInfo(dst)
                h.size = src.stat().st_size
                h.mode = 0o555 if src.stat().st_mode & 0o111 else 0o444
                with src.open("rb") as f:
                    tar.addfile(h, f)
    desc = dict(
        size=tmp.stat().st_size,
        digest="sha256:" + digest(tmp),
        mediaType=KINDS + "image.rootfs.diff.tar.gzip",
    )
    tmp.replace(blob(desc["digest"]))
    record = dict(desc=desc, id="sha256:" + writer.raw.hexdigest(), input=manifest)
    freeze(proof, record)
    return record


def group(name, items):
    blocks = []
    count = 0
    i = 0
    for src, dst in items:
        size = src.stat().st_size
        if count + size > 1024**3 and blocks:
            yield name + str(i), blocks
            blocks = []
            count = 0
            i += 1
        count += size
        blocks.append((src, dst))
    if blocks:
        yield name + str(i), blocks


def object_blob(value, kind):
    data = encoded(value)
    obj = dict(mediaType=KINDS + kind, digest="sha256:" + sha(data), size=len(data))
    freeze(blob(obj["digest"]), value)
    return obj


def pack():
    base = load(Path("base.json"))
    check(base["source"] == BASE)
    Path("layers").mkdir(exist_ok=True)
    expected = load(Path("expected.json"))
    checks = [load(Path("checks") / (str(i) + ".json")) for i in range(CHUNKS)]
    for i, r in enumerate(checks):
        check(
            r["source"] == expected[f"train-{i:05}-of-00098.parquet"]
            and r["rows"] == r["accepted"] + r["empty"] + r["overlap"]
        )
        for name, expected_hash in r["files"].items():
            check(digest(Path(name)) == expected_hash)
    totals = {
        k: sum(r[k] for r in checks) for k in ("rows", "accepted", "overlap", "empty")
    }
    # The publisher maps repeated URLs to their last entry in corpus order.
    dtype = np.dtype(
        [("url", "V16"), ("part", "u1"), ("position", ">u8"), ("slot", "u1")]
    )
    check(dtype.itemsize == 26)
    data = np.concatenate(
        [np.fromfile(f"maps/{i}.bin", dtype=dtype) for i in range(CHUNKS)]
    )
    check(len(data) == totals["accepted"])
    data = data[np.argsort(data["url"], kind="stable")]
    data = data[np.r_[data["url"][:-1] != data["url"][1:], True]]
    urls = Path("urls.bin")
    data.astype(dtype, copy=False).tofile(urls)
    totals["distinct_urls"] = len(data)
    check(urls.stat().st_size == 26 * len(data))
    del data
    stats = subprocess.run(
        [
            "java-runtime/bin/java",
            "-Xmx2g",
            "-XX:ActiveProcessorCount=2",
            "-cp",
            "anserini.jar",
            "io.anserini.index.IndexReaderUtils",
            "-index",
            "lucene",
            "-stats",
        ],
        capture_output=True,
        check=True,
    )
    n = int(
        re.search(rb"documents:\s*([0-9,]+)", stats.stdout).group(1).replace(b",", b"")
    )
    check(n == totals["accepted"])
    totals["lucene_documents"] = n
    files = [
        (p, str(p.relative_to("runtime")))
        for p in sorted(Path("runtime/app").rglob("*"))
        if p.is_file()
    ]
    files.append((urls, "app/research/urls.bin"))
    jobs = [("runtime", files)]
    jobs.extend(
        group(
            "pages",
            [
                (Path(f"pages/{i}.zst"), f"app/research/pages/{i}.zst")
                for i in range(CHUNKS)
            ],
        )
    )
    jobs.extend(
        group(
            "index",
            [
                (p, "app/research/" + str(p))
                for p in sorted(Path("lucene").iterdir())
                if p.is_file() and p.name != "write.lock"
            ],
        )
    )
    with ThreadPoolExecutor(4) as pool:
        layers = list(pool.map(layer, jobs))
    config = dict(
        architecture="amd64",
        os="linux",
        config=base["config"],
        rootfs=dict(type="layers", diff_ids=base["ids"] + [x["id"] for x in layers]),
    )
    manifest = dict(
        schemaVersion=2,
        mediaType=KINDS + "distribution.manifest.v2+json",
        config=object_blob(config, "container.image.v1+json"),
        layers=base["layers"] + [x["desc"] for x in layers],
    )
    desc = object_blob(manifest, "distribution.manifest.v2+json")
    freeze(OCI / "oci-layout", dict(imageLayoutVersion="1.0.0"))
    freeze(OCI / "index.json", dict(schemaVersion=2, manifests=[desc]))
    result = dict(
        digest=desc["digest"],
        index_sha256=sha(encoded(checks)),
        url_sha256=digest(urls),
        totals=totals,
        layers=[x["digest"] for x in manifest["layers"]],
        bytes=sum(x["size"] for x in manifest["layers"]),
        unpacked=sum(src.stat().st_size for _, es in jobs for src, _ in es),
        last=layers[-1]["id"],
    )
    freeze(Path("built.json"), result)
    return result
