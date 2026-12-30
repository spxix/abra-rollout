"""Explicit recovery keeps the original receipt and binds each exception to evidence."""

from backends import abra
from backends.cloud import cloud
from . import ledger
from .inventory import strict
from .controller import owners, receipts, request, activate_mode
from .dispatch import TERMINAL, external_runs
from .files import declared, encoded, freeze, read, sha, write
from .grade import quota
from .prepare import BASE

require = abra.require


def resume(root, rid):
    c = read(root / "config.json")
    activate_mode(root, c)
    if "campaign" in c:
        from . import campaign

        schedule = read(root / "schedule.json")
        campaign.verify_batch(root, c, schedule)
        for unit, proof in schedule.get("validated_units", {}).items():
            campaign.verify_approval(root, unit, proof)
    r = abra.reconcile_absent(root, c, rid)
    rows = ledger.manifest(root, BASE)
    group = [ledger.Sample(**r["inputs"][k]["sample"]) for k in r["ids"]]
    active = owners(root, receipts(root), rows)
    require(all(active[r["kind"], s] == rid for s in group))
    meta, data = request(
        root, rows, group, r["kind"], c, read(root / "schedule.json"), abra.preflight(c)
    )
    require(meta == r["inputs"] and sha(data) == r["payload_sha256"])
    require(abra.send(root, r, data, quota(c)))


def repaired_files(root, s, meta):
    """Rebuild only the post-solve transport from immutable original bytes."""
    import json
    from benchmarks import adapter
    from .archive import material
    from .prepare import validate_material

    require(meta["backend"] == "dind")
    data = declared(material(root, s) / "inputs", meta["files"])
    spec = json.loads(data["task_spec.json"])
    before = encoded(spec["post_verify"])
    adapter(s.dataset)[0].verifier_paths(spec["post_verify"])
    require(encoded(spec["post_verify"]) != before)
    data["task_spec.json"] = encoded(spec)
    validate_material(data, spec, "dind")
    return data


def apply_repair(root, rows, path):
    from .archive import material, repair_path

    info = read(path)
    folder = root / "runs" / info["run"]
    cid = info["id"]
    require(folder.parent == root / "runs" and folder.resolve() == folder)
    require((folder / cid).parent == folder)
    release = read(folder / (cid + ".released.json"))
    record = read(folder / "receipt.json")["inputs"][cid]
    s = ledger.Sample(**record["sample"])
    require(
        path == repair_path(root, s)
        and info["manifest"] == read(root / "manifest.sha256")
        and release["failure"] == "verifier_path"
        and release["run"] == folder.name
        and release["id"] == cid
        and info["release"] == sha(encoded(release))
        and info["incident"] == sha((folder / (cid + ".quarantine.json")).read_bytes())
        and (root / release["proof"]).resolve().is_relative_to(root)
        and sha((root / release["proof"]).read_bytes()) == release["sha256"]
        and record["files"] == rows[s]["files"]
    )
    files = {k: sha(v) for k, v in repaired_files(root, s, rows[s]).items()}
    require(files["task_spec.json"] == info["spec_sha256"])
    declared(material(root, s) / "bound-inputs", files)
    rows[s] = dict(rows[s], files=files)


def validate_cancellation(e, receipt, status, proof):
    cid = e["id"]
    require(
        receipt["kind"] == "answer"
        and receipt["run_id"] == status["runId"] == e["run"]
        and proof["receipt"] == sha(encoded(receipt))
        and status["status"] in ("CANCELED", "CANCELLED")
        and status["cleanup"]["state"] == "completed"
        and proof["run"] == e["run"]
        and proof["id"] == cid
        and proof["intent"]
        and proof["stalled"] is True
        and proof["all_unfinished_stalled"] is True
    )
    cases = status.get("result") or status["progress"]["cases"]
    (item,) = (x for x in cases if x["id"] == cid)
    require(
        item["state"] in ("canceled", "cancelled", "failed")
        and all(
            item[k] and proof["before"][k] == proof["after"][k] == item[k]
            for k in ("sessionId", "taskId")
        )
        and all(proof[phase]["delivery"] is False for phase in ("before", "after"))
        and proof["after"]["cancelled"] is True
    )


def release(root, evidence):
    e = read(evidence)
    repair = e["failure"] == "verifier_path"
    rows = ledger.manifest(root, BASE, archived=repair)
    recs = receipts(root)
    rid = e["run"]
    cid = e["id"]
    r = recs[rid]
    kind = r["kind"]
    s = ledger.Sample(**r["inputs"][cid]["sample"])
    released = root / "runs" / rid / (cid + ".released.json")
    owner = owners(root, recs, rows).get((kind, s))
    require(
        owner == rid or (owner is None and released.exists() and read(released) == e)
    )
    require(
        e["infra_confirmed"] is True
        and e["failure"]
        in (
            "congestion_cancel",
            "eviction",
            "oom",
            "image_pull",
            "daemon",
            "unrecoverable_guest",
            "verifier_path",
            "verification_environment",
        )
    )
    proof = (root / e["proof"]).resolve()
    require(
        proof.is_relative_to(root)
        and proof.is_file()
        and sha(proof.read_bytes()) == e["sha256"]
    )
    if repair:
        abra.preflight(read(root / "config.json"))
    status = abra.cli("status", rid, "--json")
    require(status["runId"] == rid and status["status"] in TERMINAL)
    if e["failure"] == "congestion_cancel":
        validate_cancellation(e, r, status, read(proof))
    folder = root / "runs" / rid
    require(not (root / s.path / "score.json").exists())
    if kind == "answer":
        require(
            e["no_valid_answer"] is True and e["failure"] != "verification_environment"
        )
        require(
            not (root / s.path / "answer.json").exists()
            and not (folder / (cid + ".archive.json")).exists()
        )
        from .archive import packet

        require(not (packet(root, s, kind) / rid / "archive.json").exists())
    else:
        from .grade import original

        answer = read(root / s.path / "answer.json")["artifacts"]
        original(root, s, answer, "answer")
        require(e["archive_sha256"] == answer["archive_sha256"])
        archived = folder / (cid + ".archive.json")
        if archived.exists():
            _, files = original(root, s, read(archived), "verify")
            require(
                int(files.get("exit-code", b"-1")) != 124 and "reward.json" not in files
            )
        verified = root / s.path / "verification.json"
        if verified.exists():
            require(archived.exists() and read(verified) == read(archived))

    attempts = sum(
        m["sample"] == vars(s)
        for x in recs.values()
        if x["kind"] == kind
        for m in x["inputs"].values()
    )
    require(attempts <= 2)
    rejected = root / "quarantine" / s.path / "incident.json"
    prior = folder / (cid + ".quarantine.json")
    if not repair and (rejected.exists() or prior.exists()):
        incident = read(rejected if rejected.exists() else prior)
        key = incident["incident"]["key"]
        require(
            incident["sample"] == vars(s)
            and (
                key
                in (
                    [stage, rid + "/" + cid, s.dataset]
                    for stage in ("archive", "audit")
                )
                or (kind == "verify" and key == ["grade", str(s.path)])
            )
            and not (root / "decisions.json").exists()
            and not (root / "retirement.json").exists()
        )
        # A live circuit breaker would restore this incident on restart.
        hold = root / "answer-holds" / s.dataset
        require(not hold.exists() or read(hold)["sample"] != vars(s))
        freeze(prior, incident)
    if kind == "verify" and verified.exists():
        verified.rename(folder / (cid + ".superseded.json"))
    if repair:
        from . import campaign
        from .archive import material, repair_path

        (item,) = (v for v in status["result"] if v["id"] == cid)
        require(
            kind == "answer"
            and item["state"] == "failed"
            and item["failure"] == {"source": "sandbox", "code": "harness_error"}
            and "Invalid verifier path" in item["error"]
            and item["stats"]["model"]["calls"] == 0
            and not (root / "decisions.json").exists()
            and not (root / "retirement.json").exists()
        )
        incident = read(rejected if rejected.exists() else prior)
        require(
            incident["sample"] == vars(s)
            and incident["incident"]["key"] == ["archive", rid + "/" + cid, s.dataset]
        )
        data = repaired_files(root, s, dict(rows[s], files=r["inputs"][cid]["files"]))
        for name, raw in data.items():
            write(material(root, s) / "bound-inputs" / name, raw)
        record = dict(
            run=rid,
            id=cid,
            manifest=read(root / "manifest.sha256"),
            source_commit=campaign.source_version(),
            spec_sha256=sha(data["task_spec.json"]),
            release=sha(encoded(e)),
            incident=sha(encoded(incident)),
        )
        freeze(released, e)
        freeze(prior, incident)
        freeze(repair_path(root, s), record)
        rejected.unlink(missing_ok=True)
    else:
        freeze(released, e)
        if prior.exists():
            rejected.unlink(missing_ok=True)


def retire(root, metrics):
    from concurrent.futures import ThreadPoolExecutor
    from .grade import original

    activate_mode(root, read(root / "config.json"))
    from .decisions import effective

    rows = ledger.manifest(root, BASE, archived=True)
    final = effective(root, rows)
    if final is None:
        require(not any((root / "quarantine").glob("*/*/*/incident.json")))
        ledger.require_scored(root, BASE, metrics)
    else:
        ledger.summary(root, BASE, metrics, rows=rows)
        require(all(v["result"] or v["review"].get("issue") for v in final.values()))
        require(not any((root / "unit-holds").glob("*")))
    recs = receipts(root)
    active = owners(root, recs, rows)
    require(not list((root / "holds").glob("*")))
    c = read(root / "config.json")
    abra.preflight(c)
    fc = sorted({s.dataset for s, m in rows.items() if m["backend"] == "fc"})
    if strict(c) or c.get("monitor_inventory") or fc:
        runs = abra.cli("list", "--all")
    else:
        runs = []
        for rid in recs:
            status = abra.cli("status", rid, "--json")
            require(status["runId"] == rid)
            runs.append(dict(runId=rid, status=status["status"]))
    states = {r["runId"]: r["status"] for r in runs}
    require(len(states) == len(runs))
    peers, unknown = external_runs(root, c, recs, runs)
    # Unidentified peers always block cloud mutations. A sealed campaign
    # with no remaining grants can still read its own terminal receipts.
    if unknown:
        from . import allocation

        require(
            not fc
            and not peers
            and c.get("campaign")
            and final is not None
            and allocation.totals(read(root.parent / "allocation.json"))
            == allocation.ZERO
        )
    observed_at = abra.now()
    def pending_without_answer(s, run_id):
        path = root / "quarantine" / s.path / "incident.json"
        require(
            final is not None
            and final[s]["state"] == "audited_pending"
            and path.exists()
        )
        if rows[s]["backend"] == "local":
            return
        # DinD may be retired without a patch only when its original receipt
        # proves cleanup and the missing export was independently reconciled.
        from benchmarks.traj2task.replay import missing_export

        require(
            s.dataset == "traj2task"
            and rows[s]["backend"] == "dind"
            and run_id == active["answer", s]
            and not (root / s.path / "answer.json").exists()
            and final[s]["review"].get("run") == run_id
            and final[s]["review"] == missing_export(root, s, read(path)["incident"])
        )

    for rid, r in recs.items():
        folder = root / "runs" / rid
        require(states.get(rid) in TERMINAL and (folder / "settled.json").exists())
        for cid in r["ids"]:
            if not (
                (folder / (cid + ".validated.json")).exists()
                or (folder / (cid + ".released.json")).exists()
            ):
                s = ledger.Sample(**r["inputs"][cid]["sample"])
                pending_without_answer(s, rid)

    def verify_settlement(s):
        ans_path = root / s.path / "answer.json"
        if not ans_path.exists():
            pending_without_answer(s, active.get(("answer", s)))
            return
        answer = read(ans_path)
        require(active["answer", s] == answer["identity"]["run"])

        def settled(proof, kind):
            archive, _ = original(root, s, proof, kind)
            receipt = archive["receipt"]
            if receipt.get("execution_env") == "dind":
                require(receipt.get("kill_ok") is True)

        settled(answer["artifacts"], "answer")
        verified = root / s.path / "verification.json"
        if ("verify", s) in active:
            proof = read(verified)
            require(proof["identity"]["run"] == active["verify", s])
            settled(proof, "verify")
        elif verified.exists():
            from .archive import packet

            require(rows[s]["backend"] == "fc")
            hashes = read(verified)["hashes"]
            require(
                all(
                    sha((packet(root, s, "verify") / "verified" / name).read_bytes())
                    == digest
                    for name, digest in hashes.items()
                )
            )

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(verify_settlement, rows))
    require(
        all(read(p).get("termination_http") == 404 for p in root.rglob("sandbox.json"))
    )
    if fc:
        require(
            not any(
                m["backend"] == "fc"
                for r in peers.values()
                for m in r["inputs"].values()
            )
        )
        cloud("retire", root, datasets=fc)
    else:
        require(not list(root.glob("resources/*/templates.json")))
        if not (root / "retirement.json").exists():
            freeze(
                root / "retirement.json",
                dict(
                    at=abra.now(),
                    readback=True,
                    readback_at=observed_at,
                    outside_active=len(unknown)
                    if strict(c) or c.get("monitor_inventory")
                    else None,
                    cloud_delete_calls=0,
                ),
            )
