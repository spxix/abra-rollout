"""Run the DSH remainder against a fixed image. Keep the first campaign immutable."""

from pathlib import Path
import sys
import time
import os
import subprocess

import study
from study import (
    A,
    BRANCH,
    INDEX,
    OUT,
    Singleton,
    abra,
    allocation,
    build,
    campaign,
    controller,
    encoded,
    freeze,
    ledger,
    native,
    read,
    require,
    sha,
    write,
)

BUILD = OUT / "pressure-build"
SHA = "14c28a266074dabef3fd5c58a472c77c9f3cb434"
BINDINGS = (*study.BINDINGS, Path(__file__))


def paths(h, m):
    require(h == "dsh" and m in ("bio", "kd"))
    root = OUT / ("t25-resume-" + m)
    return root, root / (root.name + "-" + m)


def cohort(label):
    h, m = label.split("-")
    root, b = paths(h, m)
    return b, root / "checks" / m


def key(s):
    return sha(s.case.encode())


def remaining(label):
    b, c = study.cohort(label)
    require((b / "pause-controller").is_file() and (c / "manual").is_file())
    require(
        allocation.charge(read(b.parent / "allocation.json")[b.name]) == allocation.ZERO
    )
    info = read(c / "readback.json")
    require(info["readback"] and info["cloud_delete_calls"] == 0)
    rows = ledger.manifest(b, campaign.BASE, archived=True)
    require(len(rows) == 113)
    kept = read(c / "kept.json")
    repairs = read(c / "repairs.json")
    runs = read(c / "runs.json")
    require(
        info["results"] == sha(encoded(kept))
        and info["repairs"] == sha(encoded(repairs))
    )
    require(info["receipts"] == sha(encoded(runs)))
    done = {r["case"] for r in kept}
    fix = {r["case"] for r in repairs}
    require(
        len(done) == len(kept)
        and len(fix) == len(repairs)
        and not done.intersection(fix)
    )
    sent = [r["case"] for r in runs.values() if r["kind"] == "answer"]
    require(len(sent) == len(set(sent)) and set(sent) == done | fix)
    require({p.parent.name for p in b.glob("runs/*/receipt.json")} == set(runs))
    require(all((b / "runs" / r / "settled.json").is_file() for r in runs))
    require(all(r["cleanup"] == "completed" for r in runs.values()))
    require(
        all(
            x["patch_bytes"] == 0
            and x["reason"] == "dsh_exit_after_tool_request"
            and x["stop"] == "error"
            and x["decision"] == "repair_adapter"
            for x in repairs
        )
    )
    require(len(sent) == len(kept) + len(repairs) == info["submitted"])
    require(sent and {key(s) for s in list(rows)[: len(sent)]} == set(sent))
    selected = {s: v for s, v in rows.items() if key(s) not in done}
    require(
        len(selected) + len(kept) == 113
        and set(sent).intersection(map(key, selected)) == fix
    )
    return selected


def align(label):
    b, c = cohort(label)
    m = label.split("-")[1]
    previous = study.cohort(label)[0]
    cfg = campaign.experiment(b.parent)["config"]
    require(cfg["bindings"] == {p.name: sha(p.read_bytes()) for p in BINDINGS})
    conf = read(b / "config.json")
    require(cfg["harness"] == "dsh" and cfg["commit"] == conf["commit"] == SHA)
    require(all(conf[k] == v for k, v in study.model(m).items()))
    require(conf["solve_timeout_sec"] == 10800 and conf["scoring"]["require_complete"])
    require(
        conf["owner"] == study.MODELS["bio"]["owner"] and conf["independent_tool_runs"]
    )
    require(
        conf["image"] == build.verified(b.parent, SHA)
        and not campaign.job_list(b.parent)
    )
    sched = read(b / "schedule.json")
    campaign.verify_batch(b, conf, sched)
    ref = read(previous / "schedule.json")
    selected = remaining(label)
    ids = [s.case for s in selected]
    ref["ids"]["deepswe"] = ids
    ref["units"]["deepswe"]["ids"] = ids
    require(
        sched == ref
        and list(ledger.manifest(b, campaign.BASE).items()) == list(selected.items())
    )
    require(
        abra.entry(conf, sched, "deepswe", tools=True)
        == abra.entry(read(previous / "config.json"), ref, "deepswe", tools=True)
    )
    require(
        {k: len(v) for k, v in abra.preflight(conf).items()}
        == read(b.parent / "preflight.json")["cleared"]
    )
    freeze(
        c / "alignment.json",
        dict(
            commit=SHA,
            source=conf["source_commit"],
            model=conf["model"],
            previous=sha((study.cohort(label)[1] / "readback.json").read_bytes()),
            rows=len(ids),
            order=sha(encoded([vars(s) for s in selected])),
            materials=sha(encoded(list(selected.values()))),
            image=conf["image"].split("@")[1],
            manifest=read(b / "manifest.sha256"),
            endpoint=read(OUT / "checks" / m / "receipt.json")["sandbox"],
        ),
    )
    return conf


def prepare(label):
    m = label.split("-")[1]
    b, c = cohort(label)
    root = b.parent
    with ledger.locked(root):
        selected = remaining(label)
        require(
            sha(INDEX.read_bytes())
            == "ad3cf72f0229d794c172f1071408c2ff3e7fd1c94e05dba63473de9f05d77b19"
        )
        pool = INDEX.with_name(root.name + ".json")
        require(
            all(
                p.stat().st_mode & 0o777 == 0o700
                for p in [pool.parent, pool.parent.parent]
            )
        )
        require(
            subprocess.run(["git", "check-ignore", "-q", str(pool)], cwd=OUT).returncode
            == 0
        )
        index = read(INDEX)
        ids = {s.case for s in selected}
        index["rows"] = [v for v in index["rows"] if v["id"] in ids]
        require([x["id"] for x in index["rows"]] == [s.case for s in selected])
        freeze(pool, index)
        require(pool.stat().st_mode & 0o777 == 0o600)
        require(read(OUT / "checks/pressure.json")["commit"] == SHA)
        write(root / "build.json", (BUILD / "build.json").read_bytes())
        require(
            build.verified(root, SHA)
            == abra.cli("profile", "--run", read(root / "build.json")["run"], "--json")[
                "image"
            ]
        )
        cfg = campaign.experiment(study.cohort(label)[0].parent)["config"]
        cfg.update(
            name=root.name,
            index_sha256=sha(pool.read_bytes()),
            commit=SHA,
            control=m,
            teachers={m: dict(provider=study.model(m), batches=[dict(name=b.name)])},
            bindings={p.name: sha(p.read_bytes()) for p in BINDINGS},
            reuse_build_sha256=sha((root / "build.json").read_bytes()),
        )
        config = OUT / (root.name + ".json")
        freeze(config, cfg)
        print(campaign.initialize(root, pool, config), flush=True)
        native.inventory_only(root)
        campaign.control(root, A, BRANCH)
    with ledger.locked(b):
        print(campaign.prepare_batch(b), flush=True)
        align(label)


def bind(label):
    b, c = cohort(label)
    conf = align(label)
    controller.Merge = Singleton
    native.paths = paths
    native.SHA = SHA
    native.install(*label.split("-"))
    return b, c, conf


def run(label):
    b, _ = cohort(label)
    with ledger.locked(b):
        bind(label)
        controller.run(b)


def watch(label):
    native.paths = paths
    native.watch(*label.split("-"))


def start(label):
    b, c = cohort(label)
    with ledger.locked(c / "launch"):
        align(label)
        require(
            not (c / "switch.json").exists() and not list(b.glob("runs/*/receipt.json"))
        )
        require(
            allocation.totals(read(b.parent / "allocation.json")) == allocation.ZERO
        )

        def worker(action):
            return subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), action, label],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        # Only the live coordinator grants the first answer slot and its verification.
        allocation.grant(b.parent, {b.name: dict(judge_workers=1)})
        task = worker("run")
        for _ in range(150):
            require(task.poll() is None)
            if (b / "status.json").exists():
                break
            time.sleep(1)
        require(
            (b / "status.json").exists() and not list(b.glob("runs/*/receipt.json"))
        )
        monitor = worker("watch")
        record = dict(
            at=abra.now(),
            controller=task.pid,
            monitor=monitor.pid,
            commit=SHA,
            manifest=read(b / "manifest.sha256"),
        )
        freeze(c / "switch.json", record)
        print(label, record, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    dict(prepare=prepare, run=run, watch=watch, start=start)[sys.argv[1]](sys.argv[2])
