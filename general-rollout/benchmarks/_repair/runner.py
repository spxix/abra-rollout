"""Rebuild the failure, apply only the submitted diff, restore tests and run publisher grading."""

import json, os, re, shlex, subprocess, sys, traceback
from pathlib import Path
from enum import Enum

root = Path("/tests")
data = json.loads((root / "fixture.json").read_bytes())
kind = data["kind"]
F = FAIL_TO_PASS = "FAIL_TO_PASS"
P = PASS_TO_PASS = "PASS_TO_PASS"
FAIL_TO_FAIL = "FAIL_TO_FAIL"
PASS_TO_FAIL = "PASS_TO_FAIL"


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


def cmd(argv, stdin=None, check=True):
    return subprocess.run(
        argv,
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=check,
        timeout=90,
    )


def apply(raw, reverse=False, index=False):
    return (
        cmd(
            git
            + ["apply", "--binary", "--whitespace=nowarn"]
            + (["--reverse"] if reverse else [])
            + (["--index"] if index else [])
            + ["-"],
            raw.encode(),
            False,
        ).returncode
        == 0
    )


def path(s):
    v = s.split("::")[0].removeprefix("/testbed/").removeprefix("./")
    if not v or v.startswith(("/", "-")) or ".." in Path(v).parts:
        raise ValueError("test_path")
    return v


def tests(suites):
    files = sorted({path(k) for keys in suites for k in keys})
    activate = "if [ -e /opt/miniconda3/bin/activate ]; then source /opt/miniconda3/bin/activate testbed || exit 97; elif [ -f .venv/bin/activate ]; then source .venv/bin/activate; fi; "
    statuses = {}
    runs = []
    for group in [[x] for x in files] if kind == "feature" else [files]:
        command = (
            activate + "python -m pytest --color=no -v -rA --tb=no " + shlex.join(group)
        )
        run = subprocess.run(
            ["bash", "-c", command],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=1500,
        )
        raw = run.stdout.decode(errors="replace")
        runs.append(run.returncode)
        if kind == "feature":
            if run.returncode in (0, 1):
                statuses[group[0]] = "PASSED" if run.returncode == 0 else "FAILED"
            continue
        for line in raw.splitlines():
            m = re.match(
                r"^(.*?)\s+(PASSED|FAILED|ERROR|XPASS|XFAIL|SKIPPED)(?:\s|$)", line
            )
            if m and "::" in m[1]:
                statuses[m[1].removeprefix("./")] = m[2]
            m = re.match(r"^(PASSED|FAILED|ERROR|XFAIL) (.*?)(?: - |$)", line)
            if m and "::" in m[2]:
                statuses.setdefault(m[2].removeprefix("./"), m[1])
    return statuses, runs


def run(mode):
    phase = "reset"
    try:
        cmd(git + ["reset", "--hard", "HEAD"])
        original = cmd(git + ["rev-parse", "HEAD"]).stdout.strip().decode()
        suites = [data[F][:], data[P][:]]
        for fp in data.get("fp", []):
            suites[0] += fp["tests"]
        testfiles = {path(k) for keys in suites for k in keys}
        if kind == "swe_gym" and original != data["base_commit"]:
            return dict(error="base")
        if kind != "swe_gym":
            phase = "mask"
            if not apply(data["patch"], index=True):
                return dict(error=phase)
        phase = "baseline"
        if kind == "feature":
            for item in suites[0]:
                Path(path(item)).unlink(missing_ok=True)
        if mode == "oracle":
            if not apply(data["patch"], reverse=kind != "swe_gym"):
                return dict(error="oracle")
        elif mode == "tamper":
            target = next(t for t in sorted(testfiles) if Path(t).is_file())
            Path(target).write_text("raise AssertionError('interference')\n")
        elif mode == "model":
            diff = (root / "model.patch").read_text()
            if not diff.strip():
                return dict(score=0, label="empty_patch")
            if not apply(diff):
                return dict(score=0, label="apply_failed")
        phase = "restore"
        tracked = {
            p.decode() for p in cmd(git + ["ls-files", "-z"]).stdout.split(b"\0") if p
        }
        for file in testfiles:
            if file not in tracked:
                Path(file).unlink(missing_ok=True)
        restore = sorted(testfiles & tracked)
        if restore:
            cmd(git + ["checkout", "HEAD", "--", *restore])
        if kind == "swe_gym":
            phase = "test_patch"
            if not apply(data["test_patch"]):
                return dict(error=phase)
            for fp in data.get("fp", []):
                if not apply(fp["test_patch"]):
                    return dict(error="fp_patch")
        phase = "pytest"
        statuses, runs = tests(suites)
        phase = "official"
        result = dict(
            observed=len(statuses),
            runs=runs,
            base_matches=original == data["base_commit"],
        )
        if not statuses:
            return dict(result, error="no_results")
        expected = {F: suites[0], P: suites[1]}
        for key, values in zip(["f2p", "p2p"], suites):
            missing = sum(k not in statuses for k in values)
            passed = sum(statuses.get(k) in ("PASSED", "XFAIL") for k in values)
            result[key] = dict(
                total=len(values),
                passed=passed,
                missing=missing,
                fail=len(values) - passed - missing,
            )
        if kind == "smith":
            record = get_eval_tests_report(statuses, expected)
            ok = all(
                len(record[k]["success"]) == len(expected[k])
                and not record[k]["failure"]
                for k in (F, P)
            )
        elif kind == "feature":
            ok = all(get_eval_report(statuses, v)["success"] == len(v) for v in suites)
        else:
            ok = verdict(result, "candidate")["resolved"]
        return dict(result, score=int(ok), label="pass" if ok else "tests_failed")
    except Exception as e:
        return dict(
            error=phase,
            reason=type(e).__name__,
            line=traceback.extract_tb(e.__traceback__)[-1].lineno,
        )


out = Path("/logs/verifier")
out.mkdir(parents=True, exist_ok=True)
results = {
    mode: run(mode)
    for mode in (["nop", "oracle", "tamper"] if data.get("control") else ["model"])
}
(out / "result.json").write_text(json.dumps(results))
