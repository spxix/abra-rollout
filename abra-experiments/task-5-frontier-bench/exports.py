"""Reconcile finished FC exports before cleanup or any replacement submission."""

import base64, inspect, json, os, re, shlex, time
from probe import archive_sample, encoded, now, read, save, sha
from fc_replay import (
    Sandbox,
    DOMAIN,
    environment,
    fc_options,
    pull,
    restricted,
    run,
    store_private,
)
from templates import fc, gone
from runtime import ssh
from operations import event


def inspect_export():
    import base64, contextlib, io, json, sys
    from pathlib import Path

    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        archive_sample()
    data = json.loads(output.getvalue())
    r = data.get("receipt") or {}
    files = {}
    for name in ("model.patch", "world_state.json"):
        p = Path(data["trace"]["path"]) / "work/outputs" / name
        if p.exists():
            assert p.is_file() and not p.is_symlink()
            files[name] = base64.b64encode(p.read_bytes()).decode()
    print(json.dumps(dict(receipt=r, files=files)))


def observe(row):
    code = (
        inspect.getsource(archive_sample)
        + "\n"
        + inspect.getsource(inspect_export)
        + "\ninspect_export()"
    )
    payload = {k: row[k] for k in ("sessionId", "taskId", "executionId") if row.get(k)}
    return json.loads(
        ssh("python3 -c " + shlex.quote(code), encoded(payload), timeout=180)
    )


def ownership(sid, r):
    try:
        detail = fc("GET", "/sandboxes/" + sid)
    except RuntimeError as exc:
        if str(exc) == "FC GET HTTP 404":
            return False
        raise
    meta = detail.get("metadata") or {}
    assert detail["sandboxID"] == sid and meta.get("instance_id") == r["instance_id"]
    assert (
        meta.get("abra_session") == r["session_id"]
        and meta.get("abra_creation") == r["creation_id"]
    )
    return True


def retrieve(r, spec, seconds):
    # No execution of model-supplied commands. Read the frozen simulator state
    # or regenerate only the committed diff on the same quiesced instance.
    assert r["quiesced"] and seconds > 0
    for key in ("NO_PROXY", "no_proxy"):
        if DOMAIN not in os.environ.get(key, ""):
            os.environ[key] = os.environ.get(key, "") + "," + DOMAIN + ",." + DOMAIN
    box = Sandbox.connect(r["sandbox_id"], timeout=seconds, **fc_options())
    env = environment(box)
    path = "/tmp/abra-automationbench/world_state.json"
    if r["required_artifact"] == "model.patch":
        base = r["base_sha"]
        assert (
            re.fullmatch("[0-9a-f]{40}", base)
            and spec.get("patch_source") == "committed"
        )
        path = run(box, "mktemp /tmp/recover.XXXXXXXX", env)
        assert re.fullmatch("/tmp/recover[.][A-Za-z0-9]+", path)
        run(
            box,
            "git -c safe.directory=/app diff --binary --no-ext-diff --no-textconv "
            + base
            + " HEAD > "
            + path,
            env,
        )
    size = int(run(box, "stat -c %s -- " + path, env))
    assert 0 <= size <= 33554432
    data = pull(box, path)
    assert (
        len(data) == size
        and sha(data) == run(box, "sha256sum -- " + path, env).split()[0]
    )
    return data


def reconcile(folder, record, row, live_id=None, *, inspect_case=observe):
    from recovery import settle_verified

    rid = record["run_id"]
    cid = row["id"]
    path = folder / "exports" / rid / (cid + ".json")
    dest = restricted(folder) / cid
    previous = read(path) if path.exists() else {}
    if previous:
        assert (previous["run_id"], previous["session_id"], previous["task_id"]) == (
            rid,
            row["sessionId"],
            row["taskId"],
        )
        if previous.get("termination_http") == 404:
            return previous["outcome"]
        if previous.get("next_check_ms", 0) > time.time() * 1000:
            return "pending"
    data = inspect_case(row)
    r = data["receipt"]
    spec = read(dest / "inputs/task_spec.json")
    assert (
        sha((dest / "inputs/task_spec.json").read_bytes())
        == record["inputs"][cid]["task_spec.json"]
    )
    assert row["image"] == record["image"] and row["sample"] == 1
    assert (
        r["instance_id"] == cid
        and r["template_id"] == spec["template_id"]
        and r["prompt_sha256"] == spec["prompt_sha256"]
    )
    assert r["status"] == "finished" and r.get("answer_finished_ms")
    name = "world_state.json" if spec.get("tool_profile") else "model.patch"
    assert r["required_artifact"] == name and set(data["files"]) <= {name}
    sid = r["sandbox_id"]
    assert not live_id or live_id == sid
    lease = r.get("recovery") or {}
    deadline = lease.get("deadline_ms", 0)
    proof = dict(
        run_id=rid,
        id=cid,
        session_id=row["sessionId"],
        task_id=row["taskId"],
        sandbox_id=sid,
        required_file=name,
        answer_finished_ms=r["answer_finished_ms"],
        export_ok=r["export_ok"],
        archive_verified=r["archive_verified"],
        export_attempts=r["export_attempts"],
        deadline_ms=deadline,
        recovery_attempts=previous.get("recovery_attempts", []),
        outcome="pending",
        cleanup="pending",
    )
    if "sha256" in previous:
        proof.update(sha256=previous["sha256"], bytes=previous["bytes"])
    save(path, proof)
    key = "world_state" if name == "world_state.json" else "patch"
    private = dest / "exports" / rid / name
    blob = private.read_bytes() if private.exists() else None
    if blob is not None and (
        sha(blob) != proof.get("sha256") or len(blob) != proof.get("bytes")
    ):
        raise ValueError("Unverified recovery file")
    if name in data["files"]:
        candidate = base64.b64decode(data["files"][name], validate=True)
        if sha(candidate) == r.get(key + "_sha256") and len(candidate) == r.get(
            key + "_bytes"
        ):
            blob = candidate
        elif not lease:
            raise ValueError("Archive differs from verified export")
    live = ownership(sid, r)
    attempts = proof["recovery_attempts"]
    remaining = int(deadline / 1000 - time.time())
    if (
        blob is None
        and live
        and remaining > 0
        and len(attempts) < 3
        and r.get("quiesced")
    ):
        entry = dict(started_at=now(), attempt=len(attempts) + 1)
        attempts.append(entry)
        save(path, proof)
        try:
            blob = retrieve(r, spec, remaining)
        except Exception as exc:
            entry.update(error=type(exc).__name__, outcome="failed", ended_at=now())
            proof["next_check_ms"] = int(time.time() * 1000) + 1000 * 2 ** len(attempts)
            save(path, proof)
            event("export_recovery", id=cid, run_id=rid, **entry)
            return "pending"
        entry.update(outcome="read_verified", ended_at=now())
    if blob is not None:
        if name == "world_state.json":
            assert isinstance(json.loads(blob), dict)
        proof.update(sha256=sha(blob), bytes=len(blob))
        save(path, proof)
        store_private(private, blob)
        assert sha(private.read_bytes()) == sha(blob)
        proof.update(
            outcome="verified", sha256=sha(blob), bytes=len(blob), archived_at=now()
        )
        save(path, proof)
    elif live and time.time() * 1000 < deadline:
        proof["next_check_ms"] = min(deadline, int(time.time() * 1000) + 30000)
        save(path, proof)
        return "pending"
    elif r.get("stop_reason") in ("length", "max_tokens"):
        raise RuntimeError("Length stop cannot be resampled")
    elif not lease and r.get("archive_verified"):
        raise RuntimeError("Verified archive missing; reconcile storage before retry")
    else:
        proof.update(outcome="lost", original_available=False)
    if live:
        settle_verified(folder, record, row, sid, r)
    proof.update(termination_http=gone(sid), cleanup="confirmed", closed_at=now())
    save(path, proof)
    event(
        "export_settled",
        id=cid,
        run_id=rid,
        outcome=proof["outcome"],
        recovery_attempts=len(attempts),
        termination_http=404,
    )
    return proof["outcome"]


def overlay(folder, record, row, receipt, files):
    path = folder / "exports" / record["run_id"] / (row["id"] + ".json")
    if not path.exists():
        return None
    proof = read(path)
    assert proof["outcome"] == "verified" and proof["termination_http"] == 404
    assert (
        proof["session_id"] == row["sessionId"]
        and proof["sandbox_id"] == receipt["sandbox_id"]
    )
    name = proof["required_file"]
    blob = (
        restricted(folder) / row["id"] / "exports" / record["run_id"] / name
    ).read_bytes()
    assert sha(blob) == proof["sha256"] and len(blob) == proof["bytes"]
    key = "world_state" if name == "world_state.json" else "patch"
    files[name] = blob
    receipt.update(
        export_ok=True, **{key + "_sha256": sha(blob), key + "_bytes": len(blob)}
    )
    return proof


def rates(proofs):
    """One required artifact per attempt, including lost originals before outer retries."""
    first = final = 0
    for proof in proofs:
        assert proof["termination_http"] == 404 and proof["outcome"] in (
            "verified",
            "lost",
        )
        steps = [
            a
            for a in proof["export_attempts"]
            if a["artifact"] == proof["required_file"]
        ]
        ok = proof["outcome"] == "verified"
        final += ok
        first += bool(
            ok
            and proof["archive_verified"]
            and steps
            and not proof["recovery_attempts"]
            and all(a["attempt"] == 1 and a["outcome"] == "ok" for a in steps)
        )
    n = len(proofs)

    def ratio(k, total):
        return dict(success=k, total=total, rate=k / total if total else None)

    return dict(
        first=ratio(first, n),
        recovery=ratio(final - first, n - first),
        final=ratio(final, n),
    )
