"""Frozen user turns. No judge constraints or publisher messages in the solve input."""

import json
from core.files import encoded, sha
from .material import local
from ._closed import selected_pool

dependencies = ("_closed.py", "_dialogue.py")


def prepare(src, lock, wanted=None):
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        turns = [row["prompt"], *row["turns"]]
        checks = row["reference"]["checks"]
        if len(turns) != len(checks) or len(turns) != lock["rounds"]:
            raise ValueError("dialogue length mismatch")
        files, spec, ref = local(
            row["id"], turns[0].encode(), dict(turns=turns, checks=checks), system=b""
        )
        files["followups.json"] = encoded(turns[1:])
        spec["followups"] = dict(
            sha256=sha(files["followups.json"]),
            turns=[sha(x.encode()) for x in turns[1:]],
        )
        yield row["id"], (files, spec, ref)


def score(bits):
    if not bits or not all(
        isinstance(row, list) and row and all(type(x) is bool for x in row)
        for row in bits
    ):
        raise ValueError("invalid constraint verdict")
    passed = list(map(all, bits))
    return dict(
        score=int(all(passed)),
        label="pass" if all(passed) else "constraint",
        turn_pass=passed,
        satisfied=list(map(sum, bits)),
        required=list(map(len, bits)),
    )
