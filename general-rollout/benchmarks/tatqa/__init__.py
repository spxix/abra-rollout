"""TAT-QA train. Load the two pinned upstream metric modules, without importing training code."""

import functools
from pathlib import Path
import tarfile
import types

from core.files import sha
from .._answer_json import load_answer
from .._pages import allow_internet, backend, dependencies, prepare_pages, tools

dependencies = (*dependencies, "_answer_json.py")


def prepare(src, lock, wanted=None):
    yield from prepare_pages(
        lock,
        wanted,
        'Read the table and paragraphs. Return only a JSON object with "answer" '
        '(a list of strings, one per span or one number) and "scale" '
        '(one of "", "thousand", "million", "billion", "percent"). '
        "Report the number in that scale, e.g. 7.2 with scale percent for 7.2%.",
    )


@functools.cache
def official(revision, checksum):
    path = (
        Path(__file__).resolve().parents[3]
        / ".data/raw/task-28-next-data-integration/tatqa"
        / (revision[:8] + ".tar.gz")
    )
    if sha(path.read_bytes()) != checksum:
        raise ValueError("TAT-QA release drift")
    module = types.ModuleType("tatqa_metric")
    with tarfile.open(path) as archive:
        for name in ("tatqa_utils.py", "tatqa_metric.py"):
            [member] = [
                m for m in archive if m.isfile() and m.name.split("/", 1)[-1] == name
            ]
            raw = (
                archive.extractfile(member)
                .read()
                .replace(b"from tatqa_utils import *", b"")
            )
            exec(compile(raw, name, "exec"), vars(module))
    return module


metrics = {"score": (0, 1), "f1": None, "scale_em": (0, 1)}


def valid_metric(key, result):
    return key == "f1" and type(result[key]) in (float, int) and 0 <= result[key] <= 1


def grade(ref, a, files, *, src, lock):
    metric = official(lock["revision"], lock["archive_sha256"])
    kind, gold, scale = metric.extract_gold_answers(ref)
    target = metric.get_answer_str(gold, scale)
    try:
        obj = load_answer(a["answer"])
        spans, unit = obj["answer"], obj["scale"]
        if (
            not isinstance(spans, list)
            or not spans
            or not all(isinstance(x, str) and x.strip() for x in spans)
            or unit not in ("", "thousand", "million", "billion", "percent")
        ):
            raise ValueError()
        pred = metric.add_percent_pred(metric.get_answer_str(spans, unit), unit, spans)
        em, f1 = metric.metric_max_over_ground_truths(metric.get_metrics, pred, target)
    except (KeyError, TypeError, ValueError, RecursionError, ArithmeticError):
        return dict(score=0, f1=0, scale_em=0, label="format")
    return dict(
        score=int(em),
        f1=float(em if kind in ("arithmetic", "count") else f1),
        scale_em=int(unit == scale),
        label="pass" if em else "answer",
    )
