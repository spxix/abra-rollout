"""SWE task images. Only committed changes relative to the freshly initialized tree count."""

from pathlib import Path, PurePosixPath
import shlex, json
from core.files import encoded, read, sha
from .._closed import selected_pool
from .._harbor import image as original_image
from core.errors import InconclusiveVerifier

backend = "dind"
allow_internet = False
verification = True
dependencies = (
    "_closed.py",
    "_harbor.py",
    "_repair/__init__.py",
    "_repair/runner.py",
    "_repair/reset.sh",
)
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TASK = "task-28-next-data-integration"


def image(lock, cid):
    base = original_image(lock, cid)
    replacement = lock.get("compact", {}).get(sha(cid.encode()))
    if not replacement:
        return base
    if base != replacement["base"]:
        raise ValueError("compact image source changed")
    return replacement["image"]


def driver(name):
    raw = (HERE / "runner.py").read_bytes()
    if name == "feature":
        folder = HERE.parent / "feature"
        return (
            (folder / "environment.py").read_bytes()
            + b"\n"
            + (folder / "runner.py").read_bytes()
        )
    return raw


def prepare(src, lock, wanted=None):
    name = lock["pool"]
    for line in selected_pool(name, lock, wanted):
        row = json.loads(line)
        cid = row["id"]
        bound = image(lock, cid)
        ref = row["reference"]
        prefix = "set -eu\ngit reset --hard HEAD\n"
        spec = dict(
            cwd="/testbed",
            artifact_mode="git_patch",
            patch_source="committed",
            solve_user="root",
            max_steps=500,
            timeout_sec=10800,
        )
        prompt = (
            row["prompt"]
            + "\n\nWork in /testbed. Diagnose the problem and test your changes offline. Commit the solution with git before finishing. Only committed changes will be evaluated. The environment may require source /opt/miniconda3/bin/activate testbed."
        )
        files = {"instruction.md": prompt.encode()}
        if name == "swe_gym":
            prefix += (
                'test "$(git rev-parse HEAD)" = '
                + shlex.quote(ref["base_commit"])
                + "\n"
            )
            prefix += (HERE / "reset.sh").read_text()
        else:
            if name == "feature":
                from ..feature.environment import hidden, mask

                paths = hidden(ref)
                if sha(cid.encode()) not in lock.get("compact", {}):
                    # Original images can include a second, unmasked project checkout.
                    prefix += "rm -rf -- /root/my_repo\ntest ! -e /root/my_repo\n"
                # Pin the effective tracked files of the publisher checkout before reseeding.
                prefix += (
                    "git add -u -- .\ngit rm -f -- "
                    + shlex.join(paths)
                    + "\ngit -c user.name=Evaluator -c user.email=evaluator@localhost commit -qm hidden\n"
                )
            raw = files["initial.patch"] = (
                mask(ref) if name == "feature" else ref["patch"]
            ).encode()
            spec["pre_solve"] = dict(file="initial.patch", sha256=sha(raw))
        spec["setup_command"] = prefix
        yield cid, (files, spec, encoded(dict(ref, kind=name, image=bound)))


def verification_env(src, cid, ref):
    from backends.fc import api

    img = ref["image"]
    return dict(
        execution_env="dind",
        verify_user="root",
        allow_internet=False,
        cwd="/testbed",
        artifact_mode="final_message",
        image=api.REGISTRY + "/" + img["repo"] + "@" + img["digest"],
        limits=dict(cpu=2, memory_mib=8192),
    )


def verify_input(src, cid, ref, a, files):
    name = ref["kind"]
    lock = read(HERE.parent / name / "source.json")
    data = {
        "runner.py": driver(name),
        "official.py": (
            ROOT / ".data/processed" / TASK / "prepared" / name / "official.py"
        ).read_bytes(),
    }
    if {k: sha(v) for k, v in data.items()} != lock["verifier_files"]:
        raise ValueError("publisher verifier drift")
    if sha(files["model.patch"]) != a["receipt"]["patch_sha256"]:
        raise ValueError("patch drift")
    data.update(
        {
            "model.patch": files["model.patch"],
            "fixture.json": encoded(
                {
                    k: v
                    for k, v in ref.items()
                    if k != "image" and not (k == "patch" and name == "swe_gym")
                }
            ),
        }
    )
    commands = []
    for m in ref.get("mounts") or []:
        for i, f in enumerate(m["files"]):
            path = PurePosixPath(m["container_path"]) / f["path"]
            if not path.is_relative_to("/root/.cache") or ".." in path.parts:
                raise ValueError("invalid mount")
            key = "weight-" + str(i)
            content = (
                ROOT / ".data/raw" / TASK / "swe_gym/weights" / f["sha256"]
            ).read_bytes()
            if sha(content) != f["sha256"] or len(content) != f["bytes"]:
                raise ValueError("mount drift")
            data[key] = content
            commands.append(
                "install -D -m444 /tests/" + key + " " + shlex.quote(str(path))
            )
    commands.append("python3 /tests/runner.py")
    return (
        data,
        dict(
            command=" && ".join(commands),
            files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        3600,
    )


def verified(raw, files, issues):
    row = json.loads(raw["result.json"])["model"]
    if issues or row.get("error"):
        raise InconclusiveVerifier("test_collection_error")
    if row["label"] in ("empty_patch", "apply_failed") and row["score"] == 0:
        return row
    if (
        any(rc not in (0, 1) for rc in row["runs"])
        and not (
            row.get("collection_errors") == row["runs"].count(2)
            and all(rc in (0, 1, 2) for rc in row["runs"])
        )
        or row["f2p"]["missing"]
        or row["p2p"]["missing"]
    ):
        raise InconclusiveVerifier("test_target_mismatch")
    if row["score"] != int(row["label"] == "pass") or row["label"] not in (
        "pass",
        "tests_failed",
    ):
        raise InconclusiveVerifier("invalid_test_results")
    return row
