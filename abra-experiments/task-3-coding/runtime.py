"""Shared locking, private transport and atomic public evidence for task-3."""

from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PRIVATE = ROOT / ".private"
DATA = Path("/root/.cache/abra-coding-eval/swe-bench-pro-v2")
RELEASE = "66f92766bba642462d4bbe5479e83f91f9211862"
DOMAIN = "cn-shanghai.e2b.fc.aliyuncs.com"
API = "https://api." + DOMAIN
PROTECTED = {"o38uplumsgfnfxn7i33g", "tl5tej2fd6hhdz0xiwsb"}
HOST = "106.14.5.245"
HOST_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIH8NbdhBWbR/RhEo+CdK6mthqe7c9vbp6a6qr4SxOZU5"
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def secret(name):
    p = PRIVATE / name
    if PRIVATE.stat().st_mode & 0o077 or p.stat().st_mode & 0o077 or p.is_symlink():
        raise RuntimeError("Private credential permissions invalid")
    return p.read_text().strip()


def aliyun_keys():
    rows = list(csv.reader(secret("Aliyun-AccessKey.csv").splitlines()))
    if len(rows) != 2 or len(rows[1]) != 2:
        raise RuntimeError("Unexpected Aliyun credential format")
    return rows[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def safe_save(path, obj):
    data = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
    for key in [
        secret(n) for n in ("direct-e2b.key", "suwen.key", "analysis-ssh.key")
    ] + aliyun_keys():
        if key and key.encode() in data:
            raise RuntimeError("Public evidence contains a credential")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        if not path.resolve().is_relative_to(PRIVATE.resolve()):
            os.fchmod(f.fileno(), 0o644)
        os.fsync(f.fileno())
    os.replace(f.name, path)


@contextmanager
def lock():
    with (HERE / "run.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def abra_json(*args):
    cfg = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    if (
        read(cfg / "spx-lab-orchestrator/session.json")["baseUrl"].rstrip("/")
        != "https://eval-pre.simplexfoundry.com"
    ):
        raise RuntimeError("CLI target mismatch")
    p = subprocess.run(["abra", *args], capture_output=True, timeout=120)
    if p.returncode:
        raise RuntimeError(f"Abra {args[0]} failed (exit {p.returncode})")
    return json.loads(p.stdout)


def active_runs():
    rows = abra_json("list", "--all")
    terminal = {
        "COMPLETED",
        "FAILED",
        "CANCELED",
        "CANCELLED",
        "TERMINATED",
        "TIMED_OUT",
    }
    return [row["runId"] for row in rows if row["status"] not in terminal]


def ssh(command, payload=b"", timeout=2400):
    with tempfile.TemporaryDirectory() as tmp:
        known = Path(tmp) / "known_hosts"
        known.write_text(f"{HOST} {HOST_KEY}\n")
        helper = Path(tmp) / "askpass"
        helper.write_text('#!/bin/sh\nexec cat "$ABRA_SSH_KEY_FILE"\n')
        helper.chmod(0o700)
        env = {
            **os.environ,
            "SSH_ASKPASS": str(helper),
            "SSH_ASKPASS_REQUIRE": "force",
            "DISPLAY": ":0",
            "ABRA_SSH_KEY_FILE": str(PRIVATE / "analysis-ssh.key"),
        }
        p = subprocess.run(
            [
                "ssh",
                "-T",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                f"UserKnownHostsFile={known}",
                "-o",
                "ConnectTimeout=15",
                "-o",
                "ServerAliveInterval=30",
                "-o",
                "ServerAliveCountMax=3",
                "-o",
                "NumberOfPasswordPrompts=1",
                f"wndai@{HOST}",
                command,
            ],
            input=payload,
            capture_output=True,
            env=env,
            timeout=timeout,
        )
    if p.returncode:
        raise RuntimeError(f"Analysis host command failed (exit {p.returncode})")
    return p.stdout


def checked_inputs(instance):
    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=DATA, text=True
        ).strip()
        != RELEASE
    ):
        raise RuntimeError("Benchmark release changed")
    manifest = subprocess.check_output(
        ["git", "show", f"{RELEASE}:v2/SHA256SUMS"], cwd=DATA, text=True
    )
    prefix = "tasks/" + instance + "/"
    entries = [
        line.split(None, 1)
        for line in manifest.splitlines()
        if line.split(None, 1)[-1].startswith(prefix)
    ]
    if len(entries) != 10:
        raise RuntimeError("Incomplete task manifest")
    for expected, name in entries:
        path = DATA / "v2" / name
        if (
            path.is_symlink()
            or not path.is_file()
            or sha(path.read_bytes()) != expected
        ):
            raise RuntimeError("Task file missing or changed: " + name)
    return DATA / "v2/tasks" / instance
