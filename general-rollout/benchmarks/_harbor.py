"""Inputs shared by the two published Harbor in-place verifiers."""

import json
from core.files import encoded, sha
from ._closed import TASK, digest, selected_pool


def image(lock, cid):
    return lock["cases"][sha(cid.encode())]["image"]


def selected(lock, wanted):
    if lock.get("accepted_sha256"):
        path = selected_pool(lock["pool"], lock)
    else:
        path = TASK / "pools/alignment" / (lock["pool"] + ".jsonl")
        if digest(path) != lock["index_sha256"]:
            raise ValueError("source index mismatch")
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            cid = row["id"]
            if wanted is not None and cid not in wanted:
                continue
            case = lock["cases"].get(sha(cid.encode()))
            if case and not case.get("control_only"):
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
