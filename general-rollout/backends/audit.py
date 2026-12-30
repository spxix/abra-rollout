import hashlib, json, warnings
from functools import lru_cache
from .abra import require, VM, OFFLINE
from configs.service import GATEWAY_URL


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


@lru_cache(maxsize=4)
def legacy_limits(cap):
    # Old journals only contain SHA-256. The integer domain is small and bounded.
    return {fingerprint(n) for n in range(1, cap + 1)}


def check_params(params, entry, output_limit=None, context_tokens=None, *, lite=False):
    """Check the wire audit against Pi's native options without building requests."""
    compat = entry.get("compat", {})
    sampling = dict(entry.get("samplingParams", {}))
    extra = sampling.pop("extra_body", {})
    field = compat.get("maxTokensField", "max_completion_tokens")
    cap = entry["maxTokens"]
    # Pi simple-options.js reserves 4096 tokens after estimating the used
    # context. Only accept a smaller request when the journal explains it.
    if lite:
        require(type(output_limit) is int)
        if context_tokens is not None:
            require(
                output_limit
                == min(cap, max(1, entry["contextWindow"] - context_tokens - 4096))
            )
    elif cap >= 262144 and output_limit != cap:
        if context_tokens is None and cap == entry["contextWindow"]:
            require(
                type(output_limit) is int
                and 0 < output_limit <= entry["contextWindow"] - 4096
            )
        else:
            require(type(context_tokens) is int and context_tokens > 0)
            require(
                output_limit
                == min(cap, max(1, entry["contextWindow"] - context_tokens - 4096))
            )
    if output_limit is None:
        digest = params.get(field)
        require(digest == fingerprint(cap) or digest in legacy_limits(cap))
    else:
        require(type(output_limit) is int and 0 < output_limit <= cap)
        require(params.get(field) == fingerprint(output_limit))
    expected = {
        "model": entry["id"],
        "stream": True,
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
    if compat.get("thinkingFormat") == "openrouter":
        require(
            "response_format" not in params
            and params.get("n", fingerprint(1)) == fingerprint(1)
        )
    # AbraLite journals the nested body supplied by the provider verbatim.
    if lite and extra and "extra_body" in params:
        require(not params.keys() & extra.keys())
        expected.update(sampling, extra_body=extra)
    else:
        expected.update(sampling, **extra)
    require(field not in expected)
    exclusive = {
        "max_tokens",
        "max_completion_tokens",
        "reasoning",
        "reasoning_effort",
        "thinking",
        "extra_body",
    }
    require(params.keys() & exclusive == (expected.keys() & exclusive) | {field})
    require(all(params.get(k) == fingerprint(v) for k, v in expected.items()))
    return extra.get("provider", {})


def fixed_transport(settings):
    expected = dict(
        enabled=False,
        maxRetries=0,
        providerRetries=0,
        timeoutMs=7200000,
        httpIdleTimeoutMs=7200000,
    )
    return settings == expected and all(
        type(settings[k]) is type(v) for k, v in expected.items()
    )


def check_users(a, spec):
    expected = [spec["prompt_sha256"]]
    if "followups" in spec:
        require(spec["execution_env"] == "local" and not spec["tools"])
        expected.extend(spec["followups"]["turns"])
        actual = len(a["users"])
        stops = [
            m["stopReason"] for m in a["assistants"] if not m.get("empty_transport")
        ]
        require(
            len(stops) == actual
            and 0 < actual <= len(expected)
            and all(x == "stop" for x in stops[:-1])
        )
        if actual < len(expected):
            require(
                stops[-1] in ("length", "max_tokens", "aborted", "cancelled", "error")
                or a["receipt"].get("step_limit_reached")
            )
            expected = expected[:actual]
    return a["users"] == expected


def resources_ok(actual, expected):
    if not isinstance(actual, dict) or not all(
        type(actual.get(k)) is int and actual[k] == v for k, v in expected.items()
    ):
        return False
    extra = actual.keys() - expected.keys()
    return not extra or (
        extra == {"ephemeralStorageGiB"}
        and type(actual["ephemeralStorageGiB"]) is int
        and actual["ephemeralStorageGiB"] > 0
    )


def skipped_turns(a):
    """Return failed transport turns omitted by Pi on replay before a later retry."""
    resps = [v for k, v in a["wire"] if k == "abra.response"]
    result = set()
    last = len(a["assistants"]) - 1
    for i, m in enumerate(a["assistants"]):
        if m.get("stopReason") != "error":
            continue
        if m.get("empty_transport"):
            result.add(i)
            continue
        usage = m.get("usage") or {}
        if (
            i < last
            and usage.get("totalTokens", 0) == 0
            and i < len(resps)
            and not resps[i].get("finish_reason")
        ):
            result.add(i)
    return result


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
            resources_ok(profile.get("resources"), resources)
            and r["image"] == spec["image"]
            and r["network"]
            == ("host" if spec.get("allow_internet", True) is True else "none")
            and r["memory_bytes"] == spec["limits"]["memory_mib"] * 1048576
            and r["nano_cpus"] == spec["limits"]["cpu"] * 10**9
            and r["archive_verified"]
        )
        require(all(owner == [1001, 1001] for owner in a["owners"].values()))
        for phase in ["solve", "verify"] if spec.get("post_verify") else [spec["mode"]]:
            key = phase + "_user"
            if key in r or key in spec:
                require(r.get(key) == spec.get(key, r["image_user"]))
    if spec.get("setup_command"):
        require(
            r.get("setup_sha256")
            == hashlib.sha256(spec["setup_command"].encode()).hexdigest()
        )
    if "image_cwd" in spec:
        require(
            r.get("image_cwd") == spec["image_cwd"] and r.get("task_cwd") == spec["cwd"]
        )
    for stage in ("pre_solve", "patch_export"):
        if spec.get(stage):
            require(r.get(stage + "_sha256") == spec[stage]["sha256"])
    if spec.get("precondition"):
        require(
            r["precondition_sha256"]
            == hashlib.sha256(spec["precondition"].encode()).hexdigest()
        )
    if spec["mode"] == "verify":
        # AbraNext can record its static transport settings at startup even
        # with the provider disabled. No actual exchange is allowed.
        if a["wire"]:
            (event,) = a["wire"]
            name, settings = event
            require(name == "abra.transport" and fixed_transport(settings))
        require(
            url == OFFLINE
            and not a.get("http_attempts")
            and not a.get("tools")
            and not a.get("calls")
            and not a["assistants"]
            and not a["tool_events"]
            and r["model_requests"] == 0
            and r["verification"] == spec["verification"]
            and r["export_ok"]
        )
        return
    require(
        a["journals"] >= 1
        and check_users(a, spec)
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
    # Pi omits failed turns on replay. Keep their positions for compaction.
    skipped = skipped_turns(a)
    if skipped:
        responses = sum(k == "abra.response" for k, _ in a["wire"])
        # A local terminal error after a deadline or step limit has no model response.
        terminal = (r.get("budget_exhausted") or r.get("step_limit_reached")) and a[
            "assistants"
        ][-1]["stopReason"] == "error"
        require(
            responses == len(a["assistants"])
            or (
                terminal
                and responses + 1 == len(a["assistants"])
                and responses == sum(k == "abra.request" for k, _ in a["wire"])
            )
        )
    require(
        allowed
        or not (
            a["tool_events"]
            or a["tools"]
            or a.get("calls")
            or (
                "followups" not in spec
                and any(i not in skipped for i in range(len(a["assistants"]) - 1))
            )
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
    if url.rstrip("/") == GATEWAY_URL:
        attempts = a["http_attempts"]
        require(
            attempts and len({x.get("digest_session_sha256") for x in attempts}) == 1
        )
        require(bool(attempts[0].get("digest_session_sha256")))
    audit_wire(a["wire"], entry, allowed, skipped, a.get("context_estimates"))


def audit_wire(wire, entry, allowed, skipped=(), estimates=None):
    compat = entry.get("compat", {})
    required = compat.get("requiresReasoningContentOnAssistantMessages", False)
    text_fields = ("reasoning_content", "reasoning", "reasoning_text")
    history = []
    previous = []
    lite = False
    requests = 0
    route = {}
    http = []
    for kind, data in wire:
        if kind == "abra.request":
            requests += 1
            require(bool(data["tools"]) == bool(allowed))
            lite = data.get("harness") == "abralite"
            route = check_params(
                data["params"],
                entry,
                data.get("output_limit"),
                estimates[requests - 1] if estimates else None,
                lite=lite,
            )
            if required or compat.get("thinkingFormat") == "openrouter":
                require(data["replay"] == previous)
            elif lite and any("reasoning_details" in item for item in previous):
                # Check only structured turns on routes without a text replay contract.
                require(len(data["replay"]) == len(previous))
                for expected, sent in zip(previous, data["replay"]):
                    if "reasoning_details" in expected:
                        require(sent == expected)
        elif kind == "abra.compaction":
            require(
                data == sorted(set(data)) and all(0 <= i < len(history) for i in data)
            )
            require(not any(i in skipped for i in data))
            previous = [history[i] for i in data]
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
            if len(history) in skipped:
                require(not data.get("finish_reason"))
                history.append(None)
                continue
            raw = data.get("reasoning") or {}
            if lite:
                # Pi prefers the first nonempty text field. Signed details replace
                # the text mirror, except for a standalone thought signature.
                key = next(
                    (k for k in text_fields if k in raw and raw[k] != fingerprint("")),
                    None,
                )
                replay = {key: raw[key]} if key else {}
                if "reasoning_details" in raw:
                    replay = {"reasoning_details": raw["reasoning_details"]}
                    if data.get("thoughtSignaturesOnly") and key:
                        replay["reasoning_content"] = raw[key]
                if required:
                    replay.setdefault("reasoning_content", fingerprint(""))
            else:
                replay = raw or (
                    {"reasoning_content": fingerprint("")} if required else {}
                )
            previous.append(replay)
            history.append(previous[-1])
        elif kind == "abra.http":
            http.append(data["status"])
    require(requests)
    if not http or http[-1] != 200:
        warnings.warn("Missing or unsuccessful final HTTP event", RuntimeWarning)
