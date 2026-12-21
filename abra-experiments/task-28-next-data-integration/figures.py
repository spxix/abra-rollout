"""Compare image bytes and contrast-normalized cropped diagrams. No pictures exported."""

from admit import (
    DATA,
    HERE,
    hf,
    read,
    digest,
    encoded,
    sha,
    freeze,
    guard,
    require,
    pool,
)
from core.prepare import SOURCES
from benchmarks import adapter
from benchmarks._closed import source
from structure import codefile
from PIL import Image, ImageOps
import pyarrow.parquet as pq
import base64, json, io, os, collections, zipfile, re
from pathlib import PurePosixPath


def fingerprint(raw):
    im = Image.open(io.BytesIO(raw))
    im.thumbnail((960, 960))
    if "A" in im.getbands():
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    gray = ImageOps.autocontrast(im.convert("L"))
    box = gray.point(lambda x: 255 if x < 216 else 0).getbbox()
    pixels = gray.crop(box).resize((16, 16), Image.Resampling.LANCZOS).tobytes()
    mean = sum(pixels) / len(pixels)
    return sha(raw), int("".join("1" if x < mean else "0" for x in pixels), 2)


def base():
    path = DATA / "eval-images.json"
    if path.is_file():
        require(digest(path) == read(HERE / "checks/figures.json")["sha256"])
        return read(path)
    out = collections.defaultdict(list)
    lock = adapter("hle_diamond")[1]
    name = "test-00000-of-00001.parquet"
    require(digest(SOURCES / name) == lock[name]["sha256"])
    for batch in pq.ParquetFile(SOURCES / name).iter_batches(
        batch_size=16, columns=["image"]
    ):
        for row in batch.to_pylist():
            if row["image"]:
                out["hle"].append(
                    fingerprint(
                        base64.b64decode(row["image"].split(",", 1)[1], validate=True)
                    )
                )
    lock = adapter("mmmu_pro")[1]
    for name in sorted(lock["files"]):
        for batch in pq.ParquetFile(source(lock, name)).iter_batches(
            batch_size=4, columns=["image"]
        ):
            for row in batch.to_pylist():
                out["mmmu"].append(fingerprint(row["image"]["bytes"]))
    require(len(out["mmmu"]) == 1730)
    for raw in pool.records("vqa", guard.CATALOG["pools"]["vqa"]):
        out["old"].append([json.loads(raw)["image_sha256"], None])
    freeze(path, out)
    freeze(
        HERE / "checks/figures.json",
        dict(
            counts={k: len(v) for k, v in out.items()},
            sha256=digest(path),
            side=16,
            cutoff=24,
        ),
    )
    return out


def originals(key):
    if key == "phys":
        with zipfile.ZipFile(next(hf(key))) as z:
            for n in sorted(z.namelist()):
                if not n.endswith(".json"):
                    continue
                row = json.loads(z.read(n))
                imgs = row["question_image_list"]
                if row["difficulty"] not in ("medium", "difficult") or len(imgs) != 1:
                    continue
                yield n, row, z.read(str(PurePosixPath(n).parent / imgs[0]))
    if key == "geometry":
        with zipfile.ZipFile(
            io.BytesIO(codefile(key, "data/geometry3k/train.zip"))
        ) as z:
            for n in sorted(z.namelist()):
                if not n.endswith("/data.json"):
                    continue
                prefix = n[:-9]
                row = json.loads(z.read(n))
                row["logic"] = json.loads(z.read(prefix + "logic_form.json"))
                yield n, row, z.read(prefix + "img_diagram.png")


def scan():
    block = base()
    hashes = {h for group in block.values() for h, _ in group}
    bits = [b for group in block.values() for _, b in group if b is not None]
    for key in ("phys", "geometry"):
        c = collections.Counter()
        keep = {}
        for n, row, raw in originals(key):
            c["raw"] += 1
            if key == "geometry":
                c["multiple_choice"] += bool(row["choices"])
                c["identified_option"] += row["answer"] in ("A", "B", "C", "D", "E")
                c["annotated_solution"] += bool(row["detailed_solution"].strip())
                c["numeric_options"] += bool(
                    row["precise_value"]
                    and len(row["precise_value"]) == len(row["choices"])
                )
                c["predicate"] += bool(row["logic"]["diagram_logic_form"])
                c["annotated_derivation"] += bool(
                    set(row["logic"]) & {"proof", "solution", "derivation", "equations"}
                )
            else:
                q = row["question_structure"]
                c["explicit_figure"] += bool(
                    re.search(
                        r"(?i)fig(?:ure)?\b|diagram|graph|shown|如图",
                        json.dumps(q, ensure_ascii=False),
                    )
                )
            try:
                h, b = fingerprint(raw)
            except Exception:
                c["invalid"] += 1
                continue
            if h in hashes:
                c["same"] += 1
            elif any((b ^ v).bit_count() <= 24 for v in bits):
                c["near"] += 1
            else:
                keep[sha(n.encode())] = h
                c["kept_for_review"] += 1
                hashes.add(h)
                bits.append(b)
        path = DATA / (key + "-figures.json")
        freeze(path, keep)
        freeze(
            HERE / ("checks/" + key + ".figures.json"),
            dict(checks=c, sha256=digest(path)),
        )
        print(key, c, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    scan()
