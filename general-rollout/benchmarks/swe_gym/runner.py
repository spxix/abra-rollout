"""Fresh-sandbox SWE-Gym replay. Only aggregate counts and fingerprints leave the verifier."""

from __future__ import annotations
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

VERSION = "swe-gym-verified-ecb39c8a-grouped-1"
ROOT = Path("/tests")
F = "FAIL_TO_PASS"
P = "PASS_TO_PASS"
OK = {"PASSED", "XFAIL"}
STATUS = "PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS"
VERBOSE = re.compile(r"^(.+?::.+?)\s+(" + STATUS + r")(?:\s|$)")
SUMMARY = re.compile(r"^(" + STATUS + r")\s+(.+?::.+)$")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def local(path):
    p = Path(path)
    if (
        not p.parts
        or p.is_absolute()
        or ".." in p.parts
        or ".git" in p.parts
        or path.startswith("-")
        or "\0" in path
    ):
        raise ValueError("invalid path")
    return p.as_posix()


def testfile(name):
    return local(name.split("::", 1)[0].removeprefix("/testbed/").removeprefix("./"))


def git(*args, raw=None, check=True):
    return subprocess.run(
        ["git", "-c", "safe.directory=/testbed", "--literal-pathspecs", *args],
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=90,
        check=check,
    )


def apply(diff):
    return (
        git(
            "apply",
            "--binary",
            "--whitespace=nowarn",
            "-",
            raw=diff.encode(),
            check=False,
        ).returncode
        == 0
    )


def restore(plan, files, base, config_changed):
    # The index is still the base commit. Model changes were applied to the working tree only.
    tracked = {p.decode() for p in git("ls-files", "-z").stdout.split(b"\0") if p}
    owned = {local(p) for p in plan["reads"] + plan["creates"]}
    targets = owned | {local(p) for p in plan["reset"]} | {local(p) for p in files}
    configs = {local(p) for p in plan["configs"]} - targets
    parents = {
        str(p)
        for name in targets | configs
        for p in Path(name).parents
        if p != Path(".")
    }
    if parents & tracked:
        raise ValueError("unsupported base topology")
    stats = Counter()
    with tempfile.TemporaryDirectory() as backup:

        def move(p):
            # Quarantine only occupied paths in this disposable worktree. Never follow links.
            shutil.move(str(p), str(Path(backup) / str(stats["moved"])))
            stats["moved"] += 1

        for name in sorted(parents, key=lambda n: (n.count("/"), n)):
            p = Path(name)
            if p.is_symlink() or (p.exists() and not p.is_dir()):
                move(p)
                stats["parent_collisions"] += 1
        for name in sorted(configs):
            p = Path(name)
            old = git("show", base + ":" + name).stdout if name in tracked else b""
            if (
                p.is_symlink()
                or p.is_dir()
                or config_changed(
                    name,
                    old.decode(errors="surrogateescape"),
                    p.read_bytes().decode(errors="surrogateescape")
                    if p.is_file()
                    else "",
                )
            ):
                targets.add(name)
        for name in sorted(targets):
            p = Path(name)
            if p.is_symlink() or p.is_dir() or (name not in tracked and p.exists()):
                if (
                    p.is_dir()
                    and not p.is_symlink()
                    and any(t.startswith(name + "/") for t in tracked)
                ):
                    raise ValueError("tracked directory collision")
                move(p)
        checkout = sorted(targets & tracked)
        if checkout:
            git("checkout", base, "--", *checkout)
            git("diff", "--quiet", base, "--", *checkout)
        stats.update(restored=len(checkout), official_paths=len(owned))
    return dict(stats)


def runtime_configs():
    names = {
        "conftest.py",
        "pytest.ini",
        ".pytest.ini",
        "pytest.toml",
        ".pytest.toml",
        "sitecustomize.py",
        "usercustomize.py",
    }
    out = {}
    for folder, dirs, files in os.walk("."):
        if ".git" in dirs:
            dirs.remove(".git")
        for f in files:
            if f in names or f.endswith(".pth"):
                p = Path(folder) / f
                out[str(p)] = (
                    os.readlink(p)
                    if p.is_symlink()
                    else hashlib.sha256(p.read_bytes()).hexdigest()
                )
    return out


def parse(raw):
    # Retain the full verbose node before mapping to a publisher key. A summary can
    # repeat the same node with a reason. Do not register that suffix as a new test.
    observed = defaultdict(set)
    summaries = []
    for line in raw.splitlines():
        line = line.strip()
        m = None if SUMMARY.match(line) else VERBOSE.match(line)
        if m:
            observed[m[1].removeprefix("./")].add(m[2])
        else:
            m = SUMMARY.match(line)
            if m:
                summaries.append((m[2].removeprefix("./"), m[1]))
    for name, status in summaries:
        if name not in observed and " - " in name:
            hits = [v for v in observed if name.startswith(v + " - ")]
            if hits:
                name = max(hits, key=len)
            elif name.count("[") == name.count("]"):
                # Strip a failure annotation only outside the parameter brackets.
                suffix = name.rfind("]") + 1
                name = name[:suffix] + name[suffix:].split(" - ", 1)[0]
        observed[name].add(status)
    return observed


def aggregate(observed, suites, publisher):
    # Preserve exact full keys; short keys require every matching parameter to pass.
    groups = defaultdict(set)
    for name in observed:
        groups[name.split()[0]].add(name)
    evidence = defaultdict(list)
    stats = Counter()
    result = {}
    for k, suite in zip(("f2p", "p2p"), suites):
        passed = missing = 0
        for target in suite:
            key = target.removeprefix("./")
            names = (
                sorted(groups.get(key, ()))
                if key == key.split()[0]
                else ([key] if key in observed else [])
            )
            if not names:
                missing += 1
                continue
            values = [observed[name] for name in names]
            if any(len(v) != 1 for v in values):
                raise ValueError("contradictory node statuses")
            states = [next(iter(v)) for v in values]
            if key not in observed:
                stats["aliases"] += 1
                stats["members"] += len(names)
                evidence[k].append((digest(target), digest(json.dumps(names))))
            if len(names) > 1:
                stats["one_to_many"] += 1
                stats["mixed"] += int(len(set(states)) > 1)
            if key in publisher and publisher[key] not in states:
                raise ValueError("unattributed publisher result")
            passed += int(all(v in OK for v in states))
        result[k] = dict(
            total=len(suite),
            missing=missing,
            passed=passed,
            fail=len(suite) - passed - missing,
        )
    result["groups"] = dict(
        stats,
        membership={
            k: digest(json.dumps(sorted(v), indent=2, ensure_ascii=False) + "\n")
            for k, v in evidence.items()
        },
    )
    return result


def run(data, plan, diff, official):
    phase = "base"
    try:
        git("reset", "--hard", "HEAD")
        base = git("rev-parse", "HEAD").stdout.strip().decode()
        if data["kind"] != "swe_gym" or base != data["base_commit"]:
            return dict(error=phase)
        suites = [data[F][:], data[P][:]]
        for extra in data.get("fp", []):
            suites[0] += extra["tests"]
        files = sorted({testfile(n) for suite in suites for n in suite})
        if not files or not suites[0]:
            return dict(error="empty_targets")
        if not diff.strip():
            return dict(score=0, label="empty_patch")
        phase = "model"
        if not apply(diff):
            return dict(score=0, label="apply_failed")
        phase = "restore"
        guards = restore(plan, files, base, official.touches_pytest)
        phase = "test_patch"
        for patch in [data["test_patch"]] + [
            x["test_patch"] for x in data.get("fp", [])
        ]:
            if not apply(patch):
                return dict(error=phase)
            phase = "fp_patch"
        phase = "pytest"
        before = runtime_configs()
        activate = "if [ -e /opt/miniconda3/bin/activate ]; then source /opt/miniconda3/bin/activate testbed || exit 97; elif [ -f .venv/bin/activate ]; then source .venv/bin/activate; fi; "
        command = (
            activate + "python -m pytest --color=no -v -rA --tb=no " + shlex.join(files)
        )
        proc = subprocess.run(
            ["bash", "-c", command],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=1500,
        )
        if before != runtime_configs():
            return dict(error="runtime_config")
        phase = "official"
        raw = proc.stdout.decode(errors="replace")
        nodes = parse(raw)
        if not nodes:
            return dict(error="no_results")
        published = {
            k.removeprefix("./"): v for k, v in official.parse_pytest(raw).items()
        }
        result = aggregate(nodes, suites, published)
        result.update(
            observed=len(nodes), base_matches=True, runs=[proc.returncode], guard=guards
        )
        ok = official.verdict(result, diff)["resolved"]
        return dict(result, score=int(ok), label="pass" if ok else "tests_failed")
    except Exception as exc:
        return dict(error=phase, reason=type(exc).__name__)


if __name__ == "__main__":
    import official

    os.chdir("/testbed")
    fixture = json.loads((ROOT / "fixture.json").read_bytes())
    guard = json.loads((ROOT / "guard.json").read_bytes())
    row = run(fixture, guard, (ROOT / "model.patch").read_text(), official)
    out = Path("/logs/verifier")
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps({"model": dict(row, protocol=VERSION)}))
