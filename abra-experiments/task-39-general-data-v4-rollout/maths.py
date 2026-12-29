"""Select closed-form independently checked answers, without exposing reference solutions."""

import sys, re, json, subprocess, contextlib, os
from pathlib import Path

if __name__ == "__main__" and sys.argv[1:] == ["validate"]:
    sys.path.insert(
        0, str(Path(__file__).resolve().parents[2] / "general-rollout/benchmarks")
    )
    import _validators as validator

    validator.setup("deepmath")
    with open(os.devnull, "w") as sink:
        for line in sys.stdin:
            gold, candidates = json.loads(line)
            count = 0
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                for pred in candidates:
                    try:
                        count += validator.math({"answer": gold}, pred)["score"]
                    except Exception:
                        continue
            print(count, flush=True)
    sys.exit()

from pool import *
import pyarrow.parquet as pq
from isolate import unsafe


def files(name, mask, n):
    root = RAW / name
    tree = read(root / "tree.json")
    paths = sorted(root.glob(mask))[:n]
    check(len(paths) == n)
    expected = {r["rfilename"]: r.get("lfs", {}).get("sha256") for r in tree["files"]}
    pins = {str(p.relative_to(root)): sha(p) for p in paths}
    check(all(expected[k] == v for k, v in pins.items()))
    return paths, dict(
        repo=tree["repo"],
        revision=tree["revision"],
        license=tree["license"],
        files=pins,
    )


def scan(paths, cols=None):
    for p in paths:
        i = 0
        for b in pq.ParquetFile(p).iter_batches(
            batch_size=128, columns=cols, use_threads=False
        ):
            for r in b.to_pylist():
                yield p.name, i, r
                i += 1


def scalar(s):
    return isinstance(s, str) and bool(re.fullmatch(r"-?\d{1,12}", s.strip()))


def suitable(q):
    return (
        60 <= len(q) <= 5000
        and not unsafe(q)
        and not re.search(
            r"\b(?:prove|proof|show (?:that|why)|demonstrate|find all|figure|image|diagram|attached|diagramme?|choose|options?|AMC|IMO|USAMO|Putnam|MATHCOUNTS|OEIS|RSA|ECDLP|factoriz\w*|factoris\w*|discrete log|algorithm|computer|programming)\b|https?://|\\includegraphics|\[asy\]|\(A\).+\(B\)",
            q,
            re.I | re.S,
        )
    )


def final(s):
    return s.split("</think>")[-1].strip()


def boxed(s, gold):
    return bool(
        s
        and len(s) < 150000
        and re.findall(r"\\boxed\s*\{\s*(-?\d+)\s*\}", s)[-1:] == [gold]
    )


def omr():
    paths, source = files("omr", "data/cot-*.parquet", 8)
    stats = Counter()
    candidates = {}
    blocked = set()
    for f, i, r in scan(paths):
        stats["rows"] += 1
        if (
            r["inference_mode"] != "cot"
            or r["problem_type"] != "has_answer_extracted"
            or not r["problem_source"].startswith("aops_")
        ):
            continue
        q = r["problem"].strip()
        ans = (r["expected_answer"] or "").strip()
        k = digest(q)
        if not scalar(ans) or r["pass_rate_72b_tir"] == "n/a" or not suitable(q):
            blocked.add(k)
            continue
        rate = float(r["pass_rate_72b_tir"])
        if not 0 <= rate <= 0.5:
            continue
        s = final(r["generated_solution"])
        if not boxed(s, ans):
            continue
        info = candidates.setdefault(k, [q, ans, rate, r["problem_source"], [], []])
        if (ans, rate) != (info[1], info[2]):
            blocked.add(k)
        if digest(s) not in {digest(t) for t in info[4]} and len(info[4]) < 2:
            info[4].append(s)
            info[5].append([f, i])
    stats["conflicting_or_incomplete"] = len(candidates.keys() & blocked)
    return stats, source, [v for k, v in candidates.items() if k not in blocked]


def r1():
    paths, source = files("r1", "data/*.parquet", 10)
    npaths, source["origin"] = files("numina", "data/train-*.parquet", 3)
    stats = Counter()
    candidates = {}
    for f, i, r in scan(
        paths,
        [
            "problem",
            "answer",
            "source",
            "question_type",
            "problem_type",
            "is_reasoning_complete",
            "generations",
            "correctness_math_verify",
            "correctness_count",
        ],
    ):
        stats["rows"] += 1
        if (
            r["question_type"] != "math-word-problem"
            or r["source"] == "amc_aime"
            or not scalar(r["answer"])
        ):
            continue
        q = r["problem"].strip()
        ans = r["answer"].strip()
        good = r["correctness_math_verify"]
        if (
            not good
            or not any(good)
            or max(sum(good), r["correctness_count"]) / len(good) > 0.5
            or not suitable(q)
        ):
            continue
        solutions = [
            final(s)
            for ok, done, s in zip(
                good, r["is_reasoning_complete"], r["generations"], strict=True
            )
            if ok and done and boxed(final(s), ans)
        ]
        if solutions:
            candidates[digest(q)] = [
                q,
                ans,
                sum(good) / len(good),
                r["source"],
                solutions[:1],
                [[f, i]],
            ]
    stats["generated_verified_signal"] = len(candidates)
    found = {}
    blocked = set()
    for f, i, r in scan(npaths):
        stats["numina"] += 1
        k = digest(r["problem"].strip())
        if k not in candidates:
            continue
        q, ans, rate, origin, solutions, loc = candidates[k]
        if (r["answer"] or "").strip() != ans:
            blocked.add(k)
        if (
            r["synthetic"]
            or r["source"] != origin
            or r["problem_is_valid"] != "Yes"
            or r["solution_is_valid"] != "Yes"
        ):
            continue
        if not re.search(
            r"(?<!\d)" + re.escape(ans) + r"(?!\d)", (r["solution"] or "")[-240:]
        ):
            continue
        found[k] = [q, ans, rate, origin, solutions, loc + [[f, i]]]
    stats["conflicting_or_incomplete"] = len(found.keys() & blocked)
    return stats, source, [v for k, v in found.items() if k not in blocked]


def build(name):
    stats, source, items = (omr if name == "omr" else r1)()
    stats["candidates"] = len(items)
    print(name, stats, flush=True)
    items.sort(key=lambda v: (v[2], -len(v[4]), key(v[0])))
    gate = Gate()
    rows = []
    interpreter = ROOT / ".local/general-rollout/omni/py312/bin/python"
    with subprocess.Popen(
        [interpreter, "-I", "-B", __file__, "validate"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as proc:
        for q, ans, rate, origin, solutions, loc in items:
            result = gate.check(q, [ans])
            if isinstance(result, str):
                stats[result] += 1
                continue
            print(json.dumps([ans, solutions]), file=proc.stdin, flush=True)
            n = int(proc.stdout.readline())
            if n != len(solutions):
                stats["unverified"] += 1
                continue
            rows.append(
                dict(
                    id="v4-" + key(q),
                    prompt=q,
                    reference=dict(answer=ans),
                    families=result,
                    origin=origin,
                    locations=loc,
                    pass_rate=rate,
                    checked=n,
                )
            )
            gate.seen.update(result)
            stats["verified_" + str(n)] += 1
            stats["pass_rate_" + str(rate)] += 1
            if len(rows) == BUDGET[name][1]:
                break
        proc.stdin.close()
    check(proc.returncode == 0)
    print(name, stats, len(rows), flush=True)
    if len(rows) == BUDGET[name][1]:
        seal(name, rows, stats, source, dict(kind="deepmath"))


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        build(arg)
