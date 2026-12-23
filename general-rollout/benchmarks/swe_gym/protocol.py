"""SWE-Gym-Verified ecb39c8a. Generate guards without exposing the reference patch."""

import hashlib
import io
import json
import tarfile
from functools import lru_cache
from pathlib import Path

from .. import _repair
from core.files import encoded, sha
from core.errors import InconclusiveVerifier

HERE = Path(__file__).resolve().parent
REVISION = "ecb39c8a"
TARBALL = "ba0443d9b79a82444943069eb84ea93ea7fdf5a669c882b821e34b3b4ba74487"
VERSION = "swe-gym-verified-ecb39c8a-grouped-1"


@lru_cache(None)
def publisher():
    raw = (
        HERE.parents[2]
        / ".data/raw/task-28-next-data-integration/swe_gym"
        / (REVISION + ".tar.gz")
    ).read_bytes()
    if hashlib.sha256(raw).hexdigest() != TARBALL:
        raise ValueError("publisher source mismatch")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:

        def module(name):
            return (
                tar.extractfile(
                    f"SWE-Gym-Verified-{REVISION}/taskaudit/harness/{name}.py"
                )
                .read()
                .decode()
            )

        guards = module("_guards")
        parsers = module("parsers")
    ns = {"__name__": "swe_gym_publisher"}
    exec(compile(guards, "_guards.py", "exec"), ns)
    # Reuse the publisher's pytest parser and its section-aware configuration checks.
    config = ns["CONFIG_RESTORE"]
    helpers = (
        "import difflib, re\n"
        + config[config.index("HEAD =") : config.index("def git(")]
    )
    helpers += parsers[parsers.index("_LINE_A =") : parsers.index("BUILTIN =")]
    return ns, helpers.encode()


def reset_plan(ref, model):
    guard, _ = publisher()
    patches = [ref["test_patch"]] + [v["test_patch"] for v in ref.get("fp", [])]
    reads = set()
    creates = set()
    for patch in patches:
        old, new = guard["test_patch_paths"](patch)
        if patch.strip() and not (old or new):
            raise ValueError("unrecognized test patch")
        reads.update(old)
        creates.update(new)
    reset, configs = guard["test_reset_paths"](
        model, "\n".join(patches), ref.get("patch", "")
    )
    return dict(
        reads=sorted(reads), creates=sorted(creates), reset=reset, configs=configs
    )


def upgrade(data, spec, ref):
    if ref["kind"] != "swe_gym" or "patch" in json.loads(data["fixture.json"]):
        raise ValueError("invalid independent fixture")
    lock = json.loads((HERE / "source.json").read_bytes())
    if any(sha(data[k]) != v for k, v in lock["verifier_files"].items()):
        raise ValueError("unverified starting verifier")
    _, helpers = publisher()
    files = dict(data)
    files["runner.py"] = (HERE / "runner.py").read_bytes()
    files["official.py"] += b"\n" + helpers
    files["guard.json"] = encoded(reset_plan(ref, data["model.patch"].decode()))
    changes = {
        k: dict(path="/tests/" + k, sha256=sha(files[k]))
        for k in ("official.py", "runner.py", "guard.json")
    }
    return files, dict(spec, files={**spec["files"], **changes})


def verify_input(src, cid, ref, a, files):
    data, spec, timeout = _repair.verify_input(src, cid, ref, a, files)
    return (*upgrade(data, spec, ref), timeout)


def verified(raw, files, issues):
    row = _repair.verified(raw, files, issues)
    if row.get("protocol") != VERSION:
        raise InconclusiveVerifier("invalid_test_results")
    if row["label"] in ("empty_patch", "apply_failed"):
        return row
    groups = [row["f2p"], row["p2p"]]
    if (
        not row.get("base_matches")
        or row["f2p"]["total"] <= 0
        or len(row["runs"]) != 1
        or any(
            any(
                type(v[k]) is not int or v[k] < 0
                for k in ("total", "missing", "passed", "fail")
            )
            or v["passed"] + v["fail"] + v["missing"] != v["total"]
            for v in groups
        )
        or row["score"] != int(all(v["passed"] == v["total"] for v in groups))
    ):
        raise InconclusiveVerifier("invalid_test_results")
    return row
