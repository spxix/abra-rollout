"""Only expose the mask for files that remain visible after the publisher hides F2P."""

from pathlib import PurePosixPath
import re


def test_id(value):
    key = value.removeprefix("/testbed/").removeprefix("./")
    path = PurePosixPath(key.split("::", 1)[0])
    if (
        not key
        or key.startswith(("-", "/"))
        or ".." in path.parts
        or path.suffix != ".py"
    ):
        raise ValueError("unsafe feature test path")
    return key


def hidden(ref):
    return sorted({test_id(x).split("::", 1)[0] for x in ref["FAIL_TO_PASS"]})


def mask(ref):
    omit = set(hidden(ref))
    parts = []
    for block in re.split(r"(?m)(?=^diff --git )", ref["patch"]):
        if not block.strip():
            continue
        header = block.splitlines()[0]
        if not header.startswith("diff --git "):
            raise ValueError("invalid feature diff")
        if header.rsplit(" b/", 1)[-1] not in omit:
            parts.append(block)
    if not parts:
        raise ValueError("missing implementation mask")
    return "".join(parts)
