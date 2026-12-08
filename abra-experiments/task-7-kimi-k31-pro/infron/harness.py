"""Submit a single synthetic vision/tool case or inspect its original UUID."""

import json
import os
import re
import sys
import uuid
from pathlib import Path

from probe_api import FILES, HERE, ROOT, config

sys.path.insert(0, str(ROOT / "abra-experiments/general-eval"))
import scheduler as m
from service import transport_model, verify_body

p = m.probe
read, save, sha = p.read, p.save, p.sha
BRANCH = "wndai/infron-extra-body"


def model_for(name):
    model = read(HERE / "models.json")[name]
    if model["id"] != config(name)["models"]:
        raise ValueError("Service and model configuration disagree")
    return model


def submit(folder, name, commit):
    if (folder / "receipt.json").exists():
        old = read(folder / "receipt.json")
        if (
            old["commit"] != commit
            or old["service"] != name
            or old["model"] != model_for(name)
        ):
            raise ValueError("Frozen probe identity changed")
        return status(folder)
    assert re.fullmatch("[a-f0-9]{40}", commit)
    assert (
        p.source_git("ls-remote", "origin", "refs/heads/" + BRANCH).split()[0] == commit
    )
    assert not p.active_runs()
    profile = p.abra_json("profile", "--json")
    clear = {k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")}
    assert clear == p.read(m.s.RELEASE / "receipt.json")["submission"]["config"][
        "agentConfig"
    ] and not profile.get("startupEnv")
    prompt = "Read the six digits in the image. You must use the bash tool exactly once to calculate the integer plus 3917. Then reply with just the resulting integer."
    image = HERE / "digits.png"
    spec = dict(
        instance_id="vision-tool",
        mode="solve",
        execution_env="local",
        artifact_mode="final_message",
        cwd="/workspace/work",
        tools=["bash"],
        enable_subagent=False,
        max_steps=3,
        timeout_sec=600,
        prompt_sha256=sha(prompt.encode()),
        images=[
            dict(
                filename=image.name,
                mime_type="image/png",
                sha256=sha(image.read_bytes()),
            )
        ],
    )
    save(HERE / "instruction.md", prompt.encode(), True)
    save(HERE / "task_spec.json", spec, True)
    files = [
        dict(src=str(HERE / f), dest=f)
        for f in ("instruction.md", "task_spec.json", "digits.png")
    ]
    model = model_for(name)
    cfg = config(name)
    provider = dict(
        baseUrl=cfg["url"].rstrip("/"),
        api="openai-completions",
        authHeader=True,
        apiKey=cfg["token"],
        models=[transport_model(model)],
    )
    models = dict(providers={FILES[name] + "-infron": provider})
    env = dict(
        ABRA_HARNESS_MODE="general",
        ABRA_GENERAL_IMAGE_MODEL=model["id"],
        ABRA_GENERAL_REQUEST_AUDIT="1",
    )
    payload = dict(
        mode="rollout",
        sandbox="v2",
        commit=commit,
        buildFlags={"disable-dag-filter": True},
        concurrency=1,
        samplesPerCase=1,
        episodeTimeoutS=900,
        deadlineS=3600,
        cases=[
            dict(
                id="vision-tool", query="Use the attached instruction.md.", files=files
            )
        ],
        config=dict(agentConfig=clear),
        env=env,
    )
    data = p.encoded(
        dict(
            payload,
            env=dict(env, ABRA_MODELS_JSON=json.dumps(models, separators=(",", ":"))),
        )
    )
    rid = str(uuid.uuid4())
    save(
        folder / "receipt.json",
        dict(
            run_id=rid,
            prepared_at=p.now(),
            commit=commit,
            profile_revision=profile["revision"],
            service=name,
            endpoint_sha256=sha(provider["baseUrl"].encode()),
            model=model,
            submission=payload,
            spec_sha256=sha((HERE / "task_spec.json").read_bytes()),
            payload_sha256=sha(data),
        ),
        True,
    )
    print(rid, flush=True)
    m.Runner.send(folder, rid, data)


def status(folder):
    rid = read(folder / "receipt.json")["run_id"]
    r = p.abra_json("status", rid, "--json")
    assert r["runId"] == rid
    print(
        rid,
        r["status"],
        (r.get("failure") or {}).get("code"),
        [
            (x.get("id"), x.get("state"), x.get("sessionId"), x.get("taskId"))
            for x in r.get("result") or (r.get("progress") or {}).get("cases", [])
        ],
    )
    return r


def journal():
    import hashlib
    import json
    import sys
    from pathlib import Path

    root = Path(json.load(sys.stdin)["attempt"])
    events = []
    for f in (root / "state").glob("*.jsonl"):
        with f.open() as stream:
            head = json.loads(next(stream, "{}"))
            if head.get("type") != "session" or head.get("parentSession"):
                continue
            for line in stream:
                x = json.loads(line)
                if x.get("customType") in ("abra.request", "abra.response"):
                    events.append(dict(kind=x["customType"], data=x["data"]))
                msg = x.get("message") or {}
                if msg.get("role") != "assistant":
                    continue
                blocks = [b for b in msg["content"] if b["type"] == "thinking"]
                text = "".join(b.get("thinking", "") for b in blocks)
                usage = msg.get("usage") or {}
                events.append(
                    dict(
                        kind="assistant",
                        stop=msg.get("stopReason"),
                        thinking_sha256=hashlib.sha256(text.encode()).hexdigest(),
                        blocks=len(blocks),
                        usage={
                            k: usage.get(k)
                            for k in (
                                "input",
                                "output",
                                "cacheRead",
                                "cacheWrite",
                                "totalTokens",
                            )
                        },
                        tools=[
                            b.get("name")
                            for b in msg["content"]
                            if b["type"] == "toolCall"
                        ],
                    )
                )
    print(json.dumps(events))


def inspect_run(folder):
    rec = read(folder / "receipt.json")
    r = status(folder)
    build = (r.get("progress") or {}).get("build") or {}
    print(
        "build",
        {
            k: v
            for k, v in build.items()
            if k in ("state", "status", "pipelineRunId", "commit", "stage")
        },
    )
    rows = r.get("result") or (r.get("progress") or {}).get("cases", [])
    if not rows or not rows[0].get("sessionId"):
        return
    (row,) = rows
    profile = p.abra_json("profile", "--run", rec["run_id"], "--json")
    agent = profile["agentConfig"]
    (entry,) = [
        x for x in agent["harnessSettings"]["models"] if x["id"] == rec["model"]["id"]
    ]
    print(
        "fields",
        list(entry),
        list(entry.get("samplingParams", {})),
        list(entry.get("compat", {})),
    )
    if row["state"] not in ("completed", "failed"):
        return
    archive = p.remote(p.archive_sample, row)
    path = Path(archive["trace"]["path"])
    session = path.parents[1] if path.parent.name == ".attempts" else path
    extra = p.remote(
        p.extra_sample,
        dict(attempt=str(path), session=str(session), taskId=row["taskId"]),
    )
    events = p.remote(journal, dict(attempt=str(path)))
    print(
        "answer matches",
        (extra.get("answer") or "").strip() == "718749",
        "events",
        [
            (
                x["kind"],
                x.get("stop"),
                x.get("blocks"),
                x.get("tools"),
                x.get("data", {}).get("provider"),
            )
            for x in events
        ],
    )
    return rec, r, row, profile, entry, archive, extra, events


def verify(folder):
    rec, r, row, profile, entry, archive, extra, events = inspect_run(folder)
    assert r["status"] == "COMPLETED" and row["state"] == "completed"
    oci = p.image_identity(profile["image"])
    assert (oci["revision"], oci["architecture"], oci["os"]) == (
        rec["commit"],
        "amd64",
        "linux",
    )
    assert row["image"] == profile["image"]
    model = rec["model"]
    verify_body(model, entry)
    assert all(
        entry[k] == model[k]
        for k in ("id", "contextWindow", "maxTokens", "thinkingLevelMap", "reasoning")
    )
    assert all(entry["compat"].get(k) == v for k, v in model["compat"].items())
    agent = profile["agentConfig"]
    for k, fields in rec["submission"]["config"]["agentConfig"].items():
        assert all((agent.get(k) or {}).get(n) is None for n in fields)
    assert extra["ready"] and extra["answer"].strip() == "718749"
    receipt = archive["receipt"]
    assert receipt["uid"] == 1001 and receipt["stop_reason"] == "stop"
    assert receipt["image_sha256s"] == [sha((HERE / "digits.png").read_bytes())]
    req = [x["data"] for x in events if x["kind"] == "abra.request"]
    resp = [x["data"] for x in events if x["kind"] == "abra.response"]
    assistant = [x for x in events if x["kind"] == "assistant"]
    assert len(req) == len(resp) == len(assistant) == 2
    assert assistant[0]["tools"] == ["bash"] and assistant[1]["stop"] == "stop"
    expected = dict(
        model=model["id"],
        reasoning_effort="max",
        max_tokens=model["maxTokens"],
        stream=True,
        # verify_body checked semantic equality. Pi hashes JSON in profile key order.
        **entry["samplingParams"]["extra_body"],
    )
    for q, a, b in zip(req, resp, assistant):
        assert not {"extra_body", "reasoning", "max_completion_tokens"} & q["params"].keys()
        assert q["tools"] >= 1
        for k, v in expected.items():
            data = v if isinstance(v, str) else json.dumps(v, separators=(",", ":"), ensure_ascii=False)
            assert q["params"].get(k) == sha(data.encode()), k
        assert a["service_tier"] == "standard"
        if rec["service"] == "kimi":
            assert a["provider"] == "moonshotai"
        if a["reasoning"]:
            assert a["reasoning"] == dict(reasoning_content=b["thinking_sha256"])
        else:
            assert not b["blocks"]
        assert a["total_tokens"] == b["usage"]["totalTokens"]
        assert a["completion_tokens"] == b["usage"]["output"]
        assert a["prompt_tokens"] == sum(b["usage"][k] for k in ("input", "cacheRead", "cacheWrite"))
    assert req[1]["replay"] == [resp[0]["reasoning"]] and resp[0]["reasoning"]
    proof = dict(
        passed=True,
        observed_at=p.now(),
        commit=rec["commit"],
        image=profile["image"],
        oci=oci,
        run_id=rec["run_id"],
        session_id=row["sessionId"],
        task_id=row["taskId"],
        receipt_sha256=sha((folder / "receipt.json").read_bytes()),
        answer_sha256=sha(extra["answer"].strip().encode()),
        events=events,
    )
    path = folder / "verified.json"
    if path.exists():
        proof["observed_at"] = read(path)["observed_at"]
    save(path, proof, True)


if __name__ == "__main__":
    os.umask(0o077)
    action, label, *args = sys.argv[1:]
    assert re.fullmatch("[a-z0-9-]+", label)
    folder = HERE / "runs" / label
    p.account()
    if action == "submit":
        with m.s.deep.locked("evaluation"):
            submit(folder, *args)
    elif action == "status":
        status(folder)
    elif action == "inspect":
        inspect_run(folder)
    elif action == "verify":
        verify(folder)
