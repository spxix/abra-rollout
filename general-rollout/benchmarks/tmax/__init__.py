"""Retain the task workspace and inject only the original tests after solving."""

import re, shlex, tomllib, zipfile
from core.errors import InconclusiveVerifier
from .._closed import RAW, digest
from .._harbor import image, material, output, selected

backend = "dind"
dependencies = ("_closed.py", "_harbor.py", "tmax/replay.py")


def verifier_paths(post):
    """Transport dotfiles under a plain basename. Restore them only after solving."""
    paths = {v["path"] for v in post["files"].values()}
    if len(paths) != len(post["files"]):
        raise ValueError("duplicate test path")
    plain = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
    moves = []
    for i, desc in enumerate(post["files"].values()):
        name = desc["path"]
        if re.fullmatch(rf"/tests/(?:{plain}/)*{plain}", name):
            continue
        if not re.fullmatch(rf"/tests/(?:{plain}/)*\.{plain}", name):
            raise ValueError("unsupported test path")
        alias = name.rsplit("/",1)[0] + f"/_transfer_{i}"
        if alias in paths or any(p.startswith(alias + "/") for p in paths):
            raise ValueError("ambiguous test transfer")
        paths.add(alias)
        desc["path"] = alias
        moves.append("mv -T -- " + shlex.quote(alias) + " " + shlex.quote(name))
    if moves:
        post["command"] = " && ".join([*moves, post["command"]])


def prepare(src, lock, wanted=None):
    path = RAW / "TMaxxx/tmax-13k-v1.1-harbor/tasks.zip"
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
                modes
                + [
                    "rm -f /logs/verifier/reward.txt",
                    "bash /tests/test.sh >/logs/verifier/test.log 2>&1",
                ]
            )
            verifier_paths(spec["post_verify"])
            yield row["id"], (files, spec, ref)


def grade(ref, a, files, *, src, lock):
    reward = files["reward.txt"].strip()
    if reward not in (b"0", b"1"):
        raise ValueError("invalid TMax reward")
    log = files.get("test.log", b"")
    receipt = a["receipt"]
    if receipt.get("command_exit") != 0 or receipt.get("verifier_issues"):
        raise ValueError("incomplete TMax verification")
    # pytest decorates collection failures with underscores. The wrapper
    # may still exit successfully and leave a zero reward without running tests.
    if re.search(
        rb"(?im)^[ \t_=*!-]*(?:(?:E[ \t]+)?ERROR collecting\b|Interrupted: \d+ errors? during collection\b)",
        log,
    ):
        raise InconclusiveVerifier("test_collection_error")
    if re.search(
        rb"(?im)^(?:E\s+)?(?:ImportError|ModuleNotFoundError)\b|: command not found$",
        log,
    ):
        raise ValueError("verify TMax environment")
    value = int(reward)
    return dict(score=value, label="pass" if value else "fail")


def recipes(data, lock):
    from core.files import sha

    path = RAW / "TMaxxx/tmax-13k-v1.1-harbor/tasks.zip"
    if digest(path) != lock["archive_sha256"]:
        raise ValueError("task archive drift")
    result = {}
    with zipfile.ZipFile(path) as files:
        for cid, row in data.items():
            raw = files.read(row["folder"] + "environment/Dockerfile")
            expected = [
                "FROM --platform=linux/amd64 " + row["image"],
                "USER root",
                "RUN mkdir -p /workspace /output /logs/verifier /root && ([ -d /app ] || ln -sf /workspace /app)",
                "WORKDIR /app",
            ]
            if raw.decode().strip().splitlines() != expected:
                raise ValueError("unsupported publisher recipe")
            result[cid] = sha(raw)
    return result
