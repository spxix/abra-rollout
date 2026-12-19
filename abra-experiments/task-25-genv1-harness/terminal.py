"""Keep the original DSH pilot. Run only the previously unsubmitted 112 cases."""

import os
import sys
from pathlib import Path

from core.files import write

import native as n
from experiment import (
    HERE,
    INDEX,
    abra,
    campaign,
    encoded,
    freeze,
    ledger,
    read,
    require,
    sha,
)

ROOT = HERE / "t25-terminal"
BUILD = HERE / "terminal-build"
SOURCE = Path(n.__file__)
POOL = INDEX.with_name("t25-terminal.json")


def select(h):
    require(h == "dsh")
    n.SHA = read(HERE / "checks/terminal-runtime.json")["commit"]
    n.BUILD = BUILD


def paths(h, m):
    select(h)
    require(m in ("kd", "gen"))
    return ROOT, ROOT / (ROOT.name + "-" + m)


def bind():
    # native.pilot starts the matching Python entry point for both workers.
    n.paths, n.select, n.align = paths, select, align
    n.__file__ = str(Path(__file__).resolve())
    select("dsh")


def align(h, m):
    root, batch = paths(h, m)
    cfg = campaign.experiment(root)["config"]
    c = read(batch / "config.json")
    require(
        cfg["controller"] == sha(Path(__file__).read_bytes())
        and cfg["adapter"] == sha(SOURCE.read_bytes())
        and cfg["native"] == h
    )
    require(
        c["commit"] == n.SHA and c["model"] == {"kd": n.KD, "gen": n.GEN}[m]["model"]
    )
    sched = read(batch / "schedule.json")
    campaign.verify_batch(batch, c, sched)
    ref = read(n.PI / "schedule.json")
    ref["ids"]["deepswe"] = ref["ids"]["deepswe"][1:]
    ref["units"]["deepswe"]["ids"] = ref["units"]["deepswe"]["ids"][1:]
    require(sched == ref)
    rows = ledger.manifest(batch, campaign.BASE)
    old = list(ledger.manifest(n.PI, campaign.BASE, archived=True).items())
    require(len(rows) == 112 and list(rows.items()) == old[1:])
    first = HERE / "t25-dsh" / ("t25-dsh-" + m)
    runs = [
        r for r in map(read, first.glob("runs/*/receipt.json")) if r["kind"] == "answer"
    ]
    require(
        len(runs) == 1
        and [x["sample"] for x in runs[0]["inputs"].values()] == [vars(old[0][0])]
    )
    endpoint = sha(abra.provider(c, sandbox=True)["baseUrl"].rstrip("/").encode())
    require(endpoint == read(HERE / "checks" / m / "receipt.json")["sandbox"])
    require(
        not n.grade.quota(c).paused()
        and {k: len(v) for k, v in abra.preflight(c).items()}
        == read(root / "preflight.json")["cleared"]
    )
    entry = abra.entry(c, sched, "deepswe", tools=True)
    require(
        entry
        == abra.entry(
            read(first / "config.json"),
            read(first / "schedule.json"),
            "deepswe",
            tools=True,
        )
    )
    freeze(
        root / "checks" / (m + "-alignment.json"),
        {
            "at_source": c["source_commit"],
            "commit": n.SHA,
            "rows": len(rows),
            "first": runs[0]["run_id"],
            "order": sha(encoded([vars(s) for s in rows])),
            "materials": sha(encoded(list(rows.values()))),
            "endpoint": endpoint,
            "manifest": read(batch / "manifest.sha256"),
        },
    )


def prepare():
    from backends import mirror

    root = ROOT
    with ledger.locked(root):
        index = read(INDEX)
        require(
            len(index["rows"]) == 113
            and sha(INDEX.read_bytes())
            == campaign.experiment(n.PI.parent)["config"]["index_sha256"]
        )
        require(POOL.parent.stat().st_mode & 0o777 == 0o700)
        index["rows"] = index["rows"][1:]
        freeze(POOL, index)
        require(POOL.stat().st_mode & 0o777 == 0o600)
        cfg = read(HERE / "t25-dsh.json")
        require(cfg == campaign.experiment(HERE / "t25-dsh")["config"])
        write(root / "build.json", (BUILD / "build.json").read_bytes())
        require(
            n.build.verified(root, n.SHA)
            == abra.cli("profile", "--run", read(root / "build.json")["run"], "--json")[
                "image"
            ]
        )
        cfg.update(
            name=root.name,
            index_sha256=sha(POOL.read_bytes()),
            commit=n.SHA,
            controller=sha(Path(__file__).read_bytes()),
            adapter=sha(SOURCE.read_bytes()),
            reuse_build_sha256=sha((root / "build.json").read_bytes()),
        )
        for m in ("kd", "gen"):
            cfg["teachers"][m]["batches"] = [{"name": paths("dsh", m)[1].name}]
        config = HERE / (root.name + ".json")
        freeze(config, cfg)
        print(campaign.initialize(root, POOL, config))
        require(not campaign.job_list(root) and cfg["direct_dispatch"])
        before = campaign.private(root) / "images/before.json"
        if not before.exists():
            freeze(
                before,
                dict(
                    **mirror.snapshot([]),
                    jobs_sha256=campaign.experiment(root)["jobs_sha256"],
                ),
            )
        snap = read(before)
        require(not snap["repos"] and snap["jobs_sha256"] == sha(encoded([])))
        freeze(
            root / "checks/inventory-base.json",
            {
                "at": snap["at"],
                "before": sha(before.read_bytes()),
                "templates": len(snap["templates"]),
                "live": len(snap["sandboxes"]),
                "jobs": 0,
            },
        )
        campaign.control(root, n.A, n.BRANCH)
    for m in ("kd", "gen"):
        _, batch = paths("dsh", m)
        with ledger.locked(batch):
            print(campaign.prepare_batch(batch))
        align("dsh", m)


def accept(m):
    from coordinator import accept as approve

    approve("dsh-" + m)


if __name__ == "__main__":
    os.umask(0o077)
    bind()
    op, *args = sys.argv[1:]
    if op == "build":
        n.build_native("dsh")
    elif op == "prepare":
        prepare()
    elif op == "accept":
        accept(*args)
    elif op in ("watch", "run"):
        require(args[0] == "dsh")
        getattr(n, op)(*args)
    elif op == "pilot":
        n.pilot("dsh", *args)
    else:
        raise ValueError
