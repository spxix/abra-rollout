"""Read one attempt on the analysis host."""

import base64
import hashlib
import json
import re
import sys
from pathlib import Path


def require(test):
    if not test:
        raise ValueError("archive invariant")


def rejected_tools(messages, allowed):
    """Count only exact Pi dispatcher rejections, paired with the original call ID."""
    pending = {}
    rejected = 0
    for msg in messages:
        if msg.get("role") == "assistant":
            for part in msg.get("content") or []:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "toolCall"
                    and part["name"] not in allowed
                ):
                    key = part["id"]
                    if not key or key in pending:
                        raise ValueError("Ambiguous call")
                    pending[key] = part["name"]
        if msg.get("role") == "toolResult" and msg.get("toolName") not in allowed:
            name = pending.pop(msg["toolCallId"])
            if (
                msg.get("toolName") != name
                or msg.get("isError") is not True
                or msg.get("content")
                != [dict(type="text", text="Tool " + name + " not found")]
            ):
                raise ValueError("Unexpected tool execution")
            rejected += 1
    if pending:
        raise ValueError("Unresolved tool call")
    return rejected


def fingerprint(value):
    # AbraNext hashes strings verbatim and other values with JSON.stringify.
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = (
        value
        if isinstance(value, str)
        else json.dumps(
            value, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    )
    return hashlib.sha256(text.encode()).hexdigest()


def check_params(params, entry):
    """Check the wire audit against Pi's native options without building requests."""
    compat = entry.get("compat", {})
    sampling = dict(entry.get("samplingParams", {}))
    extra = sampling.pop("extra_body", {})
    expected = {
        "model": entry["id"],
        "stream": True,
        compat.get("maxTokensField", "max_completion_tokens"): entry["maxTokens"],
    }
    effort = entry["thinkingLevelMap"]["max"]
    if compat.get("thinkingFormat") == "openrouter":
        expected["reasoning"] = {"effort": effort}
    else:
        expected["reasoning_effort"] = effort
    require(
        not (
            expected.keys() & (sampling.keys() | extra.keys())
            or sampling.keys() & extra.keys()
        )
    )
    expected.update(sampling, **extra)
    exclusive = {
        "max_tokens",
        "max_completion_tokens",
        "reasoning",
        "reasoning_effort",
        "extra_body",
    }
    require(params.keys() & exclusive == expected.keys() & exclusive)
    require(all(params.get(k) == fingerprint(v) for k, v in expected.items()))
    return extra.get("provider", {})


def filtered(assistant, receipt, answer, events):
    if assistant.get("errorMessage") != "Provider finish_reason: content_filter":
        return False
    require(
        assistant["stopReason"] == "error"
        and receipt["stop_reason"] == "error"
        and not answer.strip()
    )
    for row in events:
        event = row["event"]
        if event["type"] == "answer":
            require(
                event["data"].get("status") != "ready" and not event["data"].get("text")
            )
        if event["type"] == "run.completed":
            require(event["data"].get("stopReason") in (None, "error"))
    return True


def owned(path):
    owner = path.stat()
    require(owner.st_uid == owner.st_gid == 1001)


def collect(c):
    sid, tid = c["sessionId"], c["taskId"]
    require(
        re.fullmatch("ses_[A-Za-z0-9_-]+", sid)
        and re.fullmatch("run_[A-Za-z0-9_-]+", tid)
    )
    root = Path(c["root"])
    session = root / sid
    require(session.resolve() == root.resolve() / sid)
    attempt = session
    if c.get("executionId"):
        attempt = session / ".attempts" / c["executionId"]
    elif (session / ".attempts").exists():
        (attempt,) = (session / ".attempts").glob("exe_*")

    def read(path):
        require(path.resolve().is_relative_to(session.resolve()))
        return path.read_bytes()

    def lines(path):
        return [json.loads(x) for x in read(path).splitlines() if x.strip()]

    for name, digest in c["files"].items():
        if not (attempt / "inputs").exists():
            continue
        require(hashlib.sha256(read(attempt / "inputs" / name)).hexdigest() == digest)
    receipt = json.loads(read(attempt / "work/outputs/sandbox_receipt.json"))
    spec = c["spec"]
    inner = spec["execution_env"] in ("fc", "dind")
    if spec["execution_env"] == "dind":
        owned(attempt / "work/outputs/sandbox_receipt.json")
        require(
            receipt["execution_env"] == "dind"
            and receipt["image"] == spec["image"]
            and re.fullmatch("[a-f0-9]{64}", receipt["sandbox_id"])
            and receipt["network"] == "none"
            and receipt["memory_bytes"] == 8589934592
            and receipt["nano_cpus"] == 2000000000
            and receipt["kill_ok"] is True
            and receipt["archive_verified"] is True
            and not receipt.get("recovery")
            and not receipt.get("interrupt_unconfirmed")
        )
        if spec["mode"] != "solve":
            require(
                receipt["model_requests"] == 0
                and receipt["export_ok"]
                and receipt["status"] == "finished"
                and receipt["instance_id"] == c["id"]
                and receipt["uid"] == 1001
                and receipt.get("verification") == spec.get("verification")
            )
            sessions = 0
            for path in (attempt / "state").glob("*.jsonl"):
                for row in lines(path):
                    sessions += int(row.get("type") == "session")
                    require(
                        row.get("customType") not in ("abra.request", "abra.response")
                        and (row.get("message") or {}).get("role") != "assistant"
                    )
            require(sessions == 1)
            files = {}
            for name, h in receipt.get("verifier_files", {}).items():
                require(
                    name
                    in (
                        "exit-code",
                        "reward.json",
                        "reward.txt",
                        "ctrf.json",
                        "run.log",
                        "test-stdout.txt",
                    )
                )
                path = attempt / "work/outputs" / name
                data = read(path)
                owned(path)
                require(hashlib.sha256(data).hexdigest() == h)
                files[name] = base64.b64encode(data).decode()
            return dict(receipt=receipt, files=files)
    auto = spec.get("tool_profile") == "automationbench_api"
    allowed = set(
        ["api_search", "api_fetch", "base64_encode"] if auto else spec["tools"]
    )
    require(
        receipt["uid"] == 1001
        and receipt["status"] == "finished"
        and set(receipt["active_tools"]) == allowed
    )
    for key in (
        "instance_id",
        "prompt_sha256",
        "system_prompt_sha256",
        "execution_env",
        "artifact_mode",
        "template_id",
    ):
        require(receipt.get(key) == spec.get(key))
    require(
        receipt.get("image_sha256s", [])
        == [c["files"][v["filename"]] for v in spec.get("images", [])]
    )
    if inner:
        require(
            receipt["sandbox_id"]
            and receipt["steps"] > 0
            and receipt["timeout_sec"] == spec["timeout_sec"]
        )
        if "max_steps" in spec:
            require(receipt["steps"] <= spec["max_steps"])
        if auto:
            require(receipt["step_limit_reached"] == (receipt["steps"] == 50))
    else:
        require(
            not receipt.get("sandbox_id")
            and 1 <= receipt["steps"] <= spec.get("max_steps", 1)
        )
    journals = []
    for path in (attempt / "state").glob("*.jsonl"):
        if path.name in ("runner.jsonl", "events.jsonl"):
            continue
        rows = lines(path)
        if (
            rows
            and rows[0].get("type") == "session"
            and not rows[0].get("parentSession")
        ):
            journals.append(rows)
    (rows,) = journals
    requests = [x["data"] for x in rows if x.get("customType") == "abra.request"]
    require(requests and all(bool(q["tools"]) == bool(allowed) for q in requests))
    params = requests[-1]["params"]
    entry = c["entry"]
    require(entry["id"] == c["model"])
    for q in requests:
        route = check_params(q["params"], entry)
    routes = []
    # Pi inserts the empty string when the provider omitted assistant reasoning.
    previous = []
    replay_checks = 0
    for row in rows:
        if row.get("customType") == "abra.response":
            response = row["data"]
            if route.get("only"):
                require(response.get("provider") in route["only"])
            if route.get("service_tier"):
                require(response.get("service_tier") == route["service_tier"])
            routes.append(response.get("provider"))
            previous.append(
                row["data"].get("reasoning")
                or {"reasoning_content": hashlib.sha256(b"").hexdigest()}
            )
        if row.get("customType") == "abra.request" and entry.get("compat", {}).get(
            "requiresReasoningContentOnAssistantMessages"
        ):
            replay = row["data"]["replay"]
            require(replay == previous)
            replay_checks += bool(replay)
    require(not route.get("only") or routes)
    http = [x["data"]["status"] for x in rows if x.get("customType") == "abra.http"]
    require(http and http[-1] == 200)
    msgs = [
        x["message"]
        for x in rows
        if x.get("message") and x["message"].get("role") != "system"
    ]
    (user,) = [m for m in msgs if m["role"] == "user"]
    images = [
        hashlib.sha256(base64.b64decode(part["data"], validate=True)).hexdigest()
        for part in user["content"]
        if isinstance(part, dict) and part.get("type") == "image"
    ]
    require(images == [item["sha256"] for item in spec.get("images", [])])
    assistants = [m for m in msgs if m["role"] == "assistant"]
    assistant = assistants[-1]
    require(
        all(
            m["model"] == c["model"] and m["thinkingLevel"] == "max" for m in assistants
        )
    )
    if allowed:
        rejected = rejected_tools(msgs, allowed)
        require(auto or not rejected)
    else:
        require(len(msgs) == 2)

    def visible(m):
        parts = m["content"]
        if isinstance(parts, str):
            return parts
        require(
            all(
                p["type"] in ("thinking", "text", "image")
                or (bool(allowed) and p["type"] == "toolCall")
                for p in parts
            )
        )
        return "".join(p["text"] for p in parts if p["type"] == "text")

    require(
        user["role"] == "user"
        and hashlib.sha256(visible(user).encode()).hexdigest()
        == receipt["prompt_sha256"]
    )
    require(
        assistant["role"] == "assistant"
        and assistant["model"] == c["model"]
        and assistant["thinkingLevel"] == "max"
    )
    answer = visible(assistant)
    events = [
        e
        for path in (session / ".puck/journal").glob("*.jsonl")
        for e in lines(path)
        if e["event"].get("runId") == tid
    ]
    require(allowed or not any(e["event"]["type"].startswith("tool.") for e in events))
    stop = assistant["stopReason"]
    length = (
        any(m.get("stopReason") == "length" for m in assistants)
        or receipt["stop_reason"] in ("length", "max_tokens")
        or any(
            e["event"]["type"] == "run.completed"
            and e["event"]["data"].get("stopReason") in ("length", "max_tokens")
            for e in events
        )
    )
    extra = {}
    if inner:
        extra["receipt"] = receipt
        if auto or spec["artifact_mode"] == "git_patch":
            filename, key = (
                ("world_state.json", "world_state")
                if auto
                else ("model.patch", "patch")
            )
            if not receipt.get("export_ok") and receipt.get("recovery"):
                require(
                    receipt["quiesced"] and receipt["required_artifact"] == filename
                )
                extra["needs_recovery"] = True
            else:
                path = attempt / "work/outputs" / filename
                if spec["execution_env"] == "dind":
                    owned(path)
                data = read(path)
                require(
                    receipt["export_ok"]
                    and len(data) == receipt[key + "_bytes"]
                    and hashlib.sha256(data).hexdigest() == receipt[key + "_sha256"]
                )
                extra["artifact"] = base64.b64encode(data).decode()
    blocked = not inner and not allowed and filtered(assistant, receipt, answer, events)
    if blocked:
        extra["filtered"] = True
    if (
        not blocked
        and not length
        and not (
            inner
            and (
                "artifact" in extra
                or extra.get("needs_recovery")
                or receipt.get("budget_exhausted")
            )
        )
    ):
        require(stop == "stop" and receipt["stop_reason"] in ("stop", "end_turn"))
        if answer.strip():
            last = max(
                (e for e in events if e["event"]["type"] == "answer"),
                key=lambda e: e["localSeq"],
            )["event"]["data"]
            require(
                last["status"] == "ready" and last["text"].strip() == answer.strip()
            )
    return dict(
        **extra,
        answer=answer,
        request=params,
        routes=sorted(set(v for v in routes if v)),
        tool_results=sum(m["role"] == "toolResult" for m in msgs),
        requests=len(requests),
        replay_checks=replay_checks,
        images=images,
        http=http,
        stop=stop,
        length=length,
        provider=assistant.get("provider"),
        model=assistant["model"],
        thinking=assistant["thinkingLevel"],
        usage=assistant.get("usage", {}),
    )


if __name__ == "__main__":
    print(json.dumps(collect(json.load(sys.stdin))))
