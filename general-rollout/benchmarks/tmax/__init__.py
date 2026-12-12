"""Retain the task workspace and inject only the original tests after solving."""

import re, shlex, tomllib, zipfile
from .._closed import TASK, digest
from .._harbor import image, material, output, selected

backend = "dind"
dependencies = ("_closed.py", "_harbor.py")


def prepare(src, lock, wanted=None):
    path = TASK / "data/raw/TMaxxx/tmax-13k-v1.1-harbor/tasks.zip"
    if digest(path) != lock["archive_sha256"]:
        raise ValueError("archive mismatch")
    with zipfile.ZipFile(path) as z:
        for row in selected(lock, wanted):
            base = row["folder"]
            cfg = tomllib.loads(z.read(base + "task.toml").decode())
            if (
                cfg["metadata"]["task_id"] != row["id"]
                or cfg["metadata"]["docker_image"] != row["image"]
                or z.read(base + "instruction.md").decode() != row["prompt"]
            ):
                raise ValueError("task mismatch")
            tests = {
                n[len(base) :]: z.read(n)
                for n in z.namelist()
                if n.startswith(base + "tests/") and not n.endswith("/")
            }
            outputs = {
                "reward.txt": output("reward.txt"),
                "test.log": output("test.log", log=True),
            }
            files, spec, ref = material(row, cfg, tests, outputs, {})
            # The ZIP records executable scripts, including helpers called directly by pytest.
            modes = [
                f"chmod {(z.getinfo(base + n).external_attr >> 16) & 0o777:o} {shlex.quote('/' + n)}"
                for n in sorted(tests)
                if (z.getinfo(base + n).external_attr >> 16) & 0o111
            ]
            spec["post_verify"]["command"] = " && ".join(
                modes + ["bash /tests/test.sh >/logs/verifier/test.log 2>&1"]
            )
            yield row["id"], (files, spec, ref)


def grade(ref, a, files, *, src, lock):
    reward = files["reward.txt"].strip()
    if reward not in (b"0", b"1"):
        raise ValueError("invalid TMax reward")
    log = files.get("test.log", b"")
    # The selected publisher scripts use pytest. An import or collection failure
    # can also write 0. Preserve the original log for manual adjudication.
    summaries = re.findall(rb"(?m)^=+ (.+?) in [0-9.]+s(?: .*?)? =+\s*$", log)
    if not summaries or not re.search(
        rb"\b[1-9]\d* " + (b"passed" if reward == b"1" else b"failed") + rb"\b",
        summaries[-1],
    ):
        raise ValueError("verify TMax test execution")
    value = int(reward)
    return dict(score=value, label="pass" if value else "fail")
