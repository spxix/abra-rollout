"""Model-free real FC fault injection for the independent export release."""

import json, os, subprocess, uuid, traceback
from probe import REPO, HERE, account, source_git, read, save, sha, encoded, now
from deep import FORMAL, locked
from fc_replay import Sandbox, fc_options, restricted, store_private, environment, run, put, DOMAIN
from templates import inventory, gone
from exports import reconcile

ROOT = FORMAL / "export-runtime"
NODE = """
import {readFileSync} from 'node:fs';
import {Sandbox} from 'e2b';
import {TaskSandbox} from './packages/pi/abra-core/general/sandbox.ts';
const cfg=JSON.parse(readFileSync(0,'utf8'));
const guest=await Sandbox.connect(cfg.sid,{apiKey:cfg.key,domain:cfg.domain,apiUrl:'https://api.'+cfg.domain,validateApiKey:false,timeoutMs:900000});
const box=new TaskSandbox(cfg.spec,cfg.output);
Object.assign(box.receipt,cfg.receipt);
box.sandbox={commands:guest.commands,files:{read:async(...args)=>{
  const data=await guest.files.read(...args);
  return cfg.inject?Buffer.from('synthetic-corruption'):data;
}},kill:()=>guest.kill(),setTimeout:n=>guest.setTimeout(n)};
box.stopReason='stop';
await box.finish();
"""


def drill(kind, inject, tid):
    cid = "export-" + kind + ("-retain" if inject else "-success")
    folder = ROOT / "drill" / cid
    if (folder / "verified.json").exists():
        return
    location = folder / "sandbox.json"
    if location.exists():
        raise RuntimeError("Reconcile original drill identity")
    key = fc_options()
    uid = str(uuid.uuid4())
    session = "synthetic-" + uid
    meta = dict(
        verification=uid, abra_session=session, instance_id=cid, abra_creation=uid, abra_template=tid
    )
    spec = dict(
        mode="solve",
        execution_env="fc",
        instance_id=cid,
        template_id=tid,
        cwd="/app",
        artifact_mode="git_patch" if kind == "patch" else "final_message",
        prompt_sha256=sha(b"synthetic"),
    )
    if kind == "patch":
        spec["patch_source"] = "committed"
    else:
        spec["tool_profile"] = "automationbench_api"
    dest = restricted(folder) / cid
    store_private(dest / "inputs/task_spec.json", encoded(spec))
    record = dict(
        run_id=uid,
        case_ids=[cid],
        image="synthetic",
        commit=source_git("rev-parse", "HEAD"),
        inputs={cid: {"task_spec.json": sha(encoded(spec)), "instruction.md": spec["prompt_sha256"]}},
    )
    row = dict(id=cid, state="completed", sample=1, sessionId=session, taskId=uid, image="synthetic")
    save(folder / "receipt.json", dict(**record, prepared_at=now(), model_calls=0, inject=inject), True)
    ledger = dict(id=uid, template_id=tid, prepared_at=now())
    save(location, ledger, True)
    box = Sandbox.create(tid, timeout=900, allow_internet_access=False, metadata=meta, **key)
    sid = box.sandbox_id
    ledger.update(sandbox_id=sid)
    save(location, ledger)
    env = environment(box)
    receipt = dict(session_id=session, sandbox_id=sid, creation_id=uid)
    if kind == "patch":
        run(box, "git config --global --add safe.directory /app", env)
        base = run(box, "git rev-parse HEAD", env)
        receipt["base_sha"] = base
        expected = b""
    else:
        expected = b'{"meta":{"allowed_services":[]}}'
        run(box, "mkdir -m 700 /tmp/abra-automationbench", env)
        put(box, "/tmp/abra-automationbench/world_state.json", expected)
    out = dest / "node"
    args = dict(
        sid=sid,
        key=key["api_key"],
        domain=DOMAIN,
        spec=spec,
        output=str(out),
        receipt=receipt,
        inject=inject,
    )
    cmd = subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", NODE],
        cwd=REPO,
        input=encoded(args),
        capture_output=True,
        timeout=300,
    )
    if cmd.returncode:
        raise RuntimeError("Node drill failed")
    r = read(out / "sandbox_receipt.json")
    assert r["archive_verified"] != inject
    if inject:
        assert r["recovery"]["lease_confirmed"] and r["cleanup"] == "pending"
        assert sum(a.get("reason") == "checksum_or_length" for a in r["export_attempts"]) == 3
        import time

        for _ in range(4):
            result = reconcile(
                folder, record, row, sid, inspect_case=lambda _: dict(receipt=r, files={})
            )
            if result != "pending":
                break
            time.sleep(9)
        assert result == "verified"
        data = (dest / "exports" / uid / r["required_artifact"]).read_bytes()
    else:
        assert r["kill_ok"]
        data = (out / r["required_artifact"]).read_bytes()
    assert data == expected
    ledger.update(termination_http=gone(sid), ended_at=now())
    save(location, ledger)
    save(
        folder / "verified.json",
        dict(
            passed=True,
            commit=record["commit"],
            kind=kind,
            inject=inject,
            attempts=r["export_attempts"],
            sha256=sha(data),
            bytes=len(data),
            termination_http=404,
        ),
        True,
    )
    print(cid, "verified", flush=True)


class PatchFixture:
    ids = {"patch-template": ["export-patch-success", "export-patch-retain"]}

    def scope(self, folder):
        from deep import REPO, retained, approved

        return REPO, retained(), [approved()[0]]

    def protected(self, folder):
        from templates import PROTECTED

        return set(PROTECTED) | {
            item["template_id"]
            for b in ("office", "automation")
            for item in read(HERE / "g3" / b / "templates.json")["items"]
        }

    def references(self, folder, runs, boxes):
        from templates import PROTECTED
        from recovery import records

        allowed = {
            r["run_id"] for b in ("office", "automation") for r in records(HERE / "g3" / b / "scale")
        }
        allowed.add(read(ROOT / "receipt.json")["run_id"])
        peers = self.protected(folder) - set(PROTECTED)
        return set(runs) - allowed, {k: v for k, v in boxes.items() if v not in peers}


def main():
    account()
    assert source_git("rev-parse", "HEAD") == read(ROOT / "local.json")["commit"] and not source_git(
        "status", "--porcelain"
    )
    m = read(HERE / "g3/automation/templates.json")
    (item,) = m["items"]
    tid = item["template_id"]
    obj = inventory()[tid]
    assert m["status"] == "ready" and not obj["public"] and obj["build_id"] == item["build_id"]
    for name in ("NO_PROXY", "no_proxy"):
        os.environ[name] = os.environ.get(name, "") + "," + DOMAIN + ",." + DOMAIN
    for inject in (False, True):
        drill("world", inject, tid)
    from templates import build, retire

    peers = PatchFixture()
    folder = ROOT / "drill/patch-template"
    path = folder / "templates.json"
    if not path.exists() or read(path)["status"] == "preparing":
        build(folder, peers)
    m = read(path)
    if m["status"] == "ready":
        for inject in (False, True):
            drill("patch", inject, m["items"][0]["template_id"])
        rows = []
        for cid in peers.ids[folder.name]:
            proof = read(folder.parent / cid / "verified.json")
            assert proof["passed"] and proof["termination_http"] == 404 and proof["bytes"] == 0
            rows.append(
                dict(
                    id=cid,
                    kind="synthetic_contract_test",
                    score=int(proof["passed"]),
                    termination_http=404,
                )
            )
        save(folder / "results.json", rows, True)
        save(
            folder / "verified.json",
            dict(
                passed=True,
                batch_id=m["batch_id"],
                pending_retries=[],
                results_sha256=sha((folder / "results.json").read_bytes()),
            ),
            True,
        )
    if m["status"] != "retired":
        retire(folder, peers)
    save(
        ROOT / "drill/verified.json", dict(passed=True, real_fc=4, confirmed_404=4, model_calls=0), True
    )


if __name__ == "__main__":
    try:
        with locked("export-drill"):
            main()
    except Exception as e:
        print(type(e).__name__, [(f.name, f.lineno) for f in traceback.extract_tb(e.__traceback__)[-6:]])
        raise SystemExit(1)


def smoke():
    """Single synthetic world export through Abra, using the verified shared template."""
    import time
    from probe import active_runs
    from recovery import records, status
    from fc_run import launch, profile, attachments, archive
    from templates import live_sandboxes

    account()
    folder = ROOT / "smoke"
    if (folder / "verified.json").exists():
        return
    assert read(ROOT / "drill/verified.json")["passed"]
    assert read(ROOT / "verified.json")["oci"]["revision"] == read(ROOT / "local.json")["commit"]
    manifest = read(HERE / "g3/automation/templates.json")
    (item,) = manifest["items"]
    tid = item["template_id"]
    assert manifest["status"] == "ready" and inventory()[tid]["build_id"] == item["build_id"]
    cid = "synthetic-world-export"
    known = {r["run_id"] for b in ("office", "automation") for r in records(HERE / "g3" / b / "scale")}
    wave = folder / "wave-001"
    if not (wave / "receipt.json").exists():
        assert not set(active_runs()) - known and len(live_sandboxes()) < 128
    options = dict(
        artifact_mode="final_message",
        timeout_sec=300,
        max_steps=50,
        tools=[],
        tool_profile="automationbench_api",
    )
    data = {
        "instruction.md": b"Reply with the word ready. Do not call any tools.",
        "system_prompt.md": b"Answer directly without tools.",
        "initial_state.json": encoded(dict(initial_state={}, allowed_services=[])),
    }
    uploads, hashes, n, _ = attachments(folder, [(cid, tid, (options, data))], 1, 600)
    rid = launch(wave, "synthetic-export", uploads, hashes, n, 1200, release=ROOT)
    print("smoke", rid, flush=True)
    record = read(wave / "receipt.json")
    while True:
        done, rows = status(record)
        if done:
            break
        time.sleep(10)
    profile(record)
    row = rows[cid]
    while reconcile(folder, record, row) == "pending":
        time.sleep(5)
    result = archive(folder, record, row)
    assert (
        result["original_export_ok"] and result["termination_http"] == 404 and not result["tool_calls"]
    )
    proof = read(folder / "exports" / rid / (cid + ".json"))
    assert proof["archive_verified"] and not proof["recovery_attempts"]
    save(
        folder / "verified.json",
        dict(
            passed=True,
            run_id=rid,
            session_id=row["sessionId"],
            task_id=row["taskId"],
            commit=record["commit"],
            image=record["image"],
            termination_http=404,
            world_sha256=proof["sha256"],
            observed_at=now(),
        ),
        True,
    )
