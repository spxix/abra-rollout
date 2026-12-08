"""Orchestrate G3 with distinct account-inventory scopes and one immutable answer."""

import os, sys, time, subprocess, traceback
from concurrent.futures import ThreadPoolExecutor
from execute import D, G, read, freeze, abra
from finish import cli, finish
from verify_export import check
from core.dispatch import TERMINAL

external = D / "g3/task12-external"
root = D / "task12-mixed"
proof = root / "exercise"


def process(*args):
    return subprocess.Popen(
        [sys.executable, "-Bu", *map(str, args)], stdout=subprocess.DEVNULL
    )


def until(p, condition):
    while not condition():
        check(p.poll() is None, "early exit")
        time.sleep(1)


def done(p):
    check(p.wait() == 0, "worker")


def pause(p):
    (root / "pause-controller").touch()
    done(p)


def run():
    for level in ("off", "medium", "max"):
        check(
            (D / "g2" / (level + ".json")).exists()
            and read(D / ("task12-" + level) / "report.json")["retired"],
            "G2",
        )
    p = process(G / "rollout", "run", external)

    def active():
        for f in external.glob("runs/*/submit-*.json"):
            if read(f)["accepted"]:
                r = abra.cli("status", f.parent.name, "--json")
                if r["status"] not in TERMINAL:
                    return True
        return False

    until(p, active)
    with ThreadPoolExecutor(1) as pool:

        def close():
            done(p)
            finish(external)

        peer = pool.submit(close)
        q = process(G / "rollout", "run", root)
        until(
            q,
            lambda: (
                (root / "status.json").exists()
                and read(root / "status.json")["unknown"]
            ),
        )
        pause(q)
        q = process(D / "exercise.py", "sample")
        until(q, lambda: any(root.glob("runs/*/submit-*.json")))
        overlap = []
        for f in external.glob("runs/*/receipt.json"):
            r = abra.cli("status", f.parent.name, "--json")
            if r["status"] not in TERMINAL:
                overlap.append(r["runId"])
        check(overlap, "overlap")
        freeze(
            proof / "overlap.json",
            dict(
                at=abra.now(),
                external=overlap,
                own=[p.parent.name for p in root.glob("runs/*/receipt.json")],
            ),
        )
        done(q)
        report = cli(root, "report")
        check(
            report["quarantined"] == 1
            and sum(g["scored"] for g in report["groups"].values()) == 19,
            "isolation",
        )
        freeze(proof / "partial-export.json", cli(root, "export"))
        freeze(proof / "isolated-export.json", cli(root, "export", "--quarantine"))
        q = process(D / "exercise.py", "strict")
        until(q, lambda: (root / "holds/apex").exists())
        pause(q)
        done(process(D / "exercise.py", "recover"))
        peer.result()
        finish(root)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        run()
    except Exception as e:
        print(
            type(e).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[-6:]],
        )
        sys.exit(1)
