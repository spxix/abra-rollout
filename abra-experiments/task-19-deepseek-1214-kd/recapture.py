"""Re-read a stationary delivery after an incomplete first journal snapshot."""

import os
from records import require, MAIN, CHECKS, ledger, read, freeze, sha, encoded
from core import controller, archive
from backends import abra, analysis_host


def recover(path):
    incident = read(path)
    s = ledger.Sample(**incident["sample"])
    stage, who, b = incident["incident"]["key"]
    rid, cid = who.split("/")
    require(
        stage == "audit"
        and b == s.dataset
        and path == MAIN / "quarantine" / s.path / "incident.json"
    )
    run = MAIN / "runs" / rid
    rec = controller.receipts(MAIN)[rid]
    meta = rec["inputs"][cid]
    require(
        rec["kind"] == "answer"
        and meta["sample"] == vars(s)
        and meta["backend"] == "local"
    )
    old = run / (cid + ".archive.json")
    out = CHECKS / "recapture" / rid / cid
    raw = archive.packet(MAIN, s, "answer") / rid / "archive.json"
    proof = read(old)
    require(not proof["source"] and proof["archive_sha256"] == sha(raw.read_bytes()))
    first = read(raw)
    require(
        first["trace_error"]
        and not first.get("source")
        and not first.get("answer_sha256")
        and not proof["files"]
    )
    require(
        not (MAIN / s.path / "answer.json").exists()
        and not (MAIN / s.path / "score.json").exists()
        and not (run / (cid + ".validated.json")).exists()
    )
    r = abra.cli("status", rid, "--json")
    (item,) = [x for x in (r.get("result") or r["progress"]["cases"]) if x["id"] == cid]
    require(
        r["runId"] == rid
        and item["state"] == "completed"
        and item["sessionId"] == proof["identity"]["session"]
        and item["taskId"] == proof["identity"]["task"]
    )
    spec = read(archive.inputs(MAIN, s, "answer", meta["backend"]) / "task_spec.json")
    req = dict(
        root=analysis_host.sessions(read(MAIN / "config.json")),
        index_only=True,
        spec=spec,
        files=meta["files"],
        **{k: item.get(k) for k in ("sessionId", "taskId", "executionId")},
    )
    current = archive.fetch([req])[0]
    require(
        current["receipt"] == first["receipt"]
        and current.get("source")
        and current.get("answer_sha256")
        and not current.get("trace_error")
        and not current["ready_conflict"]
    )
    freeze(out / "initial-proof.json", proof)
    freeze(out / "incident.json", incident)
    freeze(raw.with_name("initial-incomplete.json"), first)
    raw.unlink()
    old.unlink()
    try:
        result = archive.capture(MAIN, rec, item)
        require(
            result["identity"] == proof["identity"]
            and result["source"] == current["source"]
            and read(raw)["receipt"] == first["receipt"]
            and read(raw)["answer_sha256"] == current["answer_sha256"]
        )
        archive.validate(MAIN, rec, item, result)
    except Exception:
        if not (MAIN / s.path / "answer.json").exists():
            for file in [raw, old]:
                if file.exists():
                    file.rename(file.with_suffix(".recapture"))
            freeze(raw, first)
            freeze(old, proof)
        raise
    freeze(
        out / "verified.json",
        dict(
            at=abra.now(),
            identity=result["identity"],
            initial=proof["archive_sha256"],
            archive=result["archive_sha256"],
            receipt=sha(encoded(current["receipt"])),
            sample=sha(encoded(vars(s))),
            new_answers=0,
        ),
    )
    path.unlink()
    print("recaptured", rid, s.dataset)


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(MAIN):
        require((MAIN / "pause-controller").exists())
        abra.preflight(read(MAIN / "config.json"))
        for file in (MAIN / "quarantine").glob("*/*/*/incident.json"):
            if read(file)["incident"]["key"][0] == "audit":
                recover(file)
