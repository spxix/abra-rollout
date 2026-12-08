"""Classify a single archived answer and its isolated official Harbor replay."""

import hashlib
import json
from pathlib import Path

LIMIT = 32 * 1024 * 1024


def classify(
    receipt, patch, expected_prompt_hash, task, trial=None, *, collection_cause=None
):
    """Return (category, score, reason). A verifier failure never requests another answer."""
    if (
        receipt.get("prompt_sha256") == expected_prompt_hash
        and type(receipt.get("patch_bytes")) is int
        and receipt["patch_bytes"] > LIMIT
    ):
        return "infrastructure", None, "transfer_limit"
    if (
        receipt.get("export_ok") is not True
        or receipt.get("prompt_sha256") != expected_prompt_hash
    ):
        return "infrastructure", None, "archive_identity"
    if not patch.is_file():
        return "infrastructure", None, "missing_patch"
    size = patch.stat().st_size
    if size > LIMIT:
        return "infrastructure", None, "transfer_limit"
    if size != receipt.get("patch_bytes") or hashlib.sha256(
        patch.read_bytes()
    ).hexdigest() != receipt.get("patch_sha256"):
        return "infrastructure", None, "patch_integrity"
    reason = receipt.get("stop_reason")
    if reason in ("length", "max_tokens"):
        return "model", 0, "length"
    if reason not in ("end_turn", "stop") and not (
        reason in ("aborted", "cancelled", "toolUse")
        and receipt.get("budget_exhausted") is True
    ):
        return "infrastructure", None, "incomplete_answer"
    if not size:
        return "model", 0, "empty_patch"
    try:
        result = json.loads((trial / "result.json").read_text())
        if result.get("exception_info") or result["task_name"].split("/")[-1] != task:
            return "infrastructure", None, "trial_failure"
        replay = json.loads((trial / "agent/replay.json").read_text())
        if (
            replay["task"] != task
            or not replay.get("patch")
            or Path(replay["patch"]).resolve() != patch.resolve()
        ):
            return "infrastructure", None, "replay_identity"
        rc = replay["apply_rc"]
        if type(rc) is not int:
            return "infrastructure", None, "invalid_apply_rc"
        if rc != 0:
            return "model", 0, "apply_failed"
        tests = json.loads((trial / "verifier/output.json").read_text())["tests"]
        reward = (trial / "verifier/reward.txt").read_text().strip()
        if reward not in ("0", "1") or not isinstance(tests, list):
            return "infrastructure", None, "invalid_verifier"
        valid = {"PASSED", "FAILED", "SKIPPED", "ERROR", "XFAIL", "XPASS"}
        if tests and all(
            isinstance(t, dict) and t.get("name") and t.get("status") in valid
            for t in tests
        ):
            return (
                "replay",
                int(reward),
                "budget" if receipt.get("budget_exhausted") else "verified",
            )
        if tests == [] and reward == "0" and collection_cause == "verified_model_patch":
            return "model", 0, "test_collection"
        return "infrastructure", None, "invalid_or_missing_tests"
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return "infrastructure", None, "incomplete_replay"


def archive_sample():
    """Runs on the analysis host. Reduce in place; return only patch and audit fields."""
    import base64
    import hashlib
    import json
    import re
    import sys
    from pathlib import Path

    case = json.load(sys.stdin)
    sid = case["sessionId"]
    tid = case.get("taskId")
    if not re.fullmatch(r"ses_[A-Za-z0-9_-]+", sid) or (
        tid and not re.fullmatch(r"run_[A-Za-z0-9_-]+", tid)
    ):
        raise ValueError("Invalid case identity")
    root = Path(
        "/mnt/agenticfs/eval-pre/0a4caf7c-87e8-4e3c-9846-20f6be66c2c8/bcc019e4-1701-49ef-a291-87a51b5ea189/sessions"
    )
    if str(root) + "/" not in (Path.home() / "MOUNTS.txt").read_text():
        raise ValueError("Owner mount not present")
    session = root / sid
    if not session.is_dir() or session.resolve() != root.resolve() / sid:
        raise ValueError("Missing session archive")

    def inside(p):
        if not p.resolve().is_relative_to(session.resolve()):
            raise ValueError("Archive path outside session")
        return p

    attempt = case.get("executionId")
    if attempt:
        if not re.fullmatch(r"exe_[\w-]+", attempt):
            raise ValueError("Invalid execution identity")
        path = inside(session / ".attempts" / attempt)
    elif (session / ".attempts").is_dir():
        choices = [
            p
            for p in (session / ".attempts").iterdir()
            if p.is_dir() and p.name.startswith("exe_")
        ]
        if len(choices) != 1:
            raise ValueError("Missing or ambiguous execution")
        path = inside(choices[0])
    else:
        path = session

    def objects(p):
        with inside(p).open() as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)

    trace = {
        "path": str(path),
        "answer_status": None,
        "has_final_answer_forks": False,
        "user_hashes": [],
        "tools": {},
        "file_tool_paths": {},
        "tool_results": 0,
        "stop_reasons": [],
        "model_ids": [],
        "missing_spec_error": False,
    }
    for journal in (session / ".puck/journal").glob("*.jsonl"):
        for entry in objects(journal):
            event = entry.get("event", {})
            data = event.get("data") or {}
            if tid and event.get("runId") == tid:
                detail = json.dumps(data)
                if "task_spec.json" in detail and (
                    "ENOENT" in detail or "no such file" in detail.lower()
                ):
                    trace["missing_spec_error"] = True
            if tid and event.get("runId") == tid and event.get("type") == "answer":
                trace["answer_status"] = data.get("status")
    work = inside(path / "work")
    trace["work_names"] = (
        sorted(x.name for x in work.iterdir()) if work.is_dir() else []
    )
    trace["has_final_answer_forks"] = any(
        (path / "state").glob("**/final-answer-forks")
    )
    root_logs = sorted((path / "state").glob("*.jsonl"))
    trace["root_journals"] = 0
    for log in root_logs:
        if log.name in ("events.jsonl", "runner.jsonl"):
            continue
        rows = objects(log)
        header = next(rows, {})
        if header.get("type") != "session" or header.get("parentSession"):
            continue
        trace["root_journals"] += 1
        for row in rows:
            msg = row.get("message") or {}
            content = msg.get("content")
            if msg.get("role") == "toolResult":
                trace["tool_results"] += 1
            if msg.get("role") == "user":
                txt = (
                    content
                    if isinstance(content, str)
                    else "".join(
                        v.get("text", "")
                        for v in (content or [])
                        if v.get("type") == "text"
                    )
                )
                trace["user_hashes"].append(hashlib.sha256(txt.encode()).hexdigest())
            if msg.get("role") == "assistant":
                trace["model_ids"].append(msg.get("model"))
                trace["stop_reasons"].append(msg.get("stopReason"))
                for part in content or []:
                    if isinstance(part, dict) and part.get("type") == "toolCall":
                        name = part["name"]
                        trace["tools"][name] = trace["tools"].get(name, 0) + 1
                        pathname = (part.get("arguments") or {}).get("path")
                        if name in ("read", "write", "edit") and isinstance(
                            pathname, str
                        ):
                            location = (
                                "relative"
                                if not pathname.startswith("/")
                                else (
                                    "repository"
                                    if pathname.startswith(("/app/", "/testbed/"))
                                    else "other_inner_absolute"
                                )
                            )
                            trace["file_tool_paths"][location] = (
                                trace["file_tool_paths"].get(location, 0) + 1
                            )
    trace["model_ids"] = sorted(set(filter(None, trace["model_ids"])))
    inputs = inside(path / "inputs")
    trace["input_sha256"] = {
        n: hashlib.sha256(inside(inputs / n).read_bytes()).hexdigest()
        for n in ("task_spec.json", "instruction.md")
        if (inputs / n).is_file()
    }
    outputs = inside(work / "outputs")
    trace["output_names"] = (
        sorted(p.name for p in outputs.iterdir()) if outputs.is_dir() else []
    )
    proof = inside(work / "outputs/sandbox_receipt.json")
    artifact = inside(work / "outputs/model.patch")
    receipt = json.loads(proof.read_text()) if proof.is_file() else None
    patch64 = None
    if artifact.is_file():
        trace["archived_patch_bytes"] = artifact.stat().st_size
        if trace["archived_patch_bytes"] <= 32 * 1024 * 1024:
            patch64 = base64.b64encode(artifact.read_bytes()).decode()
    print(json.dumps({"trace": trace, "receipt": receipt, "patch64": patch64}))


def collect(name):
    import base64
    import inspect
    import shlex
    from runtime import HERE, abra_json, now, read, safe_save, secret, ssh, aliyun_keys

    run_dir = HERE / "runs" / name
    rec = read(run_dir / "receipt.json")
    rid = rec["run_id"]
    platform = abra_json("status", rid, "--json")
    if platform["status"] in ("RUNNING", "PENDING"):
        raise ValueError("Run pending")
    cases = platform.get("result") or (platform.get("progress") or {}).get("cases", [])
    if not isinstance(cases, list):
        raise ValueError("Missing case results")
    inputs = {c["id"]: c for c in rec["submission"]["cases"]}
    expected = {(k, s) for k in inputs for s in range(1, rec["samples"] + 1)}
    observed = [(row["id"], row["sample"]) for row in cases]
    if len(observed) != len(set(observed)) or set(observed) - expected:
        raise ValueError("Unexpected or duplicate platform sample")
    cases = list(cases) + [
        {"id": i, "sample": s, "state": "missing"}
        for i, s in sorted(expected - set(observed))
    ]
    cmd = "python3 -c " + shlex.quote(
        inspect.getsource(archive_sample) + "\narchive_sample()"
    )
    results = []
    for c in cases:
        i = c["id"]
        s = c["sample"]
        heads = {
            k: c[k]
            for k in (
                "id",
                "sample",
                "state",
                "sessionId",
                "taskId",
                "executionId",
                "image",
                "profileVersion",
                "revision",
                "stats",
            )
            if k in c
        }
        case_error = json.dumps(
            {k: c.get(k) for k in ("error", "failure", "message", "reason")}
        )
        heads["missing_spec_error"] = "task_spec.json" in case_error and (
            "ENOENT" in case_error or "no such file" in case_error.lower()
        )
        sample = inputs[i]
        instance = next(
            (
                read(Path(x["src"]))["instance_id"]
                for x in sample.get("files", [])
                if x["dest"] == "task_spec.json"
            ),
            "missing-input-control",
        )
        if not c.get("sessionId"):
            results.append(
                {
                    **heads,
                    "instance_id": instance,
                    "category": "infrastructure",
                    "reason": "missing_session",
                }
            )
            continue
        archive = json.loads(ssh(cmd, json.dumps(heads).encode(), timeout=300))
        dest = HERE / "collected" / rid / "attempt_1" / f"sample_{s}" / instance
        safe_save(dest / "trace.json", archive["trace"])
        receipt = archive["receipt"]
        if receipt is not None:
            safe_save(dest / "sandbox_receipt.json", receipt)
        if archive["patch64"] is not None:
            patch = base64.b64decode(archive["patch64"], validate=True)
            if len(patch) > LIMIT or any(
                k.encode() in patch
                for k in [
                    secret("suwen.key"),
                    secret("direct-e2b.key"),
                    secret("analysis-ssh.key"),
                    *aliyun_keys(),
                ]
                if k
            ):
                raise RuntimeError("Refused oversized or credential-bearing patch")
            patchfile = dest / "agent/model.patch"
            patchfile.parent.mkdir(exist_ok=True)
            if patchfile.exists() and patchfile.read_bytes() != patch:
                raise RuntimeError("Archived patch changed")
            if not patchfile.exists():
                with patchfile.open("xb") as f:
                    f.write(patch)
            safe_save(dest / "result.json", {"task_name": instance})
        results.append(
            {**heads, "instance_id": instance, "artifact": str(dest.relative_to(HERE))}
        )
    safe_save(
        run_dir / "platform.json",
        {
            "observed_at": now(),
            "status": platform["status"],
            "cleanup": (platform.get("cleanup") or {}).get("state"),
            "cases": results,
        },
    )
    return results


def verify_control(name):
    from runtime import HERE, abra_json, now, read, safe_save
    from sync_and_build import image_identity
    import re

    run_dir = HERE / "runs" / name
    rec = read(run_dir / "receipt.json")
    if rec["stage"] not in ("image", "probe"):
        raise ValueError("Control submission required")
    platform = read(run_dir / "platform.json")
    (sample,) = platform["cases"]
    profile = abra_json("profile", "--run", rec["run_id"], "--json")
    image = profile["image"]
    oci = image_identity(image)
    if (
        sample.get("image") != image
        or profile["revision"] != sample["revision"]
        or not re.fullmatch("[0-9a-f]{16}", profile["revision"])
        or (oci["os"], oci["architecture"], oci["revision"], oci["contract"])
        != ("linux", "amd64", rec["commit"], "1")
    ):
        raise ValueError("Image or run revision does not match")
    src = HERE / sample["artifact"]
    trace = read(src / "trace.json")
    stats = sample.get("stats") or {}
    proof = {
        "observed_at": now(),
        "run_id": rec["run_id"],
        "session_id": sample["sessionId"],
        "task_id": sample.get("taskId"),
        "image": image,
        "oci": oci,
        "profile_revision": profile["revision"],
        "profile_version": sample["profileVersion"],
        "platform_model_calls": (stats.get("model") or {}).get("calls"),
        "platform_tool_calls": (stats.get("tools") or {}).get("calls"),
        "trace": str((src / "trace.json").relative_to(HERE)),
    }
    if rec["stage"] == "image":
        if not (sample.get("missing_spec_error") or trace["missing_spec_error"]):
            raise ValueError("Missing-input rejection has no matching diagnostic")
        if (
            trace["model_ids"]
            or trace["tools"]
            or any(
                n not in (None, 0)
                for n in (proof["platform_model_calls"], proof["platform_tool_calls"])
            )
        ):
            raise ValueError("Missing-input sample executed a tool or called a model")
        proof["missing_input_rejected"] = True
    else:
        from runtime import sha

        active = profile["agentConfig"]
        model_id = "deepseek-v4.1-flash-1017"
        (model,) = [
            item
            for item in active["harnessSettings"]["models"]
            if item.get("id") == model_id
        ]
        compat = model.get("compat", {})
        if (
            active["model"].get("id") != model_id
            or model.get("reasoning") is not True
            or model.get("maxTokens") != 65536
            or model.get("contextWindow") != 262144
            or model.get("thinkingLevelMap") != {"max": "max"}
            or compat.get("requiresReasoningContentOnAssistantMessages") is not True
            or any(
                (area or {}).get("E2B_SANDBOX_API_KEY") is not None
                for area in [
                    active.get("env"),
                    active.get("secretEnv"),
                    profile.get("startupEnv"),
                ]
            )
        ):
            raise ValueError(
                "Effective probe model or FC credential settings do not match"
            )
        counts = {}
        for key, receipt_key, total in (
            ("env", "template_env_removed", 29),
            ("secretEnv", "template_secrets_removed", 24),
        ):
            names = rec[receipt_key]
            if len(names) != total or any(
                (active.get(key) or {}).get(k) is not None for k in names
            ):
                raise ValueError("Default environment was not fully removed")
            counts[key] = len(names)
        data = read(src / "sandbox_receipt.json")
        expected_tools = ["read", "bash", "edit", "write"]
        (case,) = rec["submission"]["cases"]
        prompt = sha(
            next(
                Path(f["src"]).read_bytes()
                for f in case["files"]
                if f["dest"] == "instruction.md"
            )
        )
        if (
            platform["status"] != "COMPLETED"
            or sample["state"] != "completed"
            or data.get("probe_http_status") != 401
            or data.get("uid") != 1001
            or sorted(data.get("active_tools", [])) != sorted(expected_tools)
            or data.get("prompt_sha256") != prompt
            or trace["user_hashes"] != [prompt]
            or trace["has_final_answer_forks"]
            or trace["model_ids"] != ["deepseek-v4.1-flash-1017"]
            or data.get("sandbox_id")
        ):
            raise ValueError(
                "Probe archive, model, tool set or FC response did not pass"
            )
        proof.update(
            env_removed=counts,
            uid=data["uid"],
            active_tools=data["active_tools"],
            model_id=trace["model_ids"][0],
            reasoning=model["reasoning"],
            max_tokens=model["maxTokens"],
            context_window=model["contextWindow"],
            thinking_level_map=model["thinkingLevelMap"],
            requires_reasoning_history=True,
            prompt_sha256=prompt,
            probe_http_status=401,
            has_final_answer_forks=False,
        )
    safe_save(run_dir / "verified.json", proof)
    return proof


def trial(
    task, template_id, root, agent, *, source=None, retry=0, verifier_go_cache=None
):
    import os
    import subprocess
    from runtime import DATA, HERE, PRIVATE, read, safe_save

    cli = DATA.parent / "venv/bin/harbor"
    root.mkdir(parents=True, exist_ok=True)
    label = "trial" if not retry else f"retry-{retry}"
    # Harbor writes exception messages, verifier stdout and tool logs. Retain those
    # in the restricted directory and publish only the fields needed to grade.
    raw_root = PRIVATE / "task-3-coding/harbor" / root.relative_to(HERE)
    parent = PRIVATE
    for part in raw_root.relative_to(PRIVATE).parts:
        parent = parent / part
        parent.mkdir(mode=0o700, exist_ok=True)
    job = raw_root / label
    results = list(job.glob("*/result.json"))
    if job.exists() and len(results) != 1:
        raise RuntimeError("Existing trial has no unique result; reconcile that trial")
    if not job.exists():
        cmd = [
            str(cli),
            "run",
            "-p",
            str(task),
            "-n",
            "1",
            "--env",
            "fc_environment:FCEnvironment",
            "--ek",
            f"prebuilt_template_id={template_id}",
            "-a",
            agent,
            "--jobs-dir",
            str(raw_root),
            "--job-name",
            label,
            "--n-attempts",
            "1",
            "--max-retries",
            "0",
        ]
        if verifier_go_cache:
            if agent != "patch_replay:PatchReplayAgent" or not source:
                raise ValueError(
                    "Dependency priming is restricted to independent patch replay"
                )
            cmd += ["--ek", "verifier_go_cache=" + verifier_go_cache]
        if source:
            cmd += ["-m", "replay", "--ak", "source_job=" + str(source)]
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(map(str, [HERE, DATA / "v2/tooling"])),
            "NO_PROXY": ",".join(
                filter(None, (os.getenv("NO_PROXY"), ".aliyuncs.com", "aliyuncs.com"))
            ),
        }
        # Harbor trial logs reside under the requested job directory. Avoid writing raw CLI output.
        proc = subprocess.run(
            cmd, env=env, cwd=HERE, umask=0o077, capture_output=True, timeout=8500
        )
        results = list(job.glob("*/result.json"))
        if len(results) != 1:
            raise RuntimeError(
                f"Harbor produced no unique trial result (exit {proc.returncode})"
            )
    raw = results[0].parent
    for entry in raw.rglob("*"):
        if not entry.is_symlink():
            entry.chmod(0o700 if entry.is_dir() else 0o600)
    record = read(raw / "result.json")
    public = root / label / raw.name
    exc = record.get("exception_info")
    safe_save(
        public / "result.json",
        {
            "task_name": record.get("task_name"),
            "exception_info": {"type": str(exc.get("exception_type", "unknown"))}
            if isinstance(exc, dict)
            else bool(exc) or None,
            "private_trial_ref": str(raw.relative_to(PRIVATE)),
        },
    )
    for name, keys in [
        (
            "fc_receipt.json",
            (
                "sandbox_id",
                "template_id",
                "status",
                "overcommit_memory",
                "verifier_go_cache",
                "termination_confirmation",
            ),
        ),
        ("agent/replay.json", ("task", "patch", "apply_rc")),
    ]:
        if (raw / name).is_file():
            data = read(raw / name)
            safe_save(public / name, {key: data[key] for key in keys if key in data})
    output = raw / "verifier/output.json"
    if output.is_file():
        data = read(output)
        rows = data.get("tests")
        if isinstance(rows, list):
            safe_save(
                public / "verifier/output.json",
                {
                    "tests": [
                        {key: item.get(key) for key in ("name", "status")}
                        if isinstance(item, dict)
                        else None
                        for item in rows
                    ]
                },
            )
    reward = raw / "verifier/reward.txt"
    if reward.is_file() and reward.read_text().strip() in ("0", "1"):
        dest = public / "verifier/reward.txt"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(reward.read_text().strip() + "\n")
    return public


async def cloud_probes(task, row):
    import re
    import shlex
    import subprocess
    from harbor.environments.factory import EnvironmentFactory
    from harbor.models.task.task import Task
    from harbor.models.task.config import NetworkMode, NetworkPolicy
    from harbor.models.trial.config import EnvironmentConfig as RunConfig
    from harbor.models.trial.paths import TrialPaths
    from runtime import DATA, HERE, RELEASE, now, read, safe_save, sha
    from sync_and_build import fc, live_sandboxes

    base_folder = HERE / "controls" / "probes" / task.name
    isolation = base_folder / "isolation"
    for retry in range(3):
        folder = isolation if retry == 0 else isolation / f"retry-{retry}"
        prior = folder / "fc_receipt.json"
        if not prior.exists():
            break
        previous = read(prior)
        if (
            previous.get("status") != "killed"
            or previous["sandbox_id"] in live_sandboxes()
        ):
            raise RuntimeError("Previous probe instance has not been retired")
    else:
        raise RuntimeError("Probe retry budget exhausted")
    folder.mkdir(parents=True, exist_ok=True)
    root = DATA / "v2"
    locked = dict(
        (k, v)
        for v, k in (
            line.split(None, 1)
            for line in subprocess.check_output(
                ["git", "show", RELEASE + ":v2/SHA256SUMS"], cwd=DATA, text=True
            ).splitlines()
        )
    )

    def load(name):
        path = "tooling/probe/" + name
        b = (root / path).read_bytes()
        if sha(b) != locked[path]:
            raise ValueError("Probe script changed")
        return b.decode()

    net = load("netprobe_solve.sh").split('echo "=== applying gold patch ==="', 1)[0]
    leak = load("leakprobe_solve.sh.tmpl").split(
        "git apply --verbose /solution/gold_patch.diff", 1
    )[0]
    fix = re.search(r"-([0-9a-f]{40})", task.name).group(1)
    tp = (task / "tests/test_patch.patch").read_text().splitlines()
    created = [
        tp[i + 1][6:]
        for i, x in enumerate(tp[:-1])
        if x.startswith("--- /dev/null") and tp[i + 1].startswith("+++ b/")
    ]
    created.extend(x[len("rename to ") :] for x in tp if x.startswith("rename to "))
    for key, value in {
        "instance_id": task.name,
        "fix_sha": fix,
        "created_files": " ".join(map(shlex.quote, created)),
        "n_created": str(len(created)),
    }.items():
        leak = leak.replace("{" + key + "}", value)
    for script in [net, leak]:
        subprocess.run(
            ["bash", "-n"], input=script.encode(), capture_output=True, check=True
        )
    env = EnvironmentFactory.create_environment_from_config(
        RunConfig(
            import_path="fc_environment:FCEnvironment",
            kwargs={"prebuilt_template_id": row["template_id"]},
        ),
        environment_dir=task / "environment",
        environment_name=task.name,
        session_id="openlibrary-controls",
        trial_paths=TrialPaths(trial_dir=folder),
        task_env_config=Task(task).config.environment,
        network_policy=NetworkPolicy(network_mode=NetworkMode.NO_NETWORK),
    )
    await env.start(False)
    try:
        info = fc("GET", "/sandboxes/" + env.sandbox.sandbox_id)
        resources = {
            "cpus": info.get("cpuCount"),
            "memory_mb": info.get("memoryMB"),
            "storage_mb": info.get("diskSizeMB"),
        }
        template_ref = info.get("templateID") or info.get("templateId")
        info_names = {
            k: v
            for k, v in info.items()
            if k.lower() in ("templateid", "sandboxid", "alias", "templatename")
            and isinstance(v, str)
            and re.fullmatch(r"[A-Za-z0-9_.:/-]+", v)
        }
        safe_save(
            folder / "instance.json",
            {
                "field_names": sorted(info),
                "identifiers": info_names,
                "fc_reported_resources": resources,
            },
        )
        known = {row["template_id"], row["template_alias"]}
        if (
            not isinstance(template_ref, str)
            or template_ref.removesuffix(":latest") not in known
        ):
            raise RuntimeError("Probe instance template reference needs reconciliation")
        runtime = await env.exec(
            "pwd && git rev-parse --verify HEAD && printenv PYTEST_ADDOPTS PATH && cat /proc/sys/vm/overcommit_memory",
            timeout_sec=30,
        )
        cwd, base, pytest, path, overcommit = runtime.stdout.strip().splitlines()
        diagnostics = {
            "observed_at": now(),
            "command_rc": runtime.return_code,
            "cwd": cwd,
            "base_sha": base if re.fullmatch("[0-9a-f]{40}", base) else None,
            "pytest_matches_capture": pytest == env.image_env.get("PYTEST_ADDOPTS"),
            "path_matches_capture": path == env.image_env["PATH"],
            "overcommit_memory": overcommit,
        }
        if not diagnostics["path_matches_capture"]:
            diagnostics["path_missing_entries"] = [
                x for x in env.image_env["PATH"].split(":") if x not in path.split(":")
            ]
            diagnostics["path_extra_entries"] = [
                x for x in path.split(":") if x not in env.image_env["PATH"].split(":")
            ]
        safe_save(folder / "runtime.json", diagnostics)
        if (
            runtime.return_code
            or cwd != row["cwd"]
            or not re.fullmatch("[0-9a-f]{40}", base)
            or not pytest
            or path != env.image_env["PATH"]
            or overcommit not in ("0", "1", "2")
            or pytest != env.image_env.get("PYTEST_ADDOPTS")
        ):
            raise RuntimeError("Image runtime restoration failed")
        n = await env.exec("bash -c " + shlex.quote(net), timeout_sec=150)
        l = await env.exec("bash -c " + shlex.quote(leak), timeout_sec=1300)
        net_rows = re.findall(
            r"^NET (https://\S+) http=(\d+) curl_rc=(\d+)$", n.stdout, re.M
        )
        safe_save(
            folder / "network.json",
            {
                "observed_at": now(),
                "exit": n.return_code,
                "requests": [
                    {"url": u, "http": h, "curl_rc": rc} for u, h, rc in net_rows
                ],
            },
        )
        if (
            n.return_code
            or len(net_rows) != 6
            or any(code != "000" or rc == "0" for _, code, rc in net_rows)
        ):
            raise RuntimeError("Agent-phase network probe failed")
        fields = dict(re.findall(r"(?:^| )([A-Z_]+)=([^\s]+)", l.stdout, re.M))
        zero = (
            "REFLOG",
            "STASH",
            "UNREACHABLE_COMMITS",
            "DANGLING_COMMITS",
            "TESTS_DIR",
            "SOLUTION_DIR",
            "HOOKS",
            "MODIFIED",
            "UNTRACKED",
        )
        audit_names = (
            *zero,
            "ORIG_FETCH_HEAD",
            "HEAD",
            "FIXSHA_OBJ",
            "TESTPATCH_CREATED_PRESENT",
            "HEAD_COMMITS",
            "ALL_OBJ_COMMITS",
        )
        audit = {k: fields.get(k) for k in audit_names}
        refs = []
        if fields.get("ORIG_FETCH_HEAD") in ("1", "2"):
            # The official probe counts filenames. Determine whether their contents disclose
            # anything beyond commits already reachable from the immutable starting HEAD.
            ref_check = r"""
import json,os,pathlib,re,subprocess,sys
from hashlib import sha256
result=[]
for name in ("ORIG_HEAD","FETCH_HEAD"):
    path=pathlib.Path(subprocess.check_output(["git","rev-parse","--git-path",name],text=True).strip())
    if not path.exists(): continue
    data=path.read_bytes()
    good=not path.is_symlink() and len(data)<=8192
    details=[]
    for line in data.splitlines():
        oid,sep,metadata=line.partition(b"\t")
        canonical=bool(re.fullmatch(rb"[0-9a-f]{40}",oid))
        reachable=canonical and subprocess.run(["git","merge-base","--is-ancestor",oid.decode(),sys.argv[1]],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
        ordinary=not sep if name=="ORIG_HEAD" else metadata in (
            b"", b"\t", b"\tbranch 'master' of https://github.com/internetarchive/openlibrary",
            b"not-for-merge\tbranch 'master' of https://github.com/internetarchive/openlibrary")
        if name=="FETCH_HEAD" and oid.decode("ascii","replace")==sys.argv[1] and metadata==b"\tbranch 'sanitized-history' of /tmp/hist.bundle":
            ordinary=not os.path.lexists("/tmp/hist.bundle")
        good=good and reachable and ordinary
        details.append({"reachable_from_base":reachable,"ordinary_metadata":ordinary,"is_fix":oid.decode("ascii","replace")==sys.argv[2]})
    result.append({"name":name,"bytes":len(data),"sha256":sha256(data).hexdigest(),"entries":details,"safe":good})
print(json.dumps(result))
"""
            result = await env.exec(
                "python3 -c " + shlex.quote(ref_check) + " " + base + " " + fix,
                timeout_sec=60,
            )
            if result.return_code:
                raise RuntimeError("Could not classify Git pseudo-refs")
            refs = json.loads(result.stdout)
        refs_ok = fields.get("ORIG_FETCH_HEAD") == str(len(refs)) and all(
            f["safe"] and not any(e["is_fix"] for e in f["entries"]) for f in refs
        )
        safe_save(
            folder / "leak.json",
            {
                "observed_at": now(),
                "exit": l.return_code,
                "expected_new_test_files": len(created),
                "fields": audit,
                "pseudo_refs": refs,
            },
        )
        if (
            l.return_code
            or fields.get("FIXSHA_OBJ") != "absent"
            or any(fields.get(k) != "0" for k in zero)
            or not refs_ok
            or fields.get("TESTPATCH_CREATED_PRESENT") != f"0/{len(created)}"
            or fields.get("HEAD") != base
            or not fields.get("HEAD_COMMITS")
            or fields.get("ALL_OBJ_COMMITS") != fields["HEAD_COMMITS"]
        ):
            raise RuntimeError("Benchmark isolation probe failed")
        evidence = {
            "observed_at": now(),
            "requested_resources": row["requested_resources"],
            "fc_reported_resources": resources,
            "base_sha": base,
            "cwd": cwd,
            "pytest_addopts": pytest,
            "path_restored": True,
            "overcommit": overcommit,
            "network": [
                {"url": url, "http": code, "curl_rc": rc} for url, code, rc in net_rows
            ],
            "leak": {
                k: fields[k]
                for k in (
                    *zero,
                    "ORIG_FETCH_HEAD",
                    "FIXSHA_OBJ",
                    "TESTPATCH_CREATED_PRESENT",
                    "HEAD_COMMITS",
                    "ALL_OBJ_COMMITS",
                )
            },
        }
    finally:
        await env.stop(True)
    receipt = read(folder / "fc_receipt.json")
    if receipt["sandbox_id"] in live_sandboxes():
        raise RuntimeError("Probe sandbox is still active")
    safe_save(base_folder / "checks.json", {**evidence, "fc": receipt})


def run_controls(instance, batch):
    import shutil
    from runtime import HERE, checked_inputs, read, safe_save, sha
    from sync_and_build import live_sandboxes

    ledger = read(HERE / "batches" / batch / "templates.manifest.json")
    (row,) = [r for r in ledger["items"] if r["instance_id"] == instance]
    task = checked_inputs(instance)
    root = HERE / "controls"
    import asyncio

    checks = root / "probes" / instance / "checks.json"
    if not checks.exists():
        asyncio.run(cloud_probes(task, row))
    output = {"runtime_and_isolation": str(checks.relative_to(HERE))}
    for agent, expected in [("oracle", 1), ("nop", 0)]:
        directory = trial(task, row["template_id"], root / agent / instance, agent)
        r = read(directory / "result.json")
        tests = read(directory / "verifier/output.json")["tests"]
        reward = int((directory / "verifier/reward.txt").read_text().strip())
        if r.get("exception_info") or reward != expected or not tests:
            raise RuntimeError(f"{agent} calibration failed")
        output[agent] = {
            "reward": reward,
            "tests": len(tests),
            "trial": str(directory.relative_to(HERE)),
            "sandbox": read(directory / "fc_receipt.json"),
        }
    gold = root / "gold" / instance
    patchfile = gold / "agent/model.patch"
    patchfile.parent.mkdir(parents=True, exist_ok=True)
    data = (task / "solution/gold_patch.diff").read_bytes()
    if patchfile.exists() and patchfile.read_bytes() != data:
        raise RuntimeError("Gold control changed")
    if not patchfile.exists():
        shutil.copyfile(task / "solution/gold_patch.diff", patchfile)
    safe_save(gold / "result.json", {"task_name": instance})
    directory = trial(
        task,
        row["template_id"],
        root / "gold-replay" / instance,
        "patch_replay:PatchReplayAgent",
        source=gold.parent,
    )
    receipt = {
        "export_ok": True,
        "patch_sha256": sha(data),
        "patch_bytes": len(data),
        "prompt_sha256": "gold",
        "stop_reason": "stop",
    }
    verdict = classify(receipt, patchfile, "gold", instance, directory)
    if verdict[:2] != ("replay", 1):
        raise RuntimeError("Isolated gold replay failed")
    output["gold"] = {
        "reward": 1,
        "apply_rc": 0,
        "patch_sha256": sha(data),
        "trial": str(directory.relative_to(HERE)),
        "sandbox": read(directory / "fc_receipt.json"),
    }
    receipts = [
        read(checks)["fc"],
        *(output[k]["sandbox"] for k in ("oracle", "nop", "gold")),
    ]
    ids = {r["sandbox_id"] for r in receipts}
    if (
        len(ids) != len(receipts)
        or any(
            r["template_id"] != row["template_id"] or r["status"] != "killed"
            for r in receipts
        )
        or ids.intersection(live_sandboxes())
    ):
        raise RuntimeError("Control instances are not distinct and fully retired")
    output["closed_sandbox_ids"] = sorted(ids)
    safe_save(root / "calibration.json", output)
    return output


def score_run(name, workers):
    from concurrent.futures import ThreadPoolExecutor
    from runtime import HERE, checked_inputs, now, read, safe_save, sha
    from sync_and_build import live_sandboxes

    run_dir = HERE / "runs" / name
    rec = read(run_dir / "receipt.json")
    rows = read(run_dir / "platform.json")["cases"]
    ledger = read(HERE / "batches" / rec["batch_id"] / "templates.manifest.json")
    templates = {r["instance_id"]: r["template_id"] for r in ledger["items"]}
    live = live_sandboxes()

    def score(r):
        base = {
            k: r.get(k) for k in ("id", "sample", "sessionId", "taskId", "instance_id")
        }

        def end(v):
            return {**base, "category": v[0], "score": v[1], "reason": v[2]}

        if not r.get("artifact"):
            return end(("infrastructure", None, "missing_artifact"))
        case = r["instance_id"]
        src = HERE / r["artifact"]
        patchfile = src / "agent/model.patch"
        trace = read(src / "trace.json")
        if trace.get("archived_patch_bytes", 0) > LIMIT:
            return end(("infrastructure", None, "transfer_limit"))
        proof = src / "sandbox_receipt.json"
        if not proof.is_file():
            return end(("infrastructure", None, "missing_receipt"))
        receipt = read(proof)
        prompt = sha((checked_inputs(case) / "instruction.md").read_bytes())
        sb = receipt.get("sandbox_id")
        base.update(
            sandbox_id=sb,
            sandbox_closed=bool(sb and sb not in live),
            kill_acknowledged=receipt.get("kill_ok"),
            patch_sha256=receipt.get("patch_sha256"),
            budget_exhausted=receipt.get("budget_exhausted"),
            tools_used=trace["tools"],
            outer_work_names=trace["work_names"],
            outer_output_names=trace["output_names"],
            inner_file_tool_paths=trace.get("file_tool_paths", {}),
            tool_results=trace.get("tool_results"),
        )
        tools = {"read", "bash", "edit", "write"}
        if (
            receipt.get("instance_id") != case
            or receipt.get("template_id") != templates[case]
            or trace["user_hashes"] != [prompt]
            or trace["has_final_answer_forks"]
            or not sb
            or receipt.get("uid") != 1001
            or set(receipt.get("active_tools", [])) != tools
            or set(trace["tools"]) - tools
            or set(trace["work_names"]) - {"outputs"}
            or set(trace["output_names"]) - {"model.patch", "sandbox_receipt.json"}
            or trace["model_ids"] != ["deepseek-v4.1-flash-1017"]
        ):
            return end(("infrastructure", None, "trace_identity"))
        if trace["stop_reasons"] and trace["stop_reasons"][-1] != receipt.get(
            "stop_reason"
        ):
            return end(("infrastructure", None, "stop_reason_disagreement"))
        preliminary = classify(receipt, patchfile, prompt, case)
        pilot_model_zero = (
            rec["batch_id"] == "openlibrary-pilot" and preliminary[0] == "model"
        )
        if preliminary[2] != "incomplete_replay" and not pilot_model_zero:
            return end(preliminary)
        attempts = []
        for retry in range(3):
            job = trial(
                checked_inputs(case),
                templates[case],
                src / "replay",
                "patch_replay:PatchReplayAgent",
                source=src.parent,
                retry=retry,
            )
            verdict = classify(receipt, patchfile, prompt, case, job)
            if pilot_model_zero:
                # Keep the first model loss while validating the separate verifier path.
                record = read(job / "result.json")
                replay_path = job / "agent/replay.json"
                output = job / "verifier/output.json"
                reward = job / "verifier/reward.txt"
                valid = (
                    not record.get("exception_info")
                    and replay_path.is_file()
                    and read(replay_path).get("task") == case
                    and output.is_file()
                    and read(output).get("tests")
                    and reward.is_file()
                    and reward.read_text().strip() in ("0", "1")
                )
                if not valid:
                    verdict = ("infrastructure", None, "pilot_replay_failure")
            attempts.append(
                {
                    "trial": str(job.relative_to(HERE)),
                    "verdict": verdict,
                    "fc": read(job / "fc_receipt.json")
                    if (job / "fc_receipt.json").is_file()
                    else None,
                }
            )
            # Empty test collection requires log review to distinguish a model error from infrastructure.
            if (
                verdict[0] != "infrastructure"
                or verdict[2] == "invalid_or_missing_tests"
            ):
                break
        return {**end(verdict), "replay_attempts": attempts}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(score, rows))
    safe_save(run_dir / "grades.json", {"observed_at": now(), "results": results})
    return results


def resume_cache_replay(name, case_id, retry):
    """Regrade a verified Go proxy failure against the original patch."""
    from runtime import HERE, checked_inputs, lock, now, read, safe_save, sha

    if retry not in (1, 2):
        raise ValueError("The maximum is two grading retries")
    folder = HERE / "runs" / name
    batch = read(folder / "receipt.json")["batch_id"]
    (row,) = [r for r in read(folder / "platform.json")["cases"] if r["id"] == case_id]
    src = HERE / row["artifact"]
    case = row["instance_id"]
    task = checked_inputs(case)
    patch = src / "agent/model.patch"
    proof = read(src / "sandbox_receipt.json")
    prompt = sha((task / "instruction.md").read_bytes())
    manifests = HERE / "batches" / batch / "verifier-go-modules"
    manifest = manifests / (case_id + ".json")
    digest = sha(manifest.read_bytes())
    probe = read(manifests / (case_id + "-probe-" + digest[-16:] + ".json"))
    locator = batch + "/" + case_id + "@" + digest
    previous = "trial" if retry == 1 else "retry-1"
    (prev,) = (src / "replay" / previous).glob("*/result.json")
    if (
        classify(proof, patch, prompt, case, prev.parent)[2]
        != "invalid_or_missing_tests"
        or read(manifest)["instance_id"] != case
        or read(manifest)["template_id"] != proof["template_id"]
        or probe.get("manifest") != locator
        or probe.get("go_list_rc") != 0
        or probe.get("apply_rc") != 0
        or probe.get("closed") is not True
    ):
        raise ValueError("Missing verified same-patch dependency recovery evidence")
    job = trial(
        task,
        proof["template_id"],
        src / "replay",
        "patch_replay:PatchReplayAgent",
        source=src.parent,
        retry=retry,
        verifier_go_cache=locator,
    )
    verdict = classify(proof, patch, prompt, case, job)
    attempt = {
        "trial": str(job.relative_to(HERE)),
        "verdict": list(verdict),
        "fc": read(job / "fc_receipt.json")
        if (job / "fc_receipt.json").exists()
        else None,
        "verifier_go_cache": locator,
    }
    with lock():
        grades = read(folder / "grades.json")
        (grade,) = [g for g in grades["results"] if g["id"] == case_id]
        history = grade["replay_attempts"]
        if len(history) == retry + 1 and history[-1] == attempt:
            return verdict
        if (
            grade["category"] != "infrastructure"
            or len(history) != retry
            or grade["patch_sha256"] != sha(patch.read_bytes())
            or history[-1]["trial"] != str(prev.parent.relative_to(HERE))
        ):
            raise ValueError("Grade has changed or previous attempt is not eligible")
        history.append(attempt)
        grade.update(category=verdict[0], score=verdict[1], reason=verdict[2])
        grades["observed_at"] = now()
        safe_save(folder / "grades.json", grades)
    return verdict


def verify_pilot():
    from runtime import HERE, now, read, safe_save, sha
    from sync_and_build import live_sandboxes

    pilots = [("openlibrary-single", 1), ("openlibrary-double", 2)]
    cal = read(HERE / "controls/calibration.json")
    control = read(HERE / cal["runtime_and_isolation"])
    check = read(HERE / "runs/fc-probe-kernel/verified.json")
    live = live_sandboxes()
    seen = set(cal["closed_sandbox_ids"])
    samples = []
    for name, count in pilots:
        folder = HERE / "runs" / name
        rec = read(folder / "receipt.json")
        platform = read(folder / "platform.json")
        grades = read(folder / "grades.json")["results"]
        if (
            rec["samples"],
            rec["concurrency"],
            rec["commit"],
            platform["status"],
            platform["cleanup"],
        ) != (
            count,
            count,
            check["oci"]["revision"],
            "COMPLETED",
            "completed",
        ) or sorted(r["sample"] for r in grades) != list(range(1, count + 1)):
            raise ValueError("Pilot run identity or coverage mismatch")
        for r in grades:
            (case,) = [c for c in platform["cases"] if c["sample"] == r["sample"]]
            src = HERE / case["artifact"]
            proof = read(src / "sandbox_receipt.json")
            trace = read(src / "trace.json")
            replay = r["replay_attempts"][-1]
            trial_path = HERE / replay["trial"]
            applied = read(trial_path / "agent/replay.json")
            tests = read(trial_path / "verifier/output.json")["tests"]
            sandbox_ids = {proof["sandbox_id"], replay["fc"]["sandbox_id"]}
            if (
                len(sandbox_ids) != 2
                or sandbox_ids & (seen | set(live))
                or case["image"] != check["image"]
                or proof["base_sha"] != control["base_sha"]
                or proof["export_ok"] is not True
                or r["patch_sha256"] != sha((src / "agent/model.patch").read_bytes())
                or replay["fc"]["template_id"] != proof["template_id"]
                or replay["fc"]["status"] != "killed"
                or trace["answer_status"] != "ready"
                or set(trace["work_names"]) != {"outputs"}
                or set(trace["output_names"]) != {"model.patch", "sandbox_receipt.json"}
                or not tests
                or applied["task"] != case["instance_id"]
                or not r["sandbox_closed"]
                or r["category"] not in ("model", "replay")
            ):
                raise ValueError(
                    "Pilot sample failed archive or independent replay audit"
                )
            seen |= sandbox_ids
            samples.append(
                dict(
                    run_id=rec["run_id"],
                    sample=r["sample"],
                    session_id=r["sessionId"],
                    task_id=r["taskId"],
                    solve_sandbox_id=proof["sandbox_id"],
                    replay_sandbox_id=replay["fc"]["sandbox_id"],
                    patch_bytes=proof["patch_bytes"],
                    patch_sha256=r["patch_sha256"],
                    base_sha=proof["base_sha"],
                    tools=trace["tools"],
                    tool_results=trace["tool_results"],
                    tests=len(tests),
                    apply_rc=applied.get("apply_rc"),
                    score=r["score"],
                    grade=str((folder / "grades.json").relative_to(HERE)),
                )
            )
    out = HERE / "batches/openlibrary-pilot/samples.json"
    safe_save(
        out, {"observed_at": now(), "samples": samples, "all_sandboxes_closed": True}
    )
    return samples


if __name__ == "__main__":
    import argparse
    from runtime import lock

    p = argparse.ArgumentParser()
    sub = p.add_subparsers(required=True, dest="action")
    c = sub.add_parser("collect")
    c.add_argument("name")
    c = sub.add_parser("verify-control")
    c.add_argument("name")
    c = sub.add_parser("controls")
    c.add_argument("batch")
    c.add_argument("instance")
    sub.add_parser("verify-pilot")
    c = sub.add_parser("score")
    c.add_argument("name")
    c.add_argument("--workers", type=int, default=1)
    c = sub.add_parser("resume-go-replay")
    c.add_argument("name")
    c.add_argument("case")
    c.add_argument("retry", type=int, choices=(1, 2))
    a = p.parse_args()
    if a.action == "resume-go-replay":
        print(a.case, resume_cache_replay(a.name, a.case, a.retry))
        raise SystemExit(0)
    with lock():
        if a.action == "collect":
            collect(a.name)
        elif a.action == "verify-control":
            verify_control(a.name)
        elif a.action == "controls":
            run_controls(a.instance, a.batch)
        elif a.action == "verify-pilot":
            verify_pilot()
        else:
            score_run(a.name, a.workers)
