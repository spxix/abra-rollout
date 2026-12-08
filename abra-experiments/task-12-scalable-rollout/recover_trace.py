"""Paused migration. Preserve the original freeze and replay only the unscored archive."""

import gzip, io, json, os, zipfile
from execute import D, G, archive, ledger, read, encoded, freeze, write, sha, abra
from core import trajectories
from verify_export import check

r = D / "task12-formal"


def migrate():
    old = read(r / "runtime.json")
    folder = r / "recovery" / old["manifest"]
    m = read(r / "manifest.json")
    versions = ledger.snapshot(G, [G / p for p in m["versions"]])
    changed = [k for k, v in versions.items() if m["versions"][k] != v]
    if not changed:
        return
    check(changed == ["core/trajectories.py"], "only trace validation")
    ledger.manifest(r, G, historical=True)
    for name in (
        "manifest.json",
        "manifest.sha256",
        "runtime.json",
        "checkpoint.json",
        "report.json",
        "report-samples.json",
        "status.json",
    ):
        if (r / name).exists():
            write(folder / name, (r / name).read_bytes())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for path, digest in sorted(versions.items()):
            raw = (G / path).read_bytes()
            check(sha(raw) == digest, "source")
            z.writestr(zipfile.ZipInfo(path), raw, compress_type=zipfile.ZIP_DEFLATED)
    digest = sha(buf.getvalue())
    path = "runtime/" + digest + ".zip"
    write(D / path, buf.getvalue())
    new = encoded(dict(m, versions=versions))
    freeze(
        folder / "transition.json",
        dict(
            at=abra.now(),
            changed=changed,
            prior=old["manifest"],
            next=sha(new),
            progress=sha((r / "progress.jsonl").read_bytes()),
        ),
    )
    if (r / "checkpoint.json").exists():
        (r / "checkpoint.json").rename(folder / "original-checkpoint.json")
    write(r / "manifest.json", new, replace=True)
    write(r / "manifest.sha256", encoded(sha(new)), replace=True)
    write(
        r / "runtime.json",
        encoded(dict(old, manifest=sha(new), snapshot=path, sha256=digest)),
        replace=True,
    )
    ledger.manifest(r, G)


def recover():
    hold = r / "holds/automation"
    problem = read(hold)
    rid, cid = problem["target"].split("/")
    run = r / "runs" / rid
    s = ledger.Sample(**read(run / "receipt.json")["inputs"][cid]["sample"])
    check(
        problem["stage"] == "audit" and not (r / s.path / "answer.json").exists(),
        "unscored",
    )
    dest = archive.packet(r, s, "answer") / rid
    p = dest / "archive.json"
    proof_path = run / (cid + ".archive.json")
    backup = dest / "before-recovery"
    public = r / "recovery" / rid / cid
    for path in (p, proof_path):
        if not (backup / path.name).exists():
            write(backup / path.name, path.read_bytes())
    a = read(backup / p.name)
    proof = read(backup / proof_path.name)
    check(
        proof["archive_sha256"] == sha((backup / p.name).read_bytes())
        and a.get("trace_error") == "invalid_trajectory",
        "original",
    )
    trace = json.loads(gzip.decompress((dest / "incomplete.json.gz").read_bytes()))
    receipt = a["receipt"]
    check(
        receipt["step_limit_reached"]
        and receipt["steps"] == receipt["max_steps"]
        and receipt["export_ok"]
        and trace["interrupted"],
        "step limit",
    )
    trajectories.validate(trace)
    check(
        all(
            sha((dest / "files" / k).read_bytes()) == v
            for k, v in proof["files"].items()
        ),
        "artifacts",
    )
    ref = public / "ref.json"
    if not ref.exists():
        freeze(ref, trajectories.store(archive.material(r, s).parents[1], trace))
    check(
        trajectories.load(archive.material(r, s).parents[1], read(ref)) == trace,
        "trace",
    )
    a.pop("trace_error")
    a["trajectory"] = read(ref)
    write(p, encoded(a), replace=True)
    new = dict(proof, archive_sha256=sha(p.read_bytes()))
    write(proof_path, encoded(new), replace=True)
    freeze(
        public / "replay.json",
        dict(
            sample=vars(s),
            identity=proof["identity"],
            original=proof["archive_sha256"],
            recovered=new["archive_sha256"],
            files=proof["files"],
            unexecuted=sum(
                len(x.get("unexecuted_at_stop", [])) for x in trace["sessions"]
            ),
        ),
    )
    hold.rename(public / "original-hold.json")


if __name__ == "__main__":
    os.umask(0o077)
    with ledger.locked(r):
        check((r / "pause-controller").exists(), "paused")
        migrate()
        recover()
        (r / "pause-controller").unlink()
