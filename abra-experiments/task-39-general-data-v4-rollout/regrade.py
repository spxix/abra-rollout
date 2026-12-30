"""Migrate scoring in place. No change to a paid request, teacher, or archived answer."""

import sys, time, traceback, fcntl
from pathlib import Path
from collections import Counter
from operate import (
    HERE,
    OUT,
    ROOT,
    POOL,
    require,
    campaign,
    assets,
    ledger,
    controller,
    prepare,
    abra,
    read,
    sha,
    file_key,
    check_training,
    adapter,
)
from sources import save, secure
from core.files import encoded, write, sha as digest
from contextlib import ExitStack


def inspect(root, redraw=False, nemo=False):
    name = root.name
    b = root / (name + "-carbon")
    index = (
        (OUT / "math-scope/index.json")
        if name == "t39-02-mathv4" and not nemo
        else POOL / (name + ".index")
    )
    if redraw:
        key = name.split("-")[-1]
        index = OUT / "math-draw" / key / "index.json"
    prior = read(b / "manifest.json")
    order = prior["schedule"]["order"]
    (ds,) = order
    mod = adapter(ds)[0]
    if nemo:
        require(name == "t39-02-mathv4" and not redraw)
        require(
            mod.PROTOCOL.startswith("nemo-skills-math-")
            and not hasattr(mod, "score_answer")
        )
        mod.template()
    elif name in ("t39-02-mathv4", "t39-03-poly"):
        require(hasattr(mod, "score_answer") and not hasattr(mod, "judge_payload"))
    else:
        require(
            name in ("t39-04-sci266", "t39-05-spark")
            and hasattr(mod, "verdict_with_reference")
        )
    version = campaign.source_version()
    require(version != prior["config"]["source_commit"])
    require(
        sha(b / "manifest.json")
        == read(b / "manifest.sha256")
        == read(root / "offline.json")["manifest"]
    )
    old = {r["case"]: r["inputs"] for r in prior["cases"]}
    doc = read(index)
    ids = list(assets.check_index(doc)[ds])
    cfg = dict(read(root / "collection.json"), index_sha256=sha(index))
    shard = campaign.plan(cfg, doc)
    runtime = read(root / "runtime.json")
    meta = prepare.prepare_one(
        ds,
        prepare.PRIVATE / "experiments" / b.name,
        ids,
        "local",
        solve_timeout_sec=cfg["solve_timeout_sec"],
        binding=assets.binding(ds),
        share=runtime.get("share_material", False),
    )
    changes = 1 if name == "t39-02-mathv4" and not nemo else 0
    if redraw:
        snap = read(OUT / "math-draw" / (key + ".snapshot"))
        require(snap["meta"]["manifest"] == read(b / "manifest.sha256"))
        require(snap["meta"]["index"] == sha(POOL / (name + ".index")))
        changes = len(old) - read(OUT / "math-draw" / key / "audit.json")["overlap"]
    require(len(meta) == len(old) == len(ids) == len(doc["rows"]))
    require(
        len(set(old) - set(meta)) == changes
        and all(old[k] == meta[k] for k in old.keys() & meta.keys())
    )
    require(
        all(
            tuple(row["input_key"]) == file_key(meta[row["id"]]["files"])
            for row in doc["rows"]
        )
    )
    require(
        all(
            read(
                prepare.PRIVATE
                / "experiments"
                / b.name
                / ds
                / k
                / "inputs/task_spec.json"
            )["tools"]
            == []
            for k in meta
        )
    )
    print(
        abra.now(),
        "preflight",
        ds,
        len(ids),
        "unissued substitutions",
        changes,
        flush=True,
    )
    return b, index, doc, meta, ds, version, cfg, shard, runtime


def switch(root, checked, redraw=False, nemo=False):
    b, index, doc, meta, ds, version, cfg, shards, runtime = checked
    backup = (
        OUT
        / ("nemo-history" if nemo else "draw-history" if redraw else "scoring-history")
        / root.name
    )
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    secure(backup)
    proof = root / (
        "nemo.json" if nemo else "redraw.json" if redraw else "scoring.json"
    )
    ledger_index = campaign.private(root) / "index.json"
    shared = POOL / (root.name + ".index")
    with ExitStack() as stack:
        stack.enter_context(ledger.locked(b))
        stack.enter_context(ledger.locked(root))
        stack.enter_context(campaign.reservation_lock())
        lock = stack.enter_context((POOL / ".lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX)
        require(
            not (b / "certification.json").exists()
            and not (root / "training.json").exists()
        )
        receipts = controller.receipts(b)
        used = {
            i["sample"]["case"] for r in receipts.values() for i in r["inputs"].values()
        }
        require(
            used <= meta.keys()
            and all(
                i["files"] == meta[i["sample"]["case"]]["files"]
                for r in receipts.values()
                for i in r["inputs"].values()
            )
        )
        old = read(root / "experiment.json")
        require(sha(ledger_index) == sha(shared) == old["config"]["index_sha256"])
        check_training(root, cfg, doc)
        scores = list(b.glob("*/*/sample_*/score.json"))
        incidents = list((b / "quarantine").glob("*/*/sample_*/incident.json"))
        require(all(read(f)["incident"]["stage"] == "grade" for f in incidents))
        if redraw:
            require(read(b / "holds" / ds)["reason"] == "math_redraw")
            snap = read(OUT / "math-draw" / (root.name.split("-")[-1] + ".snapshot"))
            require(
                snap["receipts"]
                == {rid: sha(b / "runs" / rid / "receipt.json") for rid in receipts}
            )
            require(
                used
                == {
                    r["id"]
                    for r, keep in zip(snap["rows"], snap["marked"], strict=True)
                    if keep
                }
            )
        else:
            require(not list((b / "holds").glob("*")))
        history = [
            *scores,
            *incidents,
            *b.glob("incidents/*.json"),
            *b.glob("answer-holds/*"),
        ]
        require(all(read(f)["stage"] == "grade" for f in b.glob("incidents/*.json")))
        history.extend(
            b / x
            for x in ("progress.jsonl", "checkpoint.json", "pause-controller")
            if (b / x).exists()
        )
        if redraw:
            # Keep all valid Math-Verify settlements and their exact journal positions.
            history = [b / "holds" / ds, b / "pause-controller"]
            if (b / "checkpoint.json").exists():
                history.append(b / "checkpoint.json")
            require(
                all(
                    read(path)["result"].get("validator") == "math-verify-0.9.0"
                    or read(path)["result"]["label"]
                    in ("length", "content_filter", "empty", "timeout", "step_limit")
                    for path in scores
                )
            )
        changed = [
            root / f
            for f in (
                "experiment.json",
                "experiment.sha256",
                "collection.json",
                "runtime.json",
                "offline.json",
                "admission.json",
            )
        ]
        changed.extend(
            [
                b / f
                for f in (
                    "config.json",
                    "schedule.json",
                    "manifest.json",
                    "manifest.sha256",
                )
            ]
        )
        changed.extend([shared, ledger_index, ledger_index.with_name("purpose.json")])
        evidence = {str(f.relative_to(ROOT)): sha(f) for f in [*changed, *history]}
        for f in [*changed, *history]:
            write(backup / f.relative_to(ROOT), f.read_bytes())

        def hashes():
            return {
                str(p.relative_to(b)): sha(p)
                for p in sorted(
                    [
                        *b.glob("runs/*/receipt.json"),
                        *b.glob("*/*/sample_*/answer.json"),
                    ]
                )
            }

        fixed = hashes()
        private = prepare.PRIVATE / "experiments" / b.name
        judge = {
            str(f.relative_to(private)): sha(f)
            for f in sorted(private.glob("*/*/sample_*/judge/*"))
            if f.is_file()
        }
        if nemo:
            # First generation used the same per-sample directory for a different LLM prompt.
            # Preserve its complete journal privately before opening the new one.
            previous = read(OUT / "scoring-history" / root.name / "evidence.json")
            require(judge == previous["judge"] and sha(shared) == sha(index))
            for file, expected in judge.items():
                target = backup / "prior-judge" / file
                write(target, (private / file).read_bytes())
                require(sha(target) == expected)
        before = read(root / "offline.json")
        record = dict(
            old=before,
            old_index=sha(shared),
            new_index=sha(index),
            source=version,
            used=len(used),
            answers=len(fixed) - len(receipts),
            receipts=len(receipts),
            scored=len(scores),
            unresolved=len(incidents),
            old_labels=dict(Counter(read(f)["result"]["label"] for f in scores)),
            judge_files=len(judge),
            evidence_sha256=digest(encoded(evidence)),
            receipts_answers_sha256=digest(encoded(fixed)),
            judge_sha256=digest(encoded(judge)),
        )
        if nemo:
            mod = adapter(ds)[0]
            record.update(
                protocol=mod.PROTOCOL,
                template_sha256=mod.TEMPLATE,
                upstream=mod.COMMIT,
                prior_failures=dict(
                    Counter(
                        read(f)["incident"].get("verifier_failure", "other")
                        for f in incidents
                    )
                ),
            )
        save(
            backup / "evidence.json",
            dict(evidence=evidence, fixed=fixed, judge=judge, record=record),
        )
        protocol = dict(old, config=cfg, shards=shards, catalog=sha(assets.CATALOG))
        runtime = dict(
            runtime, campaign=digest(encoded(protocol)), source_commit=version
        )

        def update(p, obj):
            write(p, encoded(obj), replace=True)

        try:
            if sha(shared) != sha(index):
                for path in [shared, ledger_index]:
                    write(path, index.read_bytes(), replace=True)
                update(
                    ledger_index.with_name("purpose.json"),
                    campaign.purpose_record(
                        ledger_index.parent, "collection", sha(index)
                    ),
                )
            update(root / "collection.json", cfg)
            update(root / "experiment.json", protocol)
            update(root / "experiment.sha256", runtime["campaign"])
            update(root / "runtime.json", runtime)
            c = campaign.config_for(root, shards[b.name])
            schedule = campaign.schedule_for(root, shards[b.name])
            require(
                dict(
                    read(b / "config.json"),
                    campaign=c["campaign"],
                    source_commit=version,
                )
                == c
            )
            update(b / "config.json", c)
            update(b / "schedule.json", schedule)
            for f in ("manifest.json", "manifest.sha256"):
                (b / f).unlink()
            ledger.check(b, prepare.BASE, prepare.dependencies([ds]), {ds: meta})
            rows = ledger.manifest(b, prepare.BASE)
            campaign.verify_batch(b, c, schedule)
            controller.owners(b, receipts, rows)
            require(len(rows) == len(meta) and fixed == hashes())
            after = dict(before, manifest=read(b / "manifest.sha256"), source=version)
            update(root / "offline.json", after)
            update(
                root / "admission.json",
                dict(read(root / "admission.json"), offline=sha(root / "offline.json")),
            )
            require(ledger_index in set(campaign.indexes()))
            if nemo:
                for file in judge:
                    (private / file).unlink()
            for path in history:
                path.unlink()
            save(proof, dict(record, at=abra.now(), manifest=after["manifest"]))
        except BaseException:
            if nemo:
                for file in judge:
                    write(private / file, (backup / "prior-judge" / file).read_bytes())
            for f in [*changed, *history]:
                write(f, (backup / f.relative_to(ROOT)).read_bytes(), replace=True)
            raise
    print(
        abra.now(),
        "migrated",
        ds,
        record["used"],
        record["answers"],
        record["scored"],
        record["unresolved"],
        flush=True,
    )


if __name__ == "__main__":
    root = HERE / campaign.name_ok(sys.argv[1])
    try:
        redraw = "redraw" in sys.argv[2:]
        nemo = "nemo" in sys.argv[2:]
        if not (
            root
            / ("nemo.json" if nemo else "redraw.json" if redraw else "scoring.json")
        ).exists():
            checks = inspect(root, redraw, nemo)
            if "inspect" in sys.argv[2:]:
                sys.exit()
            batch = checks[0]
            if not (batch / "pause-controller").exists():
                write(batch / "pause-controller", b"scoring handover\n")
            while True:
                try:
                    with ledger.locked(batch):
                        pass
                    break
                except BlockingIOError:
                    time.sleep(0.5)
            switch(root, checks, redraw, nemo)
        from share import start

        start(root)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(exc.__traceback__)[-9:]
            ],
            flush=True,
        )
        sys.exit(1)
