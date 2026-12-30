"""SPARK §4 consistency check against the independent response, applied to each sample."""

import json
from .._pool import prepare_pool as prepare
from .._closed import clean_answer as clean_answer, payload
from .._science import SYSTEM, record, reason

dependencies = ("_pool.py", "_closed.py", "_llm_judge.py", "_science.py")


def judge_payload(ref, answer, model):
    return payload(
        model,
        SYSTEM
        + """
Check semantic equivalence between the independent response and the published solution for the original question. Check the core scientific conclusions, critical facts, necessary reasoning, conditions of validity and every requested subquestion. Accept equivalent statements and sound alternative derivations. Do not demand the reference wording, length or every intermediate step. A materially erroneous justification cannot pass on the conclusion alone. Do not invent a rubric or requirements absent from the question. Return verdict CORRECT or INCORRECT and a short reason, or REVIEW as specified above.""",
        json.dumps(
            dict(
                question=ref["question"],
                published_solution=ref["answer"],
                response=answer,
            ),
            ensure_ascii=False,
        ),
    )


def verdict_with_reference(ref, content):
    obj = record(content)
    reason(obj["reason"])
    return dict(
        score={"CORRECT": 1, "INCORRECT": 0}[obj["verdict"]],
        label=obj["verdict"],
        protocol="spark-semantic-v1",
    )
