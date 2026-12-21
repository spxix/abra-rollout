"""Run one unprivileged Bash command at a time in a case-specific offline guest."""

import base64, json, os, signal, subprocess, sys, resource, tempfile
from pathlib import Path

WORK = Path("/workspace")
OUT = Path("/output")
TARGET = OUT / "command_capture.txt"
GUEST = Path(__file__).resolve().parent


def initialize(seeds):
    if WORK.exists() and any(WORK.iterdir()):
        raise RuntimeError("dirty workspace")
    WORK.mkdir(exist_ok=True)
    WORK.chmod(0o755)
    OUT.mkdir(exist_ok=True)
    if any(OUT.iterdir()):
        raise RuntimeError("dirty output")
    os.chown(OUT, 65534, 65534)
    OUT.chmod(0o750)
    for name, data in seeds.items():
        path = WORK / name
        if path.resolve() != path or not path.is_relative_to(WORK):
            raise ValueError("unsafe seed path")
        path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data, validate=True))
        path.chmod(0o444)


def execute(command):
    env = dict(HOME="/output", PATH="/usr/bin:/bin", LANG="C.UTF-8")

    def restrict():
        resource.setrlimit(resource.RLIMIT_FSIZE, (1048576, 1048576))
        resource.setrlimit(resource.RLIMIT_CPU, (20, 20))

    stream = tempfile.TemporaryFile()
    p = subprocess.Popen(
        ["/bin/bash", "--noprofile", "--norc", "-c", command],
        cwd=WORK,
        stdin=subprocess.DEVNULL,
        stdout=stream,
        preexec_fn=restrict,
        stderr=subprocess.STDOUT,
        user=65534,
        group=65534,
        extra_groups=[],
        env=env,
        start_new_session=True,
    )
    try:
        p.wait(timeout=30)
        stream.seek(0)
        raw = stream.read(16385)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        return dict(status=124, output="Command timed out")
    return dict(
        status=p.returncode,
        output=raw[:16384].decode(errors="replace"),
        truncated=len(raw) > 16384,
    )


def collect():
    if (
        TARGET.is_symlink()
        or not TARGET.is_file()
        or TARGET.stat().st_nlink != 1
        or TARGET.stat().st_size > 65536
    ):
        return b""
    return TARGET.read_bytes()


if __name__ == "__main__":
    if sys.argv[1] == "init":
        os.umask(0o022)
        initialize(json.loads((GUEST / "seeds.json").read_bytes()))
        (GUEST / "capture.json").write_text('{"data":""}')
    elif sys.argv[1] == "shell":
        result = execute(json.load(sys.stdin)["command"])
        (GUEST / "capture.json").write_text(
            json.dumps(dict(data=base64.b64encode(collect()).decode()))
        )
        print(json.dumps(result))
    else:
        raise ValueError("unknown tool")
