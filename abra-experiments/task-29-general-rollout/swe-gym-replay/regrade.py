"""Model-free, immutable verification of the archived SWE-Gym submissions."""

import csv, io, sys, os, subprocess, importlib.util, time, json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
from functools import lru_cache
from backends import abra, analysis_host
from backends.abra import require
from core import ledger, archive, allocation, controller, build, grade, prepare
from core.files import sha, freeze, encoded, declared, read, write
from core.dispatch import TERMINAL
from core.errors import InconclusiveVerifier
from batch import HERE as D, PRIVATE, WORK
from subscription import failure
from wave import configure

BASE = Path(__file__).resolve().parent
DIAG = D / "swe-gym-diagnosis"
OUT = BASE / "evidence"
TREE = WORK / ".local/task-29-gym"
SOURCE = TREE / "general-rollout/benchmarks/swe_gym"
COMMIT = "32d9ddcce9581aa4aa60583a9708c94c56b04a43"
CFG = read(D / "t29-b11-mix/runtime.json")
spec = importlib.util.spec_from_file_location(
    "benchmarks.swe_gym.protocol_replay", SOURCE / "protocol.py"
)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
PIN = read(SOURCE / "source.json")["verifier_files"]


def verify_source():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=TREE).decode().strip()

    require(
        git("rev-parse", "HEAD") == COMMIT
        and not git("status", "--porcelain", "--", "general-rollout")
    )
    require(
        (SOURCE / "source.json").read_bytes()
        == (prepare.BASE / "benchmarks/swe_gym/source.json").read_bytes()
    )
    require(
        (prepare.BASE / "benchmarks/_repair/__init__.py").read_bytes()
        == (SOURCE.parent / "_repair/__init__.py").read_bytes()
    )
    adapter.publisher()
    control = read(DIAG / "comparison.json")
    table = list(
        csv.reader(io.StringIO((DIAG / "cases.csv").read_text(encoding="utf-8-sig")))
    )
    require(
        len(control["cases"]) == 21
        and control["model_calls"] == 0
        and control["cleanup_completed"] == 63
    )
    require(
        len(table) == 22 and {row[0] for row in table[1:]} == control["cases"].keys()
    )
    require(control["sample_scope"] == sha((DIAG / "evidence/scope.json").read_bytes()))
    for key, x in control["cases"].items():
        require(
            x["original_result_reproduced"]
            and set(x["arms"]) == {"model", "oracle", "nop"}
        )
        for arm, y in x["arms"].items():
            folder = DIAG / "evidence" / ("t29-compare-" + key + "-" + arm)
            require(
                y == read(folder / "settled.json")
                and not y["model_calls"]
                and y["cleanup"] == "completed"
            )
            run = folder / "runs" / y["identity"]["run"]
            rec = read(run / "receipt.json")
            require(
                rec["kind"] == "verify"
                and y["verified"]
                == sha((run / (rec["ids"][0] + ".validated.json")).read_bytes())
            )
    freeze(
        BASE / "version.json",
        dict(
            commit=COMMIT,
            protocol=adapter.VERSION,
            base=CFG["source_commit"],
            publisher=adapter.REVISION,
            tar_sha256=adapter.TARBALL,
            runner=sha((SOURCE / "runner.py").read_bytes()),
            host=sha((SOURCE / "protocol.py").read_bytes()),
            comparison=sha((DIAG / "comparison.json").read_bytes()),
            cases=sha((DIAG / "cases.csv").read_bytes()),
            controller=sha(Path(__file__).read_bytes()),
            abra_commit=CFG["commit"],
            image=CFG["image"],
        ),
    )


@lru_cache(None)
def manifest(b):
    return ledger.manifest(b, prepare.BASE, archived=True)


def setup(b, s):
    loc = b / s.path
    c = read(b / "config.json")
    require(
        all(
            c[k] == CFG[k]
            for k in ("owner", "tenant", "image", "commit", "revision", "source_commit")
        )
    )
    require(build.verified(b.parent, c["commit"]) == c["image"])
    meta = manifest(b)[s]
    require(meta["backend"] == "dind" and s.dataset == "swe_gym" and s.index == 1)
    original = read(loc / "verification.json")
    require(original["platform"] == "completed" and original["usage"]["calls"] == 0)
    rec = read(b / "runs" / original["identity"]["run"] / "receipt.json")
    require(
        rec["kind"] == "verify"
        and all(rec[k] == CFG[k] for k in ("owner", "tenant", "image", "commit"))
    )
    hashes = read(loc / "verify-ready.json")
    require(
        any(
            v["files"] == hashes and v["sample"] == vars(s)
            for v in rec["inputs"].values()
        )
    )
    data = declared(archive.inputs(b, s, "verify", "dind"), hashes)
    require(all(hashes[k] == v for k, v in PIN.items()))
    task = json.loads(data["task_spec.json"])
    require(
        task["mode"] == "verify"
        and task["tools"] == []
        and task["allow_internet"] is False
        and task["execution_env"] == "dind"
        and task["timeout_sec"] == 3600
    )
    require(
        task["image"].endswith("@" + meta["image"]["digest"])
        and task["verification"]["command"].endswith("python3 /tests/runner.py")
    )
    a = read(loc / "answer.json")["artifacts"]
    src = archive.packet(b, s, "answer") / a["identity"]["run"]
    require(sha((src / "archive.json").read_bytes()) == a["archive_sha256"])
    require(
        hashes["model.patch"] == a["files"]["model.patch"]
        and (src / "files/model.patch").read_bytes() == data["model.patch"]
    )
    raw = (archive.material(b, s) / "reference.json").read_bytes()
    require(sha(raw) == meta["reference"])
    ref = json.loads(raw)
    fix = json.loads(data["fixture.json"])
    require(
        fix["kind"] == "swe_gym"
        and "patch" not in fix
        and all(ref[k] == v for k, v in fix.items())
    )
    packet, new_spec, timeout = adapter.verify_input(
        grade.SOURCES,
        s.case,
        ref,
        read(src / "archive.json"),
        {"model.patch": data["model.patch"]},
    )
    require(
        timeout == task["timeout_sec"]
        and new_spec["command"] == task["verification"]["command"]
        and new_spec["outputs"] == task["verification"]["outputs"]
    )
    require(
        all(
            packet[k] == v
            for k, v in data.items()
            if k not in ("runner.py", "official.py", "instruction.md", "task_spec.json")
        )
    )
    packet.update(
        {
            "task_spec.json": encoded(dict(task, verification=new_spec)),
            "instruction.md": data["instruction.md"],
        }
    )
    require(len(packet) <= 10 and packet.keys() == data.keys() | {"guard.json"})
    key = sha(s.case.encode())[:16]
    r = OUT / ("t29-gym-replay-" + key)
    z = ledger.Sample("swe_gym", key, 1)
    folder = archive.inputs(r, z, "verify", "dind")
    ready = {k: sha(v) for k, v in packet.items()}
    for k, v in packet.items():
        write(folder / k, v)
        require((folder / k).stat().st_mode & 0o777 == 0o600)
    declared(folder, ready)
    freeze(r / "config.json", c)
    freeze(r / "schedule.json", read(b / "schedule.json"))
    freeze(r / z.path / "verify-ready.json", ready)
    old = read(loc / "score.json")["result"] if (loc / "score.json").exists() else None
    reason = (
        None
        if old
        else read(b / "quarantine" / s.path / "incident.json")["incident"][
            "verifier_failure"
        ]
    )
    require(
        old is not None or reason in ("test_target_mismatch", "test_collection_error")
    )
    info = dict(
        shard=b.name,
        batch=b.parent.name,
        case_sha256=sha(s.case.encode()),
        sample_sha256=sha(encoded(vars(s))),
        prior=old,
        prior_issue=reason,
        first=original["identity"],
        answer=a["identity"],
        answer_archive=a["archive_sha256"],
        patch=hashes["model.patch"],
        input_sha256=sha(encoded(hashes)),
        reference_sha256=sha(raw),
        image=meta["image"]["digest"],
        effective=sha(encoded(ready)),
        version=sha((BASE / "version.json").read_bytes()),
        f2p=len(fix["FAIL_TO_PASS"]) + sum(len(x["tests"]) for x in fix.get("fp", [])),
        p2p=len(fix["PASS_TO_PASS"]),
    )
    freeze(r / "origin.json", info)
    return r, z


def locate():
    for loc in sorted(D.glob("t29-b*/t29-*/swe_gym/*/*/verification.json")):
        b = loc.parents[3]
        s = ledger.Sample(**read(loc.parent / "answer.json")["sample"])
        require(b / s.path == loc.parent)
        if (loc.parent / "score.json").exists() or (
            b / "quarantine" / s.path / "incident.json"
        ).exists():
            yield b, s


def outcome(r, z, proof):
    src = read(r / "origin.json")
    raw, files = grade.original(r, z, proof, "verify")
    receipt = raw["receipt"]
    require(receipt["model_requests"] == 0 and not receipt["verifier_issues"])
    hashes = read(r / z.path / "verify-ready.json")
    require(
        src["effective"] == sha(encoded(hashes))
        and src["patch"] == hashes["model.patch"]
    )
    data = declared(archive.inputs(r, z, "verify", "dind"), hashes)
    require(
        receipt["verification"] == json.loads(data["task_spec.json"])["verification"]
    )
    row = json.loads(files["result.json"])["model"]
    try:
        result = adapter.verified(
            files, {"model.patch": data["model.patch"]}, receipt["verifier_issues"]
        )
    except InconclusiveVerifier as e:
        return dict(score=None, issue=e.tag, observed=row)
    require(result == row)
    if result["label"] not in ("empty_patch", "apply_failed"):
        require(all(result[k]["total"] == src[k] for k in ("f2p", "p2p")))
        require(result["runs"] in ([0], [1]))
    return dict(score=result["score"], issue=None, observed=result)


def work(job, clear):
    r, z = job
    with ledger.locked(r):
        if (r / "settled.json").exists():
            return
        c = read(r / "config.json")
        meta, payload = controller.request(
            r,
            {z: {"backend": "dind"}},
            [z],
            "verify",
            c,
            read(r / "schedule.json"),
            clear,
        )
        request = json.loads(payload)
        route = json.loads(request["env"]["ABRA_MODELS_JSON"])["providers"]
        require(
            list(route) == ["offline"] and route["offline"]["baseUrl"] == abra.OFFLINE
        )
        require(
            request["concurrency"] == request["samplesPerCase"] == 1
            and request["episodeTimeoutS"] == 4800
            and request["deadlineS"] == 8400
            and request["commit"] == CFG["commit"]
        )
        prior = list(r.glob("runs/*/receipt.json"))
        if prior:
            (p,) = prior
            rec = read(p)
            require(
                rec["payload_sha256"] == sha(payload)
                and rec["kind"] == "verify"
                and rec["inputs"] == meta
            )
        else:
            rec = abra.reserve(r, c, "verify", meta, payload)
            abra.send(r, rec, payload, None)
        rid = rec["run_id"]
        errors = 0
        while True:
            try:
                q = abra.cli("status", rid, "--json")
                require(q["runId"] == rid)
                errors = 0
            except Exception:
                errors += 1
                if errors > 6:
                    raise
                time.sleep(6)
                continue
            if (
                q["status"] in TERMINAL
                and q.get("cleanup", {}).get("state") == "completed"
            ):
                break
            time.sleep(10)
        require(q["status"] == "COMPLETED")
        (item,) = q["result"]
        require(item["stats"]["model"]["calls"] == 0 and item["id"] == rec["ids"][0])
        for i in range(4):
            try:
                proof = archive.capture(r, rec, item)
                archive.validate(r, rec, item, proof)
                break
            except Exception:
                if i == 3:
                    raise
                time.sleep(5)
        result = outcome(r, z, proof)
        freeze(
            r / "settled.json",
            dict(
                **result,
                identity=proof["identity"],
                digest=proof["files"]["result.json"],
                origin=sha((r / "origin.json").read_bytes()),
                receipt=sha(encoded(rec)),
                cleanup=q["cleanup"]["state"],
                model_calls=0,
                verified=sha(encoded(proof)),
            ),
        )
        print(abra.now(), "verified", result["score"], result["issue"], flush=True)


def room():
    t = Counter()
    for f in [
        *D.glob("t29-b*/allocation.json"),
        D / "checks/service-retry/verification/allocation.json",
    ]:
        t.update(allocation.totals(read(f)))
    other = Counter()
    for f in D.parent.glob("task-30*/*/allocation.json"):
        other.update(allocation.totals(read(f)))
    return min(
        32 - t["verification_slots"] - other["verification_slots"],
        288 - t["sandbox_slots"] - max(136, other["sandbox_slots"]),
    )


def run():
    import swe_release

    os.umask(0o077)
    configure()
    with ledger.locked(BASE):
        clear = abra.preflight(CFG)
        require(all(v is None for values in clear.values() for v in values.values()))
        analysis_host.configure(CFG)
        verify_source()
        obs = swe_release.inventory()
        capacity = room()
        require(sum(obs["active"].values()) + capacity <= 288)
        evidence = dict(
            at=abra.now(),
            source=COMMIT,
            actor=CFG["owner"],
            used=obs,
            verification_slots=capacity,
            teacher=0,
            timeout=3600,
            episode=4800,
            deadline=8400,
            cleared={k: len(v) for k, v in clear.items()},
        )
        freeze(
            BASE / "checks" / ("preflight-" + sha(encoded(evidence))[:12] + ".json"),
            evidence,
        )
        todo = []
        seen = set()
        failed = 0
        running = {}
        next_scan = 0
        with ThreadPoolExecutor(32) as pool:
            while True:
                if time.monotonic() >= next_scan and len(seen) < 131:
                    for b, s in locate():
                        if s in seen:
                            continue
                        seen.add(s)
                        try:
                            job = setup(b, s)
                            if not (job[0] / "settled.json").exists():
                                todo.append(job)
                        except Exception as exc:
                            failure(exc)
                            failed += 1
                    require(len(seen) <= 131)
                    todo.sort(
                        key=lambda pair: (
                            not bool(list(pair[0].glob("runs/*/receipt.json"))),
                            read(pair[0] / "origin.json")["prior_issue"] is None,
                            -read(pair[0] / "origin.json")["p2p"],
                        )
                    )
                    next_scan = time.monotonic() + 25
                cap = room() - failed
                while todo and len(running) < cap:
                    job = todo.pop(0)
                    running[pool.submit(work, job, clear)] = job
                print(
                    abra.now(),
                    "known",
                    len(seen),
                    "queued",
                    len(todo),
                    "running",
                    len(running),
                    "errors",
                    failed,
                    flush=True,
                )
                if not running:
                    if not todo and (
                        len(seen) == 131
                        or (D / "t29-b11-mix/checks/terminal-runs.json").exists()
                    ):
                        break
                    if failed and cap <= 0:
                        break
                    time.sleep(10)
                    continue
                done, _ = wait(running, timeout=15, return_when=FIRST_COMPLETED)
                for f in done:
                    running.pop(f)
                    try:
                        f.result()
                    except Exception as exc:
                        failure(exc)
                        failed += 1
        require(
            not failed
            and not todo
            and len(seen) == len(list(OUT.glob("*/settled.json")))
        )


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        failure(exc)
        sys.exit(1)
