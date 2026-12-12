import csv, io
from ..material import checked, local
from .._templates import template

metrics = {"score": (-1, 0, 1)}


def prepare(src, lock, wanted=None):
    name = "AA-Omniscience_dataset_public.csv"
    system = template(src, lock, "README.md", "OMNISCIENCE_ANSWER_PROMPT")
    judge = template(src, lock, "README.md", "OMNISCIENCE_GRADER_TEMPLATE")
    data = checked(src / name, lock[name]["sha256"]).decode("utf-8-sig")
    for i, r in enumerate(csv.DictReader(io.StringIO(data, newline="")), 1):
        cid = f"aa-{i:04}"
        if wanted is not None and cid not in wanted:
            continue
        ref = dict(question=r["question"], answer=str(r["answer"]), template=judge)
        yield (
            cid,
            local(
                cid,
                r["question"].encode(),
                ref,
                system.format(domain=r["domain"], subtopic=r["subtopic"]).encode(),
            ),
        )


dependencies = ("_llm_judge.py", "_templates.py")


def passed(result):
    return result["label"] == "A"


def verdict(content):
    return dict(score={"A": 1, "B": -1, "C": 0, "D": 0}[content], label=content)


def judge_payload(ref, answer, model):
    prompt = ref["template"].format(
        question=ref["question"], target=ref["answer"], predicted_answer=answer
    )
    return dict(
        model=model,
        reasoning_effort="medium",
        temperature=0,
        messages=[dict(role="user", content=prompt)],
    )
