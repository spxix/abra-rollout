"""FC-specific answer material, live reservations, and offline grading."""

import base64, json, os, subprocess, sys
from pathlib import Path
from dispatch import enabled
from . import api, cases, verify, recovery
from .resources import require


def ready(out, selected):
    private = api.PRIVATE / out.name
    rows = {}
    routing = (
        json.loads((out / "backends.json").read_bytes())
        if (out / "backends.json").exists()
        else {}
    )
    for b in selected:
        if routing.get(b) == "dind":
            order = verify.LOCK if b == "deepswe" else cases.lock(b)["order"]
            for cid in enabled(json.loads((out / "schedule.json").read_bytes()), order):
                rows[cid] = cases.inputs(private, b, cid, None)
    selected = [b for b in selected if routing.get(b) != "dind"]
    for cid in verify.LOCK if "deepswe" in selected else ():
        ledger = out / "deep" / cid / "templates.json"
        if not ledger.exists():
            continue
        m = json.loads(ledger.read_bytes())
        if m["state"] != "ready":
            continue
        item = m["items"][cid]
        require(item["source"] == verify.LOCK[cid]["image"])
        rows[cid] = cases.inputs(private, "deepswe", cid, item["template_id"])
    for b in ("office", "automation"):
        path = private / (b + ".json")
        if b in selected and path.exists():
            ledger = json.loads((out / b / "templates.json").read_bytes())
            if ledger["state"] != "ready":
                continue
            (item,) = ledger["items"].values()
            group = json.loads(path.read_bytes())
            require(
                list(group) == cases.lock(b)["order"]
                and all(v["template_id"] == item["template_id"] for v in group.values())
            )
            rows.update(group)
    return rows


def score(out, cid, b):
    private = api.PRIVATE / out.name
    path = private / "answers" / (cid + ".json")
    require(api.sha(path.read_bytes()) == path.with_suffix(".sha256").read_text())
    a = json.loads(path.read_bytes())["archive"]
    r = a["receipt"]
    dind = r.get("execution_env") == "dind"
    if dind:
        require(
            r["kill_ok"] and r["archive_verified"] and r["image"] == cases.image(b, cid)
        )
        info = dict(
            backend="dind",
            sandbox_id=r["sandbox_id"],
            steps=r["steps"],
            guest_image=r["image"],
        )
    else:
        if a.get("recovered"):
            recovery.finish(out, cid, a)
        else:
            require(api.gone(r["sandbox_id"]) == 404)
        info = dict(
            sandbox_id=r["sandbox_id"],
            template_id=r["template_id"],
            termination_http=404,
            steps=r["steps"],
            creation_attempts=[
                {
                    k: v
                    for k, v in x.items()
                    if k
                    in (
                        "outcome",
                        "http",
                        "elapsed_ms",
                        "sandbox_id",
                        "error_code",
                        "request_id",
                    )
                }
                for x in r["creation_attempts"]
            ],
        )
    if dind and b == "deepswe":
        import re, tomllib

        cfg = tomllib.loads(
            verify.checked(private / "sources/deep", cid, "task.toml").decode()
        )
        require(
            re.fullmatch("[a-f0-9]{40}", r["base_sha"])
            and r["base_sha"].startswith(cfg["metadata"]["base_commit_hash"])
            and r["initial_diff"] == cases.dind_diff(cid)
        )
    if a["length"]:
        return dict(
            **info, score=0, reason="length", **({"exact": 0} if b == "office" else {})
        )
    if b == "deepswe":
        patch = base64.b64decode(a["artifact"], validate=True)
        require(
            api.sha(patch)
            == (a["recovered"]["sha256"] if a.get("recovered") else r["patch_sha256"])
        )
        if dind:
            result = json.loads(
                (out / "deep" / cid / "formal/result.json").read_bytes()
            )
            require(
                result["patch"] == api.sha(patch)
                and result["base"] == r["base_sha"]
                and result["image"] == r["image"]
            )
            info["verification_run"] = result["run_id"]
        else:
            result = verify.verify(
                out / "deep" / cid / "formal",
                private / "deep" / cid / "formal",
                private / "sources/deep",
                cid,
                r["template_id"],
                patch,
                r["base_sha"],
            )
        score = result["reward"]
        reason = (
            "correct"
            if score
            else result.get("reason")
            or (
                "empty_patch"
                if not patch
                else "apply_failed"
                if result["apply_failed"]
                else "tests_failed"
            )
        )
        return dict(**info, score=score, reason=reason)
    return dict(**info, **external(private, cid, b, a))


def external(private, cid, b, a):
    r = a["receipt"]
    if a["length"]:
        return dict(score=0, reason="length", **({"exact": 0} if b == "office" else {}))
    ref = private / "references" / (cid + ".json")
    require(api.sha(ref.read_bytes()) == cases.lock(b)["tasks"][cid])
    if b == "office":
        import scoring

        folder = private / "sources/office"
        require(
            api.sha((folder / "reward.py").read_bytes())
            == cases.lock(b)["grader_sha256"]
        )
        sys.path.insert(0, str(folder))
        import reward

        result = scoring.office(
            reward, json.loads(ref.read_bytes())["truth"], a["answer"], False
        )
    elif b == "automation":
        world = base64.b64decode(a["artifact"], validate=True)
        require(
            api.sha(world)
            == (
                a["recovered"]["sha256"]
                if a.get("recovered")
                else r["world_state_sha256"]
            )
        )
        code = """import json,sys
from scoring import automation
print(json.dumps(automation(json.load(open(sys.argv[1])),sys.stdin.buffer.read(),False)))"""
        proc = subprocess.run(
            [private / "automation-env/bin/python", "-B", "-c", code, ref],
            input=world,
            env=dict(
                os.environ,
                PYTHONPATH=os.pathsep.join(
                    map(
                        str,
                        [
                            Path(__file__).resolve().parents[1],
                            private / "sources/automation",
                        ],
                    )
                ),
            ),
            capture_output=True,
            timeout=180,
            check=True,
        )
        result = json.loads(proc.stdout)
    else:
        raise ValueError("benchmark")
    return dict(**result, reason="correct" if result["score"] else "incorrect")


if __name__ == "__main__":
    os.umask(0o077)
    action, path, *args = sys.argv[1:]
    out = Path(path)
    if action == "retire":
        from .retire import retire

        retire(out)
        value = True
    elif action == "prepare":
        from .prepare import shared
        from .resources import create
        import concurrent.futures, fcntl

        routing = (
            json.loads((out / "backends.json").read_bytes())
            if (out / "backends.json").exists()
            else {}
        )
        args = [b for b in args if routing.get(b) != "dind"]

        def build(cid):
            folder = out / "deep" / cid
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "lock").open("a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                path = folder / "templates.json"
                if path.exists() and json.loads(path.read_bytes())["state"] in (
                    "ready",
                    "retired",
                ):
                    return
                create(
                    path,
                    "spx-sandbox/deep-swe-v1.1",
                    {cid: verify.LOCK[cid]["image"]},
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            jobs = [
                pool.submit(shared, out, b)
                for b in args
                if b in ("office", "automation")
            ]
            if "deepswe" in args:
                schedule = json.loads((out / "schedule.json").read_bytes())
                jobs.extend(
                    pool.submit(build, cid) for cid in enabled(schedule, verify.LOCK)
                )
            for job in jobs:
                job.result()
        value = True
    elif action in ("verify-input", "verify-result"):
        from . import dind

        value = (dind.material if action == "verify-input" else dind.result)(out, *args)
    elif action == "ready":
        value = ready(out, args)
    elif action == "live":
        value = api.live_sandboxes()
    elif action == "retrieve":
        value = recovery.retrieve(out, *args)
    elif action == "score":
        value = score(out, *args)
    else:
        raise ValueError("unknown action")
    print(json.dumps(value))
