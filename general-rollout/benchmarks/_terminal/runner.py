"""Offline transport for the publisher's pytest test_outputs.py and its CTRF report."""

import base64, gzip, json, os, subprocess, tempfile, sys, traceback
from pathlib import Path
from bridge import install, initialize, run

ROOT = Path("/tests")
OUT = Path("/logs/verifier")
OUT.mkdir(parents=True, exist_ok=True)


def evaluate():
    obj = json.loads(gzip.decompress((ROOT / "bundle.gz").read_bytes()))
    result = {}
    if "initial" in obj:
        initialize(obj["initial"])
        result["setup"] = run(obj.get("control", "true"), obj["initial"]["cwd"], 360)[
            "status"
        ]
    install(obj["tests"], ROOT)
    # Git and similar tools expect the verifier to see the same owner as the solver.
    ROOT.chmod(0o755)
    for name in obj["tests"]:
        test = ROOT / name
        test.chmod(0o644)
        for folder in test.parents:
            if folder == ROOT:
                break
            folder.chmod(0o755)
    scratch = Path(tempfile.mkdtemp())
    os.chown(scratch, 65534, 65534)
    report = scratch / "ctrf.json"
    cmd = [
        "/usr/bin/python3",
        "-m",
        "pytest",
        "--ctrf",
        str(report),
        "/tests/test_outputs.py",
        "-rA",
    ]
    if obj.get("prelude"):
        cmd = ["/bin/bash", "-c", obj["prelude"] + '\nexec "$@"\n', "verify", *cmd]
    proc = subprocess.run(
        cmd,
        cwd=obj["cwd"],
        user=65534,
        group=65534,
        extra_groups=[],
        env=dict(
            PATH="/usr/local/bin:/usr/bin:/bin",
            HOME=str(scratch),
            LANG="C.UTF-8",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            PYTHONDONTWRITEBYTECODE="1",
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=obj["timeout"],
    )
    log = proc.stdout
    result["exit"] = proc.returncode
    if proc.returncode not in (0, 1):
        result["errors"] = [
            tag
            for tag in (
                "Permission denied",
                "not found",
                "unrecognized arguments",
                "No such file",
                "missing",
                "usage:",
                "not a directory",
                "FileNotFoundError",
                "not supported",
                "PermissionError",
                "unable",
                "directory",
                "collected 0",
            )
            if tag.encode() in log
        ]
    if b"dubious ownership" in log:
        result["git_owner_error"] = True
    result["deps"] = proc.returncode not in (0, 1) and any(
        x in log
        for x in [
            b"ModuleNotFoundError:",
            b"ImportError while importing test module",
            b"command not found",
        ]
    )
    if not report.exists():
        return dict(result, issue="no_report")
    content = json.loads(report.read_bytes())["results"]
    summary = content["summary"]
    counts = {
        k: summary.get(k, 0)
        for k in ("tests", "passed", "failed", "skipped", "pending", "other")
    }
    result.update(counts)
    if (
        proc.returncode not in (0, 1)
        or not counts["tests"]
        or counts["tests"] != len(content["tests"])
    ):
        return dict(result, issue="collection")
    # Both publisher wrappers write 1 exactly on pytest exit 0.
    return dict(
        result,
        score=int(proc.returncode == 0),
        label="pass" if proc.returncode == 0 else "tests_failed",
    )


try:
    r = evaluate()
except Exception as ex:
    r = dict(
        issue=type(ex).__name__, line=traceback.extract_tb(ex.__traceback__)[-1].lineno
    )
(OUT / "result.json").write_text(json.dumps(r))
