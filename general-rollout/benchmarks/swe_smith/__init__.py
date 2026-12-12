"""SWE-smith admits only profiles with independently calibrated clean replay."""

import json, os, shlex, subprocess
from pathlib import Path
from core.files import encoded, sha
from .._closed import TASK, clean_pool

allow_internet = False
backend = "dind"
dependencies = ("_closed.py", "swe_smith/score.py")
verification = True


def image(lock, cid):
    return lock["cases"][sha(cid.encode())]["image"]


def prepare(src, lock, wanted=None):
    pool = clean_pool("swe_smith", lock["pool_sha256"])
    with pool.open() as stream:
        for line in stream:
            row = json.loads(line)
            cid = row["id"]
            case = lock["cases"].get(sha(cid.encode()))
            if not case or wanted is not None and cid not in wanted:
                continue
            path = (
                TASK / "runtime/profiles" / (sha(row["image_name"].encode()) + ".json")
            )
            raw = path.read_bytes()
            if sha(raw) != case["profile_sha256"]:
                raise ValueError("profile changed")
            ref = json.loads(raw)
            inst = ref["instance"]
            if (
                cid != inst["instance_id"]
                or row["prompt"] != inst["problem_statement"]
                or any(
                    row["reference"][k] != inst[k]
                    for k in ("patch", "FAIL_TO_PASS", "PASS_TO_PASS")
                )
            ):
                raise ValueError("case changed")
            fault = path.with_suffix(".patch").read_bytes()
            if not fault or sha(fault) != case["initial_sha256"]:
                raise ValueError("initialization changed")
            yield (
                cid,
                (
                    {"instruction.md": row["prompt"].encode(), "initial.patch": fault},
                    dict(
                        cwd="/testbed",
                        artifact_mode="git_patch",
                        patch_source="worktree",
                        max_steps=500,
                        timeout_sec=3600,
                        pre_solve=dict(file="initial.patch", sha256=sha(fault)),
                    ),
                    raw,
                ),
            )


def replay(ref, patch, *, control=None):
    if control not in (None, "oracle", "nop", "interference"):
        raise ValueError("control")
    inst = ref["instance"]
    data = {
        "fault.patch": inst["patch"].encode(),
        "model.patch": patch,
        "evaluate.sh": ref["script"].encode(),
    }
    remove = shlex.join(ref["remove"])
    restore = shlex.join(ref["restore"])
    # Build the hidden-test-free solve state before applying the submitted diff.
    # Restore the original tests from the fault index, independent of the model's Git history.
    steps = [
        "set -euo pipefail",
        "cd /testbed",
        "git update-index --refresh",
        "git apply --index --binary /tests/fault.patch",
    ]
    if remove:
        steps.append("rm -f -- " + remove)
    if control == "nop":
        steps += ["git diff --binary --full-index HEAD >/logs/initial.patch"]
    if control == "oracle":
        steps += ["git apply --reverse --binary /tests/fault.patch"]
    elif control == "interference":
        if not restore:
            raise ValueError("no restorable tests")
        steps += [
            "printf forged >" + shlex.quote(ref["restore"][0]),
            "printf forged >/logs/test.log",
        ]
    elif control is None:
        steps += [
            "if ! test -s /tests/model.patch; then echo empty_patch >/logs/status; exit 0; fi",
            "if ! git apply --binary /tests/model.patch; then echo apply_failed >/logs/status; exit 0; fi",
        ]
    if restore:
        steps += ["git checkout -- " + restore, "git diff --quiet -- " + restore]
    steps += [
        "bash /tests/evaluate.sh >/logs/test.log 2>&1",
        "echo tested >/logs/status",
    ]
    outputs = {
        "status": dict(path="/logs/status", required=True),
        "test.log": dict(path="/logs/test.log", required=control is not None, log=True),
    }
    if control == "nop":
        outputs["initial.patch"] = dict(path="/logs/initial.patch", required=True)
    return (
        data,
        dict(
            command="\n".join(steps),
            files={
                name: dict(path="/tests/" + name, sha256=sha(value))
                for name, value in data.items()
            },
            outputs=outputs,
        ),
        1800,
    )


def verify_input(src, cid, ref, a, files):
    if (
        cid != ref["instance"]["instance_id"]
        or sha(files["model.patch"]) != a["receipt"]["patch_sha256"]
    ):
        raise ValueError("archive mismatch")
    return replay(ref, files["model.patch"])


def verified_with_reference(raw, files, issues, ref):
    status = raw["status"].decode().strip()
    if status in ("empty_patch", "apply_failed"):
        return dict(score=0, label=status)
    if status != "tested" or "test.log" in issues:
        raise ValueError("missing official test result")
    result = subprocess.run(
        [TASK / "runtime/env/bin/python", "-B", Path(__file__).with_name("score.py")],
        input=encoded([ref["instance"], raw["test.log"].decode(errors="replace")]),
        capture_output=True,
        timeout=180,
        env=dict(
            os.environ,
            PYTHONPATH=str(TASK / "upstream/SWE-smith"),
            TMPDIR=str(TASK / "runtime"),
        ),
    )
    if result.returncode:
        raise ValueError("official grading failed")
    evidence = json.loads(result.stdout)
    score = evidence["score"]
    if type(score) != int or score not in (0, 1):
        raise ValueError("invalid official result")
    return dict(
        score=score, label="correct" if score else "tests_failed", diagnostics=evidence
    )
