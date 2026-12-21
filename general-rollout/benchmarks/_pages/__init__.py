"""Per-question offline retrieval, shared by table and supporting-fact benchmarks."""

import json
from pathlib import Path
from core.files import encoded, sha
from .._closed import selected_pool

backend = "dind"
allow_internet = False
tools = ["search", "read_page"]
dependencies = ("_closed.py", "_pages/__init__.py", "_pages/reader.py")


def function(name, description, key):
    return dict(
        type="function",
        name=name,
        description=description,
        parameters=dict(
            type="object",
            properties={key: {"type": "string"}},
            required=[key],
            additionalProperties=False,
        ),
    )


def material(row, instructions):
    definitions = [
        function(
            "search",
            "List every available page title, ranked by query term overlap.",
            "query",
        ),
        function(
            "read_page",
            "Read one exact page title as [zero-based line index, text] pairs.",
            "title",
        ),
    ]
    prompt = (
        row["prompt"]
        + "\n\nUse search and read_page to inspect the supplied evidence. "
        + instructions
    )
    files = {
        "instruction.md": prompt.encode(),
        "system_prompt.md": b"",
        "tools.json": encoded(definitions),
        "reader.py": Path(__file__).with_name("reader.py").read_bytes(),
        "pages.json": encoded(row["pages"]),
    }
    invoke = "python3 /tmp/abra-guest/reader.py"
    mounts = {
        k: dict(name=k, mode="400", sha256=sha(files[k]))
        for k in ["reader.py", "pages.json"]
    }
    guest = dict(
        mounts=mounts,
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
        system_prompt_sha256=sha(b""),
    )
    return files, spec, encoded(row["reference"])


def prepare_pages(lock, wanted, instructions):
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        if wanted is None or row["id"] in wanted:
            yield row["id"], material(row, instructions)
