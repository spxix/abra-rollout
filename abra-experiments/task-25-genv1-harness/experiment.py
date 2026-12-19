"""Task-25 control. Keep the running Task-23 framework and allocations unchanged."""

import os, sys, time, json, subprocess
from pathlib import Path
from datetime import datetime, UTC
from probe import HERE, BASE, GEN, KD
from core import campaign, inventory, build, grade, ledger, allocation
from core.files import read, sha, encoded, write, freeze
from backends import abra, analysis_host
from backends.abra import require

R = HERE.parents[1]
A = R.parent / ".codex/worktrees/task-25-genv1-harness/AbraNext"
BRANCH = "origin/codex/task-25-genv1-harness"
COMMIT = "1833f1ddabb2c27c5bb9b6b199f8d1a12cb54ff1"
ROOT = HERE / "t25-swap"
MAIN = ROOT / "t25-swap-main"
PEER = next(HERE.parent.glob("task-23-*/t23-*/t23-main"))
INDEX = R / ".data/pools/t22-deepswe.json"
CHECKS = ROOT / "checks"


def scan():
    from backends import mirror

    c = dict(GEN, commit=COMMIT, revision=abra.cli("profile", "--json")["revision"])
    clear = abra.preflight(c)
    require(not grade.quota(c).paused() and not grade.quota(KD).paused())
    fc = mirror.snapshot([])
    require(not fc["sandboxes"])
    active = inventory.scan()
    ids = {r["runId"] for r in active}
    own = {p.parent.name for p in ROOT.glob("**/runs/*/receipt.json")}
    outside = ids - own
    peers = {p.parent.name for p in PEER.glob("runs/*/receipt.json")}
    others = outside - peers
    retained = read(PEER.parent / "allocation.json")[PEER.name]["retained"]
    proof = dict(
        at=abra.now(),
        revision=c["revision"],
        commit=COMMIT,
        env="eval-pre",
        owner=c["owner"],
        cleared={k: len(v) for k, v in clear.items()},
        quota_paused=False,
        fc_at=fc["at"],
        fc_templates=len(fc["templates"]),
        fc_live=len(fc["sandboxes"]),
        snapshot=sha(encoded(fc)),
        active=len(ids),
        own=len(ids & own),
        outside=len(outside),
        task23=retained,
        unmatched=len(others),
        ids=sha(encoded(sorted(ids))),
        source=campaign.source_version(),
    )
    freeze(CHECKS / ("inventory-" + proof["at"][:19].replace(":", "") + ".json"), proof)
    print(proof, flush=True)
    return proof


def build_image():
    with ledger.locked(ROOT):
        build.version(A, BRANCH, COMMIT)
        proof = scan()
        require(
            proof["unmatched"] == 0
            and max(proof["outside"], proof["task23"]["sandbox_slots"]) < 128
        )
        c = dict(
            read(R / "general-rollout/configs/config.json"),
            commit=COMMIT,
            revision=proof["revision"],
            **campaign.experiment(BASE)["config"]["teachers"]["genv1"]["provider"],
        )
        freeze(ROOT / "default/config.json", c)
        build.default(ROOT, c)
        print(build.verified(ROOT, COMMIT))


def prepare():
    with ledger.locked(ROOT):
        cfg = campaign.experiment(BASE)["config"]
        cfg.update(
            name=ROOT.name,
            commit=COMMIT,
            index_sha256=sha(INDEX.read_bytes()),
            order=["deepswe"],
            reuse_build_sha256=sha((ROOT / "build.json").read_bytes()),
        )
        require(
            cfg["index_sha256"]
            == "ad3cf72f0229d794c172f1071408c2ff3e7fd1c94e05dba63473de9f05d77b19"
        )
        cfg["teachers"]["genv1"]["batches"] = [{"name": MAIN.name}]
        route = read(HERE / "checks/kd/receipt.json")
        require(route["url"] == KD["endpoint_sha256"])
        cfg["summary"] = {k: route[k] for k in ("sandbox", "model")}
        cfg["summary"]["runner"] = sha(Path(__file__).read_bytes())
        config = HERE / (ROOT.name + ".json")
        freeze(config, cfg)
        require(
            abra.cli("profile", "--run", read(ROOT / "build.json")["run"], "--json")[
                "image"
            ]
            == build.verified(ROOT, COMMIT)
        )
        print(campaign.initialize(ROOT, INDEX, config))
        path = ROOT / "default/config.json"
        if "source_commit" not in read(path):
            require(
                read(path)["commit"] == COMMIT
                and not (CHECKS / "build-config.json").exists()
            )
            path.rename(CHECKS / "build-config.json")
        campaign.control(ROOT, A, BRANCH)
    with ledger.locked(MAIN):
        print(campaign.prepare_batch(MAIN))
    align()


def align():
    c = read(MAIN / "config.json")
    spec = campaign.experiment(ROOT)["config"]["summary"]
    require(
        spec["runner"] == sha(Path(__file__).read_bytes()) and c["commit"] == COMMIT
    )
    require(
        sha(abra.provider(KD, sandbox=True)["baseUrl"].rstrip("/").encode())
        == spec["sandbox"]
    )
    require(
        sha(abra.provider(c, sandbox=True)["baseUrl"].rstrip("/").encode())
        == read(BASE / "t20-main/answer-endpoint.sha256")
    )
    require(not grade.quota(KD).paused() and not grade.quota(c).paused())
    require(
        {k: len(v) for k, v in abra.preflight(c).items()}
        == read(ROOT / "preflight.json")["cleared"]
    )
    sched = read(MAIN / "schedule.json")
    campaign.verify_batch(MAIN, c, sched)
    rows = ledger.manifest(MAIN, campaign.BASE)
    old = ledger.manifest(BASE / "t20-main", campaign.BASE, archived=True)
    require(
        len(rows) == 113
        and list(rows.items())
        == [(s, v) for s, v in old.items() if s.dataset == "deepswe"]
    )
    delta = sorted(k for k in c.keys() | GEN.keys() if c.get(k) != GEN.get(k))
    require(
        set(delta)
        <= {"source_commit", "campaign", "revision", "commit", "image", "build_sha256"}
    )
    old_sched = read(BASE / "t20-main/schedule.json")
    require(
        abra.entry(c, sched, "deepswe", tools=True)
        == abra.entry(GEN, old_sched, "deepswe", tools=True)
    )
    require(sched["judge"] == old_sched["judge"])
    for key in ["bindings", "ids", "units"]:
        require(
            sched[key] == {k: v for k, v in old_sched[key].items() if k == "deepswe"}
        )
    freeze(
        CHECKS / "alignment.json",
        dict(
            rows=len(rows),
            materials=sha(encoded(list(rows.values()))),
            order=sha(encoded([vars(s) for s in rows])),
            delta=delta,
            source=c["source_commit"],
            commit=COMMIT,
            summary=spec,
            manifest=read(MAIN / "manifest.sha256"),
        ),
    )


def run():
    # Bind only this process, leaving other active campaigns' pinned sources alone.
    from core import controller

    normal = controller.request

    def request(root, rows, group, kind, c, schedule, clear):
        require(root == MAIN and c["commit"] == COMMIT and len(group) == 1)
        meta, data = normal(root, rows, group, kind, c, schedule, clear)
        if kind == "answer":
            j = json.loads(data)
            target = abra.provider(KD, sandbox=True)
            url = target["baseUrl"].rstrip("/")
            spec = campaign.experiment(ROOT)["config"]["summary"]
            require(
                sha(url.encode()) == spec["sandbox"] and spec["model"] == KD["model"]
            )
            j["env"].update(ABRA_SUMMARY_URL=url, ABRA_SUMMARY_API_KEY=target["apiKey"])
            data = encoded(j)
        return meta, data

    with ledger.locked(MAIN):
        align()
        controller.request = request
        controller.run(MAIN)


def monitor():
    import runpy, types

    t19 = HERE.parent / "task-19-deepseek-1214-kd"
    sys.modules["records"] = types.SimpleNamespace(
        CFG=campaign.experiment(ROOT)["config"],
        CHECKS=CHECKS,
        HERE=t19,
        MAIN=MAIN,
        encoded=encoded,
        ledger=ledger,
        read=read,
    )
    runpy.run_path(str(t19 / "monitor.py"), run_name="__main__")


def pilot():
    with ledger.locked(CHECKS / "start"):
        align()
        live = scan()
        require(not live["unmatched"] and not live["own"] and live["outside"] < 256)
        require(not list(MAIN.glob("runs/*/receipt.json")))
        require(allocation.totals(read(ROOT / "allocation.json")) == allocation.ZERO)
        allocation.grant(
            ROOT,
            {
                MAIN.name: dict(
                    slots=1,
                    verification_slots=1,
                    sandbox_slots=1,
                    service_slots=2,
                    judge_workers=1,
                )
            },
        )

        def launch(action):
            return subprocess.Popen(
                [sys.executable, __file__, action],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env={
                    **os.environ,
                    "PYTHONPATH": str(R / "general-rollout")
                    + ":"
                    + str(R / ".local/omni/main-extra"),
                },
            )

        worker = launch("run")
        try:
            while not list(MAIN.glob("runs/*/receipt.json")):
                require(worker.poll() is None)
                time.sleep(0.25)
        finally:
            allocation.grant(ROOT, {MAIN.name: {"slots": 0}})
        (r,) = MAIN.glob("runs/*/receipt.json")
        rec = read(r)
        require(rec["kind"] == "answer" and len(rec["ids"]) == 1)
        info = dict(
            at=abra.now(),
            run=rec["run_id"],
            controller=worker.pid,
            monitor=launch("monitor").pid,
        )
        freeze(CHECKS / "launch.json", info)
        print(info, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    {
        "scan": scan,
        "build": build_image,
        "prepare": prepare,
        "align": align,
        "run": run,
        "monitor": monitor,
        "pilot": pilot,
    }[sys.argv[1]]()
