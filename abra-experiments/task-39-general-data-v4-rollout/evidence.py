"""Inspect public provenance snapshots using verified, bounded range requests."""

from sources import *
import io, zipfile
import pyarrow.parquet as pq

PINS = {
    "wiki": ("wikimedia/wikipedia", "b04c8d1ceb2f5cd4588862100d08de323dccfbaa"),
    "papers": (
        "librarian-bots/arxiv-metadata-snapshot",
        "c428226b689a0e17db2cd55265133b9eca15d97f",
    ),
    "sec": ("TeraflopAI/SEC-EDGAR", "43de32c4c3cd4a56c26757345a4ec6db04fccda0"),
    "reports": (
        "chiheemwong/cleaned_sec_docs",
        "14108db4581523da7832e8c9f1d18bcbe2e9d6ad",
    ),
}


def inspect_tree(name):
    folder = RAW / name
    folder.mkdir(exist_ok=True)
    secure(folder)
    path = folder / "tree.json"
    if not path.exists():
        repo, rev = PINS[name]
        r = get(f"https://huggingface.co/api/datasets/{repo}/revision/{rev}?blobs=true")
        if r.status_code != 200:
            raise ValueError(r.status_code)
        x = r.json()
        if x["sha"] != rev:
            raise ValueError("revision")
        save(
            path,
            dict(
                repo=repo,
                revision=rev,
                license=(x.get("cardData") or {}).get("license"),
                files=x["siblings"],
            ),
        )
    return read(path)


class Remote(io.RawIOBase):
    def __init__(self, name, f):
        t = inspect_tree(name)
        self.size = f["size"]
        self.pos = 0
        self.url = f"https://huggingface.co/datasets/{t['repo']}/resolve/{t['revision']}/{f['rfilename']}"
        self.etag = f["lfs"]["sha256"]

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = [0, self.pos, self.size][whence] + offset
        if self.pos < 0:
            raise OSError
        return self.pos

    def read(self, n=-1):
        lo = self.pos
        hi = self.size if n < 0 else min(self.size, lo + n)
        if hi <= lo:
            return b""
        if hi - lo > 64 * 2**20:
            raise ValueError("oversize")
        with get(
            self.url, headers={"Range": f"bytes={lo}-{hi - 1}"}, stream=True
        ) as response:
            if (
                response.status_code != 206
                or response.headers.get("Content-Range")
                != f"bytes {lo}-{hi - 1}/{self.size}"
            ):
                raise ValueError(response.status_code)
            data = response.content
            if len(data) != hi - lo:
                raise IOError
        self.pos = hi
        return data


def parts(name):
    expr = {
        "wiki": "20231101.en/",
        "sec": "10-K/",
        "reports": "data/10K/",
        "papers": "data/train-",
        "spiqa": "train_val/SPIQA_train_val_Images.zip",
    }[name]
    return [x for x in inspect_tree(name)["files"] if x["rfilename"].startswith(expr)]


def inspect_format(name):
    try:
        ps = parts(name)
        f = Remote(name, ps[0])
        if name == "spiqa":
            with zipfile.ZipFile(f) as z:
                print(name, "members", len(z.filelist), flush=True)
        else:
            p = pq.ParquetFile(f)
            group = p.metadata.row_group(0)
            print(
                name,
                len(ps),
                p.num_row_groups,
                p.metadata.num_rows,
                [
                    (
                        group.column(i).path_in_schema,
                        group.column(i).total_compressed_size,
                    )
                    for i in range(min(group.num_columns, 22))
                ],
                flush=True,
            )
    except Exception as e:
        print(
            name,
            type(e).__name__,
            e.args[0] if e.args and type(e.args[0]) == int else "",
            flush=True,
        )


if __name__ == "__main__":
    with cf.ThreadPoolExecutor(5) as pool:
        list(pool.map(inspect_format, [*PINS, "spiqa"]))
