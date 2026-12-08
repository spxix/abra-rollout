import os, hashlib, re, threading
import subprocess
import tempfile
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[2] / ".private"
HOST = "106.14.5.245"
HOST_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIH8NbdhBWbR/RhEo+CdK6mthqe7c9vbp6a6qr4SxOZU5"
)


_settings = {}
_lock = threading.Lock()


def configure(config):
    global _settings
    _settings = dict(config.get("analysis", {}))


def sessions(config):
    root = config.get("analysis", {}).get("mount", "/mnt/agenticfs/eval-pre")
    parts = [config["tenant"], config["owner"]]
    if (
        not Path(root).is_absolute()
        or ".." in Path(root).parts
        or not all(re.fullmatch(r"[a-zA-Z0-9_-]+", v) for v in parts)
    ):
        raise ValueError("analysis identity")
    return str(Path(root, *parts, "sessions"))


def ssh(command, payload=b"", timeout=2400):
    host = _settings.get("host", HOST)
    key = _settings.get("host_key", HOST_KEY)
    user = _settings.get("user", "wndai")
    password = _settings.get("password_file", "analysis-ssh.key")
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host)
        or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", user)
        or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", password)
        or "\n" in key
    ):
        raise ValueError("analysis configuration")
    control = Path("/tmp") / ("abra-ssh-" + str(os.getuid()))
    control.mkdir(mode=0o700, exist_ok=True)
    if (
        control.resolve() != control
        or control.stat().st_uid != os.getuid()
        or control.stat().st_mode & 0o077
    ):
        raise ValueError("unsafe SSH socket directory")
    socket = (
        control
        / hashlib.sha256(repr((host, key, user, password)).encode()).hexdigest()[:32]
    )
    with tempfile.TemporaryDirectory() as tmp:
        known = Path(tmp) / "known_hosts"
        known.write_text(f"{host} {key}\n")
        helper = Path(tmp) / "askpass"
        helper.write_text('#!/bin/sh\nexec cat "$ABRA_SSH_KEY_FILE"\n')
        helper.chmod(0o700)
        env = {
            **os.environ,
            "SSH_ASKPASS": str(helper),
            "SSH_ASKPASS_REQUIRE": "force",
            "DISPLAY": ":0",
            "ABRA_SSH_KEY_FILE": str(PRIVATE / password),
        }
        p = subprocess.run(
            [
                "ssh",
                "-T",
                "-o",
                "ControlMaster=auto",
                "-o",
                "ControlPersist=120",
                "-o",
                f"ControlPath={socket}",
                "-o",
                "GlobalKnownHostsFile=/dev/null",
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
                f"{user}@{host}",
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
