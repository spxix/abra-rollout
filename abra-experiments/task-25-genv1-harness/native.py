"""Native DeepSWE cohorts, isolated from the frozen Pi controller."""

import os
import subprocess
import sys
import time
from pathlib import Path

from experiment import (
    BASE,
    BRANCH,
    GEN,
    HERE,
    INDEX,
    KD,
    PEER,
    A,
    R,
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
from experiment import (
    MAIN as PI,
)

SDK_SHA = "3620d74107686f5af99179d7e4eb1d9cec2c8767"
SHA = SDK_SHA
BUILD = HERE / "native-build"


def select(h):
    global SHA, BUILD
    if h == "agy":
        cfg = read(HERE / "checks" / "agy-runtime.json")
        SHA = cfg["commit"]
        BUILD = HERE / cfg["build"]
    else:
        SHA = SDK_SHA
        BUILD = HERE / "native-build"


def inventory_only(root):
    # No FC mirrors or synchronization for this exact DinD subset. Persist the
    # actual shared inventory, including unrelated live instances.
    from backends import mirror

    protocol = campaign.experiment(root)
    require(
        protocol["config"]["index_sha256"]
        == read(PI.parent / "experiment.json")["config"]["index_sha256"]
    )
    require(not campaign.job_list(root) and protocol["config"]["direct_dispatch"])
    before = campaign.private(root) / "images/before.json"
    if not before.exists():
        fc = mirror.snapshot([])
        freeze(before, dict(**fc, jobs_sha256=protocol["jobs_sha256"]))
    snap = read(before)
    require(not snap["repos"] and snap["jobs_sha256"] == sha(encoded([])))
    freeze(
        root / "checks" / "inventory-base.json",
        dict(
            at=snap["at"],
            before=sha(before.read_bytes()),
            templates=len(snap["templates"]),
            live=len(snap["sandboxes"]),
            jobs=0,
        ),
    )


def preflight(root):
    from backends import mirror
    from core.inventory import scan

    c = dict(
        read(R / "general-rollout/configs/config.json"),
        commit=SHA,
        revision=abra.cli("profile", "--json")["revision"],
        **campaign.experiment(BASE)["config"]["teachers"]["genv1"]["provider"],
    )
    current = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=A, text=True
    ).strip()
    build.version(A, BRANCH, current)
    if current != SHA:
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", SHA, current], cwd=A, check=True
        )
        require(
            (BUILD / "build.json").exists()
            and build.verified(BUILD, SHA)
            == abra.cli(
                "profile", "--run", read(BUILD / "build.json")["run"], "--json"
            )["image"]
        )
    clear = abra.preflight(c)
    require(not grade.quota(c).paused() and not grade.quota(KD).paused())
    fc = mirror.snapshot([])
    require(
        not campaign.job_list(PI.parent)
        and {
            r["backend"]
            for r in ledger.manifest(PI, campaign.BASE, archived=True).values()
        }
        == {"dind"}
    )
    active = {r["runId"] for r in scan()}
    peers = {p.parent.name for p in PEER.glob("runs/*/receipt.json")}
    ours = {p.parent.name for p in HERE.glob("**/runs/*/receipt.json")}
    unknown = active - ours - peers
    rec = dict(
        at=abra.now(),
        env="eval-pre",
        revision=c["revision"],
        owner=c["owner"],
        commit=SHA,
        cleared={k: len(v) for k, v in clear.items()},
        quota_paused=False,
        fc_templates=len(fc["templates"]),
        fc_live=len(fc["sandboxes"]),
        snapshot=sha(encoded(fc)),
        task23=read(PEER.parent / "allocation.json")[PEER.name]["retained"],
        active=len(active),
        ours=len(active & ours),
        unmatched=len(unknown),
        ids=sha(encoded(sorted(active))),
    )
    freeze(
        root / "checks" / ("inventory-" + rec["at"][:19].replace(":", "") + ".json"),
        rec,
    )
    print(rec, flush=True)
    require(not unknown and len(active) < 256)
    return c


def build_native(h="dsh"):
    select(h)
    with ledger.locked(BUILD):
        cfg = preflight(BUILD)
        freeze(BUILD / "default/config.json", cfg)
        build.default(BUILD, cfg)
        print(build.verified(BUILD, SHA))


def paths(harness, model):
    select(harness)
    require(harness in ("mini", "dsh", "agy") and model in ("gen", "kd"))
    root = HERE / ("t25-" + harness)
    return root, root / (root.name + "-" + model)


def prepare(h):
    from core.files import write

    root, _ = paths(h, "gen")
    with ledger.locked(root):
        cfg = campaign.experiment(BASE)["config"]
        write(root / "build.json", (BUILD / "build.json").read_bytes())
        require(
            abra.cli("profile", "--run", read(root / "build.json")["run"], "--json")[
                "image"
            ]
            == build.verified(root, SHA)
        )
        require(
            read(PI.parent / "experiment.json")["config"]["index_sha256"]
            == sha(INDEX.read_bytes())
        )
        cfg.update(
            name=root.name,
            commit=SHA,
            order=["deepswe"],
            index_sha256=sha(INDEX.read_bytes()),
            reuse_build_sha256=sha((root / "build.json").read_bytes()),
            native=h,
            controller=sha(Path(__file__).read_bytes()),
        )
        cfg.update(
            control="gen",
            teachers={
                m: dict(
                    provider=dict(
                        {k: c[k] for k in ("service", "model", "quota")},
                        thinking_level="max",
                    ),
                    batches=[dict(name=paths(h, m)[1].name)],
                )
                for m, c in [("gen", GEN), ("kd", KD)]
            },
        )
        config = HERE / (root.name + ".json")
        freeze(config, cfg)
        print(campaign.initialize(root, INDEX, config))
        inventory_only(root)
        campaign.control(root, A, BRANCH)
    for m in ["kd", "gen"]:
        batch = paths(h, m)[1]
        with ledger.locked(batch):
            print(campaign.prepare_batch(batch))
        align(h, m)


def align(h, m):
    root, batch = paths(h, m)
    c = read(batch / "config.json")
    cfg = campaign.experiment(root)["config"]
    require(
        cfg["controller"] == sha(Path(__file__).read_bytes()) and cfg["native"] == h
    )
    require(c["commit"] == SHA and c["model"] == {"gen": GEN, "kd": KD}[m]["model"])
    sched = read(batch / "schedule.json")
    campaign.verify_batch(batch, c, sched)
    require(sched == read(PI / "schedule.json"))
    rows = ledger.manifest(batch, campaign.BASE)
    require(
        list(rows.items())
        == list(ledger.manifest(PI, campaign.BASE, archived=True).items())
        and len(rows) == 113
    )
    endpoint = sha(abra.provider(c, sandbox=True)["baseUrl"].rstrip("/").encode())
    require(endpoint == read(HERE / "checks" / m / "receipt.json")["sandbox"])
    require(
        not grade.quota(c).paused()
        and {k: len(v) for k, v in abra.preflight(c).items()}
        == read(root / "preflight.json")["cleared"]
    )
    entry = abra.entry(c, sched, "deepswe", tools=True)
    require(
        entry["maxTokens"] == 65536
        and entry["contextWindow"] == 320000
        and entry["thinkingLevelMap"] == {"max": "max"}
    )
    freeze(
        root / "checks" / (m + "-alignment.json"),
        dict(
            at_source=c["source_commit"],
            commit=SHA,
            rows=len(rows),
            order=sha(encoded([vars(s) for s in rows])),
            materials=sha(encoded(list(rows.values()))),
            endpoint=endpoint,
            manifest=read(batch / "manifest.sha256"),
        ),
    )


def install(h, m):
    """Validate the actual native transcript. Native summaries can replace any prefix."""
    import json

    from backends import audit
    from core import archive, controller, decisions

    original = controller.request
    check = audit.audit
    root, batch = paths(h, m)

    def request(folder, rows, group, kind, c, schedule, clear):
        require(folder == batch and c["commit"] == SHA and len(group) == 1)
        meta, data = original(folder, rows, group, kind, c, schedule, clear)
        if kind == "answer":
            j = json.loads(data)
            j["env"]["ABRA_GENERAL_NATIVE"] = h
            data = encoded(j)
        return meta, data

    def wire(events, entry, allowed, skipped=()):
        require(not skipped and allowed)
        history = []
        started = answered = success = 0
        for tag, d in events:
            if tag == "abra.request":
                require(
                    d.get("native") is True
                    and started == answered
                    and (0 <= d["tools"] <= 128 if h == "agy" else d["tools"] in (0, 1))
                )
                audit.check_params(d["params"], entry, d["output_limit"])
                require(not {"temperature", "top_p", "top_k"} & d["params"].keys())
                # DSH/mini may compress, drop a malformed action or keep only recent
                # messages. Every replayed reasoning hash must be in chronological order.
                stream = iter(history)
                for val in d["replay"]:
                    require(any(t == val for t in stream))
                started += 1
            elif tag == "abra.http":
                require(d["status"] == 200)
                success += 1
            elif tag == "abra.response":
                require(
                    started == success == answered + 1
                    and d["completion_tokens"] > 0
                    and d["prompt_tokens"] > 0
                )
                history.append(d["reasoning"])
                answered += 1
            else:
                require(tag == "abra.transport")
        require(
            0 < answered <= started <= answered + 1
            and history[0]["reasoning_content"] != sha(b"")
        )

    def validate(a, spec, *args):
        if spec["mode"] == "solve":
            state = a["receipt"]["native"]
            require(
                state["harness"] == h
                and not state["quota"]
                and state["version"]
                == {"dsh": "0.3.0rc2", "mini": "3.1.0", "agy": "1.6.1"}[h]
                and state["calls"] == len(a["assistants"])
            )
            require(
                a["receipt"]["network"] == "none"
                and a["receipt"]["solve_user"] == a["receipt"]["image_user"]
            )
            if not a["receipt"].get("budget_exhausted"):
                require(
                    state["reason"]
                    in ("Submitted", "RepeatedFormatError", "length", "completed")
                    and (
                        "run_command" in state["tools"]
                        if h == "agy"
                        else state["tools"] == ["bash"]
                    )
                )
            require(a["source"]["verified"])
        check(a, spec, *args)

    controller.request = request
    audit.audit_wire = decisions.audit_wire = wire
    archive.audit = validate


def run(h, m):
    from core import controller

    _, batch = paths(h, m)
    with ledger.locked(batch):
        align(h, m)
        install(h, m)
        controller.run(batch)


def watch(h, m):
    import runpy
    import types

    root, batch = paths(h, m)
    t19 = HERE.parent / "task-19-deepseek-1214-kd"
    sys.modules["records"] = types.SimpleNamespace(
        CFG=campaign.experiment(root)["config"],
        CHECKS=root / "checks" / m,
        HERE=t19,
        MAIN=batch,
        encoded=encoded,
        ledger=ledger,
        read=read,
    )
    runpy.run_path(str(t19 / "monitor.py"), run_name="__main__")


def pilot(h, m):
    root, batch = paths(h, m)
    checks = root / "checks" / m
    with ledger.locked(checks / "launch"):
        align(h, m)
        preflight(root)
        require(not list(batch.glob("runs/*/receipt.json")))
        allocation.grant(
            root,
            {
                batch.name: dict(
                    slots=1,
                    verification_slots=1,
                    sandbox_slots=1,
                    service_slots=2,
                    judge_workers=1,
                )
            },
        )

        def launch(name):
            return subprocess.Popen(
                [sys.executable, __file__, name, h, m],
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
            while not list(batch.glob("runs/*/receipt.json")):
                require(worker.poll() is None)
                time.sleep(0.25)
        finally:
            allocation.grant(root, {batch.name: {"slots": 0}})
        (p,) = batch.glob("runs/*/receipt.json")
        rec = read(p)
        require(rec["kind"] == "answer" and len(rec["ids"]) == 1)
        info = dict(
            at=abra.now(),
            run=rec["run_id"],
            controller=worker.pid,
            monitor=launch("watch").pid,
        )
        freeze(checks / "launch.json", info)
        print(info, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    {
        "build": build_native,
        "prepare": prepare,
        "align": align,
        "pilot": pilot,
        "run": run,
        "watch": watch,
    }[sys.argv[1]](*sys.argv[2:])
