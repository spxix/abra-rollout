"""FinQA numeric execution accuracy for a frozen, publisher-replayed program subset."""

import math
import re
from .._pages import allow_internet, backend, dependencies, prepare_pages, tools


def prepare(src, lock, wanted=None):
    yield from prepare_pages(
        lock,
        wanted,
        "The page contains the original paragraphs and table rows in order. "
        "Return just the final number in the units of the report, rounded to five decimal places. "
        "Express rates as fractions, or include an explicit percent sign.",
    )


def grade(ref, a, files, *, src, lock):
    text = a["answer"].strip()
    if not re.fullmatch(
        r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?", text
    ):
        return dict(score=0, label="format")
    number = float(text.rstrip("%").replace(",", "")) / (
        100 if text.endswith("%") else 1
    )
    ok = math.isfinite(number) and round(number, 5) == ref["answer"]
    return dict(score=int(ok), label="pass" if ok else "numeric")
