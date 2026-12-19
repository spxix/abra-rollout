"""Synthetic GenV1 length and reasoning probes. Persist only non-content diagnostics."""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

from core.quota import exhausted
from experiment import (
    BASE,
    EARLY,
    LATE,
    LOCAL,
    ORIGINAL,
    abra,
    finished,
    freeze,
    grade,
    ledger,
    read,
    require,
    sha,
)


def probe(arm, fill, stream=True, sandbox=True):
    root = LOCAL / ("t22-" + arm)
    folder = root / "checks/probes"
    cfg = read(BASE / "config.json")
    effort = {"380k": "max", "high": "high", "medium": "medium"}[arm]
    endpoint = abra.provider(cfg, sandbox=sandbox)
    url = endpoint["baseUrl"].rstrip("/")
    model = cfg["model"]
    require(model == ORIGINAL["teachers"]["genv1"]["provider"]["model"])
    route = sha(url.encode())
    if sandbox:
        require(route == read(BASE / "answer-endpoint.sha256"))
    marker = "739251"
    msg = (
        "The marker is "
        + marker
        + ". Ignore all filler."
        + " x" * fill
        + "\nReply with the initial six digit marker only."
    )
    body = {
        "model": model,
        "stream": stream,
        "store": False,
        "messages": [{"role": "user", "content": msg}],
        "max_completion_tokens": 65536,
        "reasoning_effort": effort,
    }
    if stream:
        body["stream_options"] = {"include_usage": True}
    payload = json.dumps(body).encode()
    quota = grade.quota(cfg)
    with ledger.locked(folder):
        require(not quota.paused())
        prev = {"380k": EARLY, "high": LATE, "medium": LOCAL / "t22-high"}[arm]
        finished(prev)
        run = str(uuid.uuid4())
        name = (
            f"{fill}-{'stream' if stream else 'json'}-{'sandbox' if sandbox else 'dev'}"
        )
        target = folder / name
        receipt = {
            "id": run,
            "at": abra.now(),
            "model": model,
            "effort": effort,
            "marker_digest": sha(marker.encode()),
            "route": route,
            "filler": fill,
            "stream": stream,
            "cap": 65536,
            "digest": sha(payload),
        }
        if (target / "result.json").exists():
            old = read(target / "receipt.json")
            require(old["digest"] == receipt["digest"] and old["route"] == route)
            return read(target / "result.json")
        freeze(target / "receipt.json", receipt)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            url + "/chat/completions",
            payload,
            {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + endpoint["apiKey"],
            },
        )
        result = {
            "id": run,
            "http": None,
            "prompt": None,
            "completion": None,
            "effort_echo": None,
            "finish": None,
            "same_model": True,
            "reasoning": False,
            "match": False,
        }
        start = time.monotonic()

        def error(raw):
            if exhausted(raw):
                quota.stop(run, "synthetic_probe")
                result["quota_exhausted"] = True
            klass = (
                "maximum",
                "max_tokens",
                "max_completion_tokens",
                "limit",
                "input",
                "context",
                "length",
                "model_len",
                "prompt",
                "completion",
                "exceed",
                "total",
                "requested",
                "too long",
                "too large",
                "token",
                "reasoning_effort",
            )
            result["error_terms"] = [x for x in klass if x in raw.lower()]
            result["numbers"] = [
                int(x)
                for x in re.findall(r"(?<![\w.])\d{4,6}(?![\w.])", raw)
                if 4000 <= int(x) <= 999999
            ][:15]

        try:
            with opener.open(req, timeout=420) as response:
                result["http"] = response.status
                content = ""
                frames = (
                    (line[5:].strip() for line in response if line.startswith(b"data:"))
                    if stream
                    else [response.read()]
                )
                for line in frames:
                    if not line or line == b"[DONE]":
                        continue
                    v = json.loads(line)
                    if v.get("error"):
                        error(line.decode(errors="replace"))
                        break
                    result["same_model"] &= v.get("model") == model
                    for key in ("reasoning_effort", "reasoningEffort"):
                        if v.get(key) is not None:
                            result["effort_echo"] = v[key] == effort
                    if v.get("usage"):
                        for k in ("prompt", "completion"):
                            n = v["usage"].get(k + "_tokens")
                            if type(n) is int:
                                result[k] = n
                    for c in v.get("choices", []):
                        part = c.get("delta" if stream else "message") or {}
                        result["reasoning"] |= bool(part.get("reasoning_content"))
                        content += part.get("content") or ""
                        if c.get("finish_reason") in (
                            "stop",
                            "length",
                            "error",
                            "content_filter",
                        ):
                            result["finish"] = c["finish_reason"]
                result["match"] = content.strip() == marker
        except urllib.error.HTTPError as ex:
            result["http"] = ex.code
            error(ex.read().decode(errors="replace"))
        except Exception as ex:  # noqa: BLE001 - never include payloads or URLs in diagnostics
            result["exception"] = type(ex).__name__
        result.update(at=abra.now(), seconds=round(time.monotonic() - start, 2))
        freeze(target / "result.json", result)
        return result


if __name__ == "__main__":
    os.umask(0o077)
    print(
        probe(
            sys.argv[1], int(sys.argv[2]), "json" not in sys.argv, "dev" not in sys.argv
        )
    )
