import json, subprocess
from pathlib import Path
from core.files import encoded


def cloud(op, root, **args):
    proc = subprocess.run(
        [
            Path.home() / ".cache/abra-coding-eval/venv/bin/python",
            "-B",
            "-m",
            "backends.fc",
        ],
        cwd=Path(__file__).resolve().parents[1],
        input=encoded([op, str(root), args]),
        capture_output=True,
        timeout=3600,
    )
    if proc.returncode:
        raise RuntimeError("cloud operation failed")
    return json.loads(proc.stdout)
