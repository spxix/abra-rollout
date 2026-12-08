import json
import base64, io, re
from ..material import checked, local
from .._templates import template


def prepare(src, lock, wanted=None):
    import pyarrow.parquet as pq

    name = "test-00000-of-00001.parquet"
    system = template(src, lock, "run_model_predictions.py", "SYSTEM_PROMPT").encode()
    judge = template(src, lock, "run_judge_results.py", "JUDGE_PROMPT")
    table = pq.read_table(
        io.BytesIO(checked(src / name, lock[name]["sha256"])),
        columns=["question", "answer", "image"],
    )
    for i, r in enumerate(table.to_pylist(), 1):
        cid = f"hle-diamond-{i:04}"
        if wanted is not None and cid not in wanted:
            continue
        image = None
        if r["image"]:
            mime, data = re.fullmatch(
                r"data:(image/(?:png|jpeg|gif|webp));base64,(.+)", r["image"], re.S
            ).groups()
            image = mime, base64.b64decode(data, validate=True)
        yield (
            cid,
            local(
                cid,
                r["question"].encode(),
                dict(question=r["question"], answer=str(r["answer"]), template=judge),
                system,
                image,
            ),
        )


dependencies = ("_llm_judge.py", "_templates.py")


def verdict(content):
    obj = json.loads(content)
    confidence = obj.get("confidence")
    if (
        obj.get("strict") is not True
        or type(confidence) is not int
        or not 0 <= confidence <= 100
        or not all(
            isinstance(obj.get(k), str) for k in ("extracted_final_answer", "reasoning")
        )
    ):
        raise ValueError("invalid verdict")
    label = obj["correct"]
    return dict(score={"yes": 1, "no": 0}[label], label=label)


def judge_payload(ref, answer, model):
    payload = dict(model=model, reasoning_effort="medium", temperature=0, messages=[])
    prompt = ref["template"].format(
        question=ref["question"], correct_answer=ref["answer"], response=answer
    )
    payload.update(
        max_completion_tokens=4096,
        response_format={"type": "json_object"},
    )
    payload["messages"].append(
        dict(
            role="system",
            content='Return a JSON object with string fields "extracted_final_answer" and "reasoning", a "correct" field equal to "yes" or "no", an integer "confidence" between 0 and 100, and the boolean field "strict" set to true.',
        )
    )
    payload["messages"].append(dict(role="user", content=prompt))
    return payload


invalid_judgments = dict(score=0, label="judge_failed", attempts=3)
