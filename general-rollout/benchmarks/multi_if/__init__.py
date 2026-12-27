"""Run the release's strict per-instruction checks on each actual response."""

import functools, json, tarfile, threading, types
from pathlib import Path
from core.files import sha
from .._dialogue import prepare, dependencies, score

_LANGDETECT_LOCK = threading.Lock()


@functools.cache
def evaluator(revision, digest):
    import langdetect

    langdetect.DetectorFactory.seed = 0
    path = (
        Path(__file__).resolve().parents[3]
        / ".data/raw/task-28-next-data-integration/multi_if"
        / (revision[:8] + ".tar.gz")
    )
    if sha(path.read_bytes()) != digest:
        raise ValueError("Multi-IF checker drift")
    with tarfile.open(path) as tar:

        def source(name):
            [f] = [f for f in tar if f.name.endswith("/" + name)]
            return tar.extractfile(f).read()

        module = types.ModuleType("ifeval")
        exec(compile(source("ifeval.py"), "ifeval.py", "exec"), vars(module))
        env = {"ifeval": module}
        exec(
            compile(
                source("metrics.py").replace(b"import ifeval\n", b"\n"),
                "metrics.py",
                "exec",
            ),
            env,
        )
        return env["gen_acc_strict"]


def score_answer(src, lock, ref, answer):
    answers = json.loads(answer)
    with _LANGDETECT_LOCK:
        check = evaluator(lock["checker_revision"], lock["archive_sha256"])
        bits = []
        for reply, user, rule in zip(
            answers, ref["turns"], ref["checks"], strict=True
        ):
            result = check(
                dict(
                    prompt=user,
                    response=reply,
                    instruction_id_list=rule["instructions"],
                    kwargs=rule["arguments"],
                )
            )
            bits.append(result["follow_instruction_list"])
    return score(bits)
