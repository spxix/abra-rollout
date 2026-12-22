"""Preserve the answer workspace. Inject the task's official pytest files only after solving."""

import json, gzip
from pathlib import Path
from core.files import read, encoded, sha
from core.errors import InconclusiveVerifier
from .prelude import prepare as prelude
from .._closed import selected_pool
from .._harbor import output

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] / ".data/processed/task-28-next-data-integration/prepared"
backend = "dind"
allow_internet = False
tools = ["shell"]
dependencies = (
    "_closed.py",
    "_harbor.py",
    "_terminal/__init__.py",
    "_terminal/runner.py",
    "_terminal/prelude.py",
    "_terminal/bridge.py",
)


def prepare(src, lock, wanted=None):
    name = lock["pool"]
    scripts = {k: (HERE / k).read_bytes() for k in ("bridge.py", "runner.py")}
    if {k: sha(v) for k, v in scripts.items()} != lock["verifier_files"]:
        raise ValueError("terminal bridge drift")
    if name == "lego":
        wrappers = json.loads(
            gzip.decompress((ROOT / name / "wrappers.gz").read_bytes())
        )
    with (ROOT / name / "fixtures.bin").open("rb") as stream:
        for line in selected_pool(name, lock, wanted):
            r = json.loads(line)
            d = r["reference"]
            if d.get("supplement"):
                with (ROOT.parent / "rebuild" / (name + ".fixtures.bin")).open(
                    "rb"
                ) as extra:
                    extra.seek(d["offset"])
                    raw = extra.read(d["size"])
            else:
                stream.seek(d["offset"])
                raw = stream.read(d["size"])
            if sha(raw) != d["sha256"]:
                raise ValueError("terminal fixture drift")
            bundle = json.loads(gzip.decompress(raw))
            if sha(encoded(bundle["seeds"])) != r["input_sha"]:
                raise ValueError("initial file drift")
            initial = dict(
                cwd=r["cwd"],
                base=r["base"],
                mkdir_output=r["mkdir_output"],
                seeds=bundle["seeds"],
            )
            controls = dict(cwd=r["cwd"], timeout=d["timeout"], tests=bundle["tests"])
            if name == "lego":
                script = (
                    bundle["script"] if d.get("supplement") else wrappers[d["script"]]
                )
                if sha(script.encode()) != d["script"]:
                    raise ValueError("verifier wrapper drift")
                setup = prelude(script)
                if setup:
                    controls["prelude"] = setup
            prompt = (
                r["prompt"]
                + "\n\nUse the offline shell. Each command starts in "
                + r["cwd"]
                + " with the previous filesystem changes preserved. Complete the task in that workspace."
            )
            files = {
                "instruction.md": prompt.encode(),
                "system_prompt.md": b"",
                "initial.gz": gzip.compress(encoded(initial), mtime=0),
                "bridge.py": scripts["bridge.py"],
            }
            desc = dict(
                name="shell",
                description="Run a Bash command in the task workspace. The timeout is 180 seconds. The first 32 KiB of output are shown.",
                parameters=dict(
                    type="object",
                    properties=dict(command=dict(type="string")),
                    required=["command"],
                    additionalProperties=False,
                ),
            )
            files["tools.json"] = encoded([desc])
            invoke = "python3 /tmp/abra-guest/bridge.py"
            guest = dict(
                mounts={
                    k: dict(name=k, mode="400", sha256=sha(files[k]))
                    for k in ("initial.gz", "bridge.py")
                },
                custom_tools=dict(
                    file="tools.json",
                    sha256=sha(files["tools.json"]),
                    init=invoke + " init",
                    invoke=invoke,
                ),
                exports={
                    "actions.json": dict(
                        name="actions.json", required=True, max_bytes=65536
                    )
                },
            )
            private = {
                "runner.py": scripts["runner.py"],
                "adapter.py": scripts["bridge.py"],
                "bundle.gz": gzip.compress(encoded(controls), mtime=0),
            }
            hidden = {
                k: dict(
                    path="/tests/" + ("bridge.py" if k == "adapter.py" else k),
                    sha256=sha(v),
                )
                for k, v in private.items()
            }
            files.update(private)
            post = dict(
                command="python3 /tests/runner.py",
                timeout_sec=int(d["timeout"]) + 120,
                files=hidden,
                outputs={"result.json": output("result.json")},
            )
            spec = dict(
                cwd="/app",
                artifact_mode="final_message",
                tools=[],
                guest=guest,
                post_verify=post,
                solve_user="root",
                verify_user="root",
                system_prompt_sha256=sha(b""),
            )
            yield r["id"], (files, spec, encoded(d))


def grade(ref, a, files, *, src, lock):
    receipt = a["receipt"]
    if receipt.get("command_exit") != 0 or receipt.get("verifier_issues"):
        raise InconclusiveVerifier("test_collection_error")
    result = json.loads(files["result.json"])
    if result.get("issue") or result.get("deps"):
        raise InconclusiveVerifier("test_collection_error")
    if result["exit"] not in (0, 1) or result["score"] != int(result["exit"] == 0):
        raise InconclusiveVerifier("invalid_test_results")
    return result
