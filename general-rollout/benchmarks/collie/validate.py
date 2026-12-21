"""Evaluate a data-only graph of the pinned publisher's constraint objects."""

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve()
BASE = next(p for p in ROOT.parents if (p / "general-rollout/benchmarks").is_dir())
os.environ["NLTK_DATA"] = str(BASE / ".local/general-rollout/omni/nltk")
CODE = BASE / ".data/processed/task-28-next-data-integration/collie/constraints.py"
CLASSES = "InputLevel TargetLevel Count Position Constraint ForEach Relation Reduction All".split()


def load():
    raw = CODE.read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != "78dfee7049ee738cef6b63b665bb0f05786096e8989dd9f11d429c6736073736"
    ):
        raise ValueError("checker drift")
    scope = {"__name__": "collie_official"}
    exec(compile(raw, "constraints.py", "exec"), scope)
    return {k: scope[k] for k in CLASSES}


def restore(x, classes):
    if isinstance(x, list):
        return [restore(t, classes) for t in x]
    if isinstance(x, dict):
        cls = classes[x["kind"]]
        obj = object.__new__(cls)
        vars(obj).update({k: restore(v, classes) for k, v in x["values"].items()})
        return obj
    return x


def check(classes, ref, answer):
    validator = restore(ref["constraint"], classes)
    if isinstance(validator, classes["All"]):
        if len(validator.callables) != len(ref["targets"]):
            raise ValueError("missing subtarget")
        tasks = list(zip(validator.callables, ref["targets"], strict=True))
    else:
        tasks = [(validator, ref["targets"])]
    if not tasks:
        raise ValueError("empty constraint")
    votes = []
    for rule, target in tasks:
        try:
            votes.append(bool(answer.strip() and rule(answer, target)))
        except (IndexError, ValueError, TypeError, ZeroDivisionError, AttributeError):
            votes.append(False)
    return dict(
        score=int(all(votes)),
        criteria=votes,
        label="pass" if all(votes) else "constraint",
    )


if __name__ == "__main__":
    classes = load()
    for raw in sys.stdin.buffer:
        ref, text = json.loads(raw)
        print(json.dumps(check(classes, ref, text)))
