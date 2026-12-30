import json, uuid, re, time
from itertools import count
from core.files import encoded, write, sha
from core.quota import QuotaPaused, exhausted
from configs.service import DIGEST_HEADER, gateway_headers


from benchmarks import adapter
from core.ledger import locked
from core.errors import InconclusiveVerifier
import http.client

SESSION = uuid.uuid4().hex


def verdict(benchmark, content):
    return adapter(benchmark)[0].verdict(content)


def configured(payload):
    return dict(
        payload, temperature=0, reasoning_effort="minimal", max_completion_tokens=32768
    )


def judge_payload(b, ref, answer, model):
    return configured(adapter(b)[0].judge_payload(ref, answer, model))


class JudgeExhausted(ValueError):
    """All attempts have recorded outcomes but no permitted verdict."""


def judge(folder, b, ref, answer, model, provider, paused, stop):
    with locked(folder):
        return _judge(folder, b, ref, answer, model, provider, paused, stop)


def stream_result(response, started, timing):
    """Read OpenAI SSE events. Never mix reasoning deltas into the verdict."""
    import json
    import time
    from backends.abra import require

    last = time.monotonic()
    timing.update(headers_s=round(last - started, 3), max_gap_s=0, events=0)
    model = finish = usage = None
    calls = {}
    text = []
    data = []
    done = False
    for line in response:
        now = time.monotonic()
        timing.setdefault("first_body_s", round(now - started, 3))
        timing["max_gap_s"] = round(max(timing["max_gap_s"], now - last), 3)
        last = now
        line = line.rstrip(b"\r\n")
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
        if event.get("error"):
            from core.quota import exhausted

            if exhausted(json.dumps(event["error"])):
                raise ArithmeticError("quota")
            raise ValueError("provider stream error")
        timing["events"] += 1
        timing.setdefault("first_event_s", round(now - started, 3))
        if event.get("model"):
            require(model in (None, event["model"]))
            model = event["model"]
        usage = event.get("usage") or usage
        for choice in event.get("choices", []):
            require(choice.get("index", 0) == 0)
            delta = choice.get("delta") or {}
            if delta.get("reasoning_content") or delta.get("reasoning"):
                timing.setdefault("first_reasoning_s", round(now - started, 3))
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(
                    part["index"], dict(function=dict(name="", arguments=""))
                )
                for key in ("id", "type"):
                    if part.get(key):
                        call[key] = part[key]
                for key in ("name", "arguments"):
                    call["function"][key] += part.get("function", {}).get(key) or ""
            if delta.get("content"):
                require(isinstance(delta["content"], str))
                timing.setdefault("first_content_s", round(now - started, 3))
                text.append(delta["content"])
            if choice.get("finish_reason"):
                require(finish is None)
                finish = choice["finish_reason"]
    require(done and model and finish in ("stop", "max_tokens", "length", "tool_calls"))
    return {
        "model": model,
        "finish": finish,
        "content": "".join(text).strip(),
        "usage": usage,
        **({"tool_calls": [calls[i] for i in sorted(calls)]} if calls else {}),
    }


class TransportExhausted(RuntimeError):
    pass


def stream_body(body):
    return encoded(
        dict(json.loads(body), stream=True, stream_options={"include_usage": True})
    )


def http_event(folder, i, meta, response=None):
    if response is not None:
        value = (getattr(response, "headers", None) or {}).get("X-Request-ID")
        meta = dict(
            meta,
            status=getattr(response, "status", getattr(response, "code", None)),
            headers_ms=time.time_ns() // 1000000,
            request_id=value
            if value and re.fullmatch(r"[a-zA-Z0-9_.:/+=-]{1,256}", value)
            else None,
        )
    write(
        folder / (str(i) + "." + meta["event"] + ".http"),
        encoded(meta),
        replace=response is not None,
    )
    return meta


def _judge(folder, b, ref, answer, model, provider, paused, stop):
    import urllib.request, urllib.error, time

    folder.mkdir(parents=True, exist_ok=True)
    mod = adapter(b)[0]
    payload = judge_payload(b, ref, answer, model)
    completed = {}
    body = encoded(payload)
    stage = replies = failures = attempts = calls = 0
    for i in count():
        attempts += 1
        key = folder / f"{i}.request"
        result = folder / f"{i}.json"
        recorded = key.exists()
        if recorded:
            if key.read_bytes() != sha(body).encode():
                raise ValueError("judge identity or acceptance unresolved")
            if not result.exists():
                # Holding the exclusive sample lock proves the preceding writer is gone.
                write(result, encoded(dict(transport="interrupted")))
        else:
            if b == "dr_tulu2" and not mod.enabled(ref.get("split")):
                raise ValueError("inactive DR subset")
            if result.exists():
                raise ValueError("judge result without request")
            if paused():
                raise QuotaPaused("quota paused")
            write(folder / f"{i}.{SESSION}.started", encoded(dict(session=SESSION)))
            write(key, sha(body).encode())
            headers = gateway_headers(provider)
            if headers:
                # A transport retry resumes the same judgment, including after restart.
                affinity = folder / "gateway.session"
                if not affinity.exists():
                    write(affinity, headers[DIGEST_HEADER].encode())
                headers[DIGEST_HEADER] = str(uuid.UUID(affinity.read_text()))
            streaming = bool(headers or (failures and provider.get("stream_recovery")))
            wire = body
            if headers:
                wire = stream_body(body)
            elif streaming:
                wire = encoded(dict(json.loads(body), stream=True))
            timing = dict(
                stream=streaming, logical_sha256=sha(body), wire_sha256=sha(wire)
            )
            if headers:
                timing["digest_session_id"] = headers[DIGEST_HEADER]
            write(folder / f"{i}.{SESSION}.wire", encoded(timing))
            request = urllib.request.Request(
                provider["baseUrl"].rstrip("/") + "/chat/completions",
                wire,
                {
                    "Authorization": "Bearer " + provider["apiKey"],
                    "Content-Type": "application/json",
                    **headers,
                },
            )
            meta = http_event(
                folder,
                i,
                dict(
                    call=calls + 1,
                    attempt=attempts,
                    stage=stage + 1,
                    started_ms=time.time_ns() // 1000000,
                    event=uuid.uuid4().hex,
                    status=None,
                    request_id=None,
                    **provider.get("audit", {}),
                ),
            )
            started = time.monotonic()
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    request, timeout=960
                ) as f:
                    timing["http"] = http_event(folder, i, meta, f)
                    timing["headers_s"] = time.monotonic() - started
                    if streaming:
                        outcome = stream_result(f, started, timing)
                    else:
                        data = json.load(f)
                        if data.get("error") and exhausted(json.dumps(data["error"])):
                            raise ArithmeticError("quota")
                        choice = data["choices"][0]
                        outcome = dict(
                            model=data.get("model"),
                            finish=choice["finish_reason"],
                            content=(choice["message"].get("content") or "").strip(),
                            usage=data.get("usage"),
                        )
                        if choice["message"].get("tool_calls"):
                            outcome["tool_calls"] = choice["message"]["tool_calls"]
            except ArithmeticError:
                stop()
                key.rename(folder / f"{i}.quota-{uuid.uuid4().hex}")
                raise QuotaPaused("quota paused") from None
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                outcome = dict(transport="invalid_response")
            except TimeoutError:
                outcome = dict(transport="read_timeout")
            except urllib.error.HTTPError as exc:
                timing["http"] = http_event(folder, i, meta, exc)
                if exhausted(exc.read().decode(errors="replace")):
                    stop()
                    key.rename(folder / f"{i}.quota-{uuid.uuid4().hex}")
                    raise QuotaPaused("quota paused") from None
                if exc.code == 401 and provider.get("auth_failure"):
                    provider["auth_failure"](str(key))
                outcome = dict(http=exc.code)
            except (OSError, http.client.HTTPException) as exc:
                outcome = dict(transport=type(exc).__name__)
            timing["elapsed_s"] = time.monotonic() - started
            outcome["timing"] = timing
            write(result, encoded(outcome))
        outcome = json.loads(result.read_bytes())
        if outcome.get("transport") or outcome.get("http") in (
            401,
            408,
            425,
            429,
            500,
            502,
            503,
            504,
        ):
            failures += 1
            if failures >= 3:
                raise TransportExhausted("judge transport budget exhausted")
            if not recorded:
                raise RuntimeError("retryable judge transport failure")
            continue
        if "http" in outcome:
            raise ValueError("judge service")
        finishes = (
            ("stop", "max_tokens", "length", "tool_calls")
            if payload.get("tools")
            else ("stop", "max_tokens", "length")
        )
        if outcome["model"] != model or outcome["finish"] not in finishes:
            if outcome["model"] != model and provider.get("identity_error"):
                provider["identity_error"]()
            raise ValueError("judge route or stop")
        calls += 1
        attempts = 0
        replies += 1
        try:
            if payload.get("tools"):
                result, pending = mod.tool_verdict(ref, outcome, completed)
                if completed:
                    write(
                        folder / f"{i}.rubrics",
                        encoded({str(k): v["label"] for k, v in completed.items()}),
                    )
                if not pending:
                    return result
                payload = configured(
                    mod.judge_payload(ref, answer, model, pending=pending)
                )
                body = encoded(payload)
                if replies >= 3:
                    break
                continue
            if hasattr(mod, "next_judgment"):
                result, following = mod.next_judgment(
                    ref, outcome["content"], model, stage
                )
                if following is None:
                    return result
                stage += 1
                replies = 0
                payload = configured(following)
                body = encoded(payload)
                continue
            with_reference = getattr(mod, "verdict_with_reference", None)
            if with_reference is not None:
                return with_reference(ref, outcome["content"])
            return verdict(b, outcome["content"])
        except InconclusiveVerifier:
            raise
        except (ValueError, KeyError, TypeError, AttributeError):
            if replies == 3:
                break
    raise JudgeExhausted("judge attempts exhausted")
