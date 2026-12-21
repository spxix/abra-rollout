"""Native XLSX output scored by SheetCopilot evaluation_ubuntu.evaluate_one_task."""

import json, base64, gzip, io, zipfile
from pathlib import Path
from core.files import read, encoded, sha
from core.errors import InconclusiveVerifier
from .._closed import selected_pool, digest
from ..openthoughts import material

backend = "dind"
verification = True
allow_internet = False
tools = ["shell"]
dependencies = (
    "_closed.py",
    "openthoughts/__init__.py",
    "openthoughts/bridge.py",
    "sheetcopilot/runner.py",
)
LOCK = Path(__file__).with_name("source.json")
ROOT = LOCK.parents[3] / ".data/raw/task-28-next-data-integration/sheetcopilot"


def bundle(lock):
    path = ROOT / (lock["revision"] + ".zip")
    if digest(path) != lock["archive"]:
        raise ValueError("sheet release drift")
    return zipfile.ZipFile(path)


def prepare(src, lock, wanted=None):
    with bundle(lock) as z:
        for row in map(json.loads, selected_pool("sheetcopilot", lock, wanted)):
            seed = z.read(row["source"])
            if sha(seed) != row["input_sha"]:
                raise ValueError("initial workbook drift")
            files, spec, _ = material(
                dict(row, seeds={"source.xlsx": base64.b64encode(seed).decode()})
            )
            prompt = (
                row["prompt"]
                + "\n\nEdit /workspace/source.xlsx and save the resulting workbook to /output/answer.xlsx. Use the shell. Python 3 with openpyxl, LibreOffice Calc and UNO are installed."
            )
            files["instruction.md"] = prompt.encode()
            bridge = (
                files["bridge.py"]
                .replace(b"command_capture.txt", b"answer.xlsx")
                .replace(b"1048576", b"25165824")
                .replace(b"> 65536", b"> 25165824")
            )
            files["bridge.py"] = bridge
            spec["guest"]["mounts"]["bridge.py"]["sha256"] = sha(bridge)
            spec["guest"]["exports"]["capture.json"]["max_bytes"] = 33554432
            yield row["id"], (files, spec, encoded(row["reference"]))


def verification_env(src, cid, ref):
    from backends.fc import api

    im = read(LOCK)["image"]
    return dict(
        execution_env="dind",
        verify_user="root",
        allow_internet=False,
        cwd="/app",
        artifact_mode="final_message",
        image=api.REGISTRY + "/" + im["repo"] + "@" + im["digest"],
        limits=dict(cpu=2, memory_mib=4096),
    )


def verify_input(src, cid, ref, a, files):
    lock = read(LOCK)
    data = {
        "runner.py": LOCK.with_name("runner.py").read_bytes(),
        "engine.zip": (ROOT / "engine.zip").read_bytes(),
    }
    if {k: sha(v) for k, v in data.items()} != lock["verifier_files"]:
        raise ValueError("evaluator drift")
    refs = {}
    with bundle(lock) as z:
        for path, h in ref["files"].items():
            raw = z.read(path)
            if sha(raw) != h:
                raise ValueError("reference drift")
            refs[Path(path).name] = base64.b64encode(raw).decode()
    delivered = json.loads(files["capture.json"])["data"]
    responses = [{"tool_call": t["id"]} for t in a["tools"] if not t["error"]]
    case = dict(
        folder=ref["folder"], files=refs, student=delivered, responses=responses
    )
    data["cases.gz"] = gzip.compress(encoded([case]), mtime=0)
    return (
        data,
        dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        900,
    )


def verified(raw, files, issues):
    result = json.loads(raw["result.json"])
    if issues or not isinstance(result, list) or len(result) != 1:
        raise InconclusiveVerifier("invalid_test_results")
    [record] = result
    if record["status"] == "error" and not record["score"]:
        raise InconclusiveVerifier("inconsistent_publisher_verdict")
    return dict(record, label="pass" if record["score"] else "workbook")
