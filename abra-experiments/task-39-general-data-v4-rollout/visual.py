"""Select one licensed, grounded chart or schematic per paper. Only retrieve selected members."""

from papers import paper_inputs
from evidence import parts, Remote, inspect_tree
from pool import *
from isolate import unsafe
import collections, zlib, struct, base64, io, concurrent.futures as cf
from PIL import Image

sys.path.insert(0, str(HERE.parent / "task-28-next-data-integration"))


def directory():
    path = OUT / "spiqa-zip.json"
    if path.exists():
        return read(path)
    metadata = {}
    f = parts("spiqa")[0]
    with zipfile.ZipFile(Remote("spiqa", f)) as z:
        for e in z.infolist():
            name = Path(e.filename).name
            if not re.fullmatch(
                r"\d{4}\.\d{5}v\d+-[a-z]+\d+-\d+\.(?:png|jpg)", name, re.I
            ):
                continue
            check(name not in metadata)
            metadata[name] = [
                e.header_offset,
                e.compress_size,
                e.file_size,
                e.compress_type,
                e.CRC,
            ]
    save(path, metadata)
    print("indexed", len(metadata), flush=True)
    return metadata


def retrieve(job):
    name, info = job
    start, size, length, method, crc = info
    folder = RAW / "spiqa/members"
    dest = folder / digest(name)
    try:
        check(length < 4 * 2**20 and size < 5 * 2**20)
        if dest.exists():
            data = dest.read_bytes()
        else:
            f = Remote("spiqa", parts("spiqa")[0])
            f.seek(start)
            chunk = f.read(size + 1024)
            check(chunk[:4] == b"PK\x03\x04")
            n, e = struct.unpack_from("<HH", chunk, 26)
            check(Path(chunk[30 : 30 + n].decode()).name == name)
            data = chunk[30 + n + e : 30 + n + e + size]
            if method == 8:
                data = zlib.decompress(data, -15)
            elif method != 0:
                raise ValueError
        check(len(data) == length and zlib.crc32(data) == crc)
        with Image.open(io.BytesIO(data)) as im:
            if (
                im.format not in ("PNG", "JPEG")
                or min(im.size) < 160
                or max(im.size) > 4096
            ):
                return "resolution"
            im.verify()
        if not dest.exists():
            dest.write_bytes(data)
        secure(dest)
        return "ready"
    except Exception:
        return "invalid"


def words(s):
    generic = set(
        "with this that from which what these have were their using result table figure results number where when other where image data values graph showed shows shown performance compared model models best different same more than also over these each".split()
    )
    return {k for k in re.findall(r"[a-z0-9]{4,}", s.casefold()) if k not in generic}


def candidates():
    dest = OUT / "spiqa-candidates.json"
    if dest.exists():
        return read(dest)
    data = paper_inputs()
    seen = read(OUT / "licenses.json")
    options = []
    counts = Counter()
    path = next((RAW / "spiqa").glob("*paragraph*.zip"))
    check(sha(path) == inspect_tree("spiqa")["files"][2]["lfs"]["sha256"])
    with zipfile.ZipFile(path) as z:
        names = {Path(k).stem: k for k in z.namelist()}
        for pid, row in data.items():
            counts["papers"] += 1
            counts["questions"] += len(row["qa"])
            license = seen.get(pid.split("v")[0], "").replace("https:", "http:")
            if license not in (
                "http://creativecommons.org/licenses/by/4.0/",
                "http://creativecommons.org/publicdomain/zero/1.0/",
            ):
                continue
            counts["open_license"] += 1
            if not pid.endswith("v1") or pid not in names:
                continue
            counts["v1_with_text"] += 1
            doc = z.read(names[pid]).decode("utf8", errors="replace")
            if re.search(
                r"\b(?:cipher|cryptographic|exploit|malware|pathogen|vaccine|viral|bacteria|genome|protein|cybersecurity|payload|nuclear|weapon|patient|chemical synthesis|private key|Copyright \d{4}|All rights reserved)\b",
                doc,
                re.I,
            ):
                continue
            opts = []
            for i, q in enumerate(row["qa"]):
                name = q["reference"]
                if name not in row["all_figures"] or not name.startswith(pid + "-"):
                    continue
                info = row["all_figures"][name]
                caption = info["caption"] or ""
                kind = info["figure_type"].strip("* .").lower()
                if (
                    kind not in ("plot", "schematic", "table")
                    or not 15 <= len(caption) <= 650
                ):
                    continue
                m = re.search(r"-(figure|table)(\d+)-", name, re.I)
                if not m:
                    continue
                question, answer = q["question"], q["answer"]
                if (
                    not 25 < len(question) < 650
                    or not 5 < len(answer) < 500
                    or not words(answer)
                ):
                    continue
                if unsafe(question + " " + answer + " " + caption) or re.search(
                    r"\b(?:reprinted|adapted from|reproduced|copyright|courtesy|source:|permission|licensed from|https?://|photo|as shown in [a-z]+ paper)\b",
                    caption,
                    re.I,
                ):
                    continue
                if not re.search(
                    r"\b(?:compar\w+|differ\w+|increase\w*|decreas\w*|highest|lowest|trend|advantage|change|relationship|contrast|higher|lower|role|process|component|connected|flow|input|output)\b",
                    question,
                    re.I,
                ):
                    continue
                regex = (
                    r"\b"
                    + ("fig(?:ure)?" if m[1].lower() == "figure" else "table")
                    + r"\.?\s*"
                    + m[2]
                    + r"\b"
                )
                for r in re.finditer(regex, doc, re.I):
                    context = doc[max(0, r.start() - 320) : r.end() + 480]
                    common = words(context)
                    if (
                        len(common & words(caption)) < 2
                        or not common & words(question)
                        or not common & words(answer)
                    ):
                        continue
                    if unsafe(context):
                        continue
                    opts.append(
                        (
                            key(question),
                            dict(
                                paper=pid,
                                kind=kind,
                                question=question,
                                answer=answer,
                                caption=caption,
                                context=context,
                                member=name,
                                license=license,
                                index=i,
                            ),
                        )
                    )
                    break
            if opts:
                counts["eligible_papers"] += 1
                options.append(sorted(opts, key=lambda x: x[0])[0])
    print(counts, flush=True)
    rows = [row for _, row in sorted(options, key=lambda x: x[0])]
    save(dest, dict(counters=counts, rows=rows))
    return read(dest)


def obtain():
    folder = RAW / "spiqa/members"
    folder.mkdir(exist_ok=True)
    secure(folder)
    with cf.ThreadPoolExecutor(5) as pool:
        task = pool.submit(directory)
        inventory = candidates()
        metadata = task.result()
        jobs = [
            (v["member"], metadata[v["member"]])
            for v in inventory["rows"]
            if v["member"] in metadata
        ]
        print("mapped", len(jobs), flush=True)
        counts = Counter()
        for i, status in enumerate(pool.map(retrieve, jobs[:260]), 1):
            counts[status] += 1
            if i % 25 == 0:
                print(i, counts, flush=True)
        print(counts, flush=True)


if __name__ == "__main__":
    obtain()


def draw():
    import figures

    ref = figures.base()
    hashes = {h for group in ref.values() for h, _ in group}
    fingerprints = [b for group in ref.values() for _, b in group if b is not None]
    for name in ("phys", "geometry", "vqa", "finevision"):
        with (DATA / "processed/records" / (name + ".bin")).open("rb") as f:
            for line in f:
                r = json.loads(line)
                if "image_sha256" in r:
                    hashes.add(r["image_sha256"])
                if "image" in r:
                    fingerprints.append(
                        figures.fingerprint(base64.b64decode(r["image"]))[1]
                    )
                for data, h in r.get("pictures", []):
                    hashes.add(h)
                    fingerprints.append(figures.fingerprint(base64.b64decode(data))[1])
    gate = Gate()
    meta = directory()
    selected = []
    inventory = candidates()
    stats = Counter(inventory["counters"])
    stats.update(exact_image_block=len(hashes), perceptual_block=len(fingerprints))
    for v in inventory["rows"][:260]:
        p = RAW / "spiqa/members" / digest(v["member"])
        if not p.exists():
            stats["unavailable"] += 1
            continue
        data = p.read_bytes()
        info = meta[v["member"]]
        check(len(data) == info[2] and zlib.crc32(data) == info[-1])
        h, b = figures.fingerprint(data)
        if h in hashes or any((b ^ old).bit_count() <= 24 for old in fingerprints):
            stats["image_collision"] += 1
            continue
        question = v["question"]
        caption = v["caption"]
        if re.search(
            r"\b(?:reproduc\w+ from|adapted|courtesy|reprinted|copyright|from \[|source\s*:|extracted from|reused)\b",
            caption,
            re.I,
        ):
            stats["attribution"] += 1
            continue
        result = gate.check(
            question,
            [caption, v["answer"], v["context"]],
            ids=[v["paper"].split("v")[0], h],
        )
        if isinstance(result, str):
            stats[result] += 1
            continue
        prompt = (
            "Use the attached research figure and its caption. Explain the evidence for your answer.\n\nCaption: "
            + caption
            + "\n\n"
            + question
        )
        row = dict(
            id="v4-" + key(question),
            prompt=prompt,
            families=result,
            image_sha256=h,
            image=base64.b64encode(data).decode(),
            paper=v["paper"],
            license=v["license"],
            member=v["member"],
            index=v["index"],
            kind=v["kind"],
            reference=dict(
                question=question,
                answer=v["answer"],
                caption=caption,
                paper_excerpt=v["context"],
            ),
        )
        selected.append(row)
        hashes.add(h)
        fingerprints.append(b)
        gate.seen.update(result)
        stats["selected_" + v["kind"]] += 1
        if len(selected) == 160:
            break
    t = inspect_tree("spiqa")
    source = dict(
        revision=t["revision"],
        repo=t["repo"],
        license=t["license"],
        metadata=inspect_tree("papers")["revision"],
        rights=sha(OUT / "licenses.json"),
        files={
            r["rfilename"]: r["lfs"]["sha256"]
            for i, r in enumerate(t["files"])
            if i in (2, 15, 16)
        },
        member_index=sha(OUT / "spiqa-zip.json"),
    )
    check(len(selected) == 160)
    save(
        OUT / "spiqa-attribution.json",
        [
            {k: v[k] for k in ("paper", "license", "member", "index", "image_sha256")}
            for v in selected
        ],
    )
    seal("spiqa", selected, stats, source)
