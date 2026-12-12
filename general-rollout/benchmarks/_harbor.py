"""Inputs shared by the two published Harbor in-place verifiers."""

import json
from core.files import encoded, sha
from ._closed import selected_pool


def image(lock, cid):
    return lock["cases"][sha(cid.encode())]["image"]


def selected(lock, wanted):
    for line in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(line)
        key = sha(row["id"].encode())
        case = lock["cases"].get(key)
        if not case or case.get("control_only"):
            raise ValueError("missing image binding")
        yield row


def material(row, cfg, tests, outputs, reference, *, allow_internet=True):
    env = cfg["environment"]
    agent = cfg["agent"]
    verifier = cfg["verifier"]
    cwd = env["workdir"]
    files = {"instruction.md": row["prompt"].encode()}
    hidden = {}
    for i, (path, raw) in enumerate(sorted(tests.items())):
        key = f"test-{i}"
        files[key] = raw
        hidden[key] = dict(path="/" + path, sha256=sha(raw))
    if "tests/test.sh" not in tests:
        raise ValueError("missing publisher verifier")
    post = dict(
        command="bash /tests/test.sh",
        timeout_sec=int(verifier["timeout_sec"]),
        files=hidden,
        outputs=outputs,
    )
    spec = dict(
        cwd=cwd,
        task_env=env.get("env", {}),
        artifact_mode="final_message",
        timeout_sec=int(agent["timeout_sec"]),
        post_verify=post,
        allow_internet=allow_internet,
    )
    for phase, source in [("solve", agent), ("verify", verifier)]:
        if source.get("user"):
            spec[phase + "_user"] = source["user"]
    return files, spec, encoded(reference)


def output(name, required=True, log=False):
    return dict(path="/logs/verifier/" + name, required=required, log=log)
