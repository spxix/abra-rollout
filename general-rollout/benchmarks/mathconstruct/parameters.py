"""Offline JSON bindings for publisher-generated MathConstruct instances."""

import base64, collections, copy, gzip, hashlib, importlib, json, math, re, signal, sys, tarfile, zipfile
from fractions import Fraction
from pathlib import Path


def timeout(*_):
    raise TimeoutError()


def convert(x):
    if isinstance(x, Fraction):
        return str(x)
    if hasattr(x, "tolist"):
        return x.tolist()
    raise TypeError()


def encode(x):
    return json.dumps(
        x, default=convert, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def leaves(x):
    if isinstance(x, (list, tuple)):
        for a in x:
            yield from leaves(a)
    else:
        yield x


def kind(x):
    types = set(map(type, leaves(x)))
    if not types:
        raise TypeError()
    if types == {int}:
        return "integer"
    if types <= {float, int}:
        return "real"
    if types <= {int, Fraction}:
        return "rational"
    if types == {str}:
        return "string"
    raise TypeError()


def parse(x, form):
    if isinstance(x, list) and x:
        return [parse(v, form) for v in x]
    if type(x) is int and form in ("integer", "real", "rational"):
        return x
    if form == "real" and type(x) is float and math.isfinite(x):
        return x
    if form == "string" and isinstance(x, str) and x:
        return x
    if (
        form == "rational"
        and isinstance(x, str)
        and re.fullmatch(r"-?\d+(?:/[1-9]\d*)?", x)
    ):
        return Fraction(x)
    raise ValueError()


def verdict(problem, answer, form):
    try:
        obj = parse(answer, form)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return "format"
    try:
        result = problem.check(obj)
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
    except (
        ValueError,
        TypeError,
        IndexError,
        ZeroDivisionError,
        OverflowError,
        AssertionError,
        KeyError,
        RecursionError,
    ):
        return "invalid_input"


def permutations(x):
    if isinstance(x, (list, str)) and len(x) > 1:
        yield x[::-1]
        if all(isinstance(v, (list, str)) for v in x) and isinstance(x, list):
            yield [v[::-1] for v in x]
            yield [v[::-1] for v in x[::-1]]
            if len({len(v) for v in x}) == 1 and len(x[0]) == len(x):
                yield [
                    list(v) if isinstance(x[0], list) else "".join(v) for v in zip(*x)
                ]
        for i in range(1, len(x)):
            yield x[i:] + x[:i]
            if isinstance(x, list):
                v = x.copy()
                v[0], v[i] = v[i], v[0]
                yield v
    if isinstance(x, list):
        for i, v in enumerate(x):
            if isinstance(v, (list, str)):
                for y in permutations(v):
                    yield x[:i] + [y] + x[i + 1 :]


def changes(x, form):
    if isinstance(x, list):
        for i, v in enumerate(x):
            for y in changes(v, form):
                yield x[:i] + [y] + x[i + 1 :]
    elif form == "string":
        for j, c in enumerate(x):
            for a in sorted(set(x) | ({"0", "1"} if c.isdigit() else {"A", "B"})):
                if a != c:
                    yield x[:j] + a + x[j + 1 :]
    else:
        val = parse(x, form)
        for y in (val + 1, val - 1, -val, val + 2, 2 * val, 0):
            if y != val:
                yield str(y) if isinstance(y, Fraction) else y


def rebuild(cls, params, stamp):
    problem = cls(**params)
    if hashlib.sha256(str(problem).encode()).hexdigest() != stamp:
        raise ValueError()
    return problem


def calibrate(cls, problem):
    prompt = str(problem)
    params = json.loads(
        encode({k: getattr(problem, k) for k in problem.config.parameters})
    )
    stamp = hashlib.sha256(prompt.encode()).hexdigest()
    p = rebuild(cls, params, stamp)
    solution = p.get_solution()
    form = kind(solution)
    gold = json.loads(encode(solution))
    if verdict(p, gold, form) != "pass" or verdict(p, [], form) != "format":
        return "gold_or_format"
    alt = fail = None
    for x in permutations(gold):
        if x != gold and verdict(p, x, form) == "pass":
            alt = x
            break
    for x in changes(gold, form):
        code = verdict(p, x, form)
        if code == "pass" and alt is None:
            alt = x
        if code == "violation" and fail is None:
            fail = x
        if alt is not None and fail is not None:
            break
    if alt is None:
        return "no_positive"
    if fail is None:
        return "no_violation"
    for obj, expected in (
        (gold, "pass"),
        (alt, "pass"),
        (fail, "violation"),
        ([], "format"),
    ):
        if (
            verdict(rebuild(cls, params, stamp), json.loads(encode(obj)), form)
            != expected
        ):
            return "unstable"
    return dict(
        prompt=prompt,
        stamp=stamp,
        parameters=params,
        form=form,
        gold=gold,
        alternate=hashlib.sha256(encode(alt).encode()).hexdigest(),
        negative=hashlib.sha256(encode(fail).encode()).hexdigest(),
    )


def panel(entries):
    counts = collections.Counter()
    rows = []
    for entry, scipy in entries:
        try:
            signal.alarm(30)
            cls = getattr(importlib.import_module(entry[0]), entry[1])
            first = cls.get_original()
            parent = str(first)
            cases = {parent: first}
        except Exception as e:
            counts["load_" + type(e).__name__] += 1
            continue
        finally:
            signal.alarm(0)
        for mode, n in (("generate_multiple", 5), ("generate_multiple_explicit", 24)):
            try:
                signal.alarm(60)
                generated = getattr(cls, mode)(n)
                counts[mode] += len(generated)
                for obj in generated:
                    cases.setdefault(str(obj), obj)
            except Exception as e:
                counts[mode + "_" + type(e).__name__] += 1
            finally:
                signal.alarm(0)
        for prompt, case in cases.items():
            group = "original_" if prompt == parent else "variant_"
            counts[group + "seen"] += 1
            try:
                signal.alarm(20)
                row = calibrate(cls, case)
                if isinstance(row, str):
                    counts[group + row] += 1
                else:
                    counts[group + "pass"] += 1
                    rows.append(dict(row, entry=entry, parent=parent, scipy=scipy))
            except Exception as e:
                counts[group + type(e).__name__] += 1
            finally:
                signal.alarm(0)
    return dict(
        counts=counts,
        packed=base64.b64encode(gzip.compress(encode(rows).encode(), mtime=0)).decode(),
    )


def main():
    signal.signal(signal.SIGALRM, timeout)
    root = Path("/tmp/mathconstruct")
    for f in ("checks.zip", "extra.zip"):
        with zipfile.ZipFile("/tests/" + f) as z:
            z.extractall(root)
    if Path("/tests/scipy.tar.xz").exists():
        with tarfile.open("/tests/scipy.tar.xz") as tar:
            tar.extractall(root, filter="data")
    sys.path.insert(0, str(root))
    data = json.loads(Path("/tests/input.json").read_bytes())
    if "entries" in data:
        return panel(data["entries"])
    signal.alarm(20)
    entry = data["entry"]
    cls = getattr(importlib.import_module(entry[0]), entry[1])
    p = rebuild(cls, data["parameters"], data["stamp"])
    try:
        obj = json.loads(data["answer"])
    except (ValueError, RecursionError):
        return dict(result="format")
    return dict(result=verdict(p, obj, data["form"]))


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        result = dict(error=type(exc).__name__)
    Path("/logs/verifier/result.json").write_text(json.dumps(result))
