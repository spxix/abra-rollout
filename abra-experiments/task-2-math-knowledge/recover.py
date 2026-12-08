"""Recover ready answers into private storage through the pinned archive host."""
import argparse
import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

from run import HERE, OUT, PRIVATE, original, read, save


def fetch(rows, reader=None):
    if reader is None:
        reader = (HERE / "archive.py").read_text()
    with tempfile.TemporaryDirectory() as tmp:
        known = Path(tmp) / "known_hosts"
        known.write_text(f"{original.HOST} {original.HOST_KEY}\n")
        ask = Path(tmp) / "askpass"
        ask.write_text("#!/usr/bin/env python3\nimport os\nfrom pathlib import Path\n"
                       "print(Path(os.environ['ABRA_SSH_KEY_FILE']).read_text().strip())\n")
        ask.chmod(0o700)
        ssh_key_file = os.environ.get(
            "ABRA_ANALYSIS_SSH_KEY_FILE",
            str(HERE.parents[1] / ".private/analysis-ssh.key"),
        )
        env = dict(os.environ, SSH_ASKPASS=str(ask), SSH_ASKPASS_REQUIRE="force", DISPLAY=":0",
                   ABRA_SSH_KEY_FILE=ssh_key_file)
        cmd = ["ssh", "-F", "/dev/null", "-T", "-o", f"UserKnownHostsFile={known}", "-o", "StrictHostKeyChecking=yes",
               "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "PreferredAuthentications=password",
               "-o", "NumberOfPasswordPrompts=1", "-o", "ConnectTimeout=12", "wndai@" + original.HOST,
               "python3 -c " + shlex.quote(reader)]
        answers = []
        for i in range(0, len(rows), 12):
            resp = subprocess.run(cmd, env=env, input=json.dumps(rows[i:i+12]), text=True, capture_output=True, timeout=240)
            if resp.returncode:
                raise RuntimeError(resp.stderr[:700])
            answers.extend(json.loads(resp.stdout))
    assert [r["id"] for r in answers] == [r["id"] for r in rows]
    return answers


def recover(name):
    rows = read(OUT / f"{name}.platform.json")
    answers = fetch(rows)
    save(PRIVATE / f"{name}.answers.json", answers)
    print(name, "ready", sum(r["ready_seq"] is not None for r in answers), "/", len(rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch")
    recover(p.parse_args().batch)
