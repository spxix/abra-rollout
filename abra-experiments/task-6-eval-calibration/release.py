"""Build probe, without FC credentials. Reuse the frozen archive verifier read-only."""

import fcntl, json, os, subprocess, sys, tempfile, uuid
from pathlib import Path

os.umask(0o077)
sys.dont_write_bytecode = True
H = Path(__file__).resolve().parent
P = H.parents[1] / ".private" / H.name
sys.path.insert(0, str(H.parent / "task-5-frontier-bench"))
import probe as q
from fc_inventory import live_sandboxes

D = H / "release"
q.INPUT = D / "inputs"
SHA = "aa6e8cd948d1b7fcf7260f78108e0ec0d40b236b"


def config():
    template = q.abra_json("profile", "--json")
    cfg = {k: dict.fromkeys(template["agentConfig"][k]) for k in ("env", "secretEnv")}
    assert [len(cfg[k]) for k in cfg] == [29, 24] and not template.get("startupEnv")
    models = q.model_config(q.SERVICE, q.MODEL)
    provider = models["providers"][q.SERVICE]
    model = dict(
        provider["models"][0],
        input=["text", "image"],
        contextWindow=1048576,
        maxTokens=262144,
    )
    provider["models"] = [{k: v for k, v in model.items() if k != "input"}]
    return template["revision"], cfg, model, models


def submit(folder, public, secrets, info):
    assert not (folder / "receipt.json").exists()
    rid = str(uuid.uuid4())
    payload = q.encoded(dict(public, env={**public["env"], **secrets}))
    q.save(
        folder / "receipt.json",
        dict(
            run_id=rid,
            prepared_at=q.now(),
            commit=SHA,
            submission=public,
            payload_sha256=q.sha(payload),
            **info,
        ),
        True,
    )
    with tempfile.TemporaryFile(dir=P) as f:
        f.write(payload)
        f.flush()
        f.seek(0)
        p = subprocess.run(
            ["abra", "submit", rid, f"/proc/self/fd/{f.fileno()}"],
            capture_output=True,
            pass_fds=(f.fileno(),),
            timeout=600,
        )
    if p.returncode or p.stdout.decode().strip() != rid:
        raise RuntimeError("unconfirmed")
    q.save(folder / "accepted.json", dict(run_id=rid, accepted_at=q.now()), True)
    print(rid)


def run():
    q.account()
    if (D / "receipt.json").exists():
        rid = q.read(D / "receipt.json")["run_id"]
        s = q.abra_json("status", rid, "--json")
        print(rid, s["status"], (s.get("failure") or {}).get("code"))
        if s["status"] == "COMPLETED" and not (D / "verified.json").exists():
            q.verify(D)
        return
    assert (
        q.source_git(
            "ls-remote", "--exit-code", "origin", "refs/heads/wndai/eval-calibration"
        ).split()[0]
        == SHA
    )
    assert not q.active_runs() and not live_sandboxes()
    rev, cfg, model, models = config()
    public = dict(
        mode="rollout",
        sandbox="v2",
        commit=SHA,
        buildFlags={"disable-dag-filter": True},
        concurrency=1,
        samplesPerCase=1,
        episodeTimeoutS=12000,
        deadlineS=27600,
        cases=q.cases(True),
        config={"agentConfig": cfg},
        env={"ABRA_HARNESS_MODE": "general", "ABRA_GENERAL_IMAGE_MODEL": q.MODEL},
    )
    submit(
        D,
        public,
        dict(ABRA_MODELS_JSON=json.dumps(models, separators=(",", ":"))),
        dict(profile_revision=rev, service=q.SERVICE, model=model),
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(1)
    try:
        with (P / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            run()
    except Exception as e:
        import traceback

        print(
            type(e).__name__,
            [
                (Path(t.filename).name, t.lineno)
                for t in traceback.extract_tb(e.__traceback__)
            ],
        )
        sys.exit(1)
