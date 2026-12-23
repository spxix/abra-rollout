"""Recover an absent, HTTP 413 verification only. Preserve all tests and guest budgets."""

import json, os, sys, shlex, traceback
from pathlib import Path
from batch import read, sha, encoded, freeze, require, root_for, campaign, ledger
from core import controller, scheduler, grade, allocation, archive
from core.files import write, declared
from backends import abra, analysis_host
from benchmarks import contests

original = contests.verify_input
acquire = allocation.acquire
PART = 24 * 1024**2


def split(data, spec, timeout):
    require(
        set(data) == {"input.gz", "testlib.h", "runner.py"}
        and spec["command"] == "python3 /tests/runner.py"
    )
    require(
        spec["files"]
        == {k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()}
    )
    raw = data["input.gz"]
    parts = {
        f"suite-{i // PART}.bin": raw[i : i + PART] for i in range(0, len(raw), PART)
    }
    require(1 < len(parts) <= 6 and b"".join(parts.values()) == raw)
    sent = {k: v for k, v in data.items() if k != "input.gz"} | parts
    command = (
        "import pathlib,hashlib,sys;root=pathlib.Path('/tests');"
        f"parts=[root/k for k in {list(parts)!r}];data=b''.join(f.read_bytes() for f in parts);"
        f"hashlib.sha256(data).hexdigest()=='{sha(raw)}' or sys.exit(73);"
        "(root/'input.gz').write_bytes(data);[f.unlink() for f in parts]"
    )
    packed = dict(
        spec,
        command="python3 -c " + shlex.quote(command) + " && " + spec["command"],
        files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in sent.items()},
    )
    return sent, packed, timeout


def stage(b, rid):
    c = read(b / "config.json")
    analysis_host.configure(c)
    abra.preflight(c)
    folder = b / "verify-transport" / rid
    old_path = b / "unaccepted" / rid
    require(read(b / "pause-controller")["run"] == rid)
    rec = (
        read(old_path / "receipt.json")
        if old_path.exists()
        else abra.reconcile_absent(b, c, rid)
    )
    path = old_path if old_path.exists() else b / "runs" / rid
    require(
        rec["kind"] == "verify"
        and any(
            read(f).get("statuses") == ["413"]
            and read(f).get("checked_absence")
            and not read(f)["accepted"]
            for f in path.glob("submit-*.json")
        )
    )
    (cid,) = rec["ids"]
    s = ledger.Sample(**rec["inputs"][cid]["sample"])
    require(s.dataset == "contests" and s.index == 1)
    meta = ledger.manifest(b, campaign.BASE)[s]
    require(
        all(
            not (b / s.path / key).exists()
            for key in ("score.json", "verification.json")
        )
    )
    answer = read(b / s.path / "answer.json")["artifacts"]
    a, files = grade.original(b, s, answer, "answer")
    ref = (archive.material(b, s) / "reference.json").read_bytes()
    require(sha(ref) == meta["reference"])
    data, spec, t = original(grade.SOURCES, s.case, json.loads(ref), a, files)
    before = rec["inputs"][cid]["files"]
    inputs = archive.inputs(b, s, "verify", "dind")
    keep = inputs.with_name("inputs-" + rid)
    raw = declared(keep if keep.exists() else inputs, before)
    full = json.loads(raw["task_spec.json"])
    require(
        full["verification"] == spec
        and full["timeout_sec"] == t
        and full["mode"] == "verify"
        and not full["allow_internet"]
    )
    require(all(raw[k] == v for k, v in data.items()))
    sent, v, _ = split(data, spec, t)
    after = dict(
        sent,
        **{
            "instruction.md": raw["instruction.md"],
            "task_spec.json": encoded(dict(full, verification=v)),
        },
    )
    hashes = {k: sha(z) for k, z in after.items()}
    stamp = dict(
        run=rid,
        receipt=sha(encoded(rec)),
        status=413,
        archive=answer["archive_sha256"],
        input_bytes=len(data["input.gz"]),
        sample=sha(encoded(vars(s))),
        before=before,
        files=hashes,
        timeout=t,
        adapter=sha(Path(__file__).read_bytes()),
    )
    freeze(folder / "transport.json", stamp)
    if not old_path.exists():
        require(abra.reconcile_absent(b, c, rid) == rec)
        old_path.parent.mkdir(mode=0o700, exist_ok=True)
        path.rename(old_path)
    ready = b / s.path / "verify-ready.json"
    if not (folder / "verify-ready.json").exists():
        require(read(ready) == before)
        ready.rename(folder / "verify-ready.json")
    if not keep.exists():
        inputs.rename(keep)
    for k, z in after.items():
        write(inputs / k, z)
    declared(inputs, hashes)
    freeze(ready, hashes)
    freeze(folder / "staged.json", dict(proof=sha(encoded(stamp))))
    print(
        abra.now(), b.name, "staged", len(data["input.gz"]), len(sent) - 2, flush=True
    )


def run(b):
    proofs = {}
    for p in (b / "verify-transport").glob("*/transport.json"):
        x = read(p)
        old = b / "unaccepted" / x["run"]
        require(
            sha((old / "receipt.json").read_bytes()) == x["receipt"]
            and read(p.parent / "staged.json")["proof"] == sha(p.read_bytes())
        )
        require(x["adapter"] == sha(Path(__file__).read_bytes()) and x["status"] == 413)
        proofs[x["sample"]] = x
    require(proofs)

    def cold(src, cid, ref, a, files):
        built = original(src, cid, ref, a, files)
        key = sha(encoded(vars(ledger.Sample("contests", cid, 1))))
        if key not in proofs:
            return built
        z = proofs[key]
        require(sha(built[0]["input.gz"]) == z["before"]["input.gz"])
        sent, v, t = split(*built)
        require(
            all(sha(f) == z["files"][k] for k, f in sent.items()) and t == z["timeout"]
        )
        return sent, v, t

    def retain_one(batch, snapshot=None, *, done=False):
        # The normal supervisor has drained this failed shard. Its one verifier
        # remains in the shared ledger and no answer slot can be granted.
        require(batch == b)
        if not done:
            cap = scheduler.capacity(campaign.experiment(b.parent), b.name, 0)
            require(cap["verification_slots"] == 1 and cap["sandbox_slots"] == 1)
            allocation.grant(b.parent, {b.name: cap})
        return acquire(batch, snapshot, done=done)

    rows = ledger.manifest(b, campaign.BASE)
    require(all((b / s.path / "answer.json").is_file() for s in rows))
    require(not sum(read(b / "status.json")["waiting"].values()))
    contests.verify_input = cold
    allocation.acquire = retain_one
    try:
        marker = b / "pause-controller"
        if marker.exists():
            require(read(marker)["run"] in [x["run"] for x in proofs.values()])
            marker.unlink()
        if not scheduler.finished(scheduler.snapshot(b)):
            controller.run(b)
        require(scheduler.finished(scheduler.snapshot(b)))
        campaign.certify(b)
    finally:
        contests.verify_input = original
        allocation.acquire = acquire


if __name__ == "__main__":
    os.umask(0o077)
    try:
        r = root_for(int(sys.argv[1]))
        b = r / (r.name + "-contests")
        with ledger.locked(b):
            if (b / "pause-controller").exists():
                stage(b, read(b / "pause-controller")["run"])
            run(b)
        scheduler.call(b, "report")
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(x.filename).name, x.lineno)
                for x in traceback.extract_tb(exc.__traceback__)
            ],
            flush=True,
        )
        sys.exit(1)
