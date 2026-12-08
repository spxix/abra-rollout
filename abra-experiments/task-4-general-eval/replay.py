"""Replay a verified patch on its original FC template in a clean Harbor trial."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess

from evidence import HERE, OLD, RESTRICTED, lock, now, read, save, sha, write
from regrade import classify
from runtime import DATA, checked_inputs
from sync_and_build import live_sandboxes


def trial(task, tid, source, attempt, cache=None):
    folder = RESTRICTED / "harbor" / source.relative_to(HERE) / "replay"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    label = f"trial-{attempt}"
    job = folder / label
    if not job.exists():
        cmd = [
            str(DATA.parent / "venv/bin/harbor"),
            "run",
            "-p",
            str(task),
            "-n",
            "1",
            "--env",
            "fc_environment:FCEnvironment",
            "--ek",
            "prebuilt_template_id=" + tid,
            "-a",
            "patch_replay:PatchReplayAgent",
            "-m",
            "replay",
            "--ak",
            "source_job=" + str(source.parent),
            "--jobs-dir",
            str(folder),
            "--job-name",
            label,
            "--n-attempts",
            "1",
            "--max-retries",
            "0",
        ]
        if cache:
            cmd += ["--ek", "verifier_go_cache=" + cache]
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(map(str, [OLD, DATA / "v2/tooling"])),
            "NO_PROXY": ",".join(
                filter(
                    None, [os.environ.get("NO_PROXY"), ".aliyuncs.com", "aliyuncs.com"]
                )
            ),
        }
        p = subprocess.run(
            cmd, env=env, cwd=folder, capture_output=True, timeout=8500, umask=0o077
        )
        if not list(job.glob("*/result.json")):
            raise RuntimeError(f"Harbor trial missing (exit {p.returncode})")
    (result,) = list(job.glob("*/result.json"))
    return result.parent


def replays(name, workers, *, gold=False):
    os.umask(0o077)
    run = HERE / "runs" / name
    rec = read(run / "receipt.json")
    verified = read(run / "verified.json")
    ledger = read(HERE / "batches" / rec["batch_id"] / "templates.manifest.json")
    tables = {r["instance_id"]: r for r in ledger["items"]}
    rows = verified["cases"]
    if set(tables) != {r["id"] for r in rows} or gold and len(rows) != 1:
        raise ValueError("Incomplete replay batch")
    live = live_sandboxes()

    def grade(r):
        cid = r["id"]
        task = checked_inputs(cid)
        row = tables[cid]
        src = HERE / r["artifact"]
        trace = read(src / "trace.json")
        rc = read(src / "sandbox_receipt.json")
        outer = rc.get("sandbox_id")
        if (
            not outer
            or outer in live
            or rc["template_id"] != row["template_id"]
            or trace["work_names"] != ["outputs"]
        ):
            raise ValueError("Outer sample isolation or termination unverified")
        # The unchanged original image was measured under the identical Task-3 capture layer.
        known = {
            read(p).get("base_sha")
            for p in (OLD / "collected").glob("*/*/*/" + cid + "/sandbox_receipt.json")
        }
        if not rc.get("base_sha") or rc["base_sha"] not in known:
            raise ValueError("Original repository HEAD mismatch")
        expected = sha((task / "instruction.md").read_bytes())
        if gold:
            data = (task / "solution/gold_patch.diff").read_bytes()
            src = HERE / "controls" / rec["run_id"] / "gold" / "sample_1" / cid
            write(src / "agent/model.patch", data, frozen=True)
            save(src / "result.json", {"task_name": cid}, frozen=True)
            rc = dict(
                prompt_sha256=expected,
                patch_bytes=len(data),
                patch_sha256=sha(data),
                export_ok=True,
                stop_reason="stop",
            )
        patch = src / "agent/model.patch"
        result = classify(rc, patch, expected, cid)
        if not gold and set(trace["stop_reasons"]) & {"length", "max_tokens"}:
            result = ("model", 0, "length")
        attempts = []
        if result[2] == "incomplete_replay":
            for ix in range(3):
                raw = trial(task, row["template_id"], src, ix)
                out = classify(rc, patch, expected, cid, raw)
                sandbox = read(raw / "fc_receipt.json")
                if (
                    sandbox.get("sandbox_id") == outer
                    or sandbox.get("template_id") != row["template_id"]
                    or sandbox["status"] != "killed"
                ):
                    raise RuntimeError("Independent grading sandbox not verified")
                replay = (
                    read(raw / "agent/replay.json")
                    if (raw / "agent/replay.json").is_file()
                    else {}
                )
                tests = (
                    read(raw / "verifier/output.json").get("tests")
                    if (raw / "verifier/output.json").is_file()
                    else []
                )
                attempts.append(
                    dict(
                        attempt=ix,
                        trial=str(raw.relative_to(RESTRICTED)),
                        sandbox_id=sandbox["sandbox_id"],
                        patch_sha256=rc["patch_sha256"],
                        apply_rc=replay.get("apply_rc"),
                        tests=len(tests or []),
                        category=out[0],
                        score=out[1],
                        reason=out[2],
                    )
                )
                result = out
                if out[0] != "infrastructure" or out[2] == "invalid_or_missing_tests":
                    break
                record = read(raw / "result.json")
                if not record.get("exception_info"):
                    break
        if gold and (result[:2] != ("replay", 1) or attempts[-1]["apply_rc"] != 0):
            raise RuntimeError("Gold replay failed")
        return dict(
            id=cid,
            sessionId=r["sessionId"],
            taskId=r["taskId"],
            sample=r["sample"],
            base_sha=rc.get("base_sha"),
            category=result[0],
            score=result[1],
            reason=result[2],
            sandbox_id=outer,
            template_id=row["template_id"],
            attempts=attempts,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        grades = list(pool.map(grade, rows))
    save(
        run / ("gold.json" if gold else "grades.json"),
        dict(run_id=rec["run_id"], rows=grades),
    )
    if (not gold and len(rows) > 1) or gold:
        formal = read(run / "grades.json")["rows"]
        decisions = {r["id"]: r["score"] for r in formal}
        save(
            HERE / "batches" / rec["batch_id"] / "outcomes.json",
            dict(
                batch_id=rec["batch_id"],
                decisions=decisions,
                pending_retries=[k for k, v in decisions.items() if v is None],
                source=str(run.relative_to(HERE)),
                observed_at=now(),
            ),
        )
    print(
        name,
        "gold" if gold else "formal",
        len(grades),
        sum(g["score"] or 0 for g in grades),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--gold", action="store_true")
    a = p.parse_args()
    with lock():
        replays(a.name, a.workers, gold=a.gold)
