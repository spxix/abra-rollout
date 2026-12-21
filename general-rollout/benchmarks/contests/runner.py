"""Run the publisher checker separately from each resource-limited submission."""

import gzip, json, os, resource, signal, subprocess, tempfile
from pathlib import Path

tests = Path("/tests")
out = Path("/logs/verifier")
out.mkdir(parents=True, exist_ok=True)
for private in (tests, out.parent, out):
    private.chmod(0o700)
source = json.loads(gzip.decompress((tests / "input.gz").read_bytes()))
fail = subprocess.DEVNULL
common = ["g++", "-std=gnu++17", "-O2", "-pipe"]
root = Path(tempfile.mkdtemp())
(root / "checker.cpp").write_text(source["checker"])
compiled = subprocess.run(
    [*common, "-I/tests", "checker.cpp", "-o", "check"],
    cwd=root,
    timeout=120,
    stdout=fail,
    stderr=fail,
)


def run(cmd, cwd, secs, mib, stdin=fail, stdout=fail):
    def limit():
        resource.setrlimit(resource.RLIMIT_AS, (mib << 20,) * 2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20,) * 2)
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (int(secs) + 1,) * 2)
        resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))

    p = subprocess.Popen(
        cmd,
        cwd=cwd,
        user=65534,
        group=65534,
        extra_groups=[],
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(cwd)},
        stdin=stdin,
        stdout=stdout,
        stderr=fail,
        start_new_session=True,
        preexec_fn=limit,
    )
    try:
        return p.wait(timeout=secs)
    except subprocess.TimeoutExpired:
        return "timeout"
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()


def judge(code):
    passed = 0

    def result(label):
        return dict(
            label=label,
            score=int(label == "pass"),
            passed=passed,
            total=len(source["test_cases"]),
        )

    if compiled.returncode:
        return result("checker_compile")
    if not code.strip():
        return result("empty")
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        (cwd / "solution.cpp").write_text(code)
        (cwd / "solution.cpp").chmod(0o444)
        os.chown(cwd, 65534, 65534)
        if run([*common, "solution.cpp", "-o", "solution"], cwd, 90, 2048):
            return result("compile")
        for case in source["test_cases"]:
            (root / "input").write_text(case["input"])
            (root / "expected").write_text(case["output"])
            with (root / "input").open("rb") as f, (root / "actual").open("wb") as g:
                rc = run(
                    ["./solution"],
                    cwd,
                    source["time_limit"] / 1000,
                    source["memory_limit"],
                    f,
                    g,
                )
            if rc:
                return result("timeout" if rc == "timeout" else "runtime")
            c = subprocess.run(
                ["./check", "input", "actual", "expected"],
                cwd=root,
                timeout=30,
                stdout=fail,
                stderr=fail,
            )
            if c.returncode in (1, 2, 8):
                return result("wrong")
            if c.returncode:
                return result("checker_error")
            passed += 1
        return result("pass")


(out / "result.json").write_text(
    json.dumps([judge(code) for code in source["programs"]])
)
