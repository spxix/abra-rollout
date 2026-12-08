"""Read pinned simple-evals literals without importing its network clients."""

import ast, csv, io, random, re, zipfile
from ..material import checked, local


def protocol(src, lock):
    checked(src / "gpqa_eval.py", lock["gpqa_eval.py"]["sha256"])
    tree = ast.parse(checked(src / "common.py", lock["common.py"]["sha256"]))
    keys = ("QUERY_TEMPLATE_MULTICHOICE", "ANSWER_PATTERN_MULTICHOICE")
    values = {
        n.targets[0].id: ast.literal_eval(n.value.func.value).strip()
        if n.targets[0].id == keys[0]
        else ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id in keys
    }
    return values[keys[0]], re.compile(values[keys[1]])


def prepare(src, lock, wanted=None):
    src = src / "gpqa"
    template, _ = protocol(src, lock)
    doc = checked(src / "README.md", lock["README.md"]["sha256"]).decode()
    password = re.search(r"(?i)password[^\n]*?`([^`]+)`", doc)[1]
    with zipfile.ZipFile(
        io.BytesIO(checked(src / "dataset.zip", lock["dataset.zip"]["sha256"]))
    ) as z:
        data = z.read("dataset/gpqa_diamond.csv", pwd=password.encode())
    rng = random.Random(0)
    for i, r in enumerate(
        csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")), 1
    ):
        perm = rng.sample(range(4), 4)
        if wanted is not None and str(i) not in wanted:
            continue
        choices = [
            r["Correct Answer"],
            *(r[f"Incorrect Answer {j}"] for j in range(1, 4)),
        ]
        shuffled = [choices[j] for j in perm]
        prompt = template.format(
            Question=r["Question"], **dict(zip("ABCD", shuffled, strict=True))
        )
        ref = dict(gold="ABCD"[shuffled.index(choices[0])], permutation=perm)
        yield str(i), local(str(i), prompt.encode(), ref)


def grade(pattern, ref, answer, length):
    match = pattern.search(answer)
    label = (
        "length"
        if length
        else "no_extraction"
        if not match
        else "correct"
        if match[1] == ref["gold"]
        else "incorrect"
    )
    return dict(score=int(label == "correct"), label=label)


def score_answer(src, lock, ref, answer):
    return grade(protocol(src / "gpqa", lock)[1], ref, answer, False)
