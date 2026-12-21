"""Offline publisher property checks on typed integer lists."""

import sys, pathlib, zipfile, importlib, json, signal, collections, os
from pathlib import Path


def timeout(*_):
    raise TimeoutError()


def check(problem, answer):
    if (
        not isinstance(answer, list)
        or not all(type(x) is int and x.bit_length() <= 128 for x in answer)
        or not 2 <= len(answer) <= 300
    ):
        return "format"
    result = problem.check(answer)
    if isinstance(result, tuple):
        valid, _, tag = result
        if not valid:
            return (
                "violation"
                if tag.value == "Incorrect solution; some constraint violated"
                else "format"
            )
    else:
        valid = result
    return "pass" if valid else "rejected"


def original(entry):
    name, klass = entry
    return getattr(importlib.import_module(name), klass).get_original()


def panel(entries):
    c = collections.Counter()
    retained = []
    for entry in entries:
        c["loaded"] += 1
        signal.alarm(6)
        try:
            problem = original(entry)
            gold = problem.get_solution()
            if check(problem, gold) != "pass":
                continue
            c["gold"] += 1
            if check(problem, []) != "format":
                continue
            alt = gold[::-1]
            if alt == gold or check(problem, alt) != "pass":
                continue
            c["alternative"] += 1
            for i in range(min(3, len(gold))):
                if any(
                    check(problem, gold[:i] + [gold[i] + delta] + gold[i + 1 :])
                    == "violation"
                    for delta in (1, -1)
                ):
                    retained.append(dict(entry=entry, prompt=str(problem), gold=gold))
                    c["specific_negative"] += 1
                    break
        except BaseException as exc:
            c[type(exc).__name__] += 1
        finally:
            signal.alarm(0)
    return dict(counts=dict(c), examples=retained)


def verify(request):
    signal.alarm(20)
    problem = original(request["entry"])
    try:
        answer = json.loads(request["answer"])
    except (ValueError, RecursionError):
        return dict(result="format")
    try:
        return dict(result=check(problem, answer))
    except (ValueError, TypeError, IndexError, ZeroDivisionError, OverflowError):
        return dict(result="invalid_input")


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, timeout)
    target = Path("/logs/verifier/result.json")
    target.parent.mkdir(exist_ok=True, parents=True)
    result = {}
    try:
        root = Path("/tmp/mathconstruct")
        root.mkdir()
        with zipfile.ZipFile("/tests/checks.zip") as z:
            z.extractall(root)
        sys.path.insert(0, str(root))
        request = json.loads(Path("/tests/input.json").read_bytes())
        result = panel(request["entries"]) if "entries" in request else verify(request)
    except Exception as exc:
        result = dict(error=type(exc).__name__)
    target.write_text(json.dumps(result))
