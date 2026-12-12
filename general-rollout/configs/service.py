"""Compose a single-provider Pi configuration from a private service and a public model spec."""

import copy
import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

HERE = Path(__file__).resolve().parent
PRIVATE = HERE.parents[1] / ".private"
PUBLIC_SERVICE = "deepseek-v41-flash-1017-public"
MODEL = "deepseek-v4.1-flash-1017"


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


def model_config(service, model, private=PRIVATE, specs=HERE / "models.json", profile=None):
    private_dir(private)
    private_dir(private / "llm")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", service):
        raise ValueError("Invalid service identifier")
    settings = fields(private / "llm" / (service + ".env"))
    url = urlsplit(settings["url"])
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("Expected HTTPS service root without credentials")
    if service == "ds41_metagross_tmp_router":
        if not re.fullmatch(r"gw-[a-z0-9-]+[.]cn-wulanchabu[.]pai-eas[.]aliyuncs[.]com", url.netloc) or "-vpc." in url.netloc:
            raise ValueError("Unexpected EAS public gateway")
        url = url._replace(netloc=url.netloc.replace(".", "-vpc.", 1))
    path = url.path.rstrip("/")
    if not path.endswith("/v1"):
        path += "/v1"
    if "models" in settings and model not in {
        s.strip() for s in settings["models"].split(",")
    }:
        raise ValueError("Model unavailable on requested service")
    matches = [
        (p, m)
        for name,p in json.loads(specs.read_bytes())["providers"].items()
        if profile is None or name == profile
        for m in p["models"]
        if m["id"] == model
    ]
    if len(matches) != 1:
        raise ValueError("Expected a single public model specification")
    provider, entry = matches[0]
    config = {
        **copy.deepcopy(provider),
        "baseUrl": urlunsplit((url.scheme, url.netloc, path, "", "")),
        "models": [transport_model(entry)],
        "apiKey": settings["token"],
    }
    return {"providers": {service: config}}
