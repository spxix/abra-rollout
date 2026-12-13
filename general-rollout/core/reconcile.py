"""Explicit recovery keeps the original receipt and binds each exception to evidence."""

from backends import abra
from backends.cloud import cloud
from . import ledger
from .inventory import strict
from .controller import owners, receipts, request, activate_mode
from .dispatch import TERMINAL, external_runs
from .files import freeze, read, sha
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


def release(root, evidence):
    rows = ledger.manifest(root, BASE)
    recs = receipts(root)
    e = read(evidence)
    rid = e["run"]
    cid = e["id"]
    r = recs[rid]
    kind = r["kind"]
    s = ledger.Sample(**r["inputs"][cid]["sample"])
    require(owners(root, recs, rows)[kind, s] == rid)
    require(
        e["infra_confirmed"] is True
        and e["failure"]
        in (
            "eviction",
            "oom",
            "image_pull",
            "daemon",
            "unrecoverable_guest",
            "verification_environment",
        )
    )
    proof = (root / e["proof"]).resolve()
    require(
        proof.is_relative_to(root)
        and proof.is_file()
        and sha(proof.read_bytes()) == e["sha256"]
    )
    status = abra.cli("status", rid, "--json")
    require(status["runId"] == rid and status["status"] in TERMINAL)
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
    if kind == "verify" and verified.exists():
        verified.rename(folder / (cid + ".superseded.json"))
    freeze(folder / (cid + ".released.json"), e)


def retire(root, metrics):
    activate_mode(root, read(root / "config.json"))
    from .decisions import effective

    rows = ledger.manifest(root, BASE)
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
    if strict(c) or c.get("monitor_inventory"):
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
    require(not unknown)
    for rid, r in recs.items():
        folder = root / "runs" / rid
        require(states.get(rid) in TERMINAL and (folder / "settled.json").exists())
        for cid in r["ids"]:
            require(
                (folder / (cid + ".validated.json")).exists()
                or (folder / (cid + ".released.json")).exists()
            )
    for s in rows:
        answer = read(root / s.path / "answer.json")
        require(active["answer", s] == answer["identity"]["run"])
        from .grade import original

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
    require(
        all(read(p).get("termination_http") == 404 for p in root.rglob("sandbox.json"))
    )
    fc = sorted({s.dataset for s, m in rows.items() if m["backend"] == "fc"})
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
                dict(at=abra.now(), readback=True, cloud_delete_calls=0),
            )
