"""Aligned DeepSWE campaigns. Reuse the existing manifest, settlement and wire checks."""

import os
from pathlib import Path
import subprocess
import sys
import time

OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT.parent))
import native
from experiment import (
    A,
    BRANCH,
    INDEX,
    KD,
    PEER,
    MAIN,
    abra,
    allocation,
    build,
    campaign,
    encoded,
    freeze,
    grade,
    ledger,
    read,
    require,
    sha,
)
from core import controller, inventory
from core.files import write
from isolated import Singleton
from history import PI

MODELS = dict(bio=read(PEER / "config.json"), kd=KD)
LABELS = ("pi-bio", "dsh-kd", "dsh-bio", "mini-kd", "mini-bio", "agy-kd", "agy-bio")
BINDINGS = (Path(__file__), OUT.parent / "native.py", OUT.parent / "isolated.py")
BUILD = OUT / "native-build"


def paths(h, m):
    require(f"{h}-{m}" in LABELS)
    r = OUT / ("t25-aligned-" + h)
    return r, r / (r.name + "-" + m)


def cohort(label):
    h, m = label.split("-")
    root, b = paths(h, m)
    return b, root / "checks" / m


def model(m):
    x = MODELS[m]
    v = read(OUT / "checks" / m / "result.json")
    require(v == dict(match=True, reasoning=True, ok=True, status=200, stop=True))
    c = {k: x[k] for k in ("quota", "service", "model")}
    require(not grade.quota(c).paused())
    cfg = read(OUT / "checks" / m / "receipt.json")
    require(cfg["model"] == c["model"])
    for sandbox in (False, True):
        url = abra.provider(c, sandbox=sandbox)["baseUrl"].rstrip("/")
        require(sha(url.encode()) == cfg["sandbox" if sandbox else "url"])
    return dict(c, thinking_level="max")


def preflight(where, sha1):
    from backends import mirror

    c = dict(
        read(campaign.BASE / "configs/config.json"),
        commit=sha1,
        revision=abra.cli("profile", "--json")["revision"],
        **model("bio"),
    )
    clear = abra.preflight(c)
    model("kd")
    started = abra.now()
    active = {r["runId"] for r in inventory.scan()}
    ours = {p.parent.name for p in OUT.glob("**/runs/*/receipt.json")}
    fc = mirror.snapshot([])
    d = dict(
        at=abra.now(),
        started=started,
        commit=sha1,
        environment="eval-pre",
        owner=c["owner"],
        revision=c["revision"],
        cleared={k: len(v) for k, v in clear.items()},
        active=len(active),
        other=len(active - ours),
        ids=sha(encoded(sorted(active))),
        quota_paused=False,
        templates=len(fc["templates"]),
        live=len(fc["sandboxes"]),
        inventory=sha(encoded(fc)),
    )
    freeze(
        where / "checks" / ("inventory-" + d["at"][:19].replace(":", "") + ".json"), d
    )
    print(d, flush=True)
    require(d["other"] == 0 and len(active) < 256)
    return c


def build_native():
    with ledger.locked(BUILD):
        commit = read(OUT / "checks/calibration.json")["commit"]
        build.version(A, BRANCH, commit)
        c = preflight(BUILD, commit)
        freeze(BUILD / "default/config.json", c)
        build.default(BUILD, c)
        print(build.verified(BUILD, commit))


def prepare(h):
    root, _ = paths(h, "bio")
    pi = h == "pi"
    origin = PEER.parent if pi else BUILD
    rec = read(origin / "build.json")
    commit = rec["commit"]
    with ledger.locked(root):
        require(
            sha(INDEX.read_bytes())
            == "ad3cf72f0229d794c172f1071408c2ff3e7fd1c94e05dba63473de9f05d77b19"
        )
        write(root / "build.json", (origin / "build.json").read_bytes())
        require(
            build.verified(root, commit)
            == abra.cli("profile", "--run", rec["run"], "--json")["image"]
        )
        cfg = campaign.experiment(PEER.parent)["config"]
        cfg.update(
            name=root.name,
            commit=commit,
            order=["deepswe"],
            index_sha256=sha(INDEX.read_bytes()),
            reuse_build_sha256=sha((root / "build.json").read_bytes()),
            harness=h,
            bindings={p.name: sha(p.read_bytes()) for p in BINDINGS},
            control="bio",
            teachers={
                m: dict(provider=model(m), batches=[dict(name=paths(h, m)[1].name)])
                for m in (["bio"] if pi else ["kd", "bio"])
            },
        )
        config = OUT / (root.name + ".json")
        freeze(config, cfg)
        print(campaign.initialize(root, INDEX, config), flush=True)
        native.inventory_only(root)
        campaign.control(
            root, PI if pi else A, "origin/wndai/task-13-omni" if pi else BRANCH
        )
    for m in cfg["teachers"]:
        b = paths(h, m)[1]
        with ledger.locked(b):
            print(campaign.prepare_batch(b), flush=True)
        align(h, m)


def align(h, m):
    root, b = paths(h, m)
    cfg = campaign.experiment(root)["config"]
    c = read(b / "config.json")
    require(cfg["bindings"] == {p.name: sha(p.read_bytes()) for p in BINDINGS})
    require(cfg["harness"] == h and all(c[k] == v for k, v in model(m).items()))
    require(
        c["solve_timeout_sec"] == 10800
        and c["scoring"]["require_complete"]
        and c["image"] == build.verified(root, c["commit"])
        and c["owner"] == MODELS["bio"]["owner"]
    )
    s = read(b / "schedule.json")
    campaign.verify_batch(b, c, s)
    require(s == read(MAIN / "schedule.json"))
    rows = ledger.manifest(b, campaign.BASE)
    require(
        len(rows) == 113
        and list(rows.items())
        == list(ledger.manifest(MAIN, campaign.BASE, archived=True).items())
    )
    require(
        not campaign.job_list(root)
        and {r["backend"] for r in rows.values()} == {"dind"}
    )
    require(
        {k: len(v) for k, v in abra.preflight(c).items()}
        == read(root / "preflight.json")["cleared"]
    )
    entry = abra.entry(c, s, "deepswe", tools=True)
    require(
        entry["contextWindow"] == 320000
        and entry["maxTokens"] == 65536
        and entry["thinkingLevelMap"] == {"max": "max"}
    )
    freeze(
        root / "checks" / m / "alignment.json",
        dict(
            commit=c["commit"],
            source=c["source_commit"],
            rows=len(rows),
            manifest=read(b / "manifest.sha256"),
            materials=sha(encoded(list(rows.values()))),
            order=sha(encoded([vars(a) for a in rows])),
            endpoint=read(OUT / "checks" / m / "receipt.json")["sandbox"],
            model=c["model"],
            image=c["image"].split("@")[1],
        ),
    )
    return c


def bind(label):
    h, m = label.split("-")
    b, checks = cohort(label)
    c = align(h, m)
    controller.Merge = Singleton
    if h != "pi":
        native.paths = paths
        native.SHA = c["commit"]
        native.install(h, m)
    return b, checks, c


def run(label):
    b, checks = cohort(label)
    with ledger.locked(b):
        bind(label)
        controller.run(b)


def watch(label):
    native.paths = paths
    native.watch(*label.split("-"))


def pilot(label):
    b, checks = cohort(label)
    with ledger.locked(checks / "launch"):
        align(*label.split("-"))
        require(
            not list(b.glob("runs/*/receipt.json"))
            and not (checks / "launch.json").exists()
        )
        if not label.startswith("pi-"):
            require(
                read(OUT / "checks/calibration.json")["commit"]
                == read(b / "config.json")["commit"]
            )
        allocation.grant(
            b.parent,
            {
                b.name: dict(
                    slots=1,
                    verification_slots=1,
                    sandbox_slots=1,
                    service_slots=1,
                    judge_workers=1,
                )
            },
        )

        def start(action):
            return subprocess.Popen(
                [sys.executable, __file__, action, label],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        worker = start("run")
        try:
            while not list(b.glob("runs/*/receipt.json")):
                require(worker.poll() is None)
                time.sleep(0.2)
        finally:
            allocation.grant(b.parent, {b.name: dict(slots=0, service_slots=0)})
        (path,) = b.glob("runs/*/receipt.json")
        rec = read(path)
        require(rec["kind"] == "answer" and len(rec["ids"]) == 1)
        info = dict(
            at=abra.now(),
            run=rec["run_id"],
            controller=worker.pid,
            monitor=start("watch").pid,
        )
        freeze(checks / "launch.json", info)
        print(label, info, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    dict(
        prepare=prepare,
        pilot=pilot,
        run=run,
        watch=watch,
        build=build_native,
        scan=lambda: preflight(OUT, MODELS["bio"]["commit"]),
    )[sys.argv[1]](*sys.argv[2:])
