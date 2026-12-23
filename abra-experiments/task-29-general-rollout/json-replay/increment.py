"""Overlap screened score cohorts with export while preserving frozen review policy."""

from json_scores import *
from core.files import write
import training
from collections import defaultdict


def screen(k, jobs, n, version):
    folder = BASE / "screen" / k / post.VERSION / str(n)
    dest = folder / "export.json"
    if dest.exists():
        return read(dest)
    ordered = []
    for _, b, s, old, meta in jobs:
        h = old["sample_sha256"]
        row = read(BASE / "decisions" / k / (h + ".json"))
        require(
            row["evidence"]["prior"] == sha(encoded(old))
            and row["sample_sha256"] == h
            and not old["selected"]
        )
        if row["selected"]:
            ordered.append((b, s, row))
    conf = read(v.root_for(1) / "post-rollout" / post.VERSION / "review-workers.json")[
        "config"
    ]
    freeze(
        folder / "review-workers.json",
        dict(config=dict(conf, initial=32, probe=32, view_batch=48)),
    )
    print(k, n, "candidates", len(ordered), flush=True)
    chosen, rep = screening.screen(
        folder, version, ordered, offline=(folder / "report.json").is_file()
    )
    require(
        sha((folder / "decisions.json").read_bytes())
        == rep["decisions_sha256"]
        == read(folder / "decisions.sha256")
    )
    idx = decisions.delivery(v.HERE, chosen, destination=folder / "exports")
    require(len(chosen) == rep["kept"] == len(idx.read_bytes().splitlines()))
    info = dict(
        rows=len(chosen),
        sha256=sha(idx.read_bytes()),
        supervision_tokens=rep["supervision_tokens"],
        review=sha(encoded(rep)),
    )
    freeze(dest, info)
    print(k, n, "kept", rep["kept"], "requests", rep["requests"], flush=True)
    return info


def export(k, n, info):
    folder = BASE / "screen" / k / post.VERSION / str(n)
    rows = v.effective.training(folder, info)
    require(all(r["version"] == training.version() and r["item"] == k for r in rows))
    stage = BASE / "delta"
    stage.mkdir(mode=0o700, exist_ok=True)
    if rows:
        v.d.export(stage, f"{k}-{n}.parquet", rows, "new")


def start(k):
    p = campaign.experiment(v.root_for(1))
    version = post.policy(p["config"]["judge"])
    require(version == p["post_rollout"])
    jobs = defaultdict(list)
    for j in records(k):
        jobs[j[0]].append(j)
    with ThreadPoolExecutor(2) as pool:
        tasks = []
        start = time.time()
        while jobs:
            for n, group in list(jobs.items()):
                if all(
                    (
                        BASE / "decisions" / k / (j[3]["sample_sha256"] + ".json")
                    ).exists()
                    for j in group
                ):
                    info = screen(k, group, n, version)
                    tasks.append(pool.submit(export, k, n, info))
                    del jobs[n]
            if time.time() - start > 1800:
                raise TimeoutError()
            if jobs:
                time.sleep(2)
        for task in tasks:
            task.result()
    print("done", k, flush=True)


if __name__ == "__main__":
    try:
        setup()
        k = sys.argv[1]
        with ledger.locked(BASE / "locks" / ("screen-" + k)):
            start(k)
    except Exception as e:
        failure(e)
        sys.exit(1)
