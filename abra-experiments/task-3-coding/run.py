"""Freeze and submit the Gate 1 negative control, probe, pilot, or a HARD-51 batch."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.request
import uuid

from runtime import (
    HERE,
    ROOT,
    active_runs,
    abra_json,
    checked_inputs,
    lock,
    now,
    read,
    safe_save,
    secret,
    sha,
)

BRANCH_REPO = Path("/SPXvePFS/users/wndai/AbraNext")
USER = "rollout-01@pre.internal.simplex.co"
OWNER = "bcc019e4-1701-49ef-a291-87a51b5ea189"
DONE = {"COMPLETED", "FAILED", "TIMED_OUT", "TERMINATED", "CANCELLED", "CANCELED"}


def account():
    cfg = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "spx-lab-orchestrator/session.json"
    )
    session = read(cfg)
    if session["baseUrl"].rstrip("/") != "https://eval-pre.simplexfoundry.com":
        raise ValueError("Wrong Abra environment")
    req = urllib.request.Request(
        session["baseUrl"].rstrip("/") + "/api/v1/auth/me",
        headers={"Cookie": session["cookie"]},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=15
    ) as response:
        who = json.load(response)
    if (who["id"], who["email"]) != (OWNER, USER):
        raise ValueError("Wrong Abra owner")


def freeze(path, data):
    if path.exists():
        if path.is_symlink() or path.read_bytes() != data:
            raise ValueError("Frozen input changed")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
    return {"src": str(path.resolve()), "dest": path.name}


def make_cases(stage, batch, out):
    if stage == "image":
        return [
            {
                "id": "gate1-missing-spec",
                "query": "Exercise the coding input validation.",
            }
        ]
    if stage == "probe":
        rows = [{"instance_id": "connectivity-probe", "cwd": "/app"}]
    else:
        batch_path = HERE / "batches" / batch / "templates.manifest.json"
        ledger = read(batch_path)
        if ledger["batch_id"] != batch or ledger["status"] != "ready":
            raise ValueError("Templates are not ready for this batch")
        rows = ledger["items"]
    cases = []
    for i, row in enumerate(rows, 1):
        instance = row["instance_id"]
        directory = out / "inputs" / instance
        if stage == "probe":
            data = b"Reply with OK.\n"
            spec = {"mode": "connectivity_probe"}
        else:
            data = (checked_inputs(instance) / "instruction.md").read_bytes()
            spec = {"mode": "solve", "template_id": row["template_id"]}
        spec.update(
            instance_id=instance,
            cwd=row["cwd"],
            prompt_sha256=sha(data),
            enable_subagent=False,
        )
        files = [
            freeze(directory / "instruction.md", data),
            freeze(
                directory / "task_spec.json",
                (json.dumps(spec, indent=2) + "\n").encode(),
            ),
        ]
        cases.append(
            {
                "id": f"case-{i:03d}",
                "query": "Use the attached instruction.md.",
                "files": files,
            }
        )
    return cases


def submit(stage, batch, name, commit, samples, concurrency, *, retry=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", name) or not re.fullmatch(
        r"[a-z0-9-]{1,40}", batch
    ):
        raise ValueError("Invalid batch or submission name")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Exact harness commit required")
    account()
    out = HERE / "runs" / name
    receipt_path = out / "receipt.json"
    prior = read(receipt_path) if receipt_path.exists() else None
    if prior:
        if prior.get("outer_retry") != retry:
            raise ValueError("Prior submission has a different retry scope")
        if (
            prior["stage"],
            prior["batch_id"],
            prior["commit"],
            prior["samples"],
            prior["concurrency"],
        ) != (stage, batch, commit, samples, concurrency):
            raise ValueError("Submission identity changed")
        try:
            state = abra_json("status", prior["run_id"], "--json")
        except RuntimeError:
            raise RuntimeError(
                "Run status unavailable; retain UUID for reconciliation"
            ) from None
        if state.get("runId") != prior["run_id"]:
            raise ValueError("Run identity mismatch")
        return prior["run_id"]
    if active_runs():
        raise RuntimeError("Reconcile reserved capacity before submission")
    if not (1 <= samples and 1 <= concurrency <= 16):
        raise ValueError("Invalid sampling or concurrency")
    profile = abra_json("profile", "--json")
    agent = profile["agentConfig"]
    if (
        profile.get("startupEnv")
        or not isinstance(agent["env"], dict)
        or not isinstance(agent["secretEnv"], dict)
    ):
        raise ValueError("Unexpected default profile layout")
    if retry is None:
        cases = make_cases(stage, batch, out)
    else:
        parent = HERE / "runs" / retry["parent"]
        parent_receipt = read(parent / "receipt.json")
        eligibility = read(parent / "outer-retry.json")
        ids = retry["case_ids"]
        if (
            samples != 1
            or parent_receipt["stage"] != "solve"
            or stage != "solve"
            or (parent_receipt["batch_id"], parent_receipt["commit"]) != (batch, commit)
            or parent_receipt["run_id"] != retry["parent_run_id"]
            or eligibility["run_id"] != retry["parent_run_id"]
            or sorted(eligibility["case_ids"]) != sorted(ids)
            or retry["index"]
            != (parent_receipt.get("outer_retry") or {}).get("index", 0) + 1
            or retry["index"] not in (1, 2)
        ):
            raise ValueError("Infrastructure retry scope mismatch")
        cases = [c for c in parent_receipt["submission"]["cases"] if c["id"] in ids]
        if not cases or len(cases) != len(set(ids)):
            raise ValueError("Infrastructure subset does not match frozen cases")
        for c in cases:
            attachments = {x["dest"]: Path(x["src"]) for x in c["files"]}
            spec = read(attachments["task_spec.json"])
            original = (
                checked_inputs(spec["instance_id"]) / "instruction.md"
            ).read_bytes()
            if (
                original != attachments["instruction.md"].read_bytes()
                or sha(original) != spec["prompt_sha256"]
            ):
                raise ValueError("Retry input changed")
    out.mkdir(parents=True, exist_ok=True)
    models = read(ROOT / "examples/deepseek/models.json")
    payload = {
        "mode": "rollout",
        "sandbox": "v2",
        "commit": commit,
        "buildFlags": {"disable-dag-filter": True},
        "samplesPerCase": samples,
        "concurrency": concurrency,
        "episodeTimeoutS": 4200,
        "cases": cases,
        "config": {
            "agentConfig": {
                "env": dict.fromkeys(agent["env"]),
                "secretEnv": dict.fromkeys(agent["secretEnv"]),
            }
        },
        "env": {"ABRA_HARNESS_MODE": "coding"},
    }
    evidence = {
        "stage": stage,
        "batch_id": batch,
        "commit": commit,
        "samples": samples,
        "concurrency": concurrency,
        "run_id": str(uuid.uuid4()),
        "prepared_at": now(),
        "profile_revision": profile["revision"],
        "template_env_removed": sorted(agent["env"]),
        "template_secrets_removed": sorted(agent["secretEnv"]),
        "models_sha256": sha((ROOT / "examples/deepseek/models.json").read_bytes())
        if stage != "image"
        else None,
        "submission": json.loads(json.dumps(payload)),
        "accepted": False,
    }
    if retry is not None:
        evidence["outer_retry"] = retry
    if stage != "image":
        models["providers"]["suwen"]["apiKey"] = secret("suwen.key")
        payload["env"]["ABRA_MODELS_JSON"] = json.dumps(models, separators=(",", ":"))
    if stage == "solve":
        payload["env"]["E2B_SANDBOX_API_KEY"] = secret("direct-e2b.key")
    encoded = json.dumps(payload, separators=(",", ":")).encode()
    evidence["payload_sha256"] = sha(encoded)
    safe_save(receipt_path, evidence)
    with tempfile.TemporaryFile(dir="/dev/shm") as fd:
        fd.write(encoded)
        fd.flush()
        fd.seek(0)
        r = subprocess.run(
            ["abra", "submit", evidence["run_id"], f"/proc/self/fd/{fd.fileno()}"],
            pass_fds=(fd.fileno(),),
            capture_output=True,
            timeout=600,
        )
    if r.returncode or r.stdout.decode().strip() != evidence["run_id"]:
        raise RuntimeError("Submission unconfirmed; check the recorded UUID")
    evidence.update(accepted=True, accepted_at=now())
    safe_save(receipt_path, evidence)
    return evidence["run_id"]


def outer_retry_evidence(name, rows):
    """Authorize only independently confirmed infrastructure losses without an archived answer."""
    folder = HERE / "runs" / name
    rec = read(folder / "receipt.json")
    rid = rec["run_id"]
    candidates = {r["id"] for r in rows if r["category"] == "infrastructure"}
    approved = {}
    if candidates:
        platform = abra_json("status", rid, "--json")
        raw = platform.get("result") or (platform.get("progress") or {}).get(
            "cases", []
        )
        cases = {r["id"]: r for r in raw}
        for row in read(folder / "platform.json")["cases"]:
            if row["id"] not in candidates or not row.get("artifact"):
                continue
            c = cases[row["id"]]
            src = HERE / row["artifact"]
            trace = read(src / "trace.json")
            proof_path = src / "sandbox_receipt.json"
            if not proof_path.is_file() or (src / "agent/model.patch").exists():
                continue
            proof = read(proof_path)
            if proof.get("export_ok") is not False or proof.get("patch_sha256"):
                continue
            if (
                row["state"] == "failed"
                and "FC sandbox initialization failed" in str(c.get("error"))
                and c.get("stats", {}).get("model", {}).get("calls") == 0
                and c.get("stats", {}).get("tools", {}).get("calls") == 0
                and not trace["model_ids"]
                and not trace["tools"]
                and not trace["stop_reasons"]
                and not proof.get("sandbox_id")
                and proof.get("status") == "preparing"
            ):
                approved[row["id"]] = (
                    "FC initialization failed before model, tools or sandbox ID"
                )
                continue
            diagnostic = (
                HERE / "batches" / rec["batch_id"] / (row["id"] + "-export.json")
            )
            if not diagnostic.exists():
                continue
            evidence = read(diagnostic)
            # Some budget aborts arrive as harness_error while the FC exporter is failing.
            # A valid archived patch was already excluded above.
            observed = evidence.get("first_attempt") or {}
            observed = observed.get("platform") or {}
            budget_export_failed = (
                row["state"] == "failed"
                and (c.get("failure") or {}).get("code") == "harness_error"
                and "operation was aborted" in str(c.get("error")).lower()
                and proof.get("budget_exhausted") is True
                and proof.get("stop_reason") == "error"
                and observed.get("run_id") == rid
                and observed.get("session_id") == row["sessionId"]
                and observed.get("task_id") == row["taskId"]
            )
            if (
                evidence.get("export_ok") is True
                and evidence.get("closed") is True
                and evidence.get("template_id") == proof.get("template_id")
                and evidence.get("instance_id")
                == row["instance_id"]
                == proof.get("instance_id")
                and evidence.get("base_sha") == proof.get("base_sha")
                and proof.get("status") == "finished"
                and (
                    (
                        row["state"] == "completed"
                        and proof.get("stop_reason") in ("stop", "end_turn")
                    )
                    or budget_export_failed
                )
                and proof.get("export_error") == "patch_export_failed"
                and proof.get("patch_bytes") is None
                and trace.get("output_names") == ["sandbox_receipt.json"]
                and trace.get("model_ids") == ["deepseek-v4.1-flash-1017"]
            ):
                approved[row["id"]] = (
                    "Patch export failed before a patch or hash was archived; isolated export control passed"
                )
    safe_save(
        folder / "outer-retry.json",
        {
            "observed_at": now(),
            "run_id": rid,
            "case_ids": sorted(approved),
            "verified_causes": approved,
        },
    )
    return sorted(approved)


def hard51(commit, concurrency, build_workers, grade_workers):
    """Resume two disjoint official batches at their last confirmed stage."""
    from regrade import collect, score_run
    from runtime import DATA, RELEASE
    from sync_and_build import build, cleanup, manifest_path

    if not 8 <= concurrency <= 16 or not 8 <= grade_workers <= 16:
        raise ValueError("Use the agreed solve and grading concurrency")
    pilot = read(manifest_path("openlibrary-pilot"))
    if (
        pilot["status"] != "retired"
        or read(HERE / "runs/openlibrary-double/receipt.json")["commit"] != commit
    ):
        raise ValueError("Verify and retire the pilot on the selected runtime first")
    official = subprocess.check_output(
        ["git", "show", RELEASE + ":v2/hard51_ids.txt"], cwd=DATA
    )
    cases = official.decode().splitlines()
    if len(cases) != 51 or len(set(cases)) != 51:
        raise ValueError("Wrong HARD-51 membership")
    with lock():
        subprocess.run(
            ["git", "sparse-checkout", "add", "--stdin"],
            cwd=DATA,
            input="".join("v2/tasks/" + case + "\n" for case in cases).encode(),
            check=True,
            capture_output=True,
        )
        for case in cases:
            checked_inputs(case)
    for batch, members in [("hard51-01", cases[:26]), ("hard51-02", cases[26:])]:
        path = manifest_path(batch)
        with lock():
            ledger = read(path) if path.exists() else {}
            if ledger and ledger["requested_instances"] != members:
                raise ValueError("HARD-51 batch membership changed")
            if ledger.get("status") == "retired":
                continue
            if ledger.get("status") in (None, "preparing"):
                print(batch, "preparing", now(), flush=True)
                build(batch, members, build_workers)
        retry = None
        name = batch
        for attempt in range(3):
            parallel = concurrency if retry is None else min(2, len(retry["case_ids"]))
            with lock():
                rid = submit("solve", batch, name, commit, 1, parallel, retry=retry)
            print(name, rid, now(), flush=True)
            while True:
                platform = abra_json("status", rid, "--json")
                if platform["status"] in DONE and (platform.get("cleanup") or {}).get(
                    "state"
                ) in ("completed", "failed"):
                    break
                time.sleep(45)
            with lock():
                run_dir = HERE / "runs" / name
                if not (run_dir / "platform.json").is_file():
                    collect(name)
                if (run_dir / "grades.json").is_file():
                    results = read(run_dir / "grades.json")["results"]
                else:
                    results = score_run(name, grade_workers)
                ids = outer_retry_evidence(name, results)
            if not ids or attempt == 2:
                break
            retry = {
                "index": attempt + 1,
                "parent": name,
                "parent_run_id": rid,
                "case_ids": ids,
            }
            name = f"{batch}-infra-{attempt + 1}"
        with lock():
            cleanup(batch, batch)
        print(batch, "retired", now(), flush=True)


if __name__ == "__main__":
    import sys

    p = argparse.ArgumentParser()
    if sys.argv[1:2] == ["hard51"]:
        p.add_argument("--commit", required=True)
        p.add_argument("--concurrency", type=int, default=13)
        p.add_argument("--build-workers", type=int, default=4)
        p.add_argument("--grade-workers", type=int, default=8)
        args = p.parse_args(sys.argv[2:])
        try:
            hard51(**vars(args))
        except Exception as exc:
            import traceback

            loc = traceback.extract_tb(exc.__traceback__)[-1]
            raise SystemExit(
                f"HARD-51 stopped ({type(exc).__name__}, {Path(loc.filename).name}:{loc.lineno}); inspect the current ledger"
            ) from None
        raise SystemExit(0)
    p.add_argument("stage", choices=["image", "probe", "solve"])
    p.add_argument("batch")
    p.add_argument("name")
    p.add_argument("--commit", required=True)
    p.add_argument("--samples", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=1)
    args = p.parse_args()
    with lock():
        print(submit(**vars(args)))
