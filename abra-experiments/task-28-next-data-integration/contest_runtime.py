"""Account for both complete test columns across every locked 5x shard."""

import os
from contests import jobs, Remote, secure
from admit import HERE, read, require, freeze
import pyarrow.parquet as pq


def check():
    secure()
    manifests = [
        read(p) for p in sorted((HERE / "sources/contests").glob("part-*.json"))
    ]
    require(len(manifests) == 39)
    hq = read(HERE / "checks/contests.checkers.json")
    require(
        hq["testlib"] == hq["cpp_main"] == hq["hq"] == sum(x["hq"] for x in manifests)
    )
    totals = []
    for record, item in zip(
        manifests, sorted(jobs(), key=lambda x: x[2]["rfilename"]), strict=True
    ):
        require(
            item[1] == record["revision"]
            and item[2]["lfs"]["sha256"] == record["sha256"]
        )
        pf = pq.ParquetFile(Remote(*item))
        group = pf.metadata.row_group(0)
        fields = [
            group.column(i)
            for i in range(group.num_columns)
            if group.column(i).path_in_schema.startswith("test_cases.")
        ]
        require(
            len(fields) == 2
            and fields[0].num_values == fields[1].num_values
            and pf.num_row_groups == 1
        )
        require(sum(x.total_compressed_size for x in fields) == record["test_bytes"])
        totals.append(
            dict(
                tasks=group.num_rows,
                cases=fields[0].num_values,
                compressed=record["test_bytes"],
                has_index=any(x.has_offset_index for x in fields),
            )
        )
    summary = dict(
        shards=len(totals),
        columns=totals,
        checks=hq,
        image=read(HERE / "checks/environment.json")["tools"]["g++"],
    )
    freeze(HERE / "checks/full/contests.layout.json", summary)
    print(
        "contests",
        len(totals),
        sum(x["tasks"] for x in totals),
        sum(x["cases"] for x in totals),
    )


if __name__ == "__main__":
    os.umask(0o077)
    check()
