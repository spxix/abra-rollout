"""Exercise a graceful stop with live UUIDs, then resume and compare sample ownership."""

from live import *
import time
from core.dispatch import TERMINAL


def observe(root):
    runs = {p.parent.name: read(p) for p in root.glob("runs/*/receipt.json")}
    active = []
    for rid in runs:
        if not (root / "runs" / rid / "settled.json").exists():
            if abra.cli("status", rid, "--json")["status"] not in TERMINAL:
                active.append(rid)
    scores = {
        str(p.relative_to(root)): sha(p.read_bytes())
        for p in root.glob("*/*/sample_*/score.json")
    }
    return dict(
        at=abra.now(),
        active=active,
        receipts={rid: sha(encoded(v)) for rid, v in runs.items()},
        scores=scores,
    )


def drill(name):
    root = D / name
    pause = root / "pause-controller"
    proof = root / "checks/interrupted.json"

    def start():
        return subprocess.Popen(
            [P, "-B", D / "live.py", "run", name], stdout=subprocess.DEVNULL
        )

    if not proof.exists():
        need(not pause.exists())
        p = start()
        while p.poll() is None:
            if next(root.glob("*/*/sample_*/score.json"), None):
                snap = observe(root)
                if snap["active"]:
                    pause.touch(exist_ok=False)
                    need(p.wait(timeout=1200) == 0)
                    freeze(proof, dict(request=snap, stopped=observe(root)))
                    break
            time.sleep(5)
        need(proof.exists())
    if pause.exists():
        pause.unlink()
    if "--verify-only" not in sys.argv:
        need(start().wait() == 0)
    need(not observe(root)["active"])
    before = read(proof)["stopped"]
    after = observe(root)
    need(
        all(
            after[k].get(i) == v
            for k in ("scores", "receipts")
            for i, v in before[k].items()
        )
    )
    attempts = {}
    for rid in after["receipts"]:
        r = read(root / "runs" / rid / "receipt.json")
        for item in r["inputs"].values():
            key = (r["kind"], ledger.Sample(**item["sample"]))
            attempts.setdefault(key, []).append(rid)
    need(all(len(v) == 1 for v in attempts.values()))
    freeze(
        root / "checks/resumed.json", dict(after=after, unique_attempts=len(attempts))
    )


if __name__ == "__main__":
    os.umask(0o077)
    drill(sys.argv[1])
