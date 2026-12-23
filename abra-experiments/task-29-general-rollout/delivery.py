"""Export only sealed tracks. Reconstruct and verify each segment on the analysis host."""

import base64, fcntl, gzip, io, json, os, shlex, subprocess, sys, traceback, zipfile
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1]
sys.path.insert(0, str(HERE.with_name("task-16-general-rollout")))
import export_parquet as old
import verify_parquet as verify
from export_parquet import pa, pq, compact, protected, need, training, analysis_host
from core.files import freeze, read, sha, write

PRIVATE = WORK / ".data/processed" / HERE.name
V1 = old.VERSION + ".1"
BASE = read(old.HERE / "checks" / (old.VERSION + ".json"))
LEGACY = subprocess.check_output(
    [
        "git",
        "show",
        "9daae852c3dbccb21f5cad2da2c5d95428726db2:general-rollout/training/reader.py",
    ],
    cwd=WORK,
)
SEGMENTS = "segments.jsonl"
OWNER = analysis_host.sessions(read(WORK / "general-rollout/configs/config.json"))


def original():
    need(dict(training.version(), reader=sha(LEGACY)) == BASE["reader"])
    files = {f["name"]: f["sha256"] for f in BASE["files"]}
    for name, h in files.items():
        need(verify.file_hash(old.FINAL / name) == h)
    return files


def inputs():
    original()
    _, parts = old.inputs(BASE["reader"])
    need((old.FINAL / old.INDEX).read_bytes() == old.agenticfs_index(parts))
    return parts


@lru_cache
def bundle():
    buf = io.BytesIO(base64.b64decode(training.bundle()))
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("legacy.py", LEGACY)
        z.write(training.HERE / "segments.py", "segments.py")
    return base64.b64encode(buf.getvalue())


BOOT = (
    old.REMOTE.split("    project =")[0]
    + """
    import segments, legacy,traceback
    tok=reader.tokenizer(pathlib.Path(folder))
    with gzip.GzipFile(fileobj=sys.stdout.buffer,mode='wb',compresslevel=2) as out:
        for line in gzip.GzipFile(fileobj=sys.stdin.buffer,mode='rb'):
            try:
                item=json.loads(line)
                if sys.argv[1]=='verify':
                    result=segments.read_segment(tok,*item)
                else:
                    rows,_=reader.source_rows(item['source'])
                    result=segments.prepare(tok,rows,item,legacy if sys.argv[1]=='old' else None)
            except Exception as e:
                result={'error':type(e).__name__,'at':[(pathlib.Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)]}
            out.write((json.dumps(result,ensure_ascii=False,separators=(',',':'))+'\\n').encode())
"""
)


def remote(mode, values):
    body = gzip.compress(("\n".join(map(compact, values))).encode(), compresslevel=2)
    raw = analysis_host.ssh(
        "umask 077; python3 -B -c " + shlex.quote(BOOT) + " " + mode,
        bundle() + b"\n" + body,
    )
    for i, row in enumerate(map(json.loads, gzip.decompress(raw).splitlines())):
        if isinstance(row, dict) and "error" in row:
            print(mode, i, row, flush=True)
            raise ValueError("segment validation")
        yield row


def source(r):
    src = r["source"]
    root = Path(src["path"])
    session = Path(OWNER) / src["session"]
    need(root == session or root == session / ".attempts" / src["execution"])
    (name,) = src["sources"]
    need(Path(name).name == name and name.endswith(".jsonl"))
    return dict(
        id=r["projection_sha256"],
        dataset=names[r["item"]],
        session_id=src["session"],
        task_id=src["task"],
        agenticfs_path=str(root / "state" / name),
    )


def regression(parts):
    cuts = [r for group in parts.values() for r in group if r["source"]["compactions"]]
    need(len(cuts) == 11)
    total = Counter()
    for r, (stats, tools, segments) in zip(cuts, remote("old", cuts), strict=True):
        total.update(stats)
        print(r["projection_sha256"][:10], stats, len(segments), flush=True)
    for k, v in dict(
        splits=9,
        removed=397,
        replayed=46,
        continuations=194,
        continuation_calls=257,
        terminal_cuts=2,
    ).items():
        need(total[k] == v)
    freeze(
        HERE / "checks" / ("regression-" + version()["segments"][:12] + ".json"),
        dict(total=total, version=version()),
    )


def version():
    return dict(
        legacy=BASE["reader"],
        current=training.version(),
        segments=sha((training.HERE / "segments.py").read_bytes()),
    )


def protect():
    os.umask(0o077)
    for p in (WORK / ".private", WORK / ".data", PRIVATE.parent, PRIVATE):
        need(
            subprocess.run(
                ["git", "check-ignore", "-q", str(p / "probe")], cwd=WORK
            ).returncode
            == 0
        )
        p.mkdir(mode=0o700, exist_ok=True)
        protected(p, 0o700)
    lock = (PRIVATE / "delivery.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_NB | fcntl.LOCK_EX)
    return lock


names = old.NAMES.copy()


def export(stage, name, rows, mode):
    path = stage / name
    refs = stage.parent / (stage.name + "-proofs") / (name + ".json")
    key = sha(compact([version(), rows]).encode())
    if refs.is_file():
        data = read(refs)
        need(data["key"] == key and data["sha256"] == verify.file_hash(path))
        return data
    need(not (stage == old.FINAL))
    tmp = path.with_suffix(".partial")
    proofs = []
    with pq.ParquetWriter(
        tmp,
        old.SCHEMA,
        compression="zstd",
        compression_level=6,
        use_dictionary=["dataset"],
        write_statistics=["id", "dataset"],
        write_page_checksum=True,
    ) as writer:
        for i in range(0, len(rows), 96):
            group = rows[i : i + 96]
            values = []
            for r, (stats, tools, parts) in zip(
                group, remote(mode, group), strict=True
            ):
                evidence = []
                cursor = 0
                for n, (meta, ms, proof) in enumerate(parts):
                    need(
                        meta["original_id"] == r["projection_sha256"]
                        and meta["segment"] == n
                    )
                    need(meta["target_start"] == cursor and meta["target_end"] > cursor)
                    cursor = meta["target_end"]
                    need(old.fingerprint([ms, tools]) == meta["id"])
                    values.append(
                        dict(
                            id=meta["id"],
                            dataset=names[r["item"]],
                            messages=compact(ms),
                            tools=compact(tools),
                        )
                    )
                    evidence.append([meta, proof])
                need(cursor == r["k3"]["assistant_turns"])
                proofs.append([stats, evidence])
            writer.write_table(
                pa.Table.from_pylist(values, schema=old.SCHEMA), row_group_size=48
            )
            print("export", name, len(proofs), flush=True)
    protected(tmp, 0o600)
    tmp.replace(path)
    data = dict(key=key, sha256=verify.file_hash(path), rows=proofs)
    freeze(refs, data)
    return data


def run(parts, release, *, verify_now=True):
    need(
        read(HERE / "checks" / ("regression-" + version()["segments"][:12] + ".json"))[
            "version"
        ]
        == version()
    )
    stage = PRIVATE / release
    stage.mkdir(mode=0o700, exist_ok=True)
    protected(stage, 0o700)
    entries = [source(r) for rows in parts.values() for r in rows]
    for k in ("id", "task_id", "session_id", "agenticfs_path"):
        need(len({r[k] for r in entries}) == len(entries))
    write(stage / old.INDEX, b"".join((compact(x) + "\n").encode() for x in entries))
    bundle()
    with ThreadPoolExecutor(3) as pool:
        evidence = dict(
            zip(
                parts,
                pool.map(
                    lambda n: export(
                        stage, n, parts[n], "old" if release == V1 else "new"
                    ),
                    parts,
                ),
                strict=True,
            )
        )
    metas = [
        meta for p in evidence.values() for _, track in p["rows"] for meta, _ in track
    ]
    need(len({x["id"] for x in metas}) == len(metas))
    write(stage / SEGMENTS, b"".join((compact(x) + "\n").encode() for x in metas))
    print("export complete", len(metas), flush=True)
    if verify_now:
        from readback import readback

        return readback(sys.modules[__name__], stage, parts, evidence)


def main():
    lock = protect()
    parts = inputs()
    print("indexes", len(parts), sum(map(len, parts.values())), OWNER, flush=True)
    if sys.argv[1] == "regression":
        regression(parts)
    else:
        need(sys.argv[1] in ("export", "verify"))
        need(not (old.BASE / V1).exists())
        run(parts, V1, verify_now=sys.argv[1] == "verify")
    lock.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)
            ],
        )
        sys.exit(1)
