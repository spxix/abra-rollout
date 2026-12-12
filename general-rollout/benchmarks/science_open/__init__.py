"""Gym's configured extraction and equivalence labels with the shared judge transport."""

import json, os, subprocess
from pathlib import Path
from .._closed import TASK, digest
from .._pool import prepare_pool as prepare

dependencies = (
    "_pool.py",
    "_closed.py",
    "_gym.py",
    "_llm_judge.py",
    "science_open/official.py",
)
reject_truncated_judge = True


def call(*args):
    root = TASK / "upstream/Gym-bba99447857d"
    lock = json.loads(Path(__file__).with_name("source.json").read_bytes())
    for name, h in lock["files"].items():
        if digest(root / name) != h:
            raise ValueError("science verifier mismatch")
    p = subprocess.run(
        [
            TASK / "workplace-env/bin/python",
            "-B",
            Path(__file__).with_name("official.py"),
        ],
        env=dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(
                map(str, [root, TASK / "gym-extra", Path(__file__).parents[1]])
            ),
        ),
        input=json.dumps(args).encode(),
        capture_output=True,
        timeout=90,
    )
    if p.returncode:
        raise ValueError("invalid Gym evidence or verdict")
    return json.loads(p.stdout)


def judge_payload(ref, answer, model):
    return dict(
        model=model,
        temperature=0,
        max_completion_tokens=8192,
        messages=call("prompt", ref, answer),
    )


def verdict(content):
    return call("verdict", {}, content)
