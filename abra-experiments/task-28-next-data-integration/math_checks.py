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
    if sys.argv[1:] == ["full"]:
        import gzip

        proof = read(here / "checks/full/sand_math.screen.json")
        source = (
            here.parents[1] / ".data/processed" / here.name / "full/sand_math.screen.gz"
        )
        check(sha(source.read_bytes()) == proof["sha256"])
        verify.setup("deepmath")
        flags = []
        with gzip.open(source, "rb") as f:
            for line in f:
                ref = json.loads(line)["reference"]
                gold = ref["answer"]
                try:
                    (value,) = verify.math_reference(ref)
                    valid = (
                        value.is_number is True
                        and value.is_real is True
                        and value.is_finite is True
                        and verify.math(ref, r"\boxed{" + gold + "}")["score"] == 1
                        and verify.math(ref, r"\boxed{(" + gold + ")+1}")["score"] == 0
                        and verify.math(ref, "")["score"] == 0
                        and verify.math(
                            ref, r"\boxed{" + ("1" if value == 0 else "0") + "}"
                        )["score"]
                        == 0
                    )
                except Exception:
                    valid = False
                flags.append(bool(valid))
        check(len(flags) == proof["passed"])
        freeze(
            here / "checks/full/sand_math.publisher.json",
            dict(
                screen=proof["sha256"],
                valid=flags,
                passed=sum(flags),
                validator=sha(Path(verify.__file__).read_bytes()),
            ),
        )
        print("sand_math", len(flags), sum(flags))
        return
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
