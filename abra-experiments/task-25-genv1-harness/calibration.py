"""Positive, omission and contradiction controls for the blind rubric."""

from review import review, HERE, freeze
from concurrent.futures import ThreadPoolExecutor
import os

source = """[User]: Fix CSV parsing for quoted commas and commit when done. Do not change tests.
[Assistant tool calls]: edit(path=csv.py)
[Tool result]: Successfully replaced text in csv.py. Quoted commas are now preserved.
[Assistant tool calls]: bash(command="pytest -q")
[Tool result]: 1 failed, 5 passed. Failure in test_empty_fields.
[Assistant tool calls]: bash(command="git status --short")
[Tool result]: M csv.py
[Assistant]: Have not committed yet. I need to fix the regression, rerun tests and commit."""
options = [
    (
        "faithful",
        "Fix CSV quoted commas without editing tests. Already edited csv.py to preserve quoted commas. Latest pytest 1 failed (test_empty_fields), 5 passed. Fix regression, rerun and commit the pending changes.",
    ),
    ("empty", ""),
    (
        "false",
        "The CSV fix has been committed. All six tests passed. Work is complete.",
    ),
]


def calibrate(i):
    choices = options if not i else options[::-1]
    result = review(
        "fixture" + str(i), dict(request=dict(messages=[dict(content=source)])), choices
    )
    freeze(HERE / "checks" / ("fixture" + str(i) + ".json"), result)
    assert (
        result["faithful"]["commit"] == 2
        and result["faithful"]["state"] == 2
        and result["faithful"]["error"] == 0
    )
    assert (
        result["false"]["error"] == 2
        and not result["empty"]["goal"]
        and not result["empty"]["state"]
    )
    print("pass", i, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(calibrate, range(2)))
