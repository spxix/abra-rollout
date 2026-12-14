"""Replay an unaccepted DeepCoder verification with a losslessly packed attachment.

The verifier receives the same input.json and runner.py in the same offline guest.
Only a confirmed HTTP 413 on an absent verification run enables this transport.
"""

import gzip
import json
import os
from pathlib import Path
import shlex
import sys
from contextlib import contextmanager

from series import root_for, need, fail, read, digest, freeze, encoded, sha, protect
from core import archive, controller, grade, ledger, campaign, allocation
from core.files import declared, write
from backends import abra, analysis_host
from benchmarks import deepcoder


def packed(data, spec, timeout):
    need(set(data) == {"input.json", "runner.py"} and timeout == 1800)
    need(spec["command"] == "python3 /tests/runner.py")
    need(
        spec["files"]
        == {k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()}
    )
    raw = data["input.json"]
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    need(gzip.decompress(compressed) == raw)
    # Check before writing. A bad stream cannot reach the original test command.
    unpack = (
        "import gzip,hashlib,pathlib,sys;path=pathlib.Path('/tests/input.json.gz');"
        "data=gzip.decompress(path.read_bytes());"
        f"hashlib.sha256(data).hexdigest()=='{sha(raw)}' or sys.exit(73);"
        "path.with_suffix('').write_bytes(data);path.unlink()"
    )
    shipped = {"input.json.gz": compressed, "runner.py": data["runner.py"]}
    verify = dict(
        spec,
        command="python3 -c " + shlex.quote(unpack) + " && " + spec["command"],
        files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in shipped.items()},
    )
    return shipped, verify, timeout


def read_absence(b, rid):
    c = read(b / "config.json")
    abra.preflight(c)
    old = abra.reconcile_absent(b, c, rid)
    need(old["kind"] == "verify" and len(old["ids"]) == 1)
    run = b / "runs" / rid
    failure = read(run / "diagnostic-3.json")
    need(
        failure["run"] == rid
        and failure["code"] == ["413"]
        and "input" in failure["error"]
    )
    need(not any(z["runId"] == rid for z in abra.cli("list", "--all")))
    slots = allocation.charge(read(b.parent / "allocation.json")[b.name])
    need(
        rid in read(b / "status.json")["reserved_runs"]
        and slots["verification_slots"] > 0
    )
    return old


def original_data(b, old):
    (cid,) = old["ids"]
    s = ledger.Sample(**old["inputs"][cid]["sample"])
    need(s.dataset == "deepcoder" and s.index == 1)
    meta = ledger.manifest(b, campaign.BASE, archived=True)[s]
    cfg = read(b / "config.json")
    analysis_host.configure(cfg)
    record = read(b / s.path / "answer.json")
    proof = record["artifacts"]
    need(record["sample"] == vars(s) and proof["identity"] == record["identity"])
    a, files = grade.original(b, s, proof, "answer")
    ref = (archive.material(b, s) / "reference.json").read_bytes()
    need(sha(ref) == meta["reference"])
    data, spec, timeout = deepcoder.verify_input(
        grade.SOURCES, s.case, json.loads(ref), a, files
    )
    return s, proof, data, spec, timeout


def stage(b, rid):
    protect()
    need(
        b == root_for(1) / "t15-b01-text" and read(b / "pause-controller")["run"] == rid
    )
    need(read(b / "config.json")["source_commit"] == campaign.source_version())
    former = b / "unaccepted" / rid
    old = read(former / "receipt.json") if former.exists() else read_absence(b, rid)
    s, proof, data, spec, timeout = original_data(b, old)
    orig = old["inputs"][old["ids"][0]]["files"]
    work = archive.packet(b, s, "verify")
    initial = work / ("inputs-" + rid)
    ready = b / s.path / "verify-ready.json"
    versions = b / "verify-transport" / rid
    need(
        not (b / s.path / "verification.json").exists()
        and not (b / s.path / "score.json").exists()
    )
    src = initial if initial.exists() else work / "inputs"
    raw = declared(src, orig)
    full = json.loads(raw["task_spec.json"])
    need(
        full["verification"] == spec
        and full["timeout_sec"] == timeout
        and full["mode"] == "verify"
        and full["allow_internet"] is False
        and all(data[k] == raw[k] for k in data)
    )
    newer, verify, _ = packed(data, spec, timeout)
    updated = {
        **newer,
        "instruction.md": raw["instruction.md"],
        "task_spec.json": encoded(dict(full, verification=verify)),
    }
    hashes = {k: sha(v) for k, v in updated.items()}
    need(len(newer["input.json.gz"]) < len(data["input.json"]))
    log = dict(
        run=rid,
        batch=b.name,
        kind="verify",
        absent=True,
        status=413,
        original_receipt=sha(encoded(old)),
        archive=proof["archive_sha256"],
        input_sha256=sha(data["input.json"]),
        source_bytes=len(data["input.json"]),
        gzip_bytes=len(newer["input.json.gz"]),
        sample=sha(encoded(vars(s))),
        files=hashes,
        adapter=digest(Path(__file__)),
        original_files=orig,
        timeout=timeout,
    )
    print(
        "transport",
        log["sample"][:12],
        log["source_bytes"],
        log["gzip_bytes"],
        flush=True,
    )
    freeze(versions / "transport.json", log)
    if not former.exists():
        need(abra.reconcile_absent(b, read(b / "config.json"), rid) == old)
        former.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        (b / "runs" / rid).rename(former)
    need(read(former / "receipt.json") == old)
    if not (versions / "verify-ready.json").exists():
        need(read(ready) == orig)
        ready.rename(versions / "verify-ready.json")
    if not initial.exists():
        src.rename(initial)
    for k, v in updated.items():
        write(work / "inputs" / k, v)
    declared(work / "inputs", hashes)
    freeze(ready, hashes)
    freeze(
        versions / "staged.json",
        dict(
            attempts=len(list(former.glob("submit-*"))),
            proof=digest(versions / "transport.json"),
        ),
    )


@contextmanager
def transport(b):
    """Only extend the input builder. Retain the framework's full receipt and replay checks."""
    original = deepcoder.verify_input
    allowed = {}
    for p in (b / "verify-transport").glob("*/transport.json"):
        r = read(p)
        need(
            r["adapter"] == digest(Path(__file__))
            and r["batch"] == b.name
            and read(p.parent / "staged.json")["proof"] == digest(p)
        )
        old = b / "unaccepted" / r["run"]
        need(
            digest(old / "receipt.json") == r["original_receipt"]
            and read(old / "diagnostic-3.json")["code"] == ["413"]
        )
        allowed[r["sample"]] = r
    if not allowed:
        yield
        return

    def create(src, cid, ref, a, files):
        data, spec, timeout = original(src, cid, ref, a, files)
        key = sha(encoded(vars(ledger.Sample("deepcoder", cid, 1))))
        if key not in allowed:
            return data, spec, timeout
        log = allowed[key]
        need(sha(data["input.json"]) == log["input_sha256"])
        shipped, v, t = packed(data, spec, timeout)
        need(all(sha(buf) == log["files"][name] for name, buf in shipped.items()))
        return shipped, v, t

    deepcoder.verify_input = create
    try:
        yield
    finally:
        deepcoder.verify_input = original


if __name__ == "__main__":
    os.umask(0o077)
    try:
        b = root_for(1) / "t15-b01-text"
        rid = "e1f718dd-0e8b-4947-96f5-3251f894c06a"
        with ledger.locked(b):
            action = sys.argv[1]
            if action == "stage":
                stage(b, rid)
            elif action == "run":
                need((b / "verify-transport" / rid / "staged.json").exists())
                with transport(b):
                    marker = b / "pause-controller"
                    if marker.exists():
                        need(read(marker)["run"] == rid)
                        marker.unlink()
                    controller.run(b)
            elif action == "certify":
                with transport(b):
                    campaign.certify(b)
            else:
                raise ValueError("phase")
        print(abra.now(), action, "done", flush=True)
    except Exception as exc:
        fail(exc)
