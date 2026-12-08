"""Exercise the frozen export contract against owned templates, retaining all originals."""

import os, subprocess, uuid, time
from validate import HERE, OLD, commit, selection, cfg, p, m, read, save, sha
from validate import installed, h
import validate
import export_drill as drill

s = m.s
root = HERE / "validation" / commit[:8] / "fc"
private = p.PRIVATE / "experiments" / sha(str(root).encode())
repo = p.ROOT.parent / "AbraNext-infron"
cid = "synthetic-world-export"


def revision(*args):
    assert args == ("rev-parse", "HEAD")
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def fixture(b):
    ledger = read(OLD.parent / b / "templates.json")
    item = ledger["items"][0]
    tid = item["template_id"]
    live = s.templates.inventory()[tid]
    assert ledger["status"] == "ready" and not live["public"]
    assert (
        live["build_id"] == item["build_id"]
        and item["template_alias"] in live["aliases"]
    )
    assert item["batch_id"].startswith(ledger["batch_id"])
    return tid


def drills():
    assert not s.templates.live_sandboxes()
    assert not subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=repo
    )
    assert revision("rev-parse", "HEAD") == commit
    drill.ROOT, drill.REPO, drill.source_git = root, repo, revision
    for name in ("NO_PROXY", "no_proxy"):
        os.environ[name] = (
            os.environ.get(name, "") + "," + drill.DOMAIN + ",." + drill.DOMAIN
        )
    for kind, b in [("world", "automation"), ("patch", "deepswe")]:
        tid = fixture(b)
        for inject in (False, True):
            drill.drill(kind, inject, tid)


def smoke():
    proof = read(vision / "verified.json")
    assert proof["passed"] and proof["commit"] == commit
    models, identity = selection(service)
    assert read(vision / "receipt.json")["configuration"] == identity
    checks = []
    for kind in ("world", "patch"):
        for suffix in ("success", "retain"):
            f = root / "drill" / ("export-" + kind + "-" + suffix) / "verified.json"
            v = read(f)
            assert (
                v["passed"] and v["commit"] == commit and v["termination_http"] == 404
            )
            assert v["inject"] == (suffix == "retain") and v["kind"] == kind
            checks.append(f)
    folder = root / "smoke"
    dest = folder / "wave-001"
    path = dest / "receipt.json"
    if not path.exists():
        assert not p.active_runs() and not s.templates.live_sandboxes()
        tid = fixture("automation")
        opts = dict(
            artifact_mode="final_message",
            timeout_sec=300,
            max_steps=50,
            tools=[],
            tool_profile="automationbench_api",
        )
        data = {
            "instruction.md": b"Reply with the word ready. Do not call any tools.",
            "system_prompt.md": b"Answer directly without tools.",
            "initial_state.json": p.encoded(
                dict(initial_state={}, allowed_services=[])
            ),
        }
        uploads, hashes, n, _ = s.fc_run.attachments(
            folder, [(cid, tid, (opts, data))], 1, 600
        )
        payload = read(vision / "receipt.json")["submission"]
        profile = p.abra_json("profile", "--json")
        assert not profile.get("startupEnv") and payload["config"]["agentConfig"] == {
            k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")
        }
        payload.update(
            cases=uploads,
            episodeTimeoutS=1200,
            deadlineS=4800,
            env=cfg.environment(models, service),
        )
        payload["env"]["E2B_SANDBOX_API_KEY"] = s.fc_run.secret("direct-e2b.key")
        data = p.encoded(payload)
        rid = str(uuid.uuid4())
        save(
            path,
            dict(
                run_id=rid,
                prepared_at=p.now(),
                commit=commit,
                image=proof["image"],
                inputs=hashes,
                case_ids=[cid],
                service=service,
                model=identity["model"],
                configuration=identity,
                concurrency=1,
                samples_per_case=1,
                fc_key_present=True,
                payload_sha256=sha(data),
            ),
            True,
        )
        print(rid, flush=True)
        m.Runner.send(dest, rid, data)
    record = read(path)
    assert record["configuration"] == identity and record["commit"] == commit
    rid = record["run_id"]
    while True:
        done, rows = s.recovery.status(record)
        if done:
            break
        time.sleep(10)
    row = rows[cid]
    assert row["state"] == "completed" and row["image"] == proof["image"]
    runner = m.Runner.configured(
        root, ["arxivmath"], 1, validate.spec, service, identity["model"]["id"]
    )
    runner.use_model_proof(vision)
    runner.profile(record)
    while s.exports.reconcile(folder, record, row) == "pending":
        time.sleep(5)
    result = m.fc_archive.archive_locked(folder, record, row)
    assert (
        result["original_export_ok"]
        and result["termination_http"] == 404
        and not result["tool_calls"]
    )
    export = folder / "exports" / rid / (cid + ".json")
    v = read(export)
    assert v["archive_verified"] and not v["recovery_attempts"]
    archive = p.remote(p.archive_sample, row)
    attempt = archive["trace"]["path"]
    profile = p.abra_json("profile", "--run", rid, "--json")
    (entry,) = [
        e
        for e in profile["agentConfig"]["harnessSettings"]["models"]
        if e["id"] == identity["model"]["id"]
    ]
    audit = installed(archive, entry)
    events = p.remote(h.journal, dict(attempt=attempt))
    (req,) = [e["data"] for e in events if e["kind"] == "abra.request"]
    (resp,) = [e["data"] for e in events if e["kind"] == "abra.response"]
    expected = next(
        e["data"]["params"] for e in proof["events"] if e["kind"] == "abra.request"
    )
    assert req["params"] == expected
    route = identity["model"].get("extra_body", {}).get("provider", {})
    assert not route.get("only") or resp["provider"] in route["only"]
    assert (
        not route.get("service_tier") or resp["service_tier"] == route["service_tier"]
    )
    assert resp["total_tokens"] > 0
    checks.extend([path, export, folder / "answers" / (cid + ".json")])
    final = root / "verified.json"
    save(
        final,
        dict(
            passed=True,
            observed_at=read(final)["observed_at"] if final.exists() else p.now(),
            run_id=rid,
            session_id=row["sessionId"],
            task_id=row["taskId"],
            commit=commit,
            image=proof["image"],
            configuration=identity,
            termination_http=404,
            audit=audit,
            events=events,
            files={str(f.relative_to(root)): sha(f.read_bytes()) for f in checks},
        ),
        True,
    )


if __name__ == "__main__":
    os.umask(0o077)
    action, service = validate.arguments(["drill", "smoke"])
    vision = root.parent / service
    p.account()
    s.ops.OPS = root / "operations"
    s.fc_replay.private_outputs[root] = private
    with s.deep.locked("evaluation"):
        if action == "drill":
            drills()
        else:
            smoke()
