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


if __name__ == "__main__":
    main()
