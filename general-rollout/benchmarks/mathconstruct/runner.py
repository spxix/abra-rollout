"""Offline publisher property checks on typed integer lists."""

import sys, pathlib, zipfile, importlib, json, signal, collections, os
from pathlib import Path


def timeout(*_):
    raise TimeoutError()


def structure(answer):
    if not isinstance(answer, list) or not answer:
        return None
    if all(type(x) is int for x in answer):
        return "integers"
    if all(
        isinstance(x, list) and x and all(type(n) is int for n in x) for x in answer
    ):
        return "nested"
    if all(isinstance(x, str) and x for x in answer):
        return "strings"
    return None


def check(problem, answer, form="integers"):
    if structure(answer) != form:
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


def mutations(gold):
    for i, row in enumerate(gold):
        if type(row) is int:
            for delta in (1, -1):
                yield gold[:i] + [row + delta] + gold[i + 1 :]
        elif isinstance(row, list):
            for changed in mutations(row):
                yield gold[:i] + [changed] + gold[i + 1 :]
        else:
            alphabet = sorted(set("".join(gold)))
            for j, char in enumerate(row):
                for other in alphabet:
                    if other != char:
                        yield (
                            gold[:i] + [row[:j] + other + row[j + 1 :]] + gold[i + 1 :]
                        )


def permutations(gold):
    yield gold[::-1]
    if isinstance(gold[0], (list, str)):
        yield [x[::-1] for x in gold]
    for i in range(1, len(gold)):
        yield gold[i:] + gold[:i]


def panel(entries):
    c = collections.Counter()
    retained = []
    for entry in entries:
        c["loaded"] += 1
        signal.alarm(20)
        try:
            problem = original(entry)
            gold = json.loads(json.dumps(problem.get_solution()))
            form = structure(gold)
            if form is None:
                c["other_type"] += 1
                continue
            c[form] += 1

            def verdict(candidate):
                try:
                    return check(problem, json.loads(json.dumps(candidate)), form)
                except (
                    ValueError,
                    TypeError,
                    IndexError,
                    ZeroDivisionError,
                    OverflowError,
                ):
                    return "invalid_input"

            if verdict(gold) != "pass" or verdict([]) != "format":
                continue
            c["gold"] += 1
            alternate = any(
                a != gold and verdict(a) == "pass" for a in permutations(gold)
            )
            negative = False
            for change in mutations(gold):
                code = verdict(change)
                alternate |= code == "pass"
                negative |= code == "violation"
                if alternate and negative:
                    break
            c["alternative"] += int(alternate)
            if not (alternate and negative):
                continue
            retained.append(
                dict(entry=entry, prompt=str(problem), gold=gold, form=form)
            )
            c["specific_negative"] += 1
        except Exception as exc:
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
        return dict(result=check(problem, answer, request.get("form", "integers")))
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
