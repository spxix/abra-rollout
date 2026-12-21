"""Use original competition parameters and the official executable checker offline."""

import json
from pathlib import Path
from core.files import encoded, read, sha
from ..material import local
from .._closed import selected_pool
from ..deepcoder import verification_env

verification = True
dependencies = (
    "_closed.py",
    "mathconstruct/runner.py",
    "deepcoder/__init__.py",
    "deepcoder/source.json",
    "deepcoder/runner.py",
)
BUNDLE = (
    Path(__file__).resolve().parents[3]
    / ".data/processed/task-28-next-data-integration/checks.zip"
)


def prepare(src, lock, wanted=None):
    if sha(BUNDLE.read_bytes()) != lock["verifier_files"]["checks.zip"]:
        raise ValueError("checker changed")
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        if wanted is not None and row["id"] not in wanted:
            continue
        kind = {
            "integers": "integers",
            "nested": "arrays of integers",
            "strings": "strings",
        }[row["reference"].get("form", "integers")]
        prompt = (
            row["prompt"]
            + f"\n\nReturn just the requested construction as a JSON array of {kind}. No prose or markdown."
        )
        yield row["id"], local(row["id"], prompt.encode(), row["reference"])


def verify_input(src, cid, ref, a, files):
    lock = read(Path(__file__).with_name("source.json"))
    blobs = {
        "checks.zip": BUNDLE.read_bytes(),
        "runner.py": Path(__file__).with_name("runner.py").read_bytes(),
    }
    if {k: sha(v) for k, v in blobs.items()} != lock["verifier_files"]:
        raise ValueError("checker assets changed")
    blobs["input.json"] = encoded(
        dict(entry=ref["entry"], answer=a["answer"], form=ref.get("form", "integers"))
    )
    return (
        blobs,
        dict(
            command="python3 /tests/runner.py",
            files={
                k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in blobs.items()
            },
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        180,
    )


def verified_with_reference(raw, files, issues, ref):
    result = json.loads(raw["result.json"])
    if issues or result.get("result") not in {
        "pass",
        "violation",
        "rejected",
        "format",
        "invalid_input",
    }:
        raise ValueError("no property verdict")
    return dict(score=int(result["result"] == "pass"), label=result["result"])
