import hashlib, json
from .abra import require, VM, OFFLINE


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
    (effort,) = entry["thinkingLevelMap"].values()
    if compat.get("thinkingFormat") == "deepseek":
        off = "off" in entry["thinkingLevelMap"]
        expected["thinking"] = {"type": "disabled" if off else "enabled"}
        if not off:
            expected["reasoning_effort"] = effort
    elif compat.get("thinkingFormat") == "openrouter":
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
        "thinking",
        "extra_body",
    }
    require(params.keys() & exclusive == expected.keys() & exclusive)
    require(all(params.get(k) == fingerprint(v) for k, v in expected.items()))
    return extra.get("provider", {})


def audit(a, spec, inputs, profile, entry, url, clear, allowed, resources=VM):
    r = a["receipt"]
    backend = spec["execution_env"]
    require(
        not a.get("trace_error")
        and (a.get("execution") or a.get("layout") == "session")
    )
    require(profile["agentConfig"]["model"]["baseUrl"].rstrip("/") == url.rstrip("/"))
    agent = profile["agentConfig"]
    require(
        all(
            (agent.get(k) or {}).get(name) is None
            for k, names in clear.items()
            for name in names
            if not (backend == "fc" and name == "E2B_SANDBOX_API_KEY")
        )
    )
    require(r["uid"] == 1001 and set(r["active_tools"]) == set(allowed))
    require(
        all(
            r.get(k) == spec.get(k)
            for k in (
                "instance_id",
                "execution_env",
                "artifact_mode",
                "template_id",
                "prompt_sha256",
                "system_prompt_sha256",
            )
        )
    )
    require(a["inputs"] is None or a["inputs"] == inputs)
    if backend == "dind":
        require(
            profile.get("resources") == resources
            and r["image"] == spec["image"]
            and r["network"] == ("host" if spec.get("allow_internet") is True else "none")
            and r["memory_bytes"] == spec["limits"]["memory_mib"] * 1048576
            and r["nano_cpus"] == spec["limits"]["cpu"] * 10**9
            and r["kill_ok"]
            and r["archive_verified"]
            and not r.get("interrupt_unconfirmed")
        )
        require(all(owner == [1001, 1001] for owner in a["owners"].values()))
    if spec.get("setup_command"):
        require(r.get("setup_sha256") == hashlib.sha256(spec["setup_command"].encode()).hexdigest())
    if "image_cwd" in spec:
        require(r.get("image_cwd") == spec["image_cwd"] and r.get("task_cwd") == spec["cwd"])
    for stage in ("pre_solve", "patch_export"):
        if spec.get(stage):
            require(r.get(stage + "_sha256") == spec[stage]["sha256"])
    if spec.get("precondition"):
        require(
            r["precondition_sha256"]
            == hashlib.sha256(spec["precondition"].encode()).hexdigest()
        )
    if spec["mode"] == "verify":
        require(
            url == OFFLINE
            and not a["wire"]
            and not a["assistants"]
            and not a["tool_events"]
            and r["model_requests"] == 0
            and r["verification"] == spec["verification"]
            and r["export_ok"]
        )
        return
    require(
        a["journals"] == 1
        and a["users"] == [spec["prompt_sha256"]]
        and a["images"] == [x["sha256"] for x in spec.get("images", [])]
    )
    require(
        a["assistants"]
        and all(
            m["model"] == entry["id"]
            and m["thinkingLevel"] == next(iter(entry["thinkingLevelMap"]))
            for m in a["assistants"]
        )
    )
    require(
        allowed
        or not (
            a["tool_events"]
            or a["tools"]
            or a.get("calls")
            or len(a["assistants"]) != 1
        )
    )
    # Only the installed tools can execute. A rejected unknown call must have a
    # matching failure under the same call ID, with no evidence of execution.
    rejected = [
        (t["id"], t["name"]) for t in a.get("calls", []) if t["name"] not in allowed
    ]
    errors = [t for t in a["tools"] if t["name"] not in allowed]
    require(all(t["error"] is True and t["id"] for t in errors))
    require(
        len(set(rejected)) == len(rejected)
        and rejected == [(t["id"], t["name"]) for t in errors]
    )
    require(not rejected or not a["tool_events"])
    previous = []
    requests = 0
    route = {}
    http = []
    for kind, data in a["wire"]:
        if kind == "abra.request":
            requests += 1
            require(bool(data["tools"]) == bool(allowed))
            route = check_params(data["params"], entry)
            if entry.get("compat", {}).get(
                "requiresReasoningContentOnAssistantMessages"
            ):
                require(data["replay"] == previous)
        elif kind == "abra.response":
            if route.get("only"):
                require(data.get("provider") in route["only"])
            if route.get("service_tier"):
                require(data.get("service_tier") == route["service_tier"])
            if "off" in entry["thinkingLevelMap"]:
                require(
                    all(
                        h == fingerprint("")
                        for h in (data.get("reasoning") or {}).values()
                    )
                )
            previous.append(
                data.get("reasoning") or {"reasoning_content": fingerprint("")}
            )
        elif kind == "abra.http":
            http.append(data["status"])
    require(requests and http and http[-1] == 200)
