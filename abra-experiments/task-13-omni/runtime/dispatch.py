"""Fill the assigned model-free slots as pinned representative images become available.

Each child locks its original UUID and performs its own live allocation check.
An ambiguous submit keeps its slot through reconciliation. Failed controls never admit a case.
"""

import os, subprocess, sys, time
from control import D, read, ledger, need

jobs = [
    ("210240", 5),
    ("205822", 9),
    ("205822", 7),
    ("205822", 5),
    ("205822", 2),
    ("211143", 1),
    ("211143", 0),
    ("permissions", 5),
]
build = D.parent / "g1/3b4d2fc9957f/build.json"


def pending():
    for stamp, index in jobs:
        record = D / (
            "registry-"
            + (
                "permissions-cfc1b7b87a9a"
                if stamp == "permissions"
                else "20261208T" + stamp + "Z"
            )
            + ".json"
        )
        item = read(record)[index]
        group = item["group"]
        ultra = group == "ultra-hard" and index == 1
        digest = item["dev"]["manifest"]["sha256"]
        repo = {"terminal": "terminal-bench-2.1", "ultra-hard": "ultraterminal"}.get(
            group, "swe-smith"
        )
        if not (
            D / "mirror" / repo / ("sha-" + digest[:24]) / "published.json"
        ).exists():
            continue
        prefix = (
            "omni-" + ("ultra-code" if ultra else group.lower()) + "-" + digest[:12]
        )
        base = D / "controls" / prefix
        if ultra:
            if not build.exists():
                continue
            for variant in ("oracle", "nop"):
                root = base.with_name(prefix + "-" + variant)
                if (root / "result.json").exists():
                    variant += "-verify"
                    root = base.with_name(prefix + "-" + variant)
                yield root, ["ultra_control.py", record, index, variant]
            continue
        if not (base / "result.json").exists():
            if not (base / "audit-failed.json").exists():
                yield base, ["control.py", record, index]
                continue
            if not build.exists():
                continue
        if not group.startswith("SWE-smith-"):
            continue
        for kind in ("oracle", "nop", "interference", "initialize"):
            if (
                kind == "initialize"
                and not (base.with_name(prefix + "-nop") / "result.json").exists()
            ):
                continue
            yield base.with_name(prefix + "-" + kind), ["smith.py", record, index, kind]


def terminal(root):
    from control_status import one

    for filename in ("result.json", "audit-failed.json"):
        if (root / filename).exists():
            return read(root / filename)["metrics"]["kill_ok"] is True
    receipts = list(root.glob("runs/*/receipt.json"))
    if not receipts:
        return True
    (path,) = receipts
    try:
        row = one(path)
        return (
            row["status"] in ("COMPLETED", "FAILED", "CANCELLED")
            and row.get("image_match")
            and row.get("metrics", {}).get("kill_ok") is True
        )
    except Exception:
        return False


def main(limit, seconds):
    need(0 < limit <= 8)
    active = {}
    tried = set()
    end = time.monotonic() + seconds
    while active or time.monotonic() < end:
        for root, proc in list(active.items()):
            if proc.poll() is not None and terminal(root):
                print(root.name, "exit", proc.returncode, flush=True)
                del active[root]
        if time.monotonic() < end:
            for root, args in pending():
                if len(active) >= limit:
                    break
                if root in tried or root.exists():
                    continue
                tried.add(root)
                active[root] = subprocess.Popen(
                    [sys.executable, "-B", D / args[0], *map(str, args[1:])]
                )
                print(root.name, "reserved", len(active), flush=True)
        time.sleep(20)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(D / "dispatch"):
        main(int(sys.argv[1]), int(sys.argv[2]))
