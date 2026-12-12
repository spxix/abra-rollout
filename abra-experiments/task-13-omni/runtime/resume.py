"""Reconcile unacknowledged model-free controls under their original UUID."""

from control import abra, ledger, archive, grade, read, sha, need, live
from pathlib import Path
import os, sys


def resume(root):
    with ledger.locked(root):
        c = read(root / "config.json")
        (p,) = root.glob("runs/*/receipt.json")
        rec = abra.reconcile_absent(root, c, p.parent.name)
        need(rec["kind"] == "verify")
        clear = live.gate(c)
        (name,) = rec["ids"]
        meta = rec["inputs"][name]
        s = ledger.Sample(**meta["sample"])
        need(meta["clear"] == clear)
        dest = archive.packet(root, s, "verify") / "inputs"
        payload = abra.payload(
            c,
            read(root / "schedule.json"),
            clear,
            s.dataset,
            "dind",
            {name: (dest, meta["files"])},
            True,
        )
        need(sha(payload) == rec["payload_sha256"])
        need(abra.send(root, rec, payload, grade.quota(c)))
        print(rec["run_id"], "accepted", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        resume(Path(sys.argv[1]))
    except Exception as e:
        print(type(e).__name__)
        sys.exit(1)
