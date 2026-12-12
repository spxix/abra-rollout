import ast, json
from .._closed import clean_answer, score_answer, source, image, TASK, ENV, digest
from ..material import local

dependencies = ("_closed.py", "_validators.py", "validators.json", "validators.txt")


def prepare(src, lock, wanted=None):
    import pyarrow.parquet as pq
    import yaml

    ids = TASK / "data/samples/mmmu_pro.json"
    if digest(ids) != lock["sample_sha256"]:
        raise ValueError("MMMU sample digest")
    selected = set(json.loads(ids.read_text()))
    if len(selected) != 300:
        raise ValueError("MMMU sample count")
    path = ENV / "official/MMMU/mmmu-pro/prompts.yaml"
    if digest(path) != lock["prompt_sha256"]:
        raise ValueError("MMMU prompt digest")
    prompt = yaml.safe_load(path.read_text())["cot"]["vision"].encode()
    for name in sorted(lock["files"]):
        for batch in pq.ParquetFile(source(lock, name)).iter_batches(batch_size=4):
            for r in batch.to_pylist():
                cid = str(r["id"])
                if cid not in selected or (wanted is not None and cid not in wanted):
                    continue
                options = (
                    ast.literal_eval(r["options"])
                    if isinstance(r["options"], str)
                    else r["options"]
                )
                ref = dict(answer=r["answer"], options=options)
                yield cid, local(cid, prompt, ref, image=image(r["image"]["bytes"]))
