"""Replay a pinned historical probe or submit the independent vision/tool fixture once."""

import fcntl, json, os, runpy, shlex, sys, traceback
from pathlib import Path

V = Path(__file__).resolve().parent
D = V.parent
ROOT = D.parents[1]
G = ROOT / "general-eval"
P = ROOT / ".private" / D.name / "compat"
sys.path.insert(0, str(G))
runner = runpy.run_path(str(G / "evaluate"))["submit"].__globals__
read, save, sha, cli, service = [
    runner[k] for k in ("read", "save", "sha", "cli", "service")
]


def require(ok):
    if not ok:
        raise ValueError("probe mismatch")


def main(mode):
    config = read(D / "config.json")
    fixture = read(V / "fixture.json")
    replay = mode == "infron"
    name = "kimi-k31-pro-" + mode
    spec = G / "models.json"
    (model,) = read(spec)["providers"][name]["models"]
    config.update(service=name, model=model["id"], quota=name, slots=1)
    models = service.model_config(name, config["model"], specs=spec)
    provider = models["providers"][name]
    (entry,) = provider["models"]
    # Keep the original EAS xhigh receipt and private archive intact.
    effort = entry["thinkingLevelMap"]["max"]
    label = mode if replay or effort == "xhigh" else f"{mode}-{effort}"
    out = V / label
    out.mkdir(exist_ok=True)
    cid = "vision-tool"
    files = fixture["files"]
    for k, h in files.items():
        require(sha((P / "inputs" / cid / k).read_bytes()) == h)
    task = read(P / "inputs" / cid / "task_spec.json")
    judge = read(D / "schedule.json")["judge"]
    jp = service.model_config(judge["service"], judge["model"], specs=spec)
    require(
        jp
        == service.model_config(
            judge["service"], judge["model"], specs=D / "models.json"
        )
    )
    pins = dict(
        config=config,
        models=sha(spec.read_bytes()),
        endpoint=sha(provider["baseUrl"].encode()),
        files=files,
        judge=judge,
        source={
            f.name: sha(f.read_bytes())
            for f in [G / "evaluate", G / "archive.py", Path(service.__file__)]
        },
    )
    version = sha(runner["encoded"](pins))
    runner["freeze"](out / (version + ".json"), runner["encoded"](pins))
    runner.update(
        out=out,
        private=P,
        c=config,
        models=models,
        provider=provider,
        entry=entry,
        version=version,
        rows={cid: dict(benchmark="compatibility", files=files)},
        quota=runner["Quota"](ROOT / ".private/evaluation-quota", name, provider),
    )
    clear = runner["identity"]()
    if replay:
        rid = fixture["run_id"]
    else:
        if not list(out.glob("runs/*/receipt.json")):
            require(
                all(
                    x["status"]
                    in (
                        "COMPLETED",
                        "FAILED",
                        "CANCELED",
                        "CANCELLED",
                        "TERMINATED",
                        "TIMED_OUT",
                    )
                    for x in cli("list", "--all")
                )
            )
            runner["submit"]([cid], clear)
        (receipt,) = out.glob("runs/*/receipt.json")
        rid = read(receipt)["run_id"]
    status = cli("status", rid, "--json")
    require(status["runId"] == rid)
    print(mode, rid, status["status"], flush=True)
    if status["status"] != "COMPLETED":
        return
    (row,) = status["result"]
    require(
        row["id"] == cid
        and row["state"] == "completed"
        and row["image"] == config["image"]
    )
    if replay:
        require(
            row["sessionId"] == fixture["session_id"]
            and row["taskId"] == fixture["task_id"]
        )
    profile = cli("profile", "--run", rid, "--json")
    agent = profile["agentConfig"]
    require(
        profile["image"] == config["image"]
        and agent["model"]["baseUrl"] == provider["baseUrl"]
    )
    (installed,) = [
        m for m in agent["harnessSettings"]["models"] if m["id"] == entry["id"]
    ]
    entry = runner["effective_entry"](entry, installed)
    require(
        all(
            installed.get(k) == entry[k]
            for k in ("maxTokens", "contextWindow", "thinkingLevelMap")
        )
    )
    request = dict(
        root=f"/mnt/agenticfs/eval-pre/{config['tenant']}/{config['owner']}/sessions",
        model=config["model"],
        entry=entry,
        id=cid,
        spec=task,
        files=files,
        **{k: row.get(k) for k in ("sessionId", "taskId", "executionId")},
    )
    code = (
        (G / "archive.py").read_text().split("if __name__")[0]
        + """
import traceback
try:
    c=json.load(sys.stdin)
    a=collect(c)
    session=Path(c["root"])/c["sessionId"]
    folder=next((session/".attempts").glob("exe_*"),session)
    events=[json.loads(line) for f in (folder/"state").glob("*.jsonl") if f.name not in ("runner.jsonl","events.jsonl") for line in f.open() if line.strip()]
    installed,=[x["data"] for x in events if x.get("customType")=="abra.installed"]
    require(installed["verified"] and installed["level"]=="max")
    responses=[x["data"] for x in events if x.get("customType")=="abra.response"]
    require(len(responses)==2)
    thought=responses[0]["reasoning"].get("reasoning_content")
    require(thought and thought!=fingerprint(""))
    calls=[m.get("toolName") for x in events if (m:=x.get("message") or {}).get("role")=="toolResult"]
    require(calls==["bash"])
    a.update(first_reasoning_nonempty=True,installed_level=installed["level"],tools=calls)
    print(json.dumps(a))
except Exception as exc:print(json.dumps(dict(error=type(exc).__name__,frames=[f.lineno for f in traceback.extract_tb(exc.__traceback__)])))
"""
    )
    a = json.loads(
        runner["ssh"]("python3 -c " + shlex.quote(code), runner["encoded"](request))
    )
    if "error" in a:
        print(a)
        raise ValueError("archive")
    save(P / (label + ".json"), a)
    require(
        a["requests"] == 2
        and a["tool_results"] == 1
        and a["replay_checks"] == 1
        and a["images"] == [files["digits.png"]]
        and a["http"] == [200, 200]
    )
    require(
        a["stop"] == "stop"
        and sha(a["answer"].strip().encode()) == fixture["answer_sha256"]
    )
    save(
        out / "verified.json",
        dict(
            at=runner["now"](),
            historical=replay,
            run_id=rid,
            session_id=row["sessionId"],
            task_id=row["taskId"],
            version=version,
            answer_sha256=fixture["answer_sha256"],
            endpoint_match=True,
            requested_effort=effort,
            judge_unchanged=True,
            **{
                k: a[k]
                for k in (
                    "requests",
                    "tool_results",
                    "replay_checks",
                    "images",
                    "http",
                    "routes",
                    "installed_level",
                    "first_reasoning_nonempty",
                    "tools",
                    "request",
                    "stop",
                    "model",
                    "thinking",
                )
            },
        ),
    )
    print("verified")


if __name__ == "__main__":
    os.umask(0o077)
    mode = sys.argv[1]
    require(mode in ("infron", "eas"))
    with (V / "probe.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            main(mode)
        except Exception as exc:
            sys.exit(
                str(
                    (
                        type(exc).__name__,
                        [
                            (Path(f.filename).name, f.lineno)
                            for f in traceback.extract_tb(exc.__traceback__)[-5:]
                        ],
                    )
                )
            )
