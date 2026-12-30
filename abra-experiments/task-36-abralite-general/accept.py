"""Task 36. Synthetic eval-pre acceptance only. Reconnect through immutable receipts."""

import fcntl, os, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LITE = ROOT.parent / "AbraLite"
sys.path.insert(0, str(ROOT / "general-rollout"))
from backends import abra, platform
from core import build, grade
from core.dispatch import TERMINAL
from core.files import freeze, read
from backends.abra import require


def preflight(c, n):
    clear = abra.preflight(c)
    require(not grade.quota(c).paused())
    # Refresh the head of the account inventory after the full scan.
    seen = set()
    for r in platform.get("runs")["runs"]:
        if r["status"] in TERMINAL:
            continue
        state = platform.get(platform.run_path(r["runId"]))
        if state["status"] in TERMINAL:
            continue
        cases = state["progress"]["cases"]
        require(cases)
        seen.update((r["runId"], i) for i in range(len(cases)))
    require(len(seen) + n <= c["slots"])
    print(
        "active",
        len(seen),
        "requested",
        n,
        "cleared",
        sum(map(len, clear.values())),
        flush=True,
    )
    return clear


def main(action, commit):
    os.umask(0o077)
    out = HERE / commit[:10]
    out.mkdir(exist_ok=True)
    lock = (out / ".lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    build.version(LITE, "origin/wndai/general", commit, "abralite")
    service = "ds_flash_1214_gateway_rollout"
    c = dict(
        read(ROOT / "general-rollout/configs/config.json"),
        service=service,
        model="deepseek-v4.1-flash-1214",
        quota=service,
        harness="abralite",
        commit=commit,
        image=None,
        lite_defaults=build.lite_defaults(LITE),
        revision="f328217135248226",
    )
    if action == "build":
        preflight(c, 1)
        freeze(out / "default/config.json", c)
        build.default(out, c)
        return
    raise ValueError(action)


if __name__ == "__main__":
    main(*sys.argv[1:])
