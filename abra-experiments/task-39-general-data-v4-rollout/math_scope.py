"""Audit final-answer objectives, retaining original references even when parsing fails."""

import re
from sources import OUT

NAMES = {"mathv4": "t39-02-mathv4", "poly": "t39-03-poly"}
LEGACY = "v4_mathv4"
BUILD = OUT / "math-draw"
PROOF = re.compile(
    r"\b(?:prove|proof|show|demonstrate|establish|verify|justify|confirm that|check that|disprove|proving|deduce that|explain why)\b|证明|求证",
    re.I,
)
RESULT = re.compile(
    r"\b(?:find|evaluate|compute|determine|calculate|give|list|solve|decide|whether|express|return|report|identify|construct|derive|write|obtain|classify|simplify|indicate|what|how many|which)\b|求出|计算",
    re.I,
)
OBJECT = re.compile(
    r"\b(?:provide|give|produce|exhibit)\b[^.;]{0,60}\b(?:example|conditions?|values?|formula|equations?|functions?|intervals?|bounds?|terms?|set|range|solution|parameters?|convergence|series|sequence|coefficients?|limit|expressions?)\b",
    re.I,
)
PROSE = re.compile(
    r"^(?:q\.?e\.?d\.?|proof|proved|shown|see (?:the )?(?:proof|solution)|as (?:required|stated)|no answer|n/a|证毕)[.! ]*$",
    re.I,
)


def canonical(t):
    t = t.strip().removeprefix(r"\(").removesuffix(r"\)")
    return (
        re.sub(r"\s+|\$|\\(?:left|right|displaystyle|quad|,|;|!)|[{}]", "", t)
        .strip("., ")
        .casefold()
    )


def objective(q, a):
    # Inspect the assigned task, never the pre-conversion task or the reasoning length.
    if not PROOF.search(q):
        return "answer_task"
    if RESULT.search(q) or OBJECT.search(q):
        return "mixed_objective"
    normalized = canonical(a)
    supplied = any(
        canonical(x) == normalized
        for x in re.findall(r"\$[^$]+\$|\\\[.*?\\\]|\\\(.*?\\\)", q, re.S)
    )
    verify_given = re.search(
        r"\b(?:verify|show|prove|establish)\s+that\b.*\bgiven\b", q, re.I | re.S
    )
    restates = normalized and len(normalized) >= 4 and normalized in canonical(q)
    if (
        (supplied and verify_given)
        or PROSE.fullmatch(a.strip())
        or (
            re.search(
                r"\b(?:prove|show|verify|demonstrate|establish)\s+that\b|证明|求证",
                q,
                re.I,
            )
            and (supplied or (restates and re.search(r"[=<>]|\\(?:ge|le|implies)", a)))
        )
    ):
        return "proof_only"
    return "inspect"
