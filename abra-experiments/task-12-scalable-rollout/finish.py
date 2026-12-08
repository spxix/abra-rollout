"""Check full coverage and source evidence before retirement. Re-run safely after a pause."""

import json, os, subprocess, sys, traceback
from pathlib import Path
from execute import D, G, T
from core.files import freeze, read
from verify_export import verify, check


def cli(root, action, *args):
    p = subprocess.run(
        [sys.executable, "-B", str(G / "rollout"), action, str(root), *args],
        capture_output=True,
    )
    check(p.returncode == 0, action)
    return json.loads(p.stdout)


def finish(root):
    args = (
        ["--baseline", str(T / "comparison/report-samples.json")]
        if root.name == "task12-formal"
        else []
    )
    report = cli(root, "report", *args)
    n = sum(x["planned"] for x in report["groups"].values())
    check(
        report["scored_all"] and not report["holds"] and not report["quarantined"],
        "coverage",
    )
    receipt = cli(root, "export")
    check(receipt["exported"] == receipt["planned"] == n, "count")
    freeze(root / "checks" / "export.json", receipt)
    for source in (False, True):
        verify(root, receipt["file"], source)
    if not report["retired"]:
        cli(root, "retire")
    report = cli(root, "report", *args)
    check(report["retired"], "retire")
    print(root.name, n, "verified and retired")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        finish(Path(sys.argv[1]).resolve())
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-6:]
            ],
        )
        sys.exit(1)
