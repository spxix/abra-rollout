"""Gate 2 synthetic service probe for ds_flash_1214_gateway_rollout and judge."""

import base64
import datetime
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "general-rollout"))
from PIL import Image
from benchmarks._llm_judge import stream_body, stream_result
from configs.service import DIGEST_HEADER, model_config
from core.files import encoded, sha, write

os.umask(0o077)
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def parse_sse(resp, started):
    timing = dict(events=0)
    model = finish = usage = None
    content = []
    reasoning = []
    calls = {}
    data = []
    done = False
    for raw_line in resp:
        now = time.monotonic()
        line = raw_line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            data.append(line[5:].lstrip())
        if line or not data:
            continue
        payload = b"\n".join(data)
        data = []
        if payload.strip() == b"[DONE]":
            done = True
            break
        event = json.loads(payload)
        timing["events"] += 1
        timing.setdefault("first_event_s", round(now - started, 3))
        if event.get("model"):
            model = event["model"]
        usage = event.get("usage") or usage
        for ch in event.get("choices", []):
            delta = ch.get("delta") or {}
            if delta.get("reasoning_content"):
                reasoning.append(delta["reasoning_content"])
            if delta.get("content"):
                content.append(delta["content"])
            for part in delta.get("tool_calls") or []:
                c = calls.setdefault(
                    part["index"],
                    dict(id="", type="function", function=dict(name="", arguments="")),
                )
                if part.get("id"):
                    c["id"] = part["id"]
                if part.get("type"):
                    c["type"] = part["type"]
                fn = part.get("function") or {}
                if fn.get("name"):
                    c["function"]["name"] += fn["name"]
                if fn.get("arguments"):
                    c["function"]["arguments"] += fn["arguments"]
            if ch.get("finish_reason"):
                finish = ch["finish_reason"]
    assert done, "stream missing [DONE]"
    return (
        dict(
            model=model,
            finish=finish,
            content="".join(content),
            reasoning="".join(reasoning),
            tool_calls=[calls[i] for i in sorted(calls)],
            usage=usage or {},
        ),
        timing,
    )


def call(provider, body, *, session_id=None, stream=True, timeout=180):
    raw = json.dumps(body).encode()
    wire = stream_body(raw) if stream else raw
    headers = {
        "Authorization": "Bearer " + provider["apiKey"],
        "Content-Type": "application/json",
    }
    if session_id:
        headers[DIGEST_HEADER] = session_id
    req = urllib.request.Request(
        provider["baseUrl"].rstrip("/") + "/chat/completions", wire, headers
    )
    started = time.monotonic()
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            if stream:
                obj, timing = parse_sse(resp, started)
                return resp.status, round(time.monotonic() - started, 3), obj, timing
            data = json.load(resp)
            return resp.status, round(time.monotonic() - started, 3), data, {}
    except urllib.error.HTTPError as exc:
        return exc.code, round(time.monotonic() - started, 3), None, {}


def red_png_data_url():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 0, 0)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def main():
    service = "ds_flash_1214_gateway_rollout"
    model = "deepseek-v4.1-flash-1214"
    provider = model_config(service, model)["providers"][service]
    endpoint_sha = sha(provider["baseUrl"].rstrip("/").encode())

    # 1. Models list
    req = urllib.request.Request(
        provider["baseUrl"].rstrip("/") + "/models",
        headers={"Authorization": "Bearer " + provider["apiKey"]},
    )
    with OPENER.open(req, timeout=30) as resp:
        models_data = json.load(resp)
    listed = any(m.get("id") == model for m in models_data.get("data", []))

    # 2. Missing session header check
    missing_code, _, _, _ = call(
        provider,
        dict(
            model=model,
            messages=[{"role": "user", "content": "Reply with 4."}],
            max_tokens=64,
        ),
        session_id=None,
        stream=False,
    )

    # 3. Streaming max thinking (non-tool 131072)
    s_status, s_dur, s_obj, s_timing = call(
        provider,
        dict(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": "Compute 17 * 23 and answer with just the integer.",
                }
            ],
            reasoning_effort="max",
            temperature=1.0,
            top_p=1.0,
            max_tokens=131072,
        ),
        session_id=str(uuid.uuid4()),
        stream=True,
    )
    stream_res = dict(
        stream=True,
        max_tokens=131072,
        reasoning_effort="max",
        status=s_status,
        events=s_timing.get("events"),
        first_event_s=s_timing.get("first_event_s"),
        duration_s=s_dur,
        model_ok=bool(s_obj and s_obj.get("model") == model),
        reasoning=bool(s_obj and s_obj.get("reasoning")),
        end_ok=bool(s_obj and s_obj.get("finish") == "stop"),
        output_tokens=(s_obj or {}).get("usage", {}).get("completion_tokens"),
        correct=bool(s_obj and "391" in (s_obj.get("content") or "")),
    )
    stream_res["ok"] = (
        stream_res["status"] == 200
        and stream_res["model_ok"]
        and stream_res["reasoning"]
        and stream_res["end_ok"]
        and stream_res["correct"]
    )

    # 4. Tool call + same-session continuation with reasoning_content replay (65536)
    tool_sid = str(uuid.uuid4())
    tools = [
        {
            "type": "function",
            "function": {
                "name": "add_numbers",
                "description": "Add two integers",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "integer"},
                        "b": {"type": "integer"},
                    },
                    "required": ["a", "b"],
                },
            },
        }
    ]
    t_msgs = [
        {
            "role": "user",
            "content": "Call add_numbers with a=19 and b=23, then report the result.",
        }
    ]
    t_status, t_dur, t_obj, t_timing = call(
        provider,
        dict(
            model=model,
            messages=t_msgs,
            tools=tools,
            reasoning_effort="max",
            temperature=1.0,
            top_p=1.0,
            max_tokens=65536,
        ),
        session_id=tool_sid,
        stream=True,
    )
    tool_calls = (t_obj or {}).get("tool_calls") or []
    tool_res = dict(
        stream=True,
        max_tokens=65536,
        status=t_status,
        first_event_s=t_timing.get("first_event_s"),
        duration_s=t_dur,
        model_ok=bool(t_obj and t_obj.get("model") == model),
        reasoning=bool(t_obj and t_obj.get("reasoning")),
        end_ok=bool(t_obj and t_obj.get("finish") == "tool_calls" and tool_calls),
        output_tokens=(t_obj or {}).get("usage", {}).get("completion_tokens"),
    )
    tool_res["ok"] = (
        tool_res["status"] == 200
        and tool_res["model_ok"]
        and tool_res["reasoning"]
        and tool_res["end_ok"]
    )

    cont_res = dict(ok=False)
    if tool_res["ok"]:
        tc = tool_calls[0]
        c_msgs = [
            *t_msgs,
            {
                "role": "assistant",
                "content": t_obj.get("content") or "",
                "reasoning_content": t_obj.get("reasoning") or "",
                "tool_calls": [tc],
            },
            {
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": "42",
            },
        ]
        c_status, c_dur, c_obj, c_timing = call(
            provider,
            dict(
                model=model,
                messages=c_msgs,
                tools=tools,
                reasoning_effort="max",
                temperature=1.0,
                top_p=1.0,
                max_tokens=65536,
            ),
            session_id=tool_sid,
            stream=True,
        )
        cont_res = dict(
            stream=True,
            max_tokens=65536,
            status=c_status,
            first_event_s=c_timing.get("first_event_s"),
            duration_s=c_dur,
            model_ok=bool(c_obj and c_obj.get("model") == model),
            reasoning=bool(c_obj and c_obj.get("reasoning")),
            end_ok=bool(c_obj and c_obj.get("finish") == "stop"),
            output_tokens=(c_obj or {}).get("usage", {}).get("completion_tokens"),
            cached_tokens=(c_obj or {})
            .get("usage", {})
            .get("prompt_tokens_details", {})
            .get("cached_tokens"),
            correct=bool(c_obj and "42" in (c_obj.get("content") or "")),
        )
        cont_res["ok"] = (
            cont_res["status"] == 200
            and cont_res["model_ok"]
            and cont_res["reasoning"]
            and cont_res["end_ok"]
            and cont_res["correct"]
        )

    # 5. Image input check (131072)
    i_status, i_dur, i_obj, i_timing = call(
        provider,
        dict(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "What single primary color fills this image? Reply with one English word.",
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": red_png_data_url()},
                        },
                    ],
                }
            ],
            reasoning_effort="max",
            temperature=1.0,
            top_p=1.0,
            max_tokens=131072,
        ),
        session_id=str(uuid.uuid4()),
        stream=True,
    )
    img_res = dict(
        stream=True,
        max_tokens=131072,
        status=i_status,
        first_event_s=i_timing.get("first_event_s"),
        duration_s=i_dur,
        model_ok=bool(i_obj and i_obj.get("model") == model),
        reasoning=bool(i_obj and i_obj.get("reasoning")),
        end_ok=bool(i_obj and i_obj.get("finish") == "stop"),
        output_tokens=(i_obj or {}).get("usage", {}).get("completion_tokens"),
        correct=bool(i_obj and "red" in (i_obj.get("content") or "").lower()),
    )
    img_res["ok"] = (
        img_res["status"] == 200
        and img_res["model_ok"]
        and img_res["reasoning"]
        and img_res["end_ok"]
        and img_res["correct"]
    )

    # 6. Judge route check on ds_flash_1214_gateway
    j_provider = model_config("ds_flash_1214_gateway", model)["providers"][
        "ds_flash_1214_gateway"
    ]
    j_status, j_dur, j_obj, _ = call(
        j_provider,
        dict(
            model=model,
            messages=[{"role": "user", "content": "Output YES."}],
            reasoning_effort="minimal",
            temperature=0,
            max_completion_tokens=32768,
        ),
        session_id=str(uuid.uuid4()),
        stream=True,
    )
    judge_res = dict(
        service="ds_flash_1214_gateway",
        model=model,
        endpoint_sha256=sha(j_provider["baseUrl"].rstrip("/").encode()),
        status=j_status,
        duration_s=j_dur,
        end_ok=bool(j_obj and j_obj.get("finish") == "stop"),
        ok=j_status == 200 and bool(j_obj and j_obj.get("finish") == "stop"),
    )

    out = dict(
        observed_at=datetime.datetime.now(datetime.UTC).isoformat(),
        service=service,
        model=model,
        endpoint_sha256=endpoint_sha,
        listed=listed,
        missing_session_header_status=missing_code,
        stream=stream_res,
        tool=tool_res,
        continuation=cont_res,
        image=img_res,
        judge_probe=judge_res,
    )
    dest = Path(__file__).resolve().parent / "checks" / "service.json"
    write(dest, encoded(out), replace=True)
    print(json.dumps(out, indent=2))
    assert (
        listed
        and missing_code == 400
        and stream_res["ok"]
        and tool_res["ok"]
        and cont_res["ok"]
        and img_res["ok"]
        and judge_res["ok"]
    ), "service probe failed"


if __name__ == "__main__":
    main()
