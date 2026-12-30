"""HLE extraction for verifiable answers. Preserve each weighted Cisco criterion."""

from decimal import Decimal
from functools import lru_cache
import json, re
from core.errors import InconclusiveVerifier
from core.files import sha
from .._pool import prepare_pool as prepare
from .._closed import clean_answer as clean_answer, payload
from .._templates import template
from .._science import SYSTEM, record, reason
from .. import adapter, hle_diamond

dependencies = (
    "_pool.py",
    "_closed.py",
    "_llm_judge.py",
    "_science.py",
    "_templates.py",
    "hle_diamond/__init__.py",
    "hle_diamond/hle-diamond-04eeb7ef.json",
)


def identity(ref):
    return sha(json.dumps(ref, sort_keys=True, ensure_ascii=False).encode())


@lru_cache(None)
def formats():
    # Recover the publisher field for previously frozen references without mutating them.
    from core import pool, assets

    ds = "cisco_rl_reasoning"
    mapping = {}
    for raw in pool.records(ds, assets.binding(ds)["pool_index"]):
        row = json.loads(raw)
        key = identity(row["reference"])
        if mapping.setdefault(key, row["format"]) != row["format"]:
            raise ValueError("inconsistent format")
    return mapping


def kind(ref):
    name = ref["format"] if "format" in ref else formats()[identity(ref)]
    if (name == "verifiable" and ref.get("rubric") is None) or (
        name == "rubric" and ref.get("rubric")
    ):
        return name
    raise InconclusiveVerifier("science_format")


@lru_cache(None)
def hle():
    from core.prepare import SOURCES

    return template(
        SOURCES, adapter("hle_diamond")[1], "run_judge_results.py", "JUDGE_PROMPT"
    )


ITEM = re.compile(r"(?m)^\s*(\d+)\.\s+")
WEIGHT = re.compile(r"(?i)(?<![.\w+-])(\d+(?:\.\d+)?)\s+points?\b")
TOTAL = re.compile(
    r"(?im)^\s*(?:\*\*)?total(?:\s+score)?\s*:?\s*(?:\*\*)?\s*(\d+(?:\.\d+)?)\s+points?\b"
)


def rubric(text):
    def check(valid):
        if not valid:
            raise InconclusiveVerifier("science_rubric")

    check(isinstance(text, str))
    totals = list(TOTAL.finditer(text))
    check(len(totals) == 1)
    total = totals[0]
    parts = ITEM.split(text[: total.start()])
    check(not parts[0].strip() and len(parts) > 1)
    criteria = {}
    for num, body in zip(parts[1::2], parts[2::2], strict=True):
        weight = WEIGHT.findall(body)
        check(
            int(num) == len(criteria) + 1
            and len(weight) == 1
            and Decimal(weight[0]) > 0
        )
        criteria[int(num)] = Decimal(weight[0])
    check(
        sum(criteria.values()) == Decimal(total[1])
        and len(WEIGHT.findall(text)) == len(criteria) + 1
    )
    return criteria


def judge_payload(ref, answer, model):
    if kind(ref) == "verifiable":
        request = hle_diamond.judge_payload(dict(ref, template=hle()), answer, model)
        request["messages"][0]["content"] += (
            "\n"
            + SYSTEM
            + """
Apply HLE extraction to the final answer. For this science task check numerical precision as specified, dimensions, equivalent units and conversions, stated conditions, and all explicitly requested derivations and subparts. Accept mathematically equivalent answers and valid alternative methods. The science requirements take precedence over a literal comparison and an arbitrary numeric tolerance. Only a fully correct answer qualifies. Use REVIEW as specified above for a defective reference or materially ambiguous question."""
        )
        return request
    weights = rubric(ref["rubric"])
    return payload(
        model,
        SYSTEM
        + """
Grade the response strictly against every original Cisco criterion using its original numbering, rules and weights. Do not add, merge, omit or revise any criterion. For each entry give the integer id, numerical points earned and a short factual reason. Award full points for a satisfied criterion, zero otherwise, following any explicit partial credit rules. Return {"items":[{"id":1,"points":0,"reason":"..."}],"total":0} covering ALL items with the exact sum of earned points, or REVIEW as above. Do not report a global correctness verdict.""",
        json.dumps(
            dict(
                question=ref["question"],
                reference=ref["answer"],
                rubric=ref["rubric"],
                required_ids=list(weights),
                response=answer,
            ),
            ensure_ascii=False,
        ),
    )


def number(x):
    if type(x) not in (int, float) or not Decimal(str(x)).is_finite():
        raise ValueError("invalid score type")
    return Decimal(str(x))


def verdict_with_reference(ref, content):
    obj = record(content)
    if kind(ref) == "verifiable":
        reason(obj["reasoning"])
        if obj.get("verdict") is not None:
            raise ValueError("inconsistent HLE judgement")
        result = hle_diamond.verdict(content)
        if result["score"] and obj["extracted_final_answer"].strip().lower() in (
            "",
            "none",
        ):
            raise ValueError("missing final answer")
        return dict(result, protocol="hle-science-v1")
    weights = rubric(ref["rubric"])
    items = obj["items"]
    if "verdict" in obj or not isinstance(items, list) or len(items) != len(weights):
        raise ValueError("rubric coverage")
    earned = {}
    for entry in items:
        key = entry["id"]
        reason(entry["reason"])
        if type(key) is not int or key not in weights or key in earned:
            raise ValueError("invalid criterion id")
        points = number(entry["points"])
        if points not in (0, weights[key]):
            raise ValueError("illegal criterion points")
        earned[key] = points
    total = sum(earned.values())
    possible = sum(weights.values())
    if set(earned) != set(weights) or number(obj["total"]) != total:
        raise ValueError("inconsistent rubric total")
    return dict(
        score=int(total == possible),
        label="full" if total == possible else "partial" if total else "fail",
        protocol="cisco-rubric-v1",
        raw_score=float(total),
        maximum=float(possible),
        criteria=[
            dict(id=k, points=float(earned[k]), maximum=float(w))
            for k, w in weights.items()
        ],
    )
