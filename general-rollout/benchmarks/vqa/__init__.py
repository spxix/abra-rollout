"""Original training images and publisher metrics. Keep all annotator votes."""

import ast
import json
from functools import lru_cache
from .._closed import TASK, digest, selected_pool
from .._pool import original_image
from ..material import checked, local

dependencies = ("_closed.py", "_pool.py")
metrics = {"score": None}


def valid_metric(key, result):
    value = result[key]
    return key == "score" and type(value) in (int, float) and 0 <= value <= 1


@lru_cache
def official(path, checksum):
    # Load only the metric definitions. Pix2Struct's unrelated CIDEr scorer
    # imports a Java tokenizer and is never used for these datasets.
    source = TASK / "upstream" / path
    tree = ast.parse(checked(source, checksum))
    names = {
        "aggregate_metrics",
        "anls_metric",
        "relaxed_correctness",
        "TextVQAAccuracyEvaluator",
        "EvalAIAnswerProcessor",
    }
    tree.body = [
        n
        for n in tree.body
        if (
            isinstance(n, (ast.ClassDef, ast.FunctionDef))
            and n.name in names
            or isinstance(n, ast.Import)
            and n.names[0].name in ("re", "editdistance")
            or isinstance(n, ast.ImportFrom)
            and n.module == "typing"
        )
    ]
    env = {}
    exec(compile(tree, str(source), "exec"), env)
    return env


def score_answer(src, lock, ref, answer):
    kind = ref["kind"]
    targets = ref["answers"]
    if (
        not isinstance(targets, list)
        or not targets
        or not all(isinstance(t, str) for t in targets)
    ):
        raise ValueError("invalid VQA references")
    pin = lock["code"]["mmf" if kind == "textvqa" else "pix2struct"]
    api = official(pin["file"], pin["sha256"])
    pred = answer.strip()
    if kind == "textvqa":
        if len(targets) != 10:
            raise ValueError("expected ten votes")
        score = api["TextVQAAccuracyEvaluator"]().eval_pred_list(
            [dict(pred_answer=pred, gt_answers=targets)]
        )
    elif kind in ("docvqa", "infographicvqa", "chartqa"):
        chart = kind == "chartqa"
        score = (
            api["aggregate_metrics"](
                [targets],
                [pred],
                api["relaxed_correctness" if chart else "anls_metric"],
                normalize_fn=(lambda x: x) if chart else str.lower,
            )
            / 100
        )
    else:
        raise ValueError("unknown VQA source")
    return dict(
        score=score,
        kind=kind,
        label="correct" if score == 1 else "partial" if score else "incorrect",
    )


def prepare(src, lock, wanted=None):
    path = (
        selected_pool("vqa", lock)
        if "pilot_sha256" in lock
        else TASK / "pools/alignment/vqa.jsonl"
    )
    if "pilot_sha256" not in lock and digest(path) != lock["pool_sha256"]:
        raise ValueError("VQA pool digest")
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            if wanted is None or row["id"] in wanted:
                prompt = (row["prompt"] + "\nAnswer with a short answer only.").encode()
                yield (
                    row["id"],
                    local(
                        row["id"], prompt, row["reference"], image=original_image(row)
                    ),
                )
