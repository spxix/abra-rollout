"""Exercise the frozen math validator, without logging any parsed expression."""

import json
import sys
from pathlib import Path

from benchmarks import _validators as verify
from core.files import freeze, read, sha


def check(ok):
    if not ok:
        raise ValueError("validator control failed")


def main():
    here = Path(__file__).resolve().parent
    staged = (
        here.parents[1] / ".data/processed" / here.name / "prepared/sand_math/rows.bin"
    )
    proof = read(here / "checks/sand_math.json")
    check(sha(staged.read_bytes()) == proof["sha256"])
    verify.setup("deepmath")
    count = 0
    for line in staged.open("rb"):
        ref = json.loads(line)["reference"]
        n = int(ref["answer"])
        verify.math_reference(ref)
        for s, expected in [(str(n), 1), (str(n + 1), 0)]:
            check(verify.math(ref, r"\boxed{" + s + "}")["score"] == expected)
        count += 1
    check(count == proof["accepted"])
    for answer, value in [(r"\boxed{\frac{84}{2}}", 1), ("", 0), (r"\boxed{41}", 0)]:
        check(verify.math(dict(answer="42"), answer)["score"] == value)
    try:
        verify.math_reference(dict(answer=""))
    except ValueError:
        pass
    else:
        raise ValueError("bad gold accepted")
    from importlib.metadata import version

    freeze(
        here / "checks/sand_math.controls.json",
        dict(
            sha256=proof["sha256"],
            version=version("math-verify"),
            gold=count,
            plus_one_rejected=count,
            equivalent=1,
            wrong=0,
            nop=0,
            invalid_reference="blocked",
        ),
    )
    print(count, "controls passed")


if __name__ == "__main__":
    main()
