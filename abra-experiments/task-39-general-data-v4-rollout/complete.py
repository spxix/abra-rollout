"""Precompute the same original counts used in certification. Keep restricted content in memory."""

from contextlib import nullcontext
from operate import *
from share import REVIEW_WORKERS, review_lease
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


def stage_folder(b):
    from sources import secure

    folder = b.parent / "occ-gate"
    target = OUT / ("occ-" + b.name)
    target.mkdir(mode=0o700, exist_ok=True)
    secure(target)
    path = folder / "staged"
    folder.mkdir(mode=0o700, exist_ok=True)
    if not path.is_symlink():
        path.symlink_to(target, target_is_directory=True)
    require(path.resolve() == target)
    return folder


def structural(b):
    """Run the same pre-review structural gate in frozen campaign order."""
    from core import decisions, trajectories
    from training import occ_gate

    root = b.parent
    folder = stage_folder(b)
    plan = campaign.experiment(root)
    require(list(plan["shards"]) == [b.name])
    analysis_host.configure(read(root / "runtime.json"))
    frozen = ledger.manifest(b, prepare.BASE, archived=True)
    active = decisions.effective(b, frozen)
    trajectories.verify_index(b, frozen, read(b / "evaluation.json"))
    index = campaign.private(root) / "index.json"
    require(sha(index) == plan["config"]["index_sha256"])
    ordered = []
    for row in read(index)["rows"]:
        sample = ledger.Sample(row["dataset"], row["id"], 1)
        ordered.append((b, sample, active.pop(sample)))
    require(not active)
    _, result, _ = occ_gate.screen_structural(folder, ordered, workers=2)
    print(
        abra.now(),
        b.name,
        "structure",
        {k: result[k] for k in ("planned", "eligible", "kept", "dropped")},
        flush=True,
    )


def execute(b, actions):
    for action in actions:
        if action == "wait":
            counts(b)
            continue
        if action == "structure":
            structural(b)
            continue
        if action in ("deliver", "offline"):
            stage_folder(b)
        if action == "review":
            cfg = CFG.parent.parent / "post-rollout/whole-v1.1/review-workers.json"
            settings = read(cfg)
            settings["config"].update(initial=REVIEW_WORKERS, probe=REVIEW_WORKERS)
            freeze(b.parent / "post-rollout/whole-v1.1/review-workers.json", settings)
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
        if action == "deliver":
            cfg = read(b.parent / "post-rollout/whole-v1.1/review-workers.json")[
                "config"
            ]
            require(cfg["initial"] == cfg["probe"] == REVIEW_WORKERS)
        with review_lease() if action == "deliver" else nullcontext(()) as fds:
            result = subprocess.run(
                [sys.executable, prepare.BASE / "rollout", *args, target],
                capture_output=True,
                pass_fds=fds,
            )
        if result.returncode:
            import re

            locations = re.findall(
                r'File "[^"]*/([\w.\-]+)", line (\d+)',
                result.stderr.decode(errors="replace"),
            )
            lines = re.findall(
                r"^([A-Za-z]{1,50}) ([a-zA-Z_0-9]+(?:[.]py)?):([0-9]+)$",
                result.stderr.decode(errors="replace"),
                re.M,
            )
            print(
                "failed", result.returncode, locations[-12:] or lines[-1:], flush=True
            )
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
