"""Structural metadata only. Use the same order as the four dataset adapters."""

from collections import Counter
from functools import lru_cache

from benchmarks import adapter
from benchmarks._closed import source
from core.prepare import SOURCES
from evidence import require, sample_key, samples, sha


def checked(lock, name):
    path = SOURCES / name
    require(sha(path.read_bytes()) == lock[name]["sha256"])
    return path


@lru_cache(None)
def metadata(u):
    import pyarrow.parquet as pq
    from pyarrow import csv

    cases = {s.case: sample_key(s) for s in samples() if s.dataset == u}
    lock = adapter(u)[1]
    result = {}
    if u == "hle_diamond":
        path = checked(lock, "test-00000-of-00001.parquet")
        records = (
            pq.ParquetFile(path)
            .read(columns=["category", "partition", "answer_type"])
            .to_pylist()
        )
        for i, x in enumerate(records, 1):
            result[cases[f"hle-diamond-{i:04}"]] = x
        require(
            Counter(x["partition"] for x in records)
            == {"reasoning": 500, "knowledge": 500}
        )
    if u in ("aa_lcr", "aa"):
        (name,) = [f for f in lock.get("files", lock) if f.endswith(".csv")]
        path = source(lock, name) if u == "aa_lcr" else checked(lock, name)
        fields = (
            ["document_category", "document_set_id"] if u == "aa_lcr" else ["domain"]
        )
        records = csv.read_csv(
            path,
            parse_options=csv.ParseOptions(newlines_in_values=True),
            convert_options=csv.ConvertOptions(include_columns=fields),
        ).to_pylist()
        groups = {}
        for i, x in enumerate(records, 1):
            if u == "aa":
                result[cases[f"aa-{i:04}"]] = x
            else:
                idx = groups.setdefault(
                    tuple(str(x[f]) for f in fields), len(groups) + 1
                )
                result[cases[f"lcr-{i:03}"]] = {
                    "category": x["document_category"],
                    "cluster": idx,
                }
        if u == "aa_lcr":
            require(len(groups) == 30)
    if u == "mmmu_pro":
        for name in sorted(lock["files"]):
            data = pq.ParquetFile(source(lock, name))
            for batch in data.iter_batches(
                columns=["id", "subject"], use_threads=False
            ):
                for x in batch.to_pylist():
                    cid = str(x["id"])
                    if cid in cases:
                        result[cases[cid]] = {"subject": x["subject"]}
        require(len({x["subject"] for x in result.values()}) == 30)
    require(set(result) == set(cases.values()))
    return result
