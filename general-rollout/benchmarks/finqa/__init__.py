"""FinQA execution accuracy against the released training answers."""

import math
import re
import json
from .._pages import allow_internet, backend, dependencies, material, tools
from .._closed import selected_pool


def prepare(src, lock, wanted=None):
    numeric = (
        "The page contains the original paragraphs and table rows in order. "
        "Return just the final number in the units of the report, rounded to five decimal places. "
        "Express rates as fractions, or include an explicit percent sign."
    )
    for line in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(line)
        rule = (
            "Return only yes or no."
            if isinstance(row["reference"]["answer"], str)
            else numeric
        )
        yield row["id"], material(row, rule)


def grade(ref, a, files, *, src, lock):
    text = a["answer"].strip()
    if isinstance(ref["answer"], str):
        ok = text.casefold() == ref["answer"].casefold()
        return dict(score=int(ok), label="pass" if ok else "boolean")
    if not re.fullmatch(
        r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?", text
    ):
        return dict(score=0, label="format")
    number = float(text.rstrip("%").replace(",", "")) / (
        100 if text.endswith("%") else 1
    )
    ok = math.isfinite(number) and round(number, 5) == round(ref["answer"], 5)
    return dict(score=int(ok), label="pass" if ok else "numeric")
