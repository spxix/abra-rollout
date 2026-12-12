"""Harbor separate-verifier tasks with the published single-diff handoff."""

import json, shlex, tarfile, tomllib
from pathlib import Path
from core.files import encoded, sha
from .._closed import TASK, clean_pool, digest

backend = "dind"
dependencies = ("_closed.py",)
verification = True


def image(lock, cid):
    return lock["cases"][sha(cid.encode())]["image"]


def source(cid, expected):
    path = TASK / "data/ultra" / (cid + ".tar")
    if (
        not path.resolve().is_relative_to(TASK / "data/ultra")
        or digest(path) != expected
    ):
        raise ValueError("archive identity")
    with tarfile.open(path) as a:
        cfg = tomllib.loads(a.extractfile("task.toml").read().decode())
        env, v = cfg["environment"], cfg["verifier"]
        if not (
            v.get("environment_mode") == "separate"
            and v.get("artifact_paths") == ["/logs/artifacts/agent.diff"]
            and v.get("user") == "root"
            and env.get("allow_internet") is False
            and env.get("workdir") == "/testbed"
        ):
            raise ValueError("unsupported terminal contract")
        return path, cfg


def material(cid, expected, case):
    path, cfg = source(cid, expected)
    with tarfile.open(path) as a:
        instruction = a.extractfile("instruction.md").read()
        exporter = a.extractfile("environment/setup/export_agent_diff.sh").read()
    if sha(cfg["environment"]["docker_image"].encode()) != case["source_sha256"]:
        raise ValueError("image identity")
    setup = cfg["environment"]["healthcheck"]["command"]
    files = {"instruction.md": instruction, "export.sh": exporter}
    spec = dict(
        cwd="/testbed",
        image_cwd=case["image_cwd"],
        setup_command=setup,
        allow_internet=False,
        artifact_mode="git_patch",
        patch_source="worktree",
        patch_export=dict(file="export.sh", sha256=sha(exporter)),
        timeout_sec=int(cfg["agent"]["timeout_sec"]),
        max_steps=500,
        precondition='test "$(cat /var/lib/mimo/base)" = "$(git rev-parse HEAD)" && test -z "$(git remote)" && test ! -e /tests && test ! -e /solution',
    )
    return files, spec, encoded(dict(id=cid, archive_sha256=expected))


def prepare(src, lock, wanted=None):
    pool = clean_pool("ultraterminal", lock["pool_sha256"])
    with pool.open() as stream:
        for line in stream:
            row = json.loads(line)
            cid = row["id"]
            case = lock["cases"].get(sha(cid.encode()))
            if not case or wanted is not None and cid not in wanted:
                continue
            if row["split"] != "hard":
                raise ValueError("unexpected split")
            result = material(cid, row["reference"]["archive_sha256"], case)
            if result[0]["instruction.md"] != row["prompt"].encode():
                raise ValueError("instruction identity")
            yield cid, result


def attachments(path, prefix):
    data = {}
    files = {}
    chmod = []
    with tarfile.open(path) as a:
        for e in a:
            if not e.name.startswith(prefix + "/") or e.isdir():
                continue
            if not e.isfile() or ".." in Path(e.name).parts:
                raise ValueError("invalid test file")
            name = f"file{len(data)}"
            raw = a.extractfile(e).read()
            dest = "/" + e.name if prefix == "tests" else "/logs/" + e.name
            files[name] = dict(path=dest, sha256=sha(raw))
            data[name] = raw
            chmod.append(
                "chmod " + format(e.mode & 0o777, "o") + " -- " + shlex.quote(dest)
            )
    if not data or len(data) > 7:
        raise ValueError("unsupported attachment count")
    return data, files, chmod


def replay(cid, expected, patch):
    path, cfg = source(cid, expected)
    data, files, chmod = attachments(path, "tests")
    data["model.patch"] = patch
    files["model.patch"] = dict(path="/logs/artifacts/agent.diff", sha256=sha(patch))
    command = "\n".join(
        [
            "set -eu",
            *chmod,
            "rc=0",
            "bash /tests/test.sh >/logs/official.log 2>&1 || rc=$?",
            'echo "$rc" >/logs/exit',
        ]
    )
    outputs = {
        "reward": dict(path="/logs/verifier/reward.txt", required=True),
        "exit": dict(path="/logs/exit", required=True),
        "official.log": dict(path="/logs/official.log", required=False, log=True),
    }
    return (
        data,
        dict(files=files, command=command, outputs=outputs),
        int(cfg["verifier"]["timeout_sec"]),
    )


def verify_input(src, cid, ref, a, files):
    if cid != ref["id"] or sha(files["model.patch"]) != a["receipt"]["patch_sha256"]:
        raise ValueError("archive identity")
    return replay(cid, ref["archive_sha256"], files["model.patch"])


def verified(raw, files, issues):
    reward = float(raw["reward"].decode().strip())
    code = int(raw["exit"])
    if (
        reward not in (0.0, 1.0)
        or code not in (0, 1)
        or reward
        and (code or not files["model.patch"])
    ):
        raise ValueError("invalid official reward")
    return dict(
        score=int(reward),
        label="correct"
        if reward
        else "tests_failed"
        if files["model.patch"]
        else "empty_patch",
        diagnostics=dict(exit=code),
    )
