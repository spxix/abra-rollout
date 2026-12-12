"""Run inside the independent offline verifier guest."""

import ast, json, re
from pathlib import Path


def official():
    tree = ast.parse(Path("/app/code_reward.py").read_bytes())
    tree.body = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name in {"extract_code_from_model", "postprocess_lcb_sample"}
    ]
    env = dict(json=json, re=re)
    exec(compile(tree, "code_reward.py", "exec"), env)
    return env


def verdict(values, total):
    if not total or not values or len(values) > total:
        raise ValueError("incomplete test evidence")
    if any(
        type(x) not in (bool, int) or x not in (True, False, -1, -2, -3, -4)
        for x in values
    ):
        raise ValueError("unknown test result")
    passed = sum(x is True or x == 1 for x in values)
    if passed == len(values) < total:
        raise ValueError("truncated passing prefix")
    return dict(
        score=int(passed == total),
        label="pass" if passed == total else "failed_tests",
        passed=passed,
        total=total,
        results=values,
    )


def run(answer, ref):
    import numpy as np

    # Python 3.12 removed the legacy introspection name used by pyext2.
    import inspect

    if not hasattr(inspect, "getargspec"):
        inspect.getargspec = inspect.getfullargspec
    from rllm.rewards.code_utils import taco, livecodebench

    api = official()
    code = api["extract_code_from_model"](answer)
    tests = ref["tests"]
    if not code:
        return dict(score=0, label="extraction_failed")
    if ref["source"] == "lcbv5":
        sample = api["postprocess_lcb_sample"](tests)
        results, _ = livecodebench.run_test(sample, test=code)
        total = len(tests)
    else:
        if ref["source"] == "primeintellect":
            tests = dict(
                inputs=[t["input"] for t in tests],
                outputs=[t["output"] for t in tests],
                fn_name=ref.get("fn_name"),
            )
        total = len(tests["inputs"])
        if total != len(tests["outputs"]):
            raise ValueError("test count mismatch")
        results = taco.run_test(tests, test=code)
    return verdict(
        [x.item() if isinstance(x, np.generic) else x for x in results], total
    )


if __name__ == "__main__":
    result = run(**json.loads(Path("/tests/input.json").read_bytes()))
    Path("/logs/verifier/result.json").write_text(json.dumps(result))
