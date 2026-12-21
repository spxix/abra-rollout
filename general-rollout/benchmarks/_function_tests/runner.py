"""Unprivileged, per-submission subprocess in an offline verification guest."""

import contextlib
import gzip
import json
import os
import pathlib
import re
import resource
import signal
import subprocess
import sys
import tempfile
import zipfile

from pathlib import Path

WORKER = """
import unittest,io,json,sys,contextlib,os,importlib
with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
    if sys.argv[1]=="bigcode":
        m=importlib.import_module("test_submission")
        suite=unittest.defaultTestLoader.loadTestsFromModule(m)
        outcome=unittest.TextTestRunner(stream=io.StringIO()).run(suite)
        count=outcome.testsRun
        failed=len(outcome.failures)+len(outcome.errors)+len(outcome.skipped)+len(outcome.expectedFailures)+len(outcome.unexpectedSuccesses)
    else:
        import pytest
        class Audit:
            count=failed=0
            def pytest_runtest_logreport(self,report):
                if report.when=="call":self.count+=1
                if not report.passed:self.failed+=1
        audit=Audit()
        code=pytest.main(["-q","--noconftest","--disable-warnings","--tb=no","test_submission.py"],plugins=[audit])
        count=audit.count
        failed=audit.failed
        if code!=0 and failed==0:failed=1
print(json.dumps([count,failed]))
"""


def limits():
    os.setsid()
    resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)


def check(item, code, libs):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        d = Path(tmp)
        if item["kind"] == "bigcode":
            test = code + "\n\n" + item["test"]
        else:
            (d / "solution.py").write_text(code)
            test = item["test"]
        (d / "test_submission.py").write_text(test)
        (d / "check.py").write_text(WORKER)
        for f in d.iterdir():
            f.chmod(0o444)
        d.chmod(0o755)
        env = dict(
            PATH=os.environ["PATH"],
            PYTHONPATH=str(libs),
            HOME="/tmp",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        p = subprocess.Popen(
            [sys.executable, "-B", "check.py", item["kind"]],
            cwd=d,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            preexec_fn=limits,
        )
        try:
            stdout, _ = p.communicate(timeout=22)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            return [0, 1]
        if p.returncode != 0 or len(stdout) > 150:
            return [0, 1]
        try:
            result = json.loads(stdout)
            if (
                isinstance(result, list)
                and len(result) == 2
                and all(type(v) is int and v >= 0 for v in result)
            ):
                return result
        except (ValueError, TypeError):
            pass
        return [0, 1]


def run():
    src = Path("/tests")
    data = json.loads(gzip.decompress((src / "input.gz").read_bytes()))
    libs = Path("/tmp/offline-libs")
    libs.mkdir(mode=0o755)
    os.umask(0o022)
    libs.chmod(0o755)
    for path in src.glob("*.whl"):
        with zipfile.ZipFile(path) as archive:
            archive.extractall(libs)
    results = []
    for item in data:
        results.append([check(item, code, libs) for code in item["programs"]])
    out = Path("/logs/verifier/result.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results))


if __name__ == "__main__":
    run()
