"""Single-slot, model-free platform probes. Resume by immutable directory and Run ID."""

import argparse, fcntl, json, os, re, runpy, shlex, sys, traceback
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
G = ROOT / "general-eval"
sys.path.insert(0, str(G))
from cloud import cases
from analysis_host import PRIVATE, ssh
from math_cases import freeze, encoded, sha

ns = runpy.run_path(str(G / "evaluate"))["submit"].__globals__
read, save, cli, check = [ns[k] for k in ("read", "save", "cli", "check")]
LARGE = "goreleaser-retry-publish-auditing"


def inspect_input(private, b, fault):
    cid = LARGE if b == "deepswe" else "inspect-" + b
    files = {"instruction.md": b"Inspect the isolated runtime."}
    spec = dict(
        mode="inspect",
        execution_env="dind",
        instance_id=cid,
        cwd="/app",
        tools=[],
        enable_subagent=False,
        artifact_mode="final_message",
        image=cases.image(b, cid),
        limits=cases.LIMITS,
        prompt_sha256=sha(files["instruction.md"]),
    )
    if b == "deepswe":
        spec.update(artifact_mode="git_patch", patch_source="committed")
    if b == "automation":
        files.update(
            {
                "system_prompt.md": b"Inspect only.",
                "initial_state.json": b'{"allowed_services":[],"initial_state":{}}',
            }
        )
        spec.update(
            tool_profile="automationbench_api",
            system_prompt_sha256=sha(files["system_prompt.md"]),
            initial_state_sha256=sha(files["initial_state.json"]),
        )
    if fault:
        spec["fault"] = fault
    if fault == "steps":
        spec["max_steps"] = 1
    files["task_spec.json"] = encoded(spec)
    for n, d in files.items():
        freeze(private / "verify" / cid / n, d)
    return {
        cid: dict(
            benchmark=b,
            backend="dind",
            probe=True,
            image=spec["image"],
            files={n: sha(v) for n, v in files.items()},
        )
    }


def control(action, out, private, arg):
    import subprocess

    proc = subprocess.run(
        [
            Path.home() / ".cache/abra-coding-eval/venv/bin/python",
            "-B",
            D / "controls.py",
            action,
            out,
            private,
            arg,
        ],
        capture_output=True,
        timeout=180,
    )
    if proc.returncode:
        print(
            re.findall(r"\('[\w.]+', \d+\)", proc.stderr.decode(errors="replace"))[-4:]
        )
        raise ValueError("control")
    return json.loads(proc.stdout)


def main(a):
    out = D / a.name if a.sibling else D / "probes" / a.name
    out.mkdir(parents=True, exist_ok=True)
    lock = (D / "probes/lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    private = PRIVATE / D.name / "probes" / a.name
    c = read(G / "setup/config.json")
    c.update(commit=a.commit, image=a.image, slots=1)
    check(re.fullmatch("[a-f0-9]{40}", a.commit), "pin")
    freeze(out / "config.json", encoded(dict(**c, benchmark=a.b, fault=a.fault)))
    if a.control:
        freeze(out / "control.json", encoded(a.control))
    check(
        a.control is not None or not (out / "control.json").exists(), "control identity"
    )
    entry = read(G / "models.json")["providers"]["suwen"]["models"][0]
    ns.update(
        out=out,
        private=private,
        c=c,
        entry=entry,
        limits={},
        schedule={},
        provider={},
        version=sha((out / "config.json").read_bytes()),
    )
    clear = ns["identity"]()
    receipts = list(out.glob("runs/*/receipt.json"))
    if not receipts:
        check(a.submit, "missing receipt")
        owned = {
            p.parent.name: read(p) for p in (D / "probes").glob("*/runs/*/receipt.json")
        }
        live = {
            r["runId"]
            for r in cli("list", "--all")
            if r["status"] not in ns["TERMINAL"]
        }
        if a.sibling:
            check(a.control and a.name.startswith("task10-"), "sibling probe")
            formal = D / "task10-regression"
            snapshot = read(formal / "status.json")
            check(
                (
                    snapshot["capacity"] <= 127
                    or all(not v["pending"] for v in snapshot["benchmarks"].values())
                )
                and snapshot["reserved"] <= 127,
                "capacity",
            )
            for peer in list(live):
                candidates = [
                    b / "runs" / peer / "receipt.json"
                    for b in (
                        formal,
                        D / "task10-fc-window",
                        D / "task10-dind-window",
                        D / "task10-feedback",
                    )
                ]
                (record,) = [p for p in candidates if p.is_file()]
                if record.parents[2] != formal:
                    check(
                        read(record.parents[2] / "config.json")["slots"] <= 64
                        and snapshot["reserved"] == 0,
                        "peer capacity",
                    )
                rec = read(record)
                check(rec["owner"] == c["owner"] and rec["run_id"] == peer, "peer")
                live.remove(peer)
        check(
            live <= owned.keys()
            and all(
                owned[r]["owner"] == c["owner"] and owned[r]["commit"] == a.commit
                for r in live
            ),
            "unknown run",
        )
        reserved = {
            p.parent.name
            for p in (D / "probes").glob("*/runs/*/receipt.json")
            if not (p.parent / "observed.json").exists()
            or read(p.parent / "observed.json")["status"] not in ns["TERMINAL"]
        }
        check(len(live | reserved) < 3, "probe capacity")
        meta = (
            control("input", out, private, a.control)
            if a.control
            else inspect_input(private, a.b, a.fault)
        )
        ns["rows"] = meta
        ns["submit"](list(meta), clear, meta)
        receipts = list(out.glob("runs/*/receipt.json"))
    (path,) = receipts
    rec = read(path)
    (cid,) = rec["ids"]
    rid = rec["run_id"]
    status = cli("status", rid, "--json")
    check(status["runId"] == rid, "identity")
    result = status.get("result") or (status.get("progress") or {}).get("cases", [])
    obs = dict(
        at=ns["now"](),
        run_id=rid,
        status=status["status"],
        cases=[
            {
                k: r.get(k)
                for k in ("state", "sessionId", "taskId", "executionId", "image")
            }
            for r in result
        ],
    )
    build = (status.get("progress") or {}).get("build") or {}
    obs["build"] = {k: build.get(k) for k in ("stage", "ciRunId")}
    failure = status.get("failure") or {}
    obs["failure"] = {
        k: failure[k]
        for k in ("source", "code")
        if isinstance(failure, dict)
        and re.fullmatch("[a-zA-Z0-9_/-]{1,90}", str(failure.get(k, "")))
    }
    save(path.parent / "observed.json", obs)
    print(
        rid,
        obs["status"],
        [r["state"] for r in obs["cases"]],
        obs["build"]["stage"],
        flush=True,
    )
    if (
        a.fault == "hold"
        and status["status"] not in ns["TERMINAL"]
        and result
        and result[0].get("sessionId")
    ):
        from inspect_run import inspect
        import subprocess

        diagnostic = inspect(a.name)
        intent = path.parent / "cancel.json"
        if (diagnostic.get("sandbox") or {}).get("probe") and not intent.exists():
            check(
                rec["inputs"][cid]["probe"] and rec["owner"] == c["owner"],
                "cancel ownership",
            )
            save(intent, dict(at=ns["now"](), run_id=rid))
            subprocess.run(
                ["abra", "cancel", rid], capture_output=True, timeout=180, check=True
            )
    if status["status"] not in ns["TERMINAL"]:
        return
    profile = cli("profile", "--run", rid, "--json")
    agent = profile["agentConfig"]
    check(agent["model"]["baseUrl"].rstrip("/") == ns["OFFLINE_URL"], "offline route")
    check(
        all(
            (agent.get(k) or {}).get(n) is None
            for k, names in clear.items()
            for n in names
        ),
        "template",
    )
    image = profile["image"]
    check(
        re.fullmatch(r".+/abranext@sha256:[a-f0-9]{64}", image)
        and (not a.image or image == a.image),
        "runtime",
    )
    proof = dict(
        image=image,
        commit=a.commit,
        resources=profile.get("resources"),
        dind=profile.get("dind"),
        clean=True,
    )
    check(proof["resources"] == cases.VM, "vm")
    save(path.parent / "profile.json", proof)
    from inspect_run import inspect

    diag = inspect(a.name, rid) if a.sibling else inspect(a.name)
    check(
        diag["requests"] == diag["assistant"] == 0 and diag["journals"] >= 1,
        "zero model",
    )
    if a.fault in ("hold", "interrupt", "oom-main"):
        box = diag["sandbox"]
        check(
            not box["archive_verified"] and box["image"] == rec["inputs"][cid]["image"],
            "diagnostic only",
        )
        if a.fault == "oom-main":
            check(
                box["oom_observed"] and box["kill_ok"] and box["container_exit"] == 137,
                "main oom",
            )
        if a.fault == "hold":
            check(
                (path.parent / "cancel.json").exists()
                and status["status"] in ("CANCELED", "CANCELLED"),
                "cancel",
            )
        if a.fault == "interrupt":
            (case,) = result
            check(
                case["state"] == "failed"
                and (case.get("failure") or {}).get("code") == "harness_exited"
                and diag["cleanup"] == "completed",
                "interrupt",
            )
        save(
            path.parent / "settled.json",
            dict(
                at=ns["now"](),
                **proof,
                model_requests=0,
                cleanup=diag["cleanup"],
                kill_ok=box["kill_ok"],
                diagnostic_only=True,
            ),
        )
        return
    (r,) = result
    check(r["image"] == image and r["id"] == cid and r["sample"] == 1, "case")
    meta = rec["inputs"][cid]
    request = dict(
        root=f"/mnt/agenticfs/eval-pre/{c['tenant']}/{c['owner']}/sessions",
        id=cid,
        spec=read(private / "verify" / cid / "task_spec.json"),
        files=meta["files"],
        **{k: r.get(k) for k in ("sessionId", "taskId", "executionId")},
    )
    archive = json.loads(
        ssh(
            "python3 -c " + shlex.quote((G / "archive.py").read_text()),
            encoded(request),
            timeout=180,
        )
    )
    receipt = archive["receipt"]
    save(path.parent / "sandbox.json", receipt)
    if a.control:
        freeze(private / "verify-results" / rid / "archive.json", encoded(archive))
        check(r["state"] == "completed", "terminal")
        verified = control("result", out, private, rid)
        save(
            path.parent / "settled.json",
            dict(at=ns["now"](), **proof, result=verified, model_requests=0),
        )
        return
    if a.fault in ("timeout", "oom-child"):
        check(
            receipt["injected_exit"] == 137
            and receipt["oom_observed"] == (a.fault == "oom-child"),
            "termination attribution",
        )
    if a.fault in ("steps", "budget", "uncommitted"):
        check(
            receipt["patch_bytes"] == 0
            and receipt["worktree_bytes"] > 0
            and all(
                diag["files"][n]["sha256"] == receipt[k + "_sha256"]
                for n, k in [("model.patch", "patch"), ("worktree.patch", "worktree")]
            ),
            "commit boundary",
        )
        if a.fault == "steps":
            check(receipt["step_limit_reached"], "steps")
        if a.fault == "budget":
            check(receipt["budget_exhausted"], "budget")
    p = receipt["probe"]
    check(
        p["ipv4"]
        and not any(p["external"])
        and not p["sensitive"]
        and not p["mounts"]
        and [n for _, n in p["interfaces"]] == ["lo"],
        "isolation",
    )
    if a.b == "deepswe":
        check(
            receipt["initial_diff"] == cases.lock("deep")["cases"][cid]["diff"], "diff"
        )
    if a.b == "office":
        check(
            p["corpus"]
            == sha(
                json.dumps(
                    {
                        Path(k).name: v
                        for k, v in cases.lock("office")["files"].items()
                        if k.endswith(".txt")
                    },
                    sort_keys=True,
                ).encode()
            ),
            "corpus",
        )
    if a.b == "automation":
        check(p["api"] == ["api_fetch", "api_search", "base64_encode"], "tools")
    check(
        r["state"] == "completed"
        and not any(
            r["stats"].get("model", {}).get(k, 0)
            for k in ("inputTokens", "outputTokens", "calls")
        ),
        "terminal",
    )
    save(
        path.parent / "settled.json",
        dict(at=ns["now"](), **proof, ipv6=p["ipv6"], model_requests=0),
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument(
        "name", type=lambda s: s if re.fullmatch("[a-z0-9-]+", s) else p.error("name")
    )
    p.add_argument("commit")
    p.add_argument("--image")
    p.add_argument(
        "--b", choices=["deepswe", "office", "automation"], default="deepswe"
    )
    p.add_argument(
        "--control",
        choices=[
            "largest",
            "oracle",
            "nop",
            "broken",
            "pass",
            "fail",
            "race",
            "pilot",
            "quill",
            "quill-nop",
            "quill-current",
        ],
    )
    p.add_argument("--fault")
    p.add_argument("--submit", action="store_true")
    p.add_argument("--sibling", action="store_true")
    try:
        main(p.parse_args())
    except Exception as e:
        sys.exit(
            str(
                (
                    type(e).__name__,
                    [
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(e.__traceback__)[-6:]
                    ],
                )
            )
        )
