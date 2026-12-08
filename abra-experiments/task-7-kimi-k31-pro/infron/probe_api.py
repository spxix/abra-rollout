"""Serial synthetic Infron checks. Keep raw streams and balances private."""

import base64
import datetime
import hashlib
import json
import os
import sys
import re
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIVATE = ROOT / ".private/task-7-kimi-k31-pro/infron"
FILES = dict(ds="deepseek-v41-flash-1017", kimi="kimi-k31-pro")


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def save(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x") as f:
        json.dump(x, f, indent=2, ensure_ascii=False)
        f.write("\n")


def config(name):
    f = ROOT / ".private/llm" / (FILES[name] + "-infron.env")
    assert f.stat().st_mode & 0o777 == 0o600
    x = dict(
        s.split("=", 1)
        for s in f.read_text().splitlines()
        if "=" in s and not s.startswith("#")
    )
    assert (
        x["url"].rstrip("/") == "https://llm.onerouter.pro/v1"
        and int(x["capacity_concurrency"]) == 128
    )
    return x


def request(name, path, body=None):
    x = config(name)
    return requests.request(
        "POST" if body else "GET",
        x["url"].rstrip("/") + path,
        headers={"Authorization": "Bearer " + x["token"]},
        json=body,
        timeout=(15, 150),
        allow_redirects=False,
    )


def catalog(name):
    rows = request(name, "/models").json()["data"]
    row = next(r for r in rows if r["id"] == config(name)["models"])
    save(
        HERE / (name + "-catalog.json"),
        {k: v for k, v in row.items() if k != "description"},
    )
    print(
        name,
        row["max_input_tokens"],
        row["max_output_tokens"],
        row["supports_vision"],
        str(row["providers"])[:1200],
    )


def balance(name, label):
    save(
        PRIVATE / (name + "-" + label + ".json"),
        dict(at=now(), balance=request(name, "/balance").json()["credit_balance"]),
    )


def extensions(only=None):
    provider = {"service_tier": "standard"}
    if only:
        provider.update(only=[only], allow_fallbacks=False)
    return dict(provider=provider, usage=dict(include=True))


def call(name, label, body):
    if not re.fullmatch("[a-z0-9-]+", label):
        raise ValueError("Invalid label")
    receipt = HERE / "direct" / (label + ".json")
    raw = PRIVATE / label
    save(raw / "request.json", body)
    stamp = now()
    r = request(name, "/chat/completions", body)
    save(
        raw / "response.json",
        dict(status=r.status_code, text=r.text, headers=dict(r.headers)),
    )
    out = dict(
        at=stamp,
        http=r.status_code,
        request_sha256=sha(json.dumps(body).encode()),
        params={k: v for k, v in body.items() if k not in ("messages", "tools")},
        response_sha256=sha(r.content),
    )
    chunks = [
        json.loads(s[5:])
        for s in r.text.splitlines()
        if s.startswith("data:") and s[5:].strip() != "[DONE]"
    ]
    if not chunks:
        try:
            chunks = [r.json()]
        except ValueError:
            chunks = []
    fields = {}
    details = []
    tool = {}
    keys = set()
    for x in chunks:
        keys.update(x)
        if x.get("error"):
            err = x["error"]
            out["error_fields"] = list(err) if isinstance(err, dict) else []
            continue
        for k in ("provider", "service_tier", "id", "model", "usage", "cost"):
            if x.get(k) is not None:
                out[k] = x[k]
        for c in x.get("choices", []):
            if c.get("finish_reason"):
                out["finish"] = c["finish_reason"]
            delta = c.get("delta") or c.get("message") or {}
            for k, v in delta.items():
                if isinstance(v, str) and k != "role":
                    fields[k] = fields.get(k, "") + v
            details.extend(delta.get("reasoning_details") or [])
            for t in delta.get("tool_calls") or []:
                if t.get("id"):
                    tool.update(id=t["id"], type="function")
                fn = tool.setdefault("function", {})
                for k, v in (t.get("function") or {}).items():
                    if v:
                        fn[k] = fn.get(k, "") + v
    out.update(
        keys=sorted(keys),
        chunks=len(chunks),
        fields={
            k: dict(chars=len(v), sha256=sha(v.encode())) for k, v in fields.items()
        },
        detail_types=sorted(set(i.get("type", "") for i in details)),
        detail_count=len(details),
        tool=tool.get("function", {}).get("name"),
        matches=fields.get("content", "").strip() in ("714832", "714832-9237", "OK"),
    )
    for k in ("text", "summary"):
        text = "".join(i.get(k) or "" for i in details)
        if text:
            out["details_" + k] = dict(chars=len(text), sha256=sha(text.encode()))
    save(receipt, out)
    print(
        label,
        r.status_code,
        out.get("finish"),
        out.get("provider"),
        list(fields),
        out["detail_types"],
        out.get("tool"),
        out["matches"],
        out.get("usage"),
        flush=True,
    )
    return fields, details, tool


def probe(name, label, effort, only, mode, limit):
    body = dict(
        model=config(name)["models"],
        stream=True,
        stream_options={"include_usage": True},
        max_tokens=limit,
        **extensions(only),
    )
    if effort.startswith("unified-"):
        body["reasoning"] = {"effort": effort[8:]}
    elif effort != "omit":
        body["reasoning_effort"] = effort
    text = "Reply exactly OK."
    if mode == "tool":
        text = "Call lookup once with the six digits in the image as code. Then reply with the digits, a hyphen and the lookup result only."
    if mode == "image":
        text = "Reply with only the six digits in the image."
    content = [dict(type="text", text=text)]
    if mode in ("image", "tool"):
        content.append(
            dict(
                type="image_url",
                image_url=dict(
                    url="data:image/png;base64,"
                    + base64.b64encode((HERE / "digits.png").read_bytes()).decode()
                ),
            )
        )
    body["messages"] = [dict(role="user", content=content)]
    if mode in ("strict", "plain"):
        body["messages"][0]["content"] = text
        if mode == "strict":
            body["provider"]["require_parameters"] = True
    elif mode.startswith("context-"):
        n = int(mode.split("-")[1])
        if not 0 < n <= 250000:
            raise ValueError("Invalid context probe size")
        body["messages"][0]["content"] = (
            "Remember the starting number 714832. Here is filler."
            + " a" * n
            + " End of filler. Reply with the starting number alone."
        )
    elif mode not in ("text", "tool", "image"):
        raise ValueError("Invalid probe mode")
    if mode == "tool":
        body["tools"] = [
            dict(
                type="function",
                function=dict(
                    name="lookup",
                    parameters=dict(
                        type="object",
                        properties=dict(code=dict(type="string")),
                        required=["code"],
                    ),
                ),
            )
        ]
    fields, details, tool = call(name, label, body)
    if tool:
        assert json.loads(tool["function"]["arguments"]) == {"code": "714832"}
        msg = dict(
            role="assistant", content=fields.get("content", ""), tool_calls=[tool]
        )
        if details:
            msg["reasoning_details"] = details
        elif fields.get("reasoning_content") or fields.get("reasoning"):
            msg["reasoning_content"] = (
                fields.get("reasoning_content") or fields["reasoning"]
            )
        body["messages"] += [
            msg,
            dict(role="tool", tool_call_id=tool["id"], content="9237"),
        ]
        call(name, label + "-reply", body)


def accounting():
    """Reconcile response-level costs without attributing shared balance changes."""
    from decimal import Decimal

    items = []
    for path in sorted((HERE / "direct").glob("*.json")):
        x = json.loads(path.read_text())
        raw = PRIVATE / path.stem
        request_body = json.loads((raw / "request.json").read_text())
        response = json.loads((raw / "response.json").read_text())
        assert sha(json.dumps(request_body).encode()) == x["request_sha256"]
        assert sha(response["text"].encode()) == x["response_sha256"]
        if path.stem.endswith("-reply"):
            first = json.loads(path.with_name(path.stem[:-6] + ".json").read_text())
            assistant = request_body["messages"][-2]
            assert (
                sha(assistant["reasoning_content"].encode())
                == first["fields"]["reasoning_content"]["sha256"]
            )
            assert not set(assistant) & {"reasoning", "reasoning_details"}
            assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {
                "code": "714832"
            }
            assert x["matches"]
        if x["http"] != 200:
            err = json.loads(response["text"])["error"]
            assert err["code"] == "provider_not_available"
            items.append(
                dict(source=path.stem, http=x["http"], code=err["code"], usd=None)
            )
            continue
        usage = x["usage"]
        assert (
            usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
        )
        items.append(
            dict(
                source=path.stem,
                provider=x["provider"],
                tier=x["service_tier"],
                usd=x["cost"],
                tokens=usage["total_tokens"],
            )
        )
    direct = sum(Decimal(str(i["usd"] or 0)) for i in items)
    for f in sorted((HERE / "runs").glob("*/verified.json")):
        for event in json.loads(f.read_text())["events"]:
            if event["kind"] != "abra.response":
                continue
            x = event["data"]
            items.append(
                dict(
                    source="abra/" + f.parent.name,
                    provider=x["provider"],
                    tier=x["service_tier"],
                    usd=x["cost"],
                    tokens=x["total_tokens"],
                )
            )
    total = sum(Decimal(str(i["usd"] or 0)) for i in items)
    return dict(
        direct_usd=str(direct),
        harness_usd=str(total - direct),
        reported_usd=str(total),
        items=items,
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "catalog":
        for name in FILES:
            balance(name, "before")
            catalog(name)
    elif sys.argv[1] == "accounting":
        print(json.dumps(accounting(), indent=2))
    else:
        name, label, effort, only, mode, limit = sys.argv[1:]
        probe(name, label, effort, None if only == "any" else only, mode, int(limit))
