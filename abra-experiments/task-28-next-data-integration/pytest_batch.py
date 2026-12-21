"""Offline calibration only. Fork each pristine, unprivileged pytest invocation before loading submissions."""

import gzip
import json
import multiprocessing as mp
import os
from pathlib import Path
import signal
import sys
import tempfile
import zipfile

import verifier

LIBS = Path("/tmp/offline-libs")


def run_once(item, code):
    # The shared parent imports the frozen pytest wheel, never solution or test modules.
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        d = Path(tmp)
        (d / "solution.py").write_text(code)
        (d / "test_submission.py").write_text(item["test"])
        for file in d.iterdir():
            file.chmod(0o444)
        d.chmod(0o755)
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(r)
                os.chdir(d)
                os.dup2(w, 1)
                os.close(w)
                os.dup2(os.open("/dev/null", os.O_RDWR), 2)
                os.dup2(2, 0)
                verifier.limits()
                signal.alarm(22)
                sys.dont_write_bytecode = True
                sys.path[0] = str(d)
                sys.argv = [str(d / "check.py"), "kodcode"]
                exec(verifier.WORKER, {"__name__": "__main__"})
                sys.stdout.flush()
            except BaseException:
                os._exit(1)
            os._exit(0)
        os.close(w)
        _, rc = os.waitpid(pid, 0)
        out = os.read(r, 151)
        os.close(r)
        if rc != 0 or len(out) > 150:
            return [0, 1]
        try:
            result = json.loads(out)
        except (ValueError, TypeError):
            return [0, 1]
        if not (
            isinstance(result, list)
            and len(result) == 2
            and all(type(v) is int and v >= 0 for v in result)
        ):
            return [0, 1]
        return result


def run_item(item):
    return [run_once(item, code) for code in item["programs"]]


def main():
    src = Path("/tests")
    os.umask(0o022)
    LIBS.mkdir(mode=0o755)
    for path in src.glob("*.whl"):
        with zipfile.ZipFile(path) as whl:
            whl.extractall(LIBS)
    env = dict(
        PATH=os.environ["PATH"],
        PYTHONPATH=str(LIBS),
        HOME="/tmp",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    os.environ.clear()
    os.environ.update(env)
    sys.dont_write_bytecode = True
    sys.path.insert(1, str(LIBS))
    import pytest

    assert str(pytest.__file__).startswith(str(LIBS) + "/")
    rows = json.loads(gzip.decompress((src / "input.gz").read_bytes()))
    with mp.get_context("fork").Pool(processes=3) as workers:
        result = workers.map(run_item, rows, chunksize=1)
    out = Path("/logs/verifier/result.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result))


if __name__ == "__main__":
    main()
