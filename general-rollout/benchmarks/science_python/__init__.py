"""NeMo science questions with one persistent interpreter per isolated guest."""

import json
from pathlib import Path
from core.files import encoded, sha
from .._closed import selected_pool
from ..science_open import judge_payload, verdict

backend = "dind"
allow_internet = False
tools = ["stateful_python_code_exec"]
dependencies = (
    "_pool.py",
    "_closed.py",
    "_gym.py",
    "_llm_judge.py",
    "science_open/__init__.py",
    "science_open/official.py",
    "science_open/source.json",
    "science_python/bridge.py",
)


def material(row):
    (tool,) = row["tools"]
    if (
        tool["type"] != "function"
        or tool["name"] != tools[0]
        or tool["parameters"]["required"] != ["code"]
    ):
        raise ValueError("unexpected science tool")
    if row.get("system_prompt"):
        raise ValueError("unexpected science system prompt")
    # Explicit empty attachment suppresses the default Pi system prompt.
    files = {
        "instruction.md": row["prompt"].encode(),
        "system_prompt.md": b"",
        "tools.json": encoded([tool]),
        "bridge.py": Path(__file__).with_name("bridge.py").read_bytes(),
    }
    invoke = "python3 /tmp/abra-guest/bridge.py"
    guest = dict(
        mounts={
            "bridge.py": dict(
                name="bridge.py", mode="400", sha256=sha(files["bridge.py"])
            )
        },
        exports={},
        custom_tools=dict(
            file="tools.json",
            sha256=sha(files["tools.json"]),
            init=invoke + " init",
            invoke=invoke,
        ),
    )
    spec = dict(
        artifact_mode="final_message",
        tools=[],
        timeout_sec=10800,
        guest=guest,
        system_prompt_sha256=sha(files["system_prompt.md"]),
    )
    return files, spec, encoded(dict(row["reference"], question=row["prompt"]))


def prepare(src, lock, wanted=None):
    with selected_pool(lock["pool"], lock).open() as stream:
        for row in map(json.loads, stream):
            if wanted is None or row["id"] in wanted:
                yield row["id"], material(row)

def prepare(src,lock,wanted=None):
    prompts={
      "state":"Call stateful_python_code_exec twice. First execute x=41 followed by x+=1 on a new line. In the second call print(x). Return result= followed by its value.",
      "isolation":"Call stateful_python_code_exec once to print(int('x' in globals())). Return result= followed by the printed integer.",
      "direct":"Do not use tools. Compute 17+25 and return result= followed by the integer."
    }
    for cid,prompt in prompts.items():
        if wanted is not None and cid not in wanted:continue
        ref=dict(input=[dict(role="user",content=prompt)],answer="0" if cid=="isolation" else "42",template_metadata=dict(output_regex=r"result=(\d+)"))
        yield cid,material(dict(prompt=prompt,tools=lock["tools"],reference=ref))
