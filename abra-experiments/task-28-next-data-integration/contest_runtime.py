"""Request physical test data on the smallest 5x shard. Enforce bounded local reads."""

import os, io, json
from contests import jobs, Remote, secure, COLUMNS
from admit import HERE, DATA, read, require, freeze, sha, encoded
import pyarrow.parquet as pq


def check():
    secure()
    manifests = [
        read(p) for p in sorted((HERE / "sources/contests").glob("part-*.json"))
    ]
    require(len(manifests) == 39)
    smallest = min(manifests, key=lambda x: x["test_bytes"])
    item = next(x for x in jobs() if x[2]["rfilename"] == smallest["file"])
    require(
        item[1] == smallest["revision"]
        and item[2]["lfs"]["sha256"] == smallest["sha256"]
    )
    f = Remote(*item)
    pf = pq.ParquetFile(f)
    g = pf.metadata.row_group(0)
    side = {}
    for i in range(g.num_columns):
        col = g.column(i)
        if not col.path_in_schema.startswith("test_cases."):
            continue
        start = (
            col.dictionary_page_offset
            if col.has_dictionary_page
            else col.data_page_offset
        )
        f.seek(start)
        segment = f.read(min(2**20, col.total_compressed_size))
        require(len(segment) == 2**20)
        side[col.path_in_schema.split(".")[-1]] = dict(
            start=start,
            prefix=sha(segment),
            page_index=col.has_offset_index,
            bytes=col.total_compressed_size,
            values=col.num_values,
            codec=col.compression,
        )
    require(len(side) == 2)
    requests = []

    class Limited(Remote):
        def read(self, n=-1):
            requests.append(n)
            if n > 64 * 2**20:
                raise OSError("per-read limit")
            return super().read(n)

    try:
        next(
            pq.ParquetFile(Limited(*item)).iter_batches(
                batch_size=1, columns=["test_cases"], use_threads=False
            )
        )
        error = None
    except (OSError, ValueError) as exc:
        error = type(exc).__name__
    summary = dict(
        shards=len(manifests),
        single_group=sum(x["groups"] == 1 for x in manifests),
        offset_index=sum(x["indexed"] for x in manifests),
        rows=sum(x["rows"] for x in manifests),
        both_ten=sum(x["enough"] for x in manifests),
        hq=sum(x["hq"] for x in manifests),
        smallest=smallest["sha256"],
        test_columns=side,
        maximum_requested=max(requests),
        maximum_allowed=64 * 2**20,
        batch_size=1,
        outcome=error,
    )
    freeze(HERE / "checks/contests.runtime.json", summary)
    print(summary["maximum_requested"], error, summary["hq"])


if __name__ == "__main__":
    os.umask(0o077)
    check()
