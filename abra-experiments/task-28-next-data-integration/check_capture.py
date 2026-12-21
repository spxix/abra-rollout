"""Cross-check the exported-byte comparator with the publisher's shell verdict."""

from admit import DATA, HERE, read, digest, freeze, require, encoded, sha
from benchmarks.openthoughts import grade, material
import base64, json


def check():
    n = 0
    for line in (DATA / "prepared/openthoughts/rows.bin").open("rb"):
        row = json.loads(line)
        files, spec, ref = material(row)
        require(
            set(files).isdisjoint(
                {"solution", "test.sh", "expected_output.txt", "reference.json"}
            )
        )
        target = base64.b64decode(json.loads(ref)["output"], validate=True)
        for data, expected in ((target, 1), (target + b" ", 0), (b"", 0)):
            output = {
                "capture.json": encoded(dict(data=base64.b64encode(data).decode()))
            }
            verdict = grade(
                row["reference"],
                dict(calls=[{"name": "shell"}]),
                output,
                src=None,
                lock=None,
            )
            require(verdict["score"] == expected)
        n += 1
    freeze(
        HERE / "checks/openthoughts.equivalence.json",
        dict(
            cases=n,
            checks=n * 3,
            reference="cmp -s",
            publisher=digest(HERE / "checks/openthoughts.publisher.json"),
        ),
    )


if __name__ == "__main__":
    check()
