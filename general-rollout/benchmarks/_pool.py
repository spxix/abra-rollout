import base64, json
from core.files import read, sha
from ._closed import BASE, TASK, digest, image
from .material import local


def original_image(row):
    import pyarrow.parquet as pq

    path = (TASK / row["image_path"]).resolve()
    if not path.is_relative_to(TASK):
        raise ValueError("invalid image path")
    i = row["image_row"]
    if i < 0:
        raise ValueError("invalid image offset")
    table = pq.ParquetFile(path)
    for group in range(table.num_row_groups):
        size = table.metadata.row_group(group).num_rows
        if i < size:
            break
        i -= size
    else:
        raise ValueError("missing image")
    for batch in table.iter_batches(
        row_groups=[group], batch_size=8, columns=["images"]
    ):
        if i < len(batch):
            (pictures,) = batch.column(0)[i].as_py()
            if sha(pictures["bytes"]) != row["image_sha256"]:
                raise ValueError("original image digest mismatch")
            return image(pictures["bytes"])
        i -= len(batch)
    raise ValueError("missing image")


def prepare_pool(src, lock, wanted=None):
    name = lock["pool"]
    audit = read(BASE / "abra-experiments/task-13-omni/data/audit.json")[name]
    path = TASK / "pools" / (name + ".jsonl")
    if (
        audit.get("document_rescan_hits") != 0
        or audit["status"] != "accepted"
        or digest(path) != audit["sha256"]
    ):
        raise ValueError("training pool has not passed the full audit")
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            cid = str(row["id"])
            if wanted is not None and cid not in wanted:
                continue
            prompt = row["prompt"]
            ref = dict(row["reference"])
            pic = None
            if name in ("finevision", "science_open"):
                ref["question"] = prompt
                if not ref["answer"].strip():
                    raise ValueError("missing reference")
            if name == "finevision":
                pic = original_image(row)
                ref["image_url"] = (
                    "data:" + pic[0] + ";base64," + base64.b64encode(pic[1]).decode()
                )
            if name == "deepmath":
                prompt += "\n\nPut your final answer in \\boxed{}."
            if name == "deepcoder":
                fn = ref.get("fn_name")
                if fn:
                    if not fn.isidentifier():
                        raise ValueError("invalid function entry point")
                    prompt += f"\n\nImplement {fn} as a top-level function or a method of Solution."
                else:
                    prompt += (
                        "\n\nRead from standard input and write to standard output."
                    )
                prompt += "\n\nReturn the complete Python 3 solution in one fenced python code block."
            system = row.get("system_prompt", row.get("system"))
            yield (
                cid,
                local(
                    cid, prompt.encode(), ref, system.encode() if system else None, pic
                ),
            )
