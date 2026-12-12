"""Archive local answers before independent rLLM grading in a networkless guest."""

import json
from pathlib import Path
from core.files import encoded, sha
from .._pool import prepare_pool as prepare
from .runner import verdict

dependencies = ("_pool.py", "_closed.py", "deepcoder/runner.py")
verification = True


def verification_env(src, cid, ref):
    image = json.loads(Path(__file__).with_name("source.json").read_bytes())[
        "verifier_image"
    ]
    return dict(
        execution_env="dind",
        verify_user="root",
        allow_internet=False,
        cwd="/app",
        artifact_mode="final_message",
        image="acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/"
        + image["repo"]
        + "@"
        + image["digest"],
        limits=dict(cpu=2, memory_mib=2048),
    )


def verify_input(src, cid, ref, a, files):
    if ref.get("source") not in ("taco", "primeintellect", "lcbv5") or not ref.get(
        "tests"
    ):
        raise ValueError("original rLLM tests required")
    data = {
        "input.json": encoded(dict(answer=a["answer"], ref=ref)),
        "runner.py": Path(__file__).with_name("runner.py").read_bytes(),
    }
    return (
        data,
        dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        1800,
    )


def verified_with_reference(raw, files, issues, ref):
    result = json.loads(raw["result.json"])
    if result == dict(score=0, label="extraction_failed"):
        return result
    tests = ref["tests"]
    checked = verdict(
        result["results"], len(tests["inputs"] if isinstance(tests, dict) else tests)
    )
    if checked != result:
        raise ValueError("inconsistent test evidence")
    return checked
