from threading import BoundedSemaphore
from backends.batch import Batch

import io, sys
from pathlib import Path
from core.files import read
from .material import checked, local

_math_workers = BoundedSemaphore(2)


def prepare(src, lock, wanted=None):
    import yaml, pyarrow.parquet as pq

    for name, meta in lock.items():
        if not name.endswith(".yaml"):
            continue
        stem = name[:-5]
        cfg = yaml.safe_load(checked(src / name, meta["sha256"]))
        file = stem + ".parquet"
        rows = pq.read_table(
            io.BytesIO(checked(src / file, lock[file]["sha256"]))
        ).to_pylist()
        for i, row in enumerate(rows, 1):
            cid = str(i) if stem == "apex" else stem.replace("_", "-") + f"-{i:04}"
            if wanted is not None and cid not in wanted:
                continue
            prompt = (
                (cfg["instruction"] + "\n\n{problem}")
                .format(problem=row["problem"])
                .encode()
            )
            yield cid, local(cid, prompt, dict(config=cfg, truth=str(row["answer"])))


def load(source):
    for name, meta in read(Path(__file__).with_name("matharena.json")).items():
        checked(source / name, meta["sha256"])
    sys.path.insert(0, str(source))


def grade(ref, answer):
    from matharena.parser import extract_answer, parse_answer, check_answers
    from matharena.utils import is_conversation_broken

    cfg, truth = ref["config"], ref["truth"]
    if (
        cfg.get("lean")
        or cfg.get("exact_match_parsing")
        or truth.startswith("hash:")
        or cfg.get("grading") == "answer_judge"
    ):
        raise ValueError("unsupported competition")
    if is_conversation_broken([dict(role="assistant", content=answer)])[0]:
        raise ValueError("broken conversation")
    opts = dict(
        list_answer=cfg.get("final_answer", True) and "," in truth,
        typed_delimiters=cfg.get("typed_delimited_answers", True),
    )
    value, _ = extract_answer(
        answer, strict_parsing=cfg.get("strict_parsing", False), parse=True, **opts
    )
    gold, _ = parse_answer(truth, **opts)
    score = int(check_answers(value, gold))
    return dict(
        score=score,
        label="correct"
        if score
        else "incorrect"
        if value is not None and str(value).strip()
        else "no_extraction",
    )


dependencies = ("matharena.json",)


_batch = Batch(8)


def score_answer(src, lock, ref, answer):
    return _batch.call([ref, answer], grade_batch)


def grade_batch(items):
    import inspect, json, shlex
    from backends.analysis_host import ssh

    pins = read(Path(__file__).with_name("matharena.json"))
    code = (
        """import hashlib,json,sys,os
from pathlib import Path
pins,items=json.load(sys.stdin)
for name,meta in pins.items():
    if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=meta['sha256']:raise ValueError('math source drift')
from sympy.parsing.latex import parse_latex
if str(parse_latex('x+1'))!='x + 1':raise ValueError('LaTeX parser unavailable')
from matharena.parser import extract_answer
import signal
"""
        + inspect.getsource(grade)
        + """
for ref,answer in items:
    r,w=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(r)
        signal.alarm(180)
        try:os.write(w,json.dumps(grade(ref,answer)).encode())
        finally:os._exit(0)
    os.close(w)
    with os.fdopen(r,'rb') as f:raw=f.read()
    _,status=os.waitpid(pid,0)
    print(raw.decode() if raw and not status else 'null',flush=True)
"""
    )
    timeout = 180 * len(items) + 30
    with _math_workers:
        raw = ssh(
            "cd ~/.private/general-rollout/math && ulimit -v 12582912 && timeout "
            + str(timeout)
            + " bin/python3.12 -B -c "
            + shlex.quote(code),
            json.dumps([pins, items]).encode(),
            timeout=timeout + 15,
        )
    return [
        json.loads(line) or RuntimeError("math grade unavailable")
        for line in raw.splitlines()
    ]
