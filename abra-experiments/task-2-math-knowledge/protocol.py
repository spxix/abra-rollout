"""Prepare the frozen inputs and run the pinned short-answer and MCQ graders."""
import ast
import json
import os
import random
import re
import sys

import yaml
from sources import HERE, PRIVATE, SETS, SRC, encode, freeze, gpqa_data, sha, verify

BENCHES = (*SETS, "gpqa_diamond")
HELD = set()
sys.path.insert(0, str(SRC))


def selected(path, names):
    tree = ast.parse(path.read_text())
    def name(node):
        if isinstance(node, ast.FunctionDef):
            return node.name
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            return node.targets[0].id
    tree.body = [n for n in tree.body if name(n) in names]
    assert len(tree.body) == len(names)
    ns = {}
    exec(compile(tree, str(path), "exec"), ns)
    return ns


def common():
    return selected(SRC / "common.py", {"format_multichoice_question", "ANSWER_PATTERN_MULTICHOICE", "QUERY_TEMPLATE_MULTICHOICE"})


def cfg(bench):
    return yaml.safe_load((SRC / (bench + ".yaml")).read_bytes())


def math_grader():
    # Omit the two imports used only for Lean or hash-answer competitions.
    tree = ast.parse((SRC / "matharena/grader.py").read_text())
    tree.body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom)
                 and n.module in {"matharena.tools.lean_execution", "matharena.tools.submit_answer"})]
    ns = {}
    exec(compile(tree, str(SRC / "matharena/grader.py"), "exec"), ns)
    return ns["extract_and_grade"]


def grade_math(grade, bench, text, gold, tokens):
    from matharena.parser import WarningType
    assert not gold.startswith("hash:") and not cfg(bench).get("lean")
    value, correct, warning = grade([{"role": "assistant", "content": text}], tokens, gold, cfg(bench))
    return str(value) if value is not None else None, bool(correct), WarningType(warning).name


def prepare():
    import pyarrow.parquet as pq
    os.umask(0o077)
    verify()
    api, grade = common(), math_grader()
    data, science = gpqa_data()
    manifest, refs, templates = [], {}, {}
    gpqa_refs, private_cases, math_cases = {}, [], []
    rng = random.Random(0)
    for bench in BENCHES:
        is_gpqa = bench == "gpqa_diamond"
        if is_gpqa:
            template = api["QUERY_TEMPLATE_MULTICHOICE"]
            rows = science
        else:
            template = cfg(bench)["instruction"] + "\n\n{problem}"
            rows = sorted(pq.read_table(SRC / (bench + ".parquet")).to_pylist(), key=lambda r: r["problem_idx"])
            assert [r["problem_idx"] for r in rows] == list(range(1, cfg(bench)["n_problems"] + 1))
        templates[bench] = sha(template.encode())
        for ix, row in enumerate(rows, 1):
            cid = f"{bench}-{ix:03}"
            if is_gpqa:
                perm = rng.sample(range(4), 4)
                choices = [row["Correct Answer"], *(row[f"Incorrect Answer {i}"] for i in range(1, 4))]
                shuffled = [choices[i] for i in perm]
                query = api["format_multichoice_question"]({"Question": row["Question"], **dict(zip("ABCD", shuffled))})
                if cid not in HELD:
                    gpqa_refs[cid] = {"gold": "ABCD"[shuffled.index(choices[0])], "permutation": perm}
            else:
                query = template.format(problem=row["problem"])
                assert r"\boxed{}" in query
                refs[cid] = {"gold": str(row["answer"])}
            if cid not in HELD:
                (private_cases if is_gpqa else math_cases).append({"id": cid, "query": query})
            manifest.append({"id": cid, "benchmark": bench, "source_row": ix, "query_sha256": sha(query.encode())})
    files = {"math.cases.json": (HERE, math_cases), "math.references.json": (HERE, refs),
             "gpqa.cases.json": (PRIVATE, private_cases), "gpqa.references.json": (PRIVATE, gpqa_refs)}
    hashes = {}
    for name, (folder, value) in files.items():
        raw = encode(value)
        freeze(folder / name, raw)
        hashes[name] = sha(raw)
    freeze(HERE / "manifest.json", encode({"gpqa_csv_sha256": sha(data), "templates": templates,
                                          "files": hashes, "cases": manifest}))
    freeze(HERE / "models.json", (HERE.parents[1] / "examples/deepseek/models.json").read_bytes())
    checks = []
    for bench, answer, gold, expected in [
        (BENCHES[0], r"\boxed{007}", "7", True), (BENCHES[0], "The answer is 7", "7", True),
        (BENCHES[1], r"\boxed{\frac{\sqrt{8}}{4}}", r"\frac{\sqrt{2}}{2}", True),
        (BENCHES[1], r"\boxed{\frac{3}{4}}", r"\frac{2}{3}", False),
    ]:
        value, correct, warning = grade_math(grade, bench, answer, gold, 12)
        assert correct == expected, (answer, value, correct)
        checks.append(dict(bench=bench, answer=answer, gold=gold, extracted=value, correct=correct, warning=warning))
    assert re.search(api["ANSWER_PATTERN_MULTICHOICE"], "Answer: $B$")[1] == "B"
    assert re.search(api["ANSWER_PATTERN_MULTICHOICE"], "Choice B") is None
    freeze(HERE / "grader-checks.json", encode(checks))
    print("Frozen", len(manifest), "cases;", len(math_cases) + len(private_cases), "eligible")


def load_inputs():
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    data = {}
    for name, checksum in manifest["files"].items():
        raw = ((PRIVATE if name.startswith("gpqa.") else HERE) / name).read_bytes()
        if sha(raw) != checksum:
            raise ValueError(f"Input checksum mismatch: {name}")
        data[name] = json.loads(raw)
    cases = {r["id"]: r for name in ("math.cases.json", "gpqa.cases.json") for r in data[name]}
    refs = {**data["math.references.json"], **data["gpqa.references.json"]}
    assert len(manifest["cases"]) == 261 and set(cases) == set(refs) == {r["id"] for r in manifest["cases"]} - HELD
    for r in manifest["cases"]:
        if r["id"] in cases:
            assert sha(cases[r["id"]]["query"].encode()) == r["query_sha256"]
    return manifest, cases, refs


if __name__ == "__main__":
    prepare()
