"""Run a single AppWorld task. The evaluator is injected after the final response."""

import base64, json
from pathlib import Path
from core.files import encoded, sha
from .._closed import selected_pool

backend = "dind"
allow_internet = False
tools = ["python"]
dependencies = ("_closed.py", "appworld/bridge.py")
ASSETS = (
    Path(__file__).resolve().parents[3]
    / ".data/processed/task-28-next-data-integration/apps"
)


def material(row, blobs):
    tool = dict(
        name="python",
        description="Execute Python in this task's persistent AppWorld interpreter. Use the apis object to interact with simulated applications. Print only the observations needed.",
        parameters=dict(
            type="object",
            properties=dict(code=dict(type="string")),
            required=["code"],
            additionalProperties=False,
        ),
    )
    prompt = (
        row["prompt"]
        + """

Use the python tool to complete the task in the simulated apps. To discover the API, run print(apis.api_docs.show_app_descriptions()), print(apis.api_docs.show_api_descriptions(app_name="supervisor")) and print(apis.api_docs.show_api_doc(app_name="supervisor", api_name="show_profile")). Use the API only. Do not use files, external services or inspect program internals. Keep credentials in variables and never print them. Check that you changed only the intended records. Submit the answer through apis.supervisor.complete_task and provide a concise final response."""
    )
    inputs = {
        **blobs,
        "seed.zip": base64.b64decode(row["seed"], validate=True),
        "bridge.py": Path(__file__).with_name("bridge.py").read_bytes(),
    }
    files = {
        **inputs,
        "tools.json": encoded([tool]),
        "system_prompt.md": b"",
        "instruction.md": prompt.encode(),
        "gold.zip": base64.b64decode(row["gold"], validate=True),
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
        exports={},
    )
    post = dict(
        command=invoke + " finish",
        timeout_sec=240,
        files={"gold.zip": dict(path="/tests/gold.zip", sha256=sha(files["gold.zip"]))},
        outputs={"reward.json": dict(path="/logs/verifier/reward.json", required=True)},
    )
    return (
        files,
        dict(
            artifact_mode="final_message",
            tools=[],
            timeout_sec=10800,
            guest=guest,
            system_prompt_sha256=sha(b""),
            post_verify=post,
            verify_user="root",
        ),
        encoded(row["reference"]),
    )


def prepare(src, lock, wanted=None):
    blobs = {k: (ASSETS / k).read_bytes() for k in ("engine.zip", "base.zip")}
    if {k: sha(b) for k, b in blobs.items()} != lock["packages"]:
        raise ValueError("runtime mismatch")
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        if wanted is None or row["id"] in wanted:
            yield row["id"], material(row, blobs)


def grade(ref, a, files, *, src, lock):
    if a["receipt"].get("verifier_issues") or a["receipt"].get("command_exit") != 0:
        raise ValueError("AppWorld verification incomplete")
    result = json.loads(files["reward.json"])
    if not (
        len(result["actions"]) == len(a["calls"])
        and all(x["name"] == "python" for x in a["calls"])
        and all(
            len(x["command"]) == len(x["observation"]) == 64 for x in result["actions"]
        )
    ):
        raise ValueError("action history mismatch")
    n, k = result["tests"], result["passed"]
    if (
        type(n) != int
        or type(k) != int
        or n != ref["tests"]
        or not 0 <= k <= n
        or result["success"] is not (k == n)
    ):
        raise ValueError("assertion count mismatch")
    return dict(
        score=int(k == n), label="pass" if k == n else "assertions", passed=k, tests=n
    )
