"""Check recoverability of published offline task recipes against Harbor and TMax."""

import io, tarfile, tomllib, re, json, os, collections
from pathlib import PurePosixPath
from compatibility import records, finish
from admit import RAW, HERE, SOURCE, read, require, digest, freeze, sha, guard
from filters import sensitive


def harbor():
    meta = read(SOURCE / "termigen/git.json")
    p = RAW / "termigen" / (meta["revision"][:8] + ".tar.gz")
    require(digest(p) == meta["sha256"])
    groups = collections.defaultdict(dict)
    with tarfile.open(p, "r|gz") as tar:
        for f in tar:
            if not f.isfile() or "/environments_harbor/" not in f.name:
                continue
            key, part = f.name.split("/environments_harbor/")[1].split("/", 1)
            if part in (
                "task.toml",
                "environment/Dockerfile",
                "instruction.md",
                "tests/test.sh",
                "solution/solve.sh",
            ):
                groups[key][part] = tar.extractfile(f).read()
            elif part.startswith("tests/") and part.endswith(".py"):
                groups[key]["python_tests"] = True
    return groups.values()


def source(name):
    if name == "termigen":
        yield from harbor()
        return
    for r in records(name):
        if name == "endless" and r["execution_lane"] != "strict_isolated":
            continue
        with tarfile.open(fileobj=io.BytesIO(r["task_binary"])) as t:
            fs = {
                x.name.removeprefix("./"): t.extractfile(x).read()
                for x in t
                if x.isfile()
            }
            yield fs


def audit(name, out=None):
    c = collections.Counter()
    images = set()
    checks = set()
    for files in source(name):
        c["total"] += 1
        if not {
            "task.toml",
            "environment/Dockerfile",
            "instruction.md",
            "tests/test.sh",
        } <= set(files):
            continue
        c["oracle"] += int("solution/solve.sh" in files)
        c["complete"] += 1
        cfg = tomllib.loads(files["task.toml"].decode())
        env = cfg.get("environment", {})
        docker = files["environment/Dockerfile"].decode(errors="replace")
        test = files["tests/test.sh"].decode(errors="replace")
        q = files["instruction.md"].decode(errors="replace")
        c["pinned_environment"] += bool(
            cfg["metadata"].get("docker_image") or env.get("docker_image")
        )
        c["publisher_pytest"] += "pytest" in test
        c["publisher_reward"] += "reward" in test
        c["publisher_test_files"] += int(
            files.get("python_tests", False)
            or any(k.startswith("tests/") and k.endswith(".py") for k in files)
        )
        c["test_needs_download"] += bool(
            re.search(r"https?://|pip\d? install|uvx |uv run|apt-get", test)
        )
        c["has_run"] += bool(re.search(r"(?im)^\s*RUN\s", docker))
        c["needs_install"] += bool(
            re.search(
                r"apt(-get)?\s|pip\d?\s+install|curl\s|wget\s|git clone|dnf install|apk add",
                docker,
                re.I,
            )
        )
        c["dind_image_field"] += int(
            "docker_image" in cfg["metadata"] and "workdir" in env
        )
        c["dockerfile_tmax"] += bool(
            re.fullmatch(
                r"FROM --platform=linux/amd64 [^\n]+\nUSER root\nRUN mkdir -p /workspace /output /logs/verifier /root && .*\nWORKDIR /app",
                docker.strip(),
            )
        )
        if name == "termigen":
            c["single_category"] += (
                cfg["metadata"].get("category") == "software-engineering"
            )
            c["single_tag_pair"] += set(cfg["metadata"].get("tags", [])) == {
                "coding",
                "automation",
            }
            if not (sensitive(q) or guard.CODE.search(q)) and re.search(
                r"\b(?:cmake|makefile|build system|data processing|csv|jsonl|numerical|linear algebra|data analysis|scientific computing)\b",
                q,
                re.I,
            ):
                c["keyword_candidates"] += 1
                c["keyword_with_install"] += bool(
                    re.search(
                        r"apt(-get)?\s|pip\d?\s+install|curl\s|wget\s|git clone|dnf install|apk add",
                        docker,
                        re.I,
                    )
                )
        if name == "openthoughts":
            exp = files["tests/expected_output.txt"]
            c["workspace_seed"] += any(
                n.startswith("environment/seeds/") for n in files
            )
            c["expected_in_prompt"] += exp.strip() in files["instruction.md"]
            c["cmp"] += "cmp -s" in test
            c["missing_state_check"] += not bool(
                re.search(r"pytest|find |stat |ls |diff |grep |sha256sum", test)
            )
        images.add(sha(docker.encode()))
        checks.add(sha(test.encode()))
    c.update(dict(recipes=len(images), wrappers=len(checks)))
    if name == "termigen":
        finish(name, c)
    else:
        freeze(
            (out or HERE / "checks") / (name + ".harbor.json"),
            dict(counts=c, input=digest(SOURCE / name / "data.json")),
        )
        print(name, c, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    for name in ("termigen", "endless", "openthoughts"):
        audit(name)
