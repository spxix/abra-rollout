"""Archive local answers before independent rLLM grading in a networkless guest."""

import gzip, json, shlex
from backends.abra import require as need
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


def packed(data, spec, timeout):
    need(set(data) == {"input.json", "runner.py"} and timeout == 1800)
    need(spec["command"] == "python3 /tests/runner.py")
    need(
        spec["files"]
        == {k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()}
    )
    raw = data["input.json"]
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    need(gzip.decompress(compressed) == raw)
    # Check before writing. A bad stream cannot reach the original test command.
    unpack = (
        "import gzip,hashlib,pathlib,sys;path=pathlib.Path('/tests/input.json.gz');"
        "data=gzip.decompress(path.read_bytes());"
        f"hashlib.sha256(data).hexdigest()=='{sha(raw)}' or sys.exit(73);"
        "path.with_suffix('').write_bytes(data);path.unlink()"
    )
    shipped = {"input.json.gz": compressed, "runner.py": data["runner.py"]}
    verify = dict(
        spec,
        command="python3 -c " + shlex.quote(unpack) + " && " + spec["command"],
        files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in shipped.items()},
    )
    return shipped, verify, timeout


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
