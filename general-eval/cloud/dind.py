"""Pinned, model-free DeepSWE verification material and result validation."""

import base64
import json
import tomllib
from . import cases, verify, api
from .resources import require, save


def material(out, cid):
    private = api.PRIVATE / out.name
    path = private / "answers" / (cid + ".json")
    archive_hash = api.sha(path.read_bytes())
    require(archive_hash == path.with_suffix(".sha256").read_text())
    a = json.loads(path.read_bytes())["archive"]
    patch = base64.b64decode(a["artifact"], validate=True)
    r = a["receipt"]
    require(
        not a["length"]
        and api.sha(patch) == r["patch_sha256"]
        and r["archive_verified"]
    )
    return build(private, cid, patch, r["base_sha"], archive_hash)


def build(private, cid, patch, base, archive_hash):
    root = private / "sources/deep"
    expected = tomllib.loads(verify.checked(root, cid, "task.toml").decode())[
        "metadata"
    ]["base_commit_hash"]
    require(base.startswith(expected))
    files = {
        name: verify.checked(root, cid, "tests/" + name)
        for name in ("test.sh", "test.patch", "grader.py", "config.json")
    }
    files["model.patch"] = patch
    v = dict(
        base=base,
        diff=cases.dind_diff(cid),
        files={n: api.sha(d) for n, d in files.items()},
    )
    files["instruction.md"] = b"Verify the frozen patch locally."
    spec = dict(
        mode="verify",
        execution_env="dind",
        artifact_mode="git_patch",
        patch_source="committed",
        instance_id=cid,
        cwd="/app",
        tools=[],
        enable_subagent=False,
        timeout_sec=1800,
        image=cases.image("deepswe", cid),
        limits=cases.LIMITS,
        verification=v,
        prompt_sha256=api.sha(files["instruction.md"]),
    )
    files["task_spec.json"] = cases.encoded(spec)
    for n, d in files.items():
        cases.freeze(private / "verify" / cid / n, d)
    return dict(
        benchmark="deepswe",
        backend="dind",
        image=spec["image"],
        base=base,
        patch_sha256=api.sha(patch),
        archive_sha256=archive_hash,
        files={n: api.sha(d) for n, d in files.items()},
    )


def result(out, cid, rid, private=None):
    private = private or api.PRIVATE / out.name
    folder = private / "verify-results" / rid
    rec = json.loads((out / "runs" / rid / "receipt.json").read_bytes())
    meta = rec["inputs"][cid]
    archive = json.loads((folder / "archive.json").read_bytes())
    r = archive["receipt"]
    require(
        r["verification"]["files"]["model.patch"] == meta["patch_sha256"]
        and r["verification"]["base"] == meta["base"]
        and r["image"] == meta["image"]
        and r["kill_ok"]
        and r["archive_verified"]
        and r["model_requests"] == 0
    )
    hashes = r["verifier_files"]
    require(hashes.keys() == archive["files"].keys())
    for n, data in archive["files"].items():
        raw = base64.b64decode(data, validate=True)
        require(
            n
            in (
                "exit-code",
                "reward.json",
                "reward.txt",
                "ctrf.json",
                "run.log",
                "test-stdout.txt",
            )
            and api.sha(raw) == hashes[n]
        )
        cases.freeze(folder / n, raw)
    code = int((folder / "exit-code").read_text())
    scores = verify.evaluate_files(private / "sources/deep", cid, folder, code, hashes)
    record = dict(
        run_id=rid,
        patch=meta["patch_sha256"],
        base=meta["base"],
        image=meta["image"],
        archive_sha256=meta["archive_sha256"],
        exit_code=code,
        files=hashes,
        **scores,
    )
    save(out / "deep" / cid / "formal/result.json", record)
    return record
