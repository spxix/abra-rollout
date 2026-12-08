"""Prepare samples and submit an immutable run to eval-pre."""

import argparse
import json
import math
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path
from evidence import (
    HERE,
    MATH,
    PRIVATE,
    RESTRICTED,
    MODEL,
    SERVICE,
    WITHHELD,
    encoded,
    lock,
    model_config,
    now,
    read,
    save,
    sha,
    write,
    update_ops,
)
from runtime import active_runs, abra_json, checked_inputs, secret
from run import account

REPO = HERE.parents[2] / "AbraNext"


def cases_for(stage, name, ids, batch=None):
    if stage == "negative":
        return [
            {"id": "deprecated-mode", "query": "Use the attached task specification."}
        ]
    material = []
    if stage == "probe":
        for backend in ("local", "fc"):
            material.append(
                (
                    backend + "-probe",
                    b"Calculate 37 times 19. Reply with the integer.",
                    backend,
                    None,
                )
            )
    elif stage == "closed":
        if not ids or len(set(ids)) != len(ids) or set(ids) & WITHHELD:
            raise ValueError("Invalid closed-book inclusion set")
        manifest_file = MATH / "manifest.json"
        if (
            sha(manifest_file.read_bytes())
            != read(HERE / "gate-1.json")["task2_manifest_sha256"]
        ):
            raise ValueError("Frozen task-2 manifest changed")
        manifest = read(manifest_file)
        items = {r["id"]: r["query_sha256"] for r in manifest["cases"]}
        inputs = {}
        for filename in ("math.cases.json", "gpqa.cases.json"):
            folder = PRIVATE / MATH.name if filename.startswith("gpqa") else MATH
            raw = (folder / filename).read_bytes()
            if sha(raw) != manifest["files"][filename]:
                raise ValueError("Task-2 input checksum changed")
            inputs.update(
                {
                    r["id"]: r["query"].encode()
                    for r in json.loads(raw)
                    if r["id"] in ids
                }
            )
        for cid in ids:
            if sha(inputs[cid]) != items[cid]:
                raise ValueError("Prompt identity changed")
            material.append((cid, inputs[cid], "local", None))
    else:
        ledger = read(HERE / "batches" / batch / "templates.manifest.json")
        if ledger["batch_id"] != batch or ledger["status"] != "ready":
            raise ValueError("Unverified template batch")
        for row in ledger["items"]:
            cid = row["instance_id"]
            if not ids or cid in ids:
                material.append(
                    (
                        cid,
                        (checked_inputs(cid) / "instruction.md").read_bytes(),
                        "fc",
                        row,
                    )
                )
    cases = []
    for cid, content, backend, row in material:
        folder = (
            (RESTRICTED if cid.startswith("gpqa_diamond-") else HERE)
            / "runs"
            / name
            / "inputs"
            / cid
        )
        spec = dict(
            execution_env=backend,
            artifact_mode="git_patch" if row else "final_message",
            mode="connectivity_probe"
            if stage == "probe" and backend == "fc"
            else "solve",
            instance_id=cid,
            prompt_sha256=sha(content),
            enable_subagent=False,
            cwd=row["cwd"]
            if row
            else "/workspace/work"
            if backend == "local"
            else "/app",
            tools=["read", "bash", "edit", "write"] if row else [],
        )
        if row:
            spec["template_id"] = row["template_id"]
        paths = [
            write(folder / "instruction.md", content, frozen=True),
            save(folder / "task_spec.json", spec, frozen=True),
        ]
        cases.append(
            dict(
                id=cid,
                query="Use the attached instruction.md.",
                files=[dict(src=str(p), dest=p.name) for p in paths],
            )
        )
    return cases


def prior_attempts(stage, model, commit, cases, parent):
    """Retain each first model termination. Only a verified infrastructure loss reopens a slot."""
    if stage not in {"coding", "closed"}:
        matching = [
            (prior, path.parent)
            for path in (HERE / "runs").glob("*/receipt.json")
            if (prior := read(path))["stage"] == stage and prior["commit"] == commit
        ]
        matching.sort(key=lambda pair: pair[0]["prepared_at"])
        if not parent:
            if matching:
                raise ValueError("This control already has a reserved Run")
            return {}
        if not matching or matching[-1][0]["run_id"] != parent:
            raise ValueError("Control retry parent mismatch")
        ordinal = len(matching)
        approved = {}
        if ordinal > 2:
            previous, folder = matching[-1]
            approval = folder / "ci-retry-authorization.json"
            if stage != "negative" or not approval.is_file():
                raise ValueError("Control retry budget exhausted")
            approved = read(approval)
            if (
                approved.get("parent_run_id") != parent
                or approved.get("commit") != commit
                or approved.get("control_retry") != ordinal
                or approved.get("payload_sha256") != previous["payload_sha256"]
            ):
                raise ValueError("CI retry authorization does not match the prior Run")
        status = abra_json("status", parent, "--json")
        rows = (status.get("result") or []) + (
            status.get("progress", {}).get("cases") or []
        )
        if (
            status["status"] != "FAILED"
            or status.get("cleanup", {}).get("state") != "completed"
            or not rows
            or any(r.get("sessionId") or r.get("taskId") for r in rows)
            or status.get("failure", {}).get("code") != "ci_run_fail"
            or not any(
                "build timeout has been terminated" in line
                for line in status["failure"].get("excerpt", [])
            )
        ):
            raise ValueError("No confirmed pre-session CI timeout retry")
        return {
            "parent_run_id": parent,
            "control_retry": ordinal,
            "reason": "ci_build_timeout_before_session",
            **({"authorization": approved} if approved else {}),
        }
    requested = {c["id"] for c in cases}
    attempts = {cid: [] for cid in requested}
    for file in sorted((HERE / "runs").glob("*/receipt.json")):
        prior = read(file)
        if prior["model_id"] != model or prior["stage"] != stage:
            continue
        for cid in requested.intersection(
            c["id"] for c in prior["submission"]["cases"]
        ):
            attempts[cid].append((file, prior))
    related = {cid: chain for cid, chain in attempts.items() if chain}
    if not parent:
        if related:
            raise ValueError("An existing receipt already reserves this logical sample")
        return {}
    if set(related) != requested:
        raise ValueError("Retry contains unreserved samples")
    for cid, chain in related.items():
        chain.sort(key=lambda entry: entry[1]["prepared_at"])
        path, previous = chain[-1]
        if (
            len(chain) > 2
            or previous["run_id"] != parent
            or previous["commit"] != commit
        ):
            raise ValueError("Retry lineage or budget mismatch")
        audited = read(path.parent / "verified.json")
        if audited["run_id"] != parent:
            raise ValueError("Archive identity mismatch")
        (sample,) = [c for c in audited["cases"] if c["id"] == cid]
        if sample.get("disposition") != "infrastructure" or sample.get(
            "reason"
        ) not in {"gateway_error", "platform_error", "export_lost"}:
            raise ValueError("No verified infrastructure-only retry authorization")
    if abra_json("status", parent, "--json")["status"] not in {
        "COMPLETED",
        "FAILED",
        "TIMED_OUT",
        "TERMINATED",
        "CANCELED",
        "CANCELLED",
    }:
        raise ValueError("Parent run has not terminated")
    return {
        "parent_run_id": parent,
        "attempts": {cid: len(chain) + 1 for cid, chain in related.items()},
    }


def submit(
    stage, name, commit, service, model, concurrency, ids, batch=None, parent=None
):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", name) or not re.fullmatch(
        r"[a-f0-9]{40}", commit
    ):
        raise ValueError("Invalid run name or commit")
    if stage == "coding" and not re.fullmatch(r"[a-z0-9-]{1,40}", batch or ""):
        raise ValueError("Invalid batch")
    account()
    out = HERE / "runs" / name
    receipt = out / "receipt.json"
    if receipt.exists():
        prior = read(receipt)
        if (prior.get("retry") or {}).get("parent_run_id") != parent:
            raise ValueError("Run retry identity changed")
        if (
            prior["stage"],
            prior["commit"],
            prior["service_id"],
            prior["model_id"],
            prior["concurrency"],
            prior["requested_ids"],
            prior["batch_id"],
        ) != (
            stage,
            commit,
            None if stage == "negative" else service,
            None if stage == "negative" else model,
            concurrency,
            ids,
            batch,
        ):
            raise ValueError("Run identity changed")
        status = abra_json("status", prior["run_id"], "--json")
        if status.get("runId") != prior["run_id"]:
            raise ValueError("Unconfirmed existing Run")
        return prior["run_id"]
    git_env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/bin/false")
    git = ["git"]
    credentials = REPO / ".env.user"
    if credentials.is_file():
        from service import private_text

        git_env["GH_TOKEN"] = next(
            line[4:]
            for line in private_text(credentials).splitlines()
            if line.startswith("PAT=")
        )
        git += [
            "-c",
            "credential.helper=",
            "-c",
            "credential.https://github.com.helper=!gh auth git-credential",
        ]
    head = (
        subprocess.check_output(
            [
                *git,
                "ls-remote",
                "--exit-code",
                "origin",
                "refs/heads/wndai/general-eval-mode",
            ],
            cwd=REPO,
            env=git_env,
            timeout=60,
        )
        .decode()
        .split()[0]
    )
    if head != commit or active_runs():
        raise ValueError("Remote SHA or available run capacity changed")
    template = abra_json("profile", "--json")
    env, secrets = [template["agentConfig"][k] for k in ("env", "secretEnv")]
    if (len(env), len(secrets)) != (29, 24) or template.get("startupEnv"):
        raise ValueError("Default template shape changed")
    cases = cases_for(stage, name, ids, batch)
    if (
        not 1 <= concurrency <= min(64, len(cases))
        or stage in {"negative", "probe"}
        and concurrency != 1
    ):
        raise ValueError("Invalid concurrency")
    retry = prior_attempts(stage, model, commit, cases, parent)
    timeout = 4200 if stage == "coding" else 10800
    payload = dict(
        mode="rollout",
        sandbox="v2",
        commit=commit,
        buildFlags={"disable-dag-filter": True},
        samplesPerCase=1,
        concurrency=concurrency,
        episodeTimeoutS=timeout,
        deadlineS=math.ceil(len(cases) / concurrency) * timeout + 3600,
        cases=cases,
        config={
            "agentConfig": {
                "env": dict.fromkeys(env),
                "secretEnv": dict.fromkeys(secrets),
            }
        },
        env={"ABRA_HARNESS_MODE": "coding" if stage == "negative" else "general"},
    )
    evidence = dict(
        stage=stage,
        batch_id=batch,
        requested_ids=ids,
        retry=retry,
        run_id=str(uuid.uuid4()),
        samples=1,
        concurrency=concurrency,
        service_id=None,
        model_id=None,
        commit=commit,
        prepared_at=now(),
        accepted=False,
        profile_revision=template["revision"],
        template_env_removed=sorted(env),
        template_secrets_removed=sorted(secrets),
        submission=json.loads(json.dumps(payload)),
    )
    if stage != "negative":
        config = model_config(service, model)
        payload["env"]["ABRA_MODELS_JSON"] = json.dumps(config, separators=(",", ":"))
        provider = config["providers"][service]
        del provider["apiKey"]
        evidence.update(
            service_id=service,
            model_id=model,
            base_url=provider["baseUrl"],
            models_sha256=sha(encoded(config)),
        )
    if stage == "coding":
        payload["env"]["E2B_SANDBOX_API_KEY"] = secret("direct-e2b.key")
    data = encoded(payload)
    evidence["payload_sha256"] = sha(data)
    if (
        retry.get("authorization")
        and retry["authorization"]["payload_sha256"] != evidence["payload_sha256"]
    ):
        raise ValueError("Authorized CI retry payload changed")
    save(receipt, evidence, frozen=True)
    with tempfile.TemporaryFile(dir="/dev/shm") as f:
        f.write(data)
        f.flush()
        f.seek(0)
        result = subprocess.run(
            ["abra", "submit", evidence["run_id"], f"/proc/self/fd/{f.fileno()}"],
            capture_output=True,
            pass_fds=(f.fileno(),),
            timeout=600,
        )
    if result.returncode or result.stdout.decode().strip() != evidence["run_id"]:
        raise RuntimeError("Submission unconfirmed; query the recorded UUID")
    save(receipt, {**evidence, "accepted": True, "accepted_at": now()})
    update_ops(
        active_runs=active_runs(),
        latest_run_id=evidence["run_id"],
        latest_receipt=str(receipt.relative_to(HERE.parents[1])),
        run_observed_at=now(),
    )
    return evidence["run_id"]


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("stage", choices=["negative", "probe", "closed", "coding"])
    a.add_argument("name")
    a.add_argument("commit")
    a.add_argument("--service", default=SERVICE)
    a.add_argument("--model", default=MODEL)
    a.add_argument("--concurrency", default=1, type=int)
    a.add_argument("--batch")
    a.add_argument("--ids", nargs="+", default=[])
    a.add_argument("--parent", help="Terminal Run ID with verified infrastructure loss")
    args = a.parse_args()
    with lock():
        print(
            submit(
                args.stage,
                args.name,
                args.commit,
                args.service,
                args.model,
                args.concurrency,
                args.ids,
                args.batch,
                args.parent,
            )
        )
