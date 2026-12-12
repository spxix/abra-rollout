"""Check existing ordered pool views against their recorded cleaning evidence."""

import os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiment import D, read, sha, binding, require
from core.pool import records


def inventory():
    current = read(D / "data/active.json")
    require(
        sha((D / "data/blacklist.json").read_bytes()) == current["blacklist_sha256"]
    )
    require(current["pools"].keys() == read(D / "data/indices.json").keys())
    total = 0
    for name, entry in current["pools"].items():
        link = binding(name, [], {name: {}})
        count = sum(1 for _ in records(name, link["pool_index"]))
        require(count == entry["accepted"])
        total += count
    require(total == current["accepted"])
    return dict(pools=len(current["pools"]), accepted=total)


if __name__ == "__main__":
    os.umask(0o077)
    print(inventory())
