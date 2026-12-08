import os
import subprocess
import tempfile
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[1] / ".private"
HOST = "106.14.5.245"
HOST_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIH8NbdhBWbR/RhEo+CdK6mthqe7c9vbp6a6qr4SxOZU5"
)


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
