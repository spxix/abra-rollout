from .._closed import clean_answer, score_answer, source
from ..material import local

dependencies = ("_closed.py", "_validators.py", "validators.json", "validators.txt")
metrics = {"score": (0, 1), "strict": (0, 1)}


def prepare(src, lock, wanted=None):
    import pyarrow.parquet as pq

    table = pq.read_table(source(lock, "data/train-00000-of-00001.parquet"))
    if len(table) != 300:
        raise ValueError("IFBench count")
    for i, r in enumerate(table.to_pylist(), 1):
        cid = f"if-{i:03}"
        if wanted is None or cid in wanted:
            yield cid, local(cid, r["prompt"].encode(), r)
