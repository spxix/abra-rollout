"""Use original and published competition parameters and the official executable checker offline."""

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
    "mathconstruct/parameters.py",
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
        ref = row["reference"]
        if "parameters" in ref:
            if sha(row["prompt"].encode()) != ref["stamp"]:
                raise ValueError("parameter mismatch")
            kind = {
                "integer": "integers",
                "string": "JSON strings",
                "real": "finite numbers",
                "rational": 'integers or quoted exact fractions such as "2/3"',
            }[ref["form"]]
            prompt = (
                row["prompt"]
                + f"\n\nReturn only the requested construction as JSON. Use arrays for sequences, sets or tuples, nesting as needed. Use {kind} for the individual entries. No prose or markdown."
            )
        else:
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
    if "parameters" in ref:
        blobs = {
            "checks.zip": BUNDLE.read_bytes(),
            "extra.zip": (BUNDLE.parent / "full/construct-supplement.zip").read_bytes(),
            "runner.py": Path(__file__).with_name("parameters.py").read_bytes(),
        }
        required = dict(lock["parameters_files"])
        parser = required.pop("parser.zip")
        if ref.get("parser"):
            blobs["extra.zip"] = (
                BUNDLE.parent / "full/construct-parser.zip"
            ).read_bytes()
            required["extra.zip"] = parser
        if ref["scipy"]:
            blobs["scipy.tar.xz"] = (
                BUNDLE.parent / "full/construct-scipy.tar.xz"
            ).read_bytes()
        else:
            del required["scipy.tar.xz"]
        request = dict(ref, answer=a["answer"])
    else:
        blobs = {
            "checks.zip": BUNDLE.read_bytes(),
            "runner.py": Path(__file__).with_name("runner.py").read_bytes(),
        }
        required = lock["verifier_files"]
        request = dict(
            entry=ref["entry"], answer=a["answer"], form=ref.get("form", "integers")
        )
    if {k: sha(v) for k, v in blobs.items()} != required:
        raise ValueError("checker assets changed")
    blobs["input.json"] = encoded(request)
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
