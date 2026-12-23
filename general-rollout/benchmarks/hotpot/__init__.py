"""HotpotQA v1 distractor. Answer and supporting-fact metrics follow hotpot_evaluate_v1."""

import re
import string
from collections import Counter
from .._answer_json import load_answer
from .._pages import allow_internet, backend, dependencies, prepare_pages, tools

dependencies = (*dependencies, "_answer_json.py")

metrics = {
    "score": (0, 1),
    "em": (0, 1),
    "sp_em": (0, 1),
    "f1": None,
    "sp_f1": None,
    "joint_em": (0, 1),
    "joint_f1": None,
}


def prepare(src, lock, wanted=None):
    yield from prepare_pages(
        lock,
        wanted,
        'Return only JSON with "answer" (a short string) and "supporting_facts" '
        "(a list of [exact page title, zero-based sentence index] pairs). Include all and only the supporting sentences.",
    )


def normalize(text):
    text = text.lower().translate(str.maketrans("", "", string.punctuation))
    return " ".join(re.sub(r"\b(a|an|the)\b", " ", text).split())


def f1(prec, rec):
    return 2 * prec * rec / (prec + rec) if prec + rec else 0.0


def score(pred, ref):
    gold = normalize(ref["answer"])
    answer = normalize(pred["answer"])
    correct = sum((Counter(answer.split()) & Counter(gold.split())).values())
    if answer != gold and {answer, gold} & {"yes", "no", "noanswer"}:
        correct = 0
    p, r = correct / max(1, len(answer.split())), correct / max(1, len(gold.split()))
    evidence = set(map(tuple, pred["supporting_facts"]))
    support = set(map(tuple, ref["support"]))
    n = len(evidence & support)
    ps, rs = n / max(1, len(evidence)), n / max(1, len(support))
    em, sp = int(answer == gold), int(evidence == support)
    return dict(
        score=em * sp,
        em=em,
        sp_em=sp,
        f1=f1(p, r),
        sp_f1=f1(ps, rs),
        joint_em=em * sp,
        joint_f1=f1(p * ps, r * rs),
        label="pass" if em * sp else "answer" if not em else "evidence",
    )


def grade(ref, a, files, *, src, lock):
    try:
        pred = load_answer(a["answer"])
        facts = pred["supporting_facts"]
        if not (
            isinstance(pred["answer"], str)
            and isinstance(facts, list)
            and all(
                isinstance(x, list)
                and len(x) == 2
                and isinstance(x[0], str)
                and type(x[1]) is int
                for x in facts
            )
        ):
            raise ValueError()
    except (ValueError, KeyError, TypeError, RecursionError):
        return dict.fromkeys(metrics, 0) | {"label": "format"}
    return score(pred, ref)


def valid_metric(key, result):
    if key not in ("f1", "sp_f1", "joint_f1"):
        return False
    if not all(
        type(result.get(k)) in (float, int) and 0 <= result[k] <= 1
        for k in ("f1", "sp_f1", "joint_f1")
    ):
        return False
    if (
        result["score"] != result["joint_em"]
        or result["joint_em"] != result["em"] * result["sp_em"]
    ):
        return False
    if result["sp_em"] and result["sp_f1"] != 1:
        return False
    return result["joint_f1"] <= min(result["f1"], result["sp_f1"]) + 1e-12
