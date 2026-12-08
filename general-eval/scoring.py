"""Protocol scores. Callers verify source and artifact digests before grading."""

import ast
import json
import os
import sys
from functools import cache
from pathlib import Path


@cache
def math_grader(source):
    # MathArena imports optional Lean and hash tools even for ordinary contests.
    sys.path.insert(0, str(source))
    path = Path(source) / "matharena/grader.py"
    tree = ast.parse(path.read_text())
    unused = {"matharena.tools.lean_execution", "matharena.tools.submit_answer"}
    tree.body = [
        n
        for n in tree.body
        if not isinstance(n, ast.ImportFrom) or n.module not in unused
    ]
    ns = {}
    exec(compile(tree, str(path), "exec"), ns)
    return ns["extract_and_grade"]


def math(source, config, truth, answer, tokens):
    if config.get("lean") or truth.startswith("hash:"):
        raise ValueError("unsupported competition")
    value, correct, _ = math_grader(source)(
        [{"role": "assistant", "content": answer}], tokens, truth, config
    )
    return dict(
        score=int(correct), extracted=value is not None and bool(str(value).strip())
    )


def office(reward, truth, answer, length):
    if length or not answer.strip():
        return dict(score=0, exact=0)
    return {
        key: int(reward.score_answer(truth, answer, tolerance=t))
        for key, t in (("score", 0.01), ("exact", 0.0))
    }


def automation(task, data, length):
    os.environ["AUTOMATIONBENCH_STRICT_ASSERTIONS"] = "1"
    from automationbench.rubric import partial_credit, task_completed_correctly
    from automationbench.schema.world import WorldState

    world = WorldState.model_validate_json(data)
    initial = task["initial"]
    if world.meta.allowed_services != initial["allowed_services"] or not task["checks"]:
        raise ValueError("invalid state or rubric")
    state = dict(
        info=dict(assertions=task["checks"]),
        initial_state=initial["initial_state"],
        world=world,
    )
    # The official strict metric reads the cache populated by partial_credit.
    partial_credit(state)
    passed = task_completed_correctly(state)
    return dict(score=int(passed and not length))


def verdict(benchmark, content):
    if benchmark == "aa":
        return dict(score={"A": 1, "B": -1, "C": 0, "D": 0}[content], label=content)
    if benchmark != "hle_diamond":
        raise ValueError("unknown judge")
    obj = json.loads(content)
    confidence = obj.get("confidence")
    if (
        obj.get("strict") is not True
        or type(confidence) is not int
        or not 0 <= confidence <= 100
        or not all(
            isinstance(obj.get(k), str) for k in ("extracted_final_answer", "reasoning")
        )
    ):
        raise ValueError("invalid verdict")
    label = obj["correct"]
    return dict(score={"yes": 1, "no": 0}[label], label=label)


if __name__ == "__main__":
    import contextlib, io

    with contextlib.redirect_stdout(io.StringIO()):
        result = math(Path(sys.argv[1]), **json.load(sys.stdin))
    print(json.dumps(result))
