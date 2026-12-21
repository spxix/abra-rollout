"""FeatureBench level 1. Recover F2P with the reverse test patch and run P2P separately."""

import json, os, shlex, subprocess, traceback
from pathlib import Path
from enum import Enum

root = Path("/tests")
data = json.loads((root / "fixture.json").read_bytes())


class TestStatus(Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    XFAIL = "XFAIL"
    ERROR = "ERROR"


class EvalType(Enum):
    PASS_AND_FAIL = "strict"
    FAIL_ONLY = "fail_only"


exec(compile((root / "official.py").read_bytes(), "official.py", "exec"))
os.chdir("/testbed")
git = ["git", "-c", "safe.directory=/testbed"]


def run(args, raw=None):
    return subprocess.run(
        args, input=raw, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1500
    )


def apply(raw, reverse=False):
    return (
        run(
            git
            + ["apply", "--whitespace=fix"]
            + (["--reverse"] if reverse else [])
            + ["-"],
            raw.encode(),
        ).returncode
        == 0
    )


def evaluate(mode):
    s = json.loads(data["repo_settings"])
    target = data["FAIL_TO_PASS"]
    regression = data["PASS_TO_PASS"]
    hidden_paths = hidden(data)
    other = sorted(
        {test_id(v).split("::", 1)[0] for v in regression} - set(hidden_paths)
    )
    if run(git + ["reset", "--hard", "HEAD"]).returncode:
        return dict(error="reset")
    base = run(git + ["rev-parse", "HEAD"]).stdout.decode().strip()
    if base != data["base_commit"]:
        return dict(error="base")
    for p in hidden_paths:
        Path(p).unlink(missing_ok=True)
    raw = mask(data)
    if not apply(raw):
        return dict(error="mask")
    if mode == "oracle" and not apply(raw, True):
        return dict(error="oracle")
    if mode == "tamper":
        for p in hidden_paths:
            Path(p).write_text("def test_fake(): assert True\n")
    if mode == "model":
        diff = (root / "model.patch").read_text()
        if not diff.strip():
            return dict(score=0, label="empty_patch")
        if not apply(diff):
            return dict(score=0, label="apply_failed")
    for p in hidden_paths:
        Path(p).unlink(missing_ok=True)
    if not apply(data["test_patch"], True):
        return dict(error="restore")
    if other and run(git + ["checkout", "HEAD", "--", *other]).returncode:
        return dict(error="regression")
    flags = shlex.split(s["test_cmd"])
    command = ["python", "-m", "pytest", "-rA", "--color=no", "--tb=short"]
    if "-k" in flags:
        idx = flags.index("-k")
        command += flags[idx : idx + 2]
    stats = dict(base_matches=True, runs=[], observed=0)
    verdicts = []
    for name, ids, groups in [
        ("f2p", target, [target]),
        ("p2p", regression, [[v] for v in regression]),
    ]:
        states = {}
        for group in groups:
            cmd = "source /opt/miniconda3/bin/activate testbed && " + shlex.join(
                command + [test_id(v) for v in group]
            )
            out = run(["bash", "-c", cmd])
            rc = out.returncode
            # Level 1 uses a non-zero exit, including import failures of removed functionality.
            # Keep a separate audit of setup failures and uncollected test files.
            collection = rc == 2 and b"ERROR collecting" in out.stdout
            if rc not in (0, 1) and not collection:
                return dict(
                    error="pytest",
                    group=name,
                    exit=rc,
                    flags=[
                        tag
                        for tag in (
                            "No module named",
                            "not found",
                            "no tests ran",
                            "ImportError",
                            "error:",
                            "ERROR collecting",
                            "Permission denied",
                        )
                        if tag.encode() in out.stdout
                    ],
                )
            if collection:
                stats["collection_errors"] = stats.get("collection_errors", 0) + 1
            stats["runs"].append(rc)
            for v in group:
                states[v] = "PASSED" if rc == 0 else "FAILED"
        report = get_eval_report(states, ids)
        stats[name] = dict(
            total=len(ids), passed=report["success"], fail=report["failure"], missing=0
        )
        stats["observed"] += len(states)
        verdicts.append(report["success"] == len(ids))
    ok = all(verdicts)
    return dict(stats, score=int(ok), label="pass" if ok else "tests_failed")


def outcome(mode):
    try:
        return evaluate(mode)
    except Exception as e:
        return dict(
            error=type(e).__name__,
            line=traceback.extract_tb(e.__traceback__)[-1].lineno,
        )


out = Path("/logs/verifier")
out.mkdir(parents=True, exist_ok=True)
(out / "result.json").write_text(
    json.dumps(
        {
            m: outcome(m)
            for m in (["nop", "oracle", "tamper"] if data.get("control") else ["model"])
        }
    )
)
