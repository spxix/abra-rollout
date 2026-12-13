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
        from core.assets import identity, REPOS

        job = dict(
            case_sha256=key,
            group=lock["pool"],
            image=row["image"],
            repo=REPOS[lock["pool"]],
            recipe=case.get("recipe"),
            manifest_sha256=case.get("manifest_sha256"),
        )
        if not job["manifest_sha256"] or any(
            case.get(k) != v for k, v in identity(job).items()
        ):
            raise ValueError("wrong case image")
        import re

        base = case["base_sha256"]
        tag = (
            "task-" + key[:24] + "-" + base[:12]
            if job["recipe"]
            else "sha-" + base[:24]
        )
        if not (
            re.fullmatch("[0-9a-f]{64}", base)
            and case["image"]["tag"] == tag
            and case["image"]["repo"] == "spx-sandbox/" + job["repo"]
            and (job["recipe"] or case["image"]["digest"] == "sha256:" + base)
        ):
            raise ValueError("image drift")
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
