"""Geometry3K. Require an explicit, point-labelled sum-of-squares certificate."""

import base64
import json
import math
from core.files import sha
from .._closed import selected_pool, image, clean_answer
from ..material import local

dependencies = ("_closed.py",)
FORMAT = """
Use the original diagram. Give only a JSON certificate. Specify "vertex" (the right-angle point), "legs" (an object mapping each two-letter leg to its numeric length), "target" (the two-letter requested segment), "squares" (the three numeric terms in the equation leg1² + leg2² = target² in that order), and "value" (the target length). Use exact numbers or decimals accurate to 0.00001. Do not give a choice letter."""


def prepare(src, lock, wanted=None):
    for line in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(line)
        cid = row["id"]
        if wanted is not None and cid not in wanted:
            continue
        raw = base64.b64decode(row["image"], validate=True)
        if sha(raw) != row["image_sha256"]:
            raise ValueError("diagram drift")
        yield (
            cid,
            local(
                cid,
                (row["prompt"] + "\n" + FORMAT).encode(),
                row["reference"],
                image=image(raw),
            ),
        )


def close(x, y):
    return type(x) in (float, int) and math.isclose(x, y, rel_tol=0, abs_tol=1e-5)


def check(ref, obj):
    if not isinstance(obj, dict) or set(obj) != {
        "target",
        "legs",
        "squares",
        "vertex",
        "value",
    }:
        return "schema"
    if obj["vertex"] != ref["vertex"] or obj["target"] not in (
        ref["target"],
        ref["target"][::-1],
    ):
        return "binding"
    legs = obj["legs"]
    if not isinstance(legs, dict) or len(legs) != 2:
        return "binding"
    values = {"".join(sorted(k)): v for k, v in legs.items()}
    if set(values) != set(ref["legs"]) or not all(
        close(values[k], v) for k, v in ref["legs"].items()
    ):
        return "leg"
    s = obj["squares"]
    if (
        not isinstance(s, list)
        or len(s) != 3
        or any(type(x) not in (float, int) or not math.isfinite(x) or x <= 0 for x in s)
    ):
        return "equation"
    a, b = sorted(x * x for x in ref["legs"].values())
    if not all(close(x, y) for x, y in zip([*sorted(s[:2]), s[2]], [a, b, a + b])):
        return "equation"
    return "pass" if close(obj["value"], ref["value"]) else "value"


def score_answer(src, lock, ref, answer):
    try:
        label = check(ref, json.loads(clean_answer(answer)))
    except (ValueError, RecursionError, OverflowError):
        label = "schema"
    return dict(score=int(label == "pass"), label=label)
