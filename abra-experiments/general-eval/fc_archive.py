"""Frozen FC archive checks, with verified artifact admission on wrapper failure."""

import base64, inspect, json, shlex, time
from fc_run import (
    restricted,
    archive_sample,
    extra_sample,
    rejected_tools,
    remote_files,
    ssh,
    encoded,
    read,
    sha,
    budget_terminal,
    config,
    store_private,
    gone,
    FROZEN,
    now,
    save,
)


def archive_locked(batch, record, row):
    cid = row["id"]
    path = batch / "answers" / (cid + ".json")
    dest = restricted(batch) / cid
    if path.exists():
        old = read(path)
        if (old["run_id"], old["session_id"], old["task_id"]) != (
            record["run_id"],
            row["sessionId"],
            row["taskId"],
        ):
            raise ValueError("Attempt changed")
        assert not old.get("reconstruction")
        for name, digest in old["files"].items():
            if sha((dest / name).read_bytes()) != digest:
                raise ValueError("Corrupt answer archive")
        return old
    archive_start = time.monotonic()
    code = (
        "\n".join(
            inspect.getsource(fn)
            for fn in (archive_sample, extra_sample, rejected_tools, remote_files)
        )
        + "\nremote_files()"
    )
    payload = encoded(
        {k: row[k] for k in ("sessionId", "taskId", "executionId") if row.get(k)}
    )
    for delay in (0, 10, 30, 60):
        time.sleep(delay)
        try:
            data = json.loads(
                ssh("python3 -c " + shlex.quote(code), payload, timeout=480)
            )
            break
        except RuntimeError:
            if delay == 60:
                raise
    r, t, x = data["receipt"], data["trace"], data["extra"]
    spec = read(dest / "inputs/task_spec.json")
    frozen = record["inputs"][cid]
    assert {p.name: sha(p.read_bytes()) for p in (dest / "inputs").iterdir()} == frozen
    # AgenticFS may retain work and state only. Check every surviving attachment
    # and independently attest the consumed prompt and settings from the receipt.
    assert all(frozen.get(k) == v for k, v in t["input_sha256"].items())
    assert r["instance_id"] == cid and spec["prompt_sha256"] == frozen["instruction.md"]
    assert spec.get("system_prompt_sha256") == frozen.get("system_prompt.md")
    assert spec.get("initial_state_sha256") == frozen.get("initial_state.json")
    assert row["image"] == record["image"] and row["sample"] == 1
    assert r["uid"] == 1001 and r["status"] == "finished" and r["execution_env"] == "fc"
    for key in (
        "instance_id",
        "template_id",
        "artifact_mode",
        "prompt_sha256",
        "system_prompt_sha256",
        "timeout_sec",
        "max_steps",
    ):
        assert r.get(key) == spec.get(key)
    assert (
        t["user_hashes"] == [spec["prompt_sha256"]]
        and t["root_journals"] == 1
        and not t["has_final_answer_forks"]
    )
    assert t["model_ids"] == [record["model"]["id"]] and x["thinking_levels"] == ["max"]
    tools = (
        ["api_search", "api_fetch", "base64_encode"]
        if spec.get("tool_profile")
        else spec["tools"]
    )
    assert set(r["active_tools"]) == set(tools)
    rejected = sum(v for k, v in t["tools"].items() if k not in tools)
    assert rejected == data.get("rejected", 0)
    if rejected:
        assert spec.get("tool_profile") == "automationbench_api"
    assert 0 < r["steps"] <= spec.get("max_steps", float("inf"))
    if spec.get("tool_profile"):
        assert r["step_limit_reached"] == (r["steps"] == 50)
        assert len([v for v in t["stop_reasons"] if v != "error"]) <= 50
    length = (
        "length" in t["stop_reasons"]
        or r.get("stop_reason") in ("length", "max_tokens")
        or x["puck_stop"] in ("length", "max_tokens")
    )
    files = {k: base64.b64decode(v, validate=True) for k, v in data["files"].items()}
    from exports import overlay

    export_proof = overlay(batch, record, row, r, files)
    # A failed wrapper may still have a verified, gradable export. Keep
    # the original platform state and apply all input and output checks below.
    artifact_ok = (export_proof and export_proof["outcome"] == "verified") or (
        spec["artifact_mode"] == "final_message"
        and x["ready"]
        and bool((x["answer"] or "").strip())
        and (x["pi_visible"] or "").strip() == x["answer"].strip()
    )
    if (
        not length
        and row["state"] != "completed"
        and not budget_terminal(row, spec, r)
        and not artifact_ok
    ):
        raise ValueError("Review original session before grading")
    if spec["artifact_mode"] == "git_patch":
        assert (
            r["base_sha"].startswith(config(cid)["metadata"]["base_commit_hash"])
            and r["export_ok"]
        )
        required = {"model.patch": "patch"}
        if "worktree.patch" in files:
            required["worktree.patch"] = "worktree"
        elif not export_proof:
            raise ValueError("Missing diagnostic patch without export reconciliation")
    elif spec.get("tool_profile"):
        required = {"world_state.json": "world_state"}
    else:
        required = {}
    assert set(files) == set(required)
    if required:
        assert r.get("export_ok") is True
    for name, key in required.items():
        assert (
            sha(files[name]) == r[key + "_sha256"]
            and len(files[name]) == r[key + "_bytes"]
        )
    if not required:
        if (
            not length
            and not r.get("budget_exhausted")
            and (
                not x["ready"]
                or (x["answer"] or "").strip() != (x["pi_visible"] or "").strip()
            )
        ):
            raise ValueError("Answer archive needs review")
        files["answer.txt"] = (x["pi_visible"] or "").encode()
    for name, blob in files.items():
        store_private(dest / name, blob)
    stats = row.get("stats") or {}
    result = dict(
        id=cid,
        run_id=record["run_id"],
        session_id=row["sessionId"],
        task_id=row["taskId"],
        sample=1,
        template_id=r["template_id"],
        sandbox_id=r["sandbox_id"],
        termination_http=gone(r["sandbox_id"]),
        kill_ack=r.get("kill_ok"),
        archived_input_hashes=sorted(t["input_sha256"]),
        base_sha=r.get("base_sha"),
        length=length,
        steps=r["steps"],
        step_limit=r.get("step_limit_reached"),
        timeout=r.get("budget_exhausted"),
        tool_calls={k: v for k, v in t["tools"].items() if k in tools},
        rejected_tools=rejected,
        run_ms=stats.get("runMs"),
        provider_errors=(stats.get("model") or {}).get("errors"),
        transport_warning=bool(x["infra_cause"]),
        input_tokens=(stats.get("model") or {}).get("inputTokens"),
        output_tokens=(stats.get("model") or {}).get("outputTokens"),
        files={k: sha(v) for k, v in files.items()},
    )
    if record["commit"] != read(FROZEN / "receipt.json")["commit"]:
        diag = r["initialization"]
        attempts = r["creation_attempts"]
        assert not diag["failed_stage"] and r["image_path_sha256"]
        assert attempts[-1]["outcome"] == "reconnected" or (
            attempts[-1]["outcome"] == "created" and diag["create"]["http"] == 201
        )
        assert attempts[-1]["sandbox_id"] == r["sandbox_id"]
        result.update(
            creation_attempts=attempts,
            creation_id=r["creation_id"],
            kill_started_ms=r.get("kill_started_ms"),
            kill_finished_ms=r.get("kill_finished_ms"),
        )
        result.update(initialization=diag, image_path_sha256=r["image_path_sha256"])
    if export_proof:
        result.update(
            export_recovery_attempts=len(export_proof["recovery_attempts"]),
            original_export_ok=export_proof["export_ok"],
        )
    stop = r.get("stop_reason")
    result["stop_reason"] = (
        stop
        if stop in ("stop", "end_turn", "error", "length", "max_tokens")
        else "other"
    )
    if stop is not None:
        result["finish_sha256"] = sha(str(stop).encode())
    result.update(
        platform_state=row["state"], budget_terminal=budget_terminal(row, spec, r)
    )
    result.update(
        archived_at=now(), archive_ms=round(1000 * (time.monotonic() - archive_start))
    )
    save(path, result, True)
    from operations import event

    event(
        "archived",
        id=cid,
        run_id=record["run_id"],
        session_id=row["sessionId"],
        run_ms=result["run_ms"],
        archive_ms=result["archive_ms"],
        termination_http=result["termination_http"],
    )
    return result
