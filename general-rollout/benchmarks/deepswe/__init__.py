import tomllib
from core.files import encoded, sha
from ..material import checked


def prepare(src, lock, wanted=None):
    for cid, row in lock["cases"].items():
        if wanted is not None and cid not in wanted:
            continue

        def get(name):
            return checked(src / "deep" / cid / name, row["files"][name])

        cfg = tomllib.loads(get("task.toml").decode())
        yield (
            cid,
            (
                {"instruction.md": get("instruction.md")},
                dict(
                    artifact_mode="git_patch",
                    patch_source="committed",
                    max_steps=500,
                    timeout_sec=cfg["agent"]["timeout_sec"],
                ),
                encoded(row),
            ),
        )


def verification(src, cid, row, patch, base):
    data = {
        name: checked(
            src / "deep" / cid / "tests" / name, row["files"]["tests/" + name]
        )
        for name in ("test.sh", "test.patch", "grader.py", "config.json")
    }
    data["model.patch"] = patch
    files = {
        n: dict(
            path=("/logs/artifacts/" if n == "model.patch" else "/tests/") + n,
            sha256=sha(v),
        )
        for n, v in data.items()
    }
    outputs = {
        n: dict(
            path="/logs/verifier/" + n,
            required=n == "exit-code",
            log=n.endswith((".log", "stdout.txt")),
        )
        for n in (
            "exit-code",
            "reward.json",
            "reward.txt",
            "ctrf.json",
            "run.log",
            "test-stdout.txt",
        )
    }
    command = 'timeout --kill-after=5 1800 bash /tests/test.sh >/logs/verifier/test-stdout.txt 2>&1; rc=$?; echo "$rc" >/logs/verifier/.exit-code && mv /logs/verifier/.exit-code /logs/verifier/exit-code'
    return data, dict(base=base, command=command, files=files, outputs=outputs)


def grade(code, reward, empty=False):
    if code == 124:
        return dict(score=0, label="tests_timeout")
    if (
        code != 0
        or not isinstance(reward, dict)
        or type(reward.get("reward")) not in (int, float)
        or reward["reward"] not in (0, 1)
    ):
        raise ValueError("missing or invalid official result")
    score = int(reward["reward"])
    label = (
        "correct"
        if score
        else "empty_patch"
        if empty
        else "apply_failed"
        if reward.get("apply_failed")
        else "tests_failed"
    )
    conflict = score and (
        empty
        or reward.get("apply_failed")
        or any(
            reward.get(k + "_passed") != reward.get(k + "_total")
            for k in ("f2p", "p2p")
        )
    )
    return dict(score=score, label=label, reward_conflict=bool(conflict))


def image(lock, cid):
    return dict(
        repo="spx-sandbox/deep-swe-v1.1", tag=cid, digest=lock["cases"][cid]["image"]
    )


def verify_input(src, cid, row, archive, files):
    cfg = tomllib.loads(
        checked(src / "deep" / cid / "task.toml", row["files"]["task.toml"]).decode()
    )
    base = archive["receipt"]["base_sha"]
    if not base.startswith(cfg["metadata"]["base_commit_hash"]):
        raise ValueError("wrong baseline")
    data, v = verification(src, cid, row, files["model.patch"], base)
    return data, v, 1820


def verified(raw, files, issues):
    import json

    code = int(raw["exit-code"])
    result = grade(
        code,
        json.loads(raw["reward.json"])
        if code != 124 and "reward.json" in raw
        else None,
        not files["model.patch"],
    )
    result["diagnostics"] = {
        k: "diagnostic_log_" + v if k in ("run.log", "test-stdout.txt") else v
        for k, v in issues.items()
        if not (code == 124 and k == "reward.json")
    }
    return result


def anomalies(result):
    return {
        key: result["label"] == key
        for key in ("tests_timeout", "apply_failed", "empty_patch")
    } | {
        "missing_test_log": any(
            v.startswith("diagnostic_log_")
            for v in result.get("diagnostics", {}).values()
        )
    }


backend = "dind"
