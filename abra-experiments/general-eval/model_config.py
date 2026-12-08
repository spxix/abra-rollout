"""Select public Pi settings through examples/deepseek/service.py. Never persist credentials."""

import json
from service import model_config, verify_body
from suite import sha


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate JSON key")
    return obj


def load(spec, service, model):
    raw = spec.read_bytes()
    public = json.loads(raw, object_pairs_hook=unique)
    json.dumps(public, allow_nan=False)
    models = model_config(service, model, specs=spec)
    if spec.read_bytes() != raw:
        raise ValueError("Model specification changed while loading")
    provider = models["providers"][service]
    source, entry = next(
        (p, m)
        for p in public["providers"].values()
        for m in p["models"]
        if m["id"] == model
    )
    if (
        set(source) - {"api", "baseUrl", "authHeader", "models", "compat"}
        or {"apiKey", "headers"} & entry.keys()
    ):
        raise ValueError("Keep credentials and headers outside the public spec")
    params = entry.get("samplingParams", {})
    if not isinstance(params, dict) or "extra_body" in params:
        raise ValueError("Use model.extra_body for extensions")
    keys = params.keys() | entry.get("extra_body", {}).keys()
    reserved = {
        "messages",
        "tools",
        "model",
        "stream",
        "stream_options",
        "tool_choice",
        "max_tokens",
        "max_completion_tokens",
        "max_output_tokens",
        "extra_body",
        "parallel_tool_calls",
        "n",
        "store",
        "__proto__",
    }
    thinking = {
        "reasoning",
        "reasoning_effort",
        "thinking",
        "enable_thinking",
        "chat_template_kwargs",
        "chat_template_args",
        "thinking_token_budget",
    }
    if keys & reserved or (entry.get("thinkingLevelMap") and keys & thinking):
        raise ValueError("Conflicting request fields")
    identity = dict(
        spec_sha256=sha(raw),
        service=service,
        model=entry,
        endpoint_sha256=sha(provider["baseUrl"].encode()),
        provider={
            k: v
            for k, v in provider.items()
            if k not in ("models", "apiKey", "baseUrl")
        },
    )
    return models, identity


def normalized(value):
    # JSON numbers 1.0 and 1 round-trip through JavaScript as 1. Keep booleans distinct.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: normalized(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalized(v) for v in value]
    return value


def check_entry(identity, actual):
    model = identity["model"]
    verify_body(normalized(model), normalized(actual))
    for k, v in model.items():
        if k not in ("extra_body", "samplingParams", "compat") and actual.get(k) != v:
            raise ValueError("Effective model field changed: " + k)
    compat = {**identity["provider"].get("compat", {}), **model.get("compat", {})}
    if any(actual.get("compat", {}).get(k) != v for k, v in compat.items()):
        raise ValueError("Effective compatibility settings changed")


def environment(models, service, *, audit=True):
    env = dict(
        ABRA_HARNESS_MODE="general",
        ABRA_GENERAL_IMAGE_MODEL=models["providers"][service]["models"][0]["id"],
        ABRA_MODELS_JSON=json.dumps(models, separators=(",", ":")),
    )
    if audit:
        env["ABRA_GENERAL_REQUEST_AUDIT"] = "1"
    return env
