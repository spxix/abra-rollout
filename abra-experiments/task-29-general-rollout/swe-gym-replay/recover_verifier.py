"""One new verifier only for proven platform creation failures, never a new answer."""

from regrade import *


def attempt(r, clear):
    z = ledger.Sample("swe_gym", r.name.split("-")[-1], 1)
    with ledger.locked(r):
        if (r / "settled.json").exists():
            return
        (first,) = r.glob("runs/*/receipt.json")
        rec = read(first)
        rid = rec["run_id"]
        q = abra.cli("status", rid, "--json")
        require(q["status"] in TERMINAL and q["cleanup"]["state"] == "completed")
        (t,) = q["result"]
        require(
            rec["kind"] == "verify"
            and rec["ids"] == [t["id"]]
            and not t["stats"]["model"]["calls"]
            and t["state"] == "failed"
        )
        path = archive.packet(r, z, "verify") / rid / "archive.json"
        raw = read(path)["receipt"]
        require(
            raw["initialization"]["failed_stage"] == "create"
            and raw["kill_ok"]
            and not raw.get("model_requests")
        )
        require(
            not raw.get("verifier_files")
            and not (r / z.path / "verification.json").exists()
        )
        require(not (first.parent / (t["id"] + ".validated.json")).exists())
        proof = dict(
            run=rid,
            session=t["sessionId"],
            task=t["taskId"],
            receipt=sha(first.read_bytes()),
            archive=sha(path.read_bytes()),
            cleanup="completed",
            model_calls=0,
            failure="sandbox_create",
            error_sha256=sha(t["error"].encode()),
            retry_limit=1,
        )
        freeze(r / "initialization.json", proof)
        second = r / "attempts" / (r.name + "-2")
        hashes = read(r / z.path / "verify-ready.json")
        require(rec["inputs"][t["id"]]["files"] == hashes)
        data = declared(archive.inputs(r, z, "verify", "dind"), hashes)
        for k, v in data.items():
            write(archive.inputs(second, z, "verify", "dind") / k, v)
        declared(archive.inputs(second, z, "verify", "dind"), hashes)
        freeze(second / z.path / "verify-ready.json", hashes)
        for name in ("config.json", "schedule.json", "origin.json"):
            write(second / name, (r / name).read_bytes())
        require(room() > 0)
        work((second, z), clear)
        result = read(second / "settled.json")
        require(result["identity"]["run"] != rid and not result["model_calls"])
        freeze(
            r / "settled.json",
            dict(result, attempt=2, first_failure=sha(encoded(proof))),
        )


def recover():
    import swe_release

    configure()
    verify_source()
    clear = abra.preflight(CFG)
    analysis_host.configure(CFG)
    with ledger.locked(BASE / "recovery"):
        pending = []
        for p in OUT.glob("*/runs/*/receipt.json"):
            r = p.parents[2]
            if (r / "settled.json").exists():
                continue
            z = ledger.Sample("swe_gym", r.name.split("-")[-1], 1)
            path = archive.packet(r, z, "verify") / p.parent.name / "archive.json"
            if (
                path.exists()
                and read(path)["receipt"].get("initialization", {}).get("failed_stage")
                == "create"
            ):
                pending.append(r)
        if not pending:
            return
        obs = swe_release.inventory()
        require(sum(obs["active"].values()) + len(pending) <= 288)
        for r in pending:
            attempt(r, clear)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        recover()
    except Exception as e:
        failure(e)
        sys.exit(1)
