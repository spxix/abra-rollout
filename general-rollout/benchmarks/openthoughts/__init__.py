"""Verbatim command output for read-only, publisher-calibrated text tasks."""

import json, base64
from pathlib import Path
from core.files import encoded, sha
from .._closed import selected_pool

backend = "dind"
allow_internet = False
tools = ["shell"]
dependencies = ("_closed.py", "openthoughts/bridge.py")


def material(row):
    desc = dict(
        name="shell",
        description="Run a Bash command in /workspace. Files in /output persist. Commands time out after 30 seconds. At most 16 KiB of output is displayed.",
        parameters=dict(
            type="object",
            properties=dict(command=dict(type="string")),
            required=["command"],
            additionalProperties=False,
        ),
    )
    inputs = {
        "seeds.json": encoded(row["seeds"]),
        "bridge.py": Path(__file__).with_name("bridge.py").read_bytes(),
    }
    prompt = (
        row["prompt"]
        + "\n\nUse shell to inspect the read-only /workspace and write the exact requested output to /output/command_capture.txt. Whitespace and line endings are significant. Do not modify input files."
    )
    files = {
        **inputs,
        "tools.json": encoded([desc]),
        "instruction.md": prompt.encode(),
        "system_prompt.md": b"",
    }
    invoke = "python3 /tmp/abra-guest/bridge.py"
    guest = dict(
        mounts={n: dict(name=n, mode="400", sha256=sha(b)) for n, b in inputs.items()},
        custom_tools=dict(
            file="tools.json",
            sha256=sha(files["tools.json"]),
            init=invoke + " init",
            invoke=invoke,
        ),
        exports={
            "capture.json": dict(name="capture.json", required=True, max_bytes=131072)
        },
    )
    return (
        files,
        dict(
            artifact_mode="final_message",
            # The bridge creates protected seeds. Each command drops to uid/gid 65534.
            solve_user="root",
            tools=[],
            timeout_sec=10800,
            guest=guest,
            system_prompt_sha256=sha(b""),
        ),
        encoded(row["reference"]),
    )


def prepare(src, lock, wanted=None):
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        if wanted is None or row["id"] in wanted:
            yield row["id"], material(row)


def grade(ref, a, files, *, src, lock):
    target = base64.b64decode(ref["output"], validate=True)
    saved = base64.b64decode(json.loads(files["capture.json"])["data"], validate=True)
    if not target or (saved and not a["calls"]):
        raise ValueError("invalid output evidence")
    ok = target == saved
    return dict(
        score=int(ok),
        label="pass" if ok else "mismatch" if saved else "empty_capture",
        captured=len(saved),
    )
