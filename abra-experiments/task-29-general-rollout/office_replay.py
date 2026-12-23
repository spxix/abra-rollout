"""Model-free replay for OfficeRL rule resources absent from the frozen verification ZIP."""

import io, json, os, sys, time, traceback, zipfile
from functools import lru_cache
from pathlib import Path

from batch import root_for, read, sha, encoded, freeze, require, ledger, campaign, T28
from backends import abra, analysis_host
from core import allocation, archive, controller, build, grade, replay, scheduler
from core.errors import InconclusiveVerifier
from core.files import write, declared
from admit import archive as publisher

previous = replay.recorded_verification


@lru_cache
def resources(original):
    from benchmarks import office_rl

    require(sha(original) == read(office_rl.LOCK)["verifier_files"]["rules.zip"])
    buf = io.BytesIO(original)
    counts = {}
    with publisher("office_rl") as src, zipfile.ZipFile(buf, "a") as out:
        for m in src:
            if (
                not m.isfile()
                or "/officerl_rules/" not in m.name
                or "/tests/" in m.name
            ):
                continue
            name = m.name.split("/", 1)[1]
            require(name.startswith("officerl_rules/") and ".." not in Path(name).parts)
            if name.endswith(".py"):
                require(out.read(name) == src.extractfile(m).read())
            elif name.endswith((".xsd", ".txt")):
                raw = src.extractfile(m).read()
                require(name not in out.namelist())
                out.writestr(
                    zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED
                )
                counts[name] = sha(raw)
    require(len(counts) == 32)
    return buf.getvalue(), counts


def directory(b, s):
    return (
        b.parent
        / "checks"
        / "office-replay"
        / (b.parent.name + "-" + sha(encoded(vars(s)))[:16])
    )


def inputs(b, s):
    before = read(b / s.path / "verify-ready.json")
    source = archive.inputs(b, s, "verify", "dind")
    data = declared(source, before)
    spec = json.loads(data["task_spec.json"])
    require(
        spec["execution_env"] == "dind"
        and spec["mode"] == "verify"
        and not spec["allow_internet"]
        and spec["timeout_sec"] == 600
    )
    require(sha(encoded(spec)) == before["task_spec.json"])
    pkg, extra = resources(data["rules.zip"])
    data["rules.zip"] = pkg
    spec["verification"]["files"]["rules.zip"]["sha256"] = sha(pkg)
    data["task_spec.json"] = encoded(spec)
    return data, extra


def reproduced(b, s):
    proof = read(b / s.path / "verification.json")
    receipt, results = grade.original(b, s, proof, "verify")
    require(not receipt["receipt"]["verifier_issues"])
    detail = json.loads(results["result.json"])
    return (
        isinstance(detail, dict)
        and detail.get("error") == "RuntimeError"
        and detail.get("stage") == "check-0"
        and detail.get("line") == 52
    )


def verify(b, s, meta, mod, ref, a, files):
    try:
        return previous(b, s, meta, mod, ref, a, files)
    except InconclusiveVerifier as exc:
        if (
            s.dataset != "office_rl"
            or exc.tag != "invalid_test_results"
            or not reproduced(b, s)
        ):
            raise
    folder = directory(b, s)
    data, _ = inputs(b, s)
    hashes = {k: sha(v) for k, v in data.items()}
    require(read(folder / s.path / "verify-ready.json") == hashes)
    spec = json.loads(data["task_spec.json"])
    require(declared(archive.inputs(folder, s, "verify", "dind"), hashes) == data)
    proof = read(folder / s.path / "verification.json")
    rid = proof["identity"]["run"]
    rec = read(folder / "runs" / rid / "receipt.json")
    (cid,) = rec["ids"]
    require(
        rec["kind"] == "verify"
        and rec["inputs"][cid]["sample"] == vars(s)
        and rec["inputs"][cid]["files"] == hashes
    )
    require(read(folder / "runs" / rid / (cid + ".validated.json")) == proof)
    receipt, logs = grade.original(folder, s, proof, "verify")
    v = receipt["receipt"]
    require(v["verification"] == spec["verification"] and v["kill_ok"] is True)
    return dict(
        mod.verified(logs, files, v["verifier_issues"]), origin="independent_replay"
    )


def run(b, s, meta):
    folder = directory(b, s)
    incident = b / "quarantine" / s.path / "incident.json"
    require(
        read(incident)["incident"]["stage"] == "grade"
        and read(incident)["sample"] == vars(s)
    )
    require(not (b / s.path / "score.json").exists() and reproduced(b, s))
    c = read(b / "config.json")
    schedule = read(b / "schedule.json")
    analysis_host.configure(c)
    require(build.verified(b.parent, c["commit"]) == c["image"])
    answer = read(b / s.path / "answer.json")
    grade.original(b, s, answer["artifacts"], "answer")
    data, extra = inputs(b, s)
    hashes = {k: sha(v) for k, v in data.items()}
    clear = abra.preflight(c)
    freeze(folder / "config.json", c)
    freeze(folder / "schedule.json", schedule)
    for k, v in data.items():
        write(archive.inputs(folder, s, "verify", "dind") / k, v)
    freeze(folder / s.path / "verify-ready.json", hashes)
    runtime = read(b.parent / "runtime.json")
    require(runtime["commit"] == c["commit"] and runtime["image"] == c["image"])
    if not controller.receipts(folder):
        require(
            len(
                [
                    p
                    for p in b.glob("runs/*/receipt.json")
                    if read(p)["kind"] == "verify"
                    and any(i["sample"] == vars(s) for i in read(p)["inputs"].values())
                ]
            )
            == 1
        )
        freeze(
            folder / "preflight.json",
            dict(
                owner=c["owner"],
                commit=c["commit"],
                image=c["image"],
                account_cleared={k: len(v) for k, v in clear.items()},
                publisher=read(T28 / "sources/office_rl/git.json")["sha256"],
                added=extra,
                original=read(b / s.path / "verify-ready.json"),
                replay=hashes,
                answer=answer["artifacts"]["archive_sha256"],
                first=read(b / s.path / "verification.json")["identity"],
                code=sha(Path(__file__).read_bytes()),
            ),
        )
    metadata, payload = controller.request(
        folder, {s: meta}, [s], "verify", c, schedule, clear
    )
    rec, item, _ = build.run(folder, c, "verify", metadata, payload)
    proof = archive.capture(folder, rec, item)
    archive.validate(folder, rec, item, proof)
    result = grade.evaluate(b, s, meta, verify=verify)
    require(result["origin"] == "independent_replay" and result["score"] in (0, 1))
    freeze(
        b / s.path / "adjudication.json",
        dict(
            sample=vars(s),
            identity=answer["identity"],
            manifest=read(b / "manifest.sha256"),
            incident_sha256=sha(incident.read_bytes()),
            reference=meta["reference"],
            answer_sha256=sha((b / s.path / "answer.json").read_bytes()),
            archive_sha256=answer["artifacts"]["archive_sha256"],
            additional_generation=0,
            verification=proof["identity"],
            proof=sha(encoded(proof)),
            result=result,
        ),
    )
    freeze(
        folder / "settled.json",
        dict(
            identity=proof["identity"],
            validated=sha(encoded(proof)),
            terminal=True,
            kill_ok=True,
            model_calls=0,
            score=result["score"],
        ),
    )
    print(
        abra.now(),
        folder.name,
        "verified",
        proof["identity"]["run"],
        result["score"],
        flush=True,
    )


def office(n):
    r = root_for(n)
    b = r / (r.name + "-office")
    while not scheduler.finished(scheduler.snapshot(b)):
        time.sleep(20)
    if not scheduler.snapshot(b)["quarantined"]:
        return
    time.sleep(6)
    with ledger.locked(b):
        rows = ledger.manifest(b, campaign.BASE, archived=True)
        failed = [
            s for s in rows if (b / "quarantine" / s.path / "incident.json").is_file()
        ]
        require(
            all(
                (b / s.path / "answer.json").exists()
                and read(b / "quarantine" / s.path / "incident.json")["incident"][
                    "stage"
                ]
                == "grade"
                for s in failed
            )
        )
        for s in failed:
            if s.dataset != "office_rl" or not reproduced(b, s):
                continue
            # The original office worker has drained. Keep the same shard's independent
            # verification slot charged through the fresh guest's terminal readback.
            lane = dict(allocation.ZERO, verification_slots=1, sandbox_slots=1)
            with allocation.transaction(r) as (state, limits):
                rec = state[b.name]
                require(allocation.charge(rec) in (allocation.ZERO, lane))
                rec["retained"] = lane
                require(
                    all(v <= limits[k] for k, v in allocation.totals(state).items())
                )
            run(b, s, rows[s])
            with allocation.transaction(r) as (state, _):
                require(state[b.name]["retained"] == lane)
                state[b.name]["retained"] = allocation.ZERO
        # The isolated audit process replays the same publisher verdict a second
        # time, including all normal wire, answer, reference and artifact checks.
        replay.recorded_verification = verify
        try:
            campaign.certify(b)
        finally:
            replay.recorded_verification = previous
    scheduler.call(b, "report")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        office(int(sys.argv[1]))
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
