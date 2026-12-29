"""Compose a single-provider Pi configuration from a private service and a public model spec."""

import copy
import json
import os
import re
import stat
import uuid
from pathlib import Path
from configs.workspace import store
from urllib.parse import urlsplit, urlunsplit

HERE = Path(__file__).resolve().parent
PRIVATE = store(".private")
PUBLIC_SERVICE = "deepseek-v41-flash-1017-public"
MODEL = "deepseek-v4.1-flash-1017"
GATEWAY = "ds_flash_1214_gateway"
GATEWAY_SERVICES = frozenset(
    (
        GATEWAY,
        "ds_flash_1214_gateway_rollout",
        "dsflash1214_alldata1221_gateway",
        "dsflash1214_9source1224_gateway",
        "dsflash1214_11source1226_gateway",
    )
)
GATEWAY_URL = "https://llm-gw-pre.simplexfoundry.com/v1"
DIGEST_HEADER = "X-Digest-Session-ID"


def gateway_headers(provider):
    if provider.get("baseUrl") != GATEWAY_URL:
        return {}
    return {DIGEST_HEADER: str(uuid.uuid4())}


def private_text(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd) as stream:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600:
            raise ValueError("Credential must be a 0600 regular file")
        return stream.read()


def private_dir(path):
    mode = path.lstat().st_mode
    if not stat.S_ISDIR(mode) or stat.S_IMODE(mode) != 0o700:
        raise ValueError("Credential directory must have mode 0700")


def fields(path):
    result = {}
    for line in private_text(path).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not value or name in result:
            raise ValueError("Malformed service file")
        result[name] = value
    if not {"token", "url"} <= result.keys():
        raise ValueError("Service file requires url and token")
    return result


def transport_model(model):
    result = copy.deepcopy(model)
    if "extra_body" not in result:
        return result
    extra = result.pop("extra_body")
    if not isinstance(extra, dict) or any(
        not isinstance(k, str) or not k for k in extra
    ):
        raise ValueError("Expected extra_body object with nonempty keys")
    json.dumps(extra, allow_nan=False)
    params = result.setdefault("samplingParams", {})
    if "extra_body" in params or params.keys() & extra.keys():
        raise ValueError("Duplicate model parameters")
    params["extra_body"] = extra
    return result


def verify_body(model, actual):
    expected = transport_model(model).get("samplingParams", {})

    def canonical(obj):
        return json.dumps(obj, sort_keys=True, allow_nan=False)

    if (
        canonical(expected) != canonical(actual.get("samplingParams", {}))
        or "extra_body" in actual
    ):
        raise ValueError("Effective model parameters changed")


def model_config(
    service,
    model,
    private=PRIVATE,
    specs=HERE / "models.json",
    profile=None,
    *,
    sandbox=False,
):
    private_dir(private)
    private_dir(private / "llm")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", service):
        raise ValueError("Invalid service identifier")
    settings = fields(private / "llm" / (service + ".env"))
    key = "sandbox_url" if sandbox and "sandbox_url" in settings else "url"
    url = urlsplit(settings[key])
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("Expected HTTPS service root without credentials")
    path = url.path.rstrip("/")
    if not path.endswith(("/v1", "/v2")):
        path += "/v1"
    if "models" in settings and model not in {
        s.strip() for s in settings["models"].split(",")
    }:
        raise ValueError("Model unavailable on requested service")
    providers = json.loads(specs.read_bytes())["providers"]
    if service not in providers or profile not in (None, service):
        raise ValueError("Missing matching service specification")
    provider = providers[service]
    matches = [m for m in provider["models"] if m["id"] == model]
    if len(matches) != 1:
        raise ValueError("Expected one matching model on the requested service")
    entry = matches[0]
    config = {
        **copy.deepcopy(provider),
        "baseUrl": urlunsplit((url.scheme, url.netloc, path, "", "")),
        "models": [transport_model(entry)],
        "apiKey": settings["token"],
    }
    if service in GATEWAY_SERVICES and config["baseUrl"] != GATEWAY_URL:
        raise ValueError("Gateway endpoint mismatch")
    return {"providers": {service: config}}
