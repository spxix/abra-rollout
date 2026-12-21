"""Resolve verified external test weights, never deserialize them on the controller."""

from admit import DATA, RAW, HERE, read, freeze, sha, write, require
from publish import private
from pathlib import Path
import os, json, requests, re


def acquire():
    items = [
        m
        for x in (DATA / "prepared/swe_gym/rows.bin").open("rb")
        for m in json.loads(x)["reference"]["mounts"] or []
    ]
    proofs = []
    for m in items:
        for leaf in m["files"]:
            h = leaf["sha256"]
            name = Path(leaf["path"]).name
            require(h[:8] in name and re.fullmatch(r"[A-Za-z0-9._-]+\.pth", name))
            p = RAW / "swe_gym/weights" / h
            private(p)
            if not p.exists():
                for direct in (False, True):
                    try:
                        with requests.Session() as session:
                            session.trust_env = not direct
                            r = session.get(
                                "https://download.pytorch.org/models/" + name,
                                timeout=60,
                            )
                            if (
                                r.status_code != 200
                                or len(r.content) != leaf["bytes"]
                                or sha(r.content) != h
                            ):
                                continue
                            write(p, r.content)
                            break
                    except requests.RequestException:
                        pass
            require(p.exists() and sha(p.read_bytes()) == h)
            proofs.append(dict(tree=m["tree_sha256"], sha256=h, bytes=p.stat().st_size))
    freeze(
        HERE / "checks/swe_gym.weights.json",
        dict(source="download.pytorch.org/models", assets=proofs),
    )
    print("verified", len(proofs), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    acquire()
