"""Read the publisher's 5x Parquet row groups by verified byte range."""

import concurrent.futures as cf
import io
import json
from pathlib import Path
from urllib.parse import quote
import pyarrow.parquet as pq
from sources import HERE, HUB, RAW, check, omni, secure


class Remote(io.RawIOBase):
    def __init__(self, repo, rev, row):
        self.row = row
        self.size = row["size"]
        self.pos = 0
        self.url = f"https://huggingface.co/datasets/{repo}/resolve/{rev}/" + quote(
            row["rfilename"]
        )
        self.folder = RAW / "contests" / rev / Path(row["rfilename"]).stem
        self.folder.mkdir(parents=True, exist_ok=True)
        self.files = {}

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + offset
        check(0 <= self.pos <= self.size)
        return self.pos

    def read(self, n=-1):
        start = self.pos
        end = self.size if n < 0 else min(start + n, self.size)
        if start == end:
            return b""
        chunk = 64 * 1024**2
        if end - start > chunk:
            parts = bytearray()
            while self.pos < end:
                parts.extend(self.read(min(chunk, end - self.pos)))
            return bytes(parts)
        path = self.folder / f"{start}-{end}"
        if not path.exists():
            headers = omni.auth() | {
                "Range": f"bytes={start}-{end - 1}",
                "Accept-Encoding": "identity",
            }
            for direct in [True, False, True]:
                try:
                    with omni.stream(self.url, headers, direct) as r:
                        r.raise_for_status()
                        check(
                            r.status_code == 206
                            and r.headers["Content-Range"]
                            == f"bytes {start}-{end - 1}/{self.size}"
                        )
                        data = r.content
                        check(len(data) == end - start)
                        path.write_bytes(data)
                        break
                except Exception as e:
                    error = e
            if not path.exists():
                raise error
        check(path.stat().st_size == end - start)
        self.files[path.name] = omni.digest(path)
        self.pos = end
        return path.read_bytes()


def jobs():
    repo = HUB["contests"]
    meta = omni.metadata(repo)
    return [
        (repo, meta["sha"], row)
        for row in meta["siblings"]
        if row["rfilename"].startswith("ccplus_5x/")
    ]


COLUMNS = [
    "id",
    "description",
    "checker",
    "correct_submissions.list.element.language",
    "incorrect_submissions.list.element.language",
    "true_positive_rate",
    "true_negative_rate",
]


def inspect(job):
    f = Remote(*job)
    t = pq.ParquetFile(f)
    rows = t.read(columns=COLUMNS, use_threads=False).to_pylist()
    check(
        set(rows[0])
        >= {
            "correct_submissions",
            "incorrect_submissions",
            "true_positive_rate",
            "true_negative_rate",
        }
    )
    enough = [
        r
        for r in rows
        if all(
            len(r[k] or []) >= 10
            for k in ("correct_submissions", "incorrect_submissions")
        )
    ]
    hq = [
        r
        for r in enough
        if all((r[k] or 0) >= 0.9 for k in ("true_positive_rate", "true_negative_rate"))
    ]
    tests = [
        g.column(k)
        for g in (t.metadata.row_group(j) for j in range(t.num_row_groups))
        for k in range(g.num_columns)
        if g.column(k).path_in_schema.startswith("test_cases.")
    ]
    return dict(
        revision=job[1],
        file=job[2]["rfilename"],
        sha256=job[2]["lfs"]["sha256"],
        ranges=f.files,
        rows=len(rows),
        enough=len(enough),
        hq=len(hq),
        groups=t.num_row_groups,
        test_bytes=sum(x.total_compressed_size for x in tests),
        indexed=all(x.has_offset_index for x in tests),
    )


def main():
    secure()
    slices = jobs()

    def one(job):
        path = HERE / "sources/contests" / (Path(job[2]["rfilename"]).stem + ".json")
        if path.exists():
            return json.loads(path.read_bytes())
        try:
            result = inspect(job)
            omni.dump(path, result)
            print(
                result["file"],
                result["rows"],
                result["enough"],
                result["hq"],
                result["indexed"],
                flush=True,
            )
            return result
        except Exception as e:
            print(
                type(e).__name__,
                getattr(getattr(e, "response", None), "status_code", None),
                flush=True,
            )
            return {}

    with cf.ThreadPoolExecutor(4) as p:
        rows = list(p.map(one, slices))
    print(
        len([x for x in rows if x]),
        {k: sum(r.get(k, 0) for r in rows) for k in ("rows", "enough", "hq")},
    )


def fetch_shard(key):
    """Resume a single locked test shard in bounded 16 MiB ranges, verify publisher LFS SHA."""
    from admit import read, SOURCE, require, digest
    from publish import private
    import os, requests

    manifests = [read(p) for p in sorted((SOURCE / "contests").glob("part-*.json"))]
    [s] = [r for r in manifests if r["sha256"] == key]
    revision = s["revision"]
    size = max(int(x.split("-")[-1]) for x in s["ranges"])
    target = RAW / "contests" / revision / Path(s["file"]).name
    private(target)
    if target.exists():
        require(digest(target) == key)
        return target
    step = 16 * 1024**2

    def fetch(i):
        end = min(size, i + step)
        f = Remote(HUB["contests"], revision, dict(size=size, rfilename=s["file"]))
        f.seek(i)
        try:
            f.read(end - i)
        except Exception as exc:
            raise ValueError("range unavailable: " + type(exc).__name__) from None
        return f.folder / f"{i}-{end}"

    with cf.ThreadPoolExecutor(max_workers=8) as executor:
        chunks = list(executor.map(fetch, range(0, size, step)))
    part = target.with_suffix(".partial")
    private(part)
    with part.open("wb") as stream:
        for chunk in chunks:
            stream.write(chunk.read_bytes())
    require(digest(part) == key)
    os.replace(part, target)
    for chunk in chunks:
        if chunk.name not in s["ranges"]:
            chunk.unlink()
    return target


def extract(row, controls=False):
    import fcntl, os
    from admit import require, DATA, encoded, read, digest, sha, freeze
    from publish import private

    key = row["reference"]["shard"]
    require(len(key) == 64 and all(c in "abcdef0123456789" for c in key))
    parent = DATA / "prepared/contests"
    lock = parent / (key + ".lock")
    private(lock)
    with lock.open("ab") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        path = (
            parent
            / ("control" if controls else "tests")
            / (sha(encoded(row["reference"])) + ".gz")
        )
        meta = path.with_suffix(".json")
        private(meta)
        private(path)
        if not meta.exists():
            require(_extract(row, controls) == path)
            freeze(
                meta, dict(shard=key, row=row["reference"]["row"], sha256=digest(path))
            )
        require(
            read(meta)
            == dict(shard=key, row=row["reference"]["row"], sha256=digest(path))
        )
        return path


def _extract(row, controls=False):
    """Extract the complete selected test list on the analysis host with a verified LFS object."""
    import os, shlex, gzip
    from admit import DATA, require, digest, sha, encoded, write, read
    from backends.analysis_host import ssh
    from publish import private

    ref = row["reference"]
    key = ref["shard"]
    offset = ref["row"]
    target = (
        DATA
        / "prepared/contests"
        / ("control" if controls else "tests")
        / (sha(encoded(ref)) + ".gz")
    )
    private(target)
    raw = fetch_shard(key)
    header = f"""import os,sys,hashlib,pathlib
os.umask(0o077)
root=pathlib.Path.home()/'.data/raw/task-28-next-data-integration/contests'
root.mkdir(parents=True,exist_ok=True,mode=0o700)
assert root==root.resolve() and not any((p/'.git').exists() for p in [root,*root.parents])
assert all(p.stat().st_mode&0o777==0o700 for p in [root,*list(root.parents)[:3]])
path=root/'{key}'
def valid(p):
    if not p.is_file() or p.is_symlink() or p.stat().st_mode&0o777!=0o600:return False
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==p.name.split('.')[0]
"""

    def remote(program, data=b""):
        return ssh("python3 -B -c " + shlex.quote(header + program), data)

    if remote("print(valid(path))").strip() != b"True":
        size = raw.stat().st_size
        step = 16 * 1024**2

        def copy(i):
            with raw.open("rb") as f:
                f.seek(i)
                data = f.read(step)
            remote(
                f"""part=root/'{sha(data)}.{key}.{i}'
if not valid(part):
    data=sys.stdin.buffer.read()
    assert hashlib.sha256(data).hexdigest()==part.name.split('.')[0]
    part.write_bytes(data)
    assert valid(part)
""",
                data,
            )

        with cf.ThreadPoolExecutor(max_workers=4) as p:
            list(p.map(copy, range(0, size, step)))
        remote(f"""import shutil
temp=path.with_suffix('.partial')
chunks=[]
with temp.open('wb') as out:
    for i in range(0,{size},{step}):
        [p]=root.glob('*.'+path.name+'.'+str(i))
        assert valid(p)
        with p.open('rb') as f:shutil.copyfileobj(f,out)
        chunks.append(p)
assert valid(temp)
os.replace(temp,path)
for p in chunks:p.unlink()
""")
    blob = remote(f"""import pyarrow.parquet as pq,json,gzip
assert valid(path)
pf=pq.ParquetFile(path,pre_buffer=False)
cols=['test_cases','checker','time_limit','memory_limit']
if {controls}:cols+=['correct_submissions','incorrect_submissions']
for i,b in enumerate(pf.iter_batches(batch_size=1,columns=cols,use_threads=False)):
    if i=={offset}:
        r=b.to_pylist()[0]
        if {controls}:
            for name in ('correct_submissions','incorrect_submissions'):
                r[name]=next(x['code'] for x in r[name] if x['language']=='cpp')
        assert r['test_cases'] and hashlib.sha256(r['checker'].encode()).hexdigest()=='{ref["checker_sha256"]}'
        sys.stdout.buffer.write(gzip.compress(json.dumps(r,ensure_ascii=False,separators=(',',':')).encode(),mtime=0))
        break
""")
    data = json.loads(gzip.decompress(blob))
    require(
        data["test_cases"] and sha(data["checker"].encode()) == ref["checker_sha256"]
    )
    write(target, blob)
    print(
        "test pairs",
        len(data["test_cases"]),
        "compressed bytes",
        len(blob),
        "limits",
        data["time_limit"],
        data["memory_limit"],
        flush=True,
    )
    return target


if __name__ == "__main__":
    import os, sys

    os.umask(0o077)
    if sys.argv[1:] == ["fixture"]:
        extract({"reference": json.load(sys.stdin)})
    else:
        main()
