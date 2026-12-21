"""The task runs as an unprivileged user. Only the released working files are mounted."""

import base64, gzip, json, os, signal, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path("/app")


def install(files, root):
    root.mkdir(parents=True, exist_ok=True)
    for name, raw in files.items():
        path = root / name
        if not path.is_relative_to(root) or path.resolve() != path or path == root:
            raise ValueError("unsafe path")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(raw, validate=True))


def initialize(desc):
    if any(WORK.iterdir()):
        raise ValueError("nonempty initial directory")
    install(desc["seeds"], Path(desc["base"]))
    if desc["mkdir_output"]:
        Path("/output").mkdir(exist_ok=True)
    for root in [WORK, Path("/output")]:
        if root.is_dir():
            for p in [root, *root.rglob("*")]:
                os.chown(p, 65534, 65534)
    Path("/tmp/home").mkdir(exist_ok=True)
    os.chown("/tmp/home", 65534, 65534)


def run(command, cwd, timeout=180):
    env = dict(
        PATH="/usr/local/bin:/usr/bin:/bin",
        LANG="C.UTF-8",
        HOME="/tmp/home",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        PYTHONDONTWRITEBYTECODE="1",
        GIT_AUTHOR_NAME="Agent",
        GIT_AUTHOR_EMAIL="agent@localhost",
        GIT_COMMITTER_NAME="Agent",
        GIT_COMMITTER_EMAIL="agent@localhost",
    )
    with tempfile.TemporaryFile() as stream:
        p = subprocess.Popen(
            ["/bin/bash", "--noprofile", "--norc", "-c", command],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            user=65534,
            group=65534,
            extra_groups=[],
            start_new_session=True,
            env=env,
        )
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            rc = 124
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
        stream.seek(0)
        raw = stream.read(32769)
        return dict(
            status=rc,
            output=raw[:32768].decode(errors="replace"),
            truncated=len(raw) > 32768,
        )


if __name__ == "__main__":
    if sys.argv[1] == "init":
        os.umask(0o022)
        obj = json.loads(gzip.decompress((HERE / "initial.gz").read_bytes()))
        initialize(obj)
        (HERE / "cwd").write_text(obj["cwd"])
        (HERE / "actions.json").write_text("[]")
    elif sys.argv[1] == "shell":
        record = run(json.load(sys.stdin)["command"], (HERE / "cwd").read_text())
        path = HERE / "actions.json"
        path.write_text(json.dumps(json.loads(path.read_text()) + [record["status"]]))
        print(json.dumps(record))
    else:
        raise ValueError("unknown tool")
