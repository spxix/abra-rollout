"""Geometry3K. Publisher answers for the full split and frozen triangle certificates."""

import base64
import json
import math
from core.files import sha
from .._answer_json import load_answer
from .._closed import selected_pool, image, clean_answer
from ..material import local

dependencies = ("_closed.py", "_answer_json.py")
FORMAT = """
Use the original diagram. Give only a JSON certificate. Specify "vertex" (the right-angle point), "legs" (an object mapping each two-letter leg to its numeric length), "target" (the two-letter requested segment), "squares" (the three numeric terms in the equation leg1² + leg2² = target² in that order), and "value" (the target length). Use exact numbers or decimals accurate to 0.00001. Do not give a choice letter."""


EXTRA = {
    "numeric": 'Use the diagram. Return only JSON with a numeric "value" accurate to 0.00001.',
    "text": 'Use the diagram. Return only JSON with the final answer as a string in "value".',
    "ratio": """Use the original diagram. Return only a JSON object. Include vertex (right-angle point), target (two-letter requested side), known (a map from the two-letter given side to its length and the three-letter given acute angle to its measure in degrees, vertex in the middle), factors ([target length / hypotenuse, given length / hypotenuse] using the angle), and value (target length). Use decimals accurate to 0.00001.""",
    "leg": """Use the diagram. Give only a JSON certificate. Include vertex (right-angle point), target (requested two-letter segment), known (map each given two-letter side to its numeric length), terms (numeric squares in order hypotenuse², given leg², target leg² in the equation hypotenuse² − given leg² = target leg²) and value (requested length). Use decimals accurate to 0.00001.""",
    "angles": """Use the diagram. Give only a JSON certificate. Include target (requested three-letter interior angle, vertex in the middle), known (map each other three-letter angle in the triangle to its numeric degrees), terms (numeric degrees of the two given angles then the requested angle, adding to 180), and value (requested degrees). Use decimals accurate to 0.00001.""",
}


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
                (
                    row["prompt"]
                    + "\n"
                    + EXTRA.get(row["reference"].get("operation"), FORMAT)
                ).encode(),
                row["reference"],
                image=image(raw),
            ),
        )


def close(x, y):
    return type(x) in (float, int) and math.isclose(x, y, rel_tol=0, abs_tol=1e-5)


def certificate(ref, obj):
    leg = ref["operation"] == "leg"
    expected = {"target", "known", "terms", "value"}
    if leg:
        expected.add("vertex")
    if not isinstance(obj, dict) or set(obj) != expected:
        return "schema"
    if obj["target"] not in (ref["target"], ref["target"][::-1]) or (
        leg and obj["vertex"] != ref["vertex"]
    ):
        return "binding"
    if not isinstance(obj["known"], dict) or len(obj["known"]) != 2:
        return "binding"

    def canonical(k):
        return min(k, k[::-1])

    values = {canonical(k): v for k, v in obj["known"].items()}
    if not all(close(values.get(canonical(k)), v) for k, v in ref["known"].items()):
        return "binding"
    terms = obj["terms"]
    if (
        not isinstance(terms, list)
        or len(terms) != 3
        or not all(
            type(t) in (float, int) and math.isfinite(t) and t > 0 for t in terms
        )
    ):
        return "equation"
    x, y = sorted(ref["known"].values())
    if leg:
        expected = [y * y, x * x, y * y - x * x]
    else:
        terms = [*sorted(terms[:2]), terms[2]]
        expected = [x, y, 180 - x - y]
    if not all(close(a, b) for a, b in zip(terms, expected, strict=True)):
        return "equation"
    return "pass" if close(obj["value"], ref["value"]) else "value"


def check(ref, obj):
    if ref.get("operation") in ("numeric", "text"):
        if not isinstance(obj, dict) or "value" not in obj:
            return "schema"
        x, y = obj["value"], ref["value"]
        if ref["operation"] == "numeric":
            ok = close(x, y)
        else:
            ok = isinstance(x, str) and x.strip().casefold() == y.strip().casefold()
        return "pass" if ok else "value"
    if ref.get("operation") == "ratio":
        if not isinstance(obj, dict) or set(obj) != {
            "vertex",
            "target",
            "known",
            "factors",
            "value",
        }:
            return "schema"
        if obj["vertex"] != ref["vertex"] or obj["target"] not in (
            ref["target"],
            ref["target"][::-1],
        ):
            return "binding"
        given = obj["known"]
        if not isinstance(given, dict) or len(given) != 2:
            return "binding"
        values = {min(k, k[::-1]): v for k, v in given.items()}
        if not all(
            close(values.get(min(k, k[::-1])), v) for k, v in ref["known"].items()
        ):
            return "binding"
        factors = obj["factors"]
        if (
            not isinstance(factors, list)
            or len(factors) != 2
            or not all(
                close(a, b) for a, b in zip(factors, ref["factors"], strict=True)
            )
        ):
            return "equation"
        return "pass" if close(obj["value"], ref["value"]) else "value"
    if ref.get("operation") in EXTRA:
        return certificate(ref, obj)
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
        label = check(ref, load_answer(clean_answer(answer)))
    except (ValueError, RecursionError, OverflowError):
        label = "schema"
    return dict(score=int(label == "pass"), label=label)
