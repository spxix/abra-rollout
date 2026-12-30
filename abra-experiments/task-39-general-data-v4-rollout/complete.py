"""Precompute the same original counts used in certification. Keep restricted content in memory."""

from operate import *
from backends import analysis_host
from training import flash
from training.occ import upstream
from concurrent.futures import ThreadPoolExecutor


def counts(b):
    analysis_host.configure(read(b / "config.json"))
    upstream()
    while True:
        sources = {}
        for path in b.glob("*/*/sample_*/answer.json"):
            proof = read(path)["artifacts"]
            if proof.get("source", {}).get("verified"):
                sources[proof["identity"]["task"]] = proof["source"]
        items = list(sources.items())

        def check_group(group):
            return sum(1 for _ in flash.counts(dict(group), b / "checks/counts"))

        with ThreadPoolExecutor(2) as pool:
            n = sum(
                pool.map(
                    check_group, [items[i : i + 16] for i in range(0, len(items), 16)]
                )
            )
        d = read(b / "status.json")
        print(abra.now(), b.name, n, d["scored"], d["quarantined"], flush=True)
        if (
            d["planned"] == d["scored"] + d["quarantined"]
            and allocation.totals(read(b.parent / "allocation.json")) == allocation.ZERO
        ):
            break
        time.sleep(50)


def execute(b, actions):
    for action in actions:
        if action == "wait":
            counts(b)
            continue
        if action == "review":
            cfg = CFG.parent.parent / "post-rollout/whole-v1.1/review-workers.json"
            freeze(b.parent / "post-rollout/whole-v1.1/review-workers.json", read(cfg))
            continue
        target = b if action in ["certify", "retire", "report"] else b.parent
        args = (
            ["deliver", "--policy", "post_rollout"]
            if action in ("deliver", "offline")
            else [action]
        )
        if action == "offline":
            args.append("--offline")
        print(abra.now(), action, target.name, flush=True)
        result = subprocess.run(
            [sys.executable, prepare.BASE / "rollout", *args, target],
            capture_output=True,
        )
        if result.returncode:
            import re

            locations = re.findall(
                r'File "[^"]*/([\w.\-]+)", line (\d+)',
                result.stderr.decode(errors="replace"),
            )
            print("failed", result.returncode, locations[-12:], flush=True)
            sys.exit(1)
        print("ok", action, flush=True)


if __name__ == "__main__":
    name = sys.argv[1]
    try:
        execute(HERE / name / (name + "-carbon"), sys.argv[2:])
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
        )
        sys.exit(1)
