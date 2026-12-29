"""Read one stationary attempt on AgenticFS. Return compact evidence over SSH."""

import base64, hashlib, json, re, sys
from pathlib import Path


def require(ok):
    if not ok:
        raise ValueError("archive identity")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def join_sessions(logs):
    # Rotate by the Pi parent chain. Equal timestamps and duplicated prefixes
    # are common at file boundaries. Never select one of two answer branches.
    groups = {}
    for path, digest, rows in logs:
        if not rows or rows[0].get("type") != "session":
            continue
        groups.setdefault(rows[0].get("id") or path, []).append((path, digest, rows))
    aliases = {
        p.name: parts[0][0].name for parts in groups.values() for p, _, _ in parts
    }
    for parts in groups.values():
        path, digest, rows = parts[0]
        sources = {p.name: h for p, h, _ in parts}
        if len(parts) > 1:
            require(len(sources) == len(parts) and bool(rows[0].get("id")))
            entries = {}
            children = {}
            for _, _, fragment in parts:
                require(
                    fragment[0].get("parentSession") == rows[0].get("parentSession")
                )
                for entry in fragment[1:]:
                    key = entry.get("id")
                    parent = entry.get("parentId")
                    require(key and entries.setdefault(key, entry) == entry)
                    require(children.setdefault(parent, key) == key)
            rows = [rows[0]]
            key = None
            while key in children:
                key = children.pop(key)
                rows.append(entries[key])
            require(not children and len(rows) == len(entries) + 1)
            digest = sha(json.dumps(sources, sort_keys=True).encode())
        parent = rows[0].get("parentSession")
        if parent:
            rows = [
                dict(rows[0], parentSession=aliases.get(Path(parent).name, parent)),
                *rows[1:],
            ]
        yield path, digest, rows, sources


def visible(msg):
    content = msg.get("content", [])
    return (
        content
        if isinstance(content, str)
        else "".join(p.get("text", "") for p in content if p.get("type") == "text")
    )


def assistant_summary(m):
    row = {k: m.get(k) for k in ("model", "thinkingLevel", "stopReason", "usage")}
    if (
        m.get("stopReason") == "error"
        and m.get("content") == []
        and re.search(r"\b(408|502|504)\b", m.get("errorMessage") or "")
    ):
        row["empty_transport"] = True
    return row


def context_estimates(rows):
    """Pi estimate.js counts UTF-16 code units for each trailing message."""
    estimates = []
    tokens = None
    for row in rows:
        if row.get("type") == "compaction":
            tokens = None
        if row.get("customType") == "abra.request":
            estimates.append(tokens)
        msg = row.get("message") or {}
        if msg.get("role") == "assistant":
            usage = msg.get("usage") or {}
            tokens = usage.get("totalTokens") or None
            if msg.get("stopReason") in ("error", "aborted"):
                tokens = None
        elif tokens is not None and msg.get("role") in ("toolResult", "user"):
            content = msg.get("content", [])
            if isinstance(content, str):
                content = [dict(type="text", text=content)]
            chars = sum(len(b["text"].encode("utf-16-le", "surrogatepass")) // 2
                        if b["type"] == "text" else 4800 for b in content)
            tokens += (chars + 3) // 4
    return estimates


def wire_events(rows):
    # Pi retains the suffix starting at firstKeptEntryId and omits failed
    # assistant turns from the next provider request.
    positions = {}
    assistants = []
    for row in rows:
        if row.get("id"):
            positions[row["id"]] = len(assistants)
        msg = row.get("message") or {}
        if msg.get("role") == "assistant":
            assistants.append(msg.get("stopReason") not in ("error", "aborted"))
    wire = []
    seen = 0
    for row in rows:
        if (row.get("message") or {}).get("role") == "assistant":
            seen += 1
        if row.get("type") == "compaction":
            start = positions[row["firstKeptEntryId"]]
            wire.append(
                ("abra.compaction", [i for i in range(start, seen) if assistants[i]])
            )
        elif row.get("customType") == "abra.transport":
            fields = (
                "enabled",
                "maxRetries",
                "providerRetries",
                "timeoutMs",
                "httpIdleTimeoutMs",
            )
            wire.append(("abra.transport", {k: row["data"].get(k) for k in fields}))
        elif row.get("customType") in ("abra.request", "abra.response", "abra.http"):
            wire.append((row["customType"], row["data"]))
    return wire


def http_attempts(rows):
    """Keep only attempt metadata. Empty journals from old harnesses remain valid."""
    attempts = {}
    for row in rows:
        kind = row.get("customType")
        if kind not in ("abra.http.start", "abra.http.headers"):
            continue
        data = row["data"]
        key = data["call"], data["attempt"]
        require(all(type(i) is int and i > 0 for i in key))
        base = {k: data[k] for k in ("call", "attempt", "started_ms", "route")}
        require(
            type(base["started_ms"]) is int
            and base["route"] in ("local_proxy", "endpoint")
        )
        if "digest_session_sha256" in data:
            digest = data["digest_session_sha256"]
            require(re.fullmatch("[a-f0-9]{64}", digest))
            base["digest_session_sha256"] = digest
        if kind == "abra.http.start":
            require(key not in attempts)
            attempts[key] = dict(base, status=None, request_id=None)
        else:
            event = attempts[key]
            rid = data["request_id"]
            require(
                event["status"] is None and all(event[k] == v for k, v in base.items())
            )
            require(type(data["headers_ms"]) is int and type(data["status"]) is int)
            require(rid is None or re.fullmatch(r"[a-zA-Z0-9_.:/+=-]{1,256}", rid))
            event.update(
                headers_ms=data["headers_ms"], status=data["status"], request_id=rid
            )
    return list(attempts.values())


def waits(rows, end):
    """Milliseconds from request to first header, or observed lower bound at interruption."""
    from datetime import datetime

    result = []
    start = None
    for row in rows:
        tag = row.get("customType")
        if (
            tag not in ("abra.request", "abra.http")
            and (row.get("message") or {}).get("role") != "assistant"
        ):
            continue
        t = round(
            datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
            * 1000
        )
        if start is not None:
            result.append(
                [start, max(0, min(t, end) - start), tag != "abra.http" or t > end]
            )
        start = t if tag == "abra.request" else None
    if start is not None:
        result.append([start, max(0, end - start), True])
    return result


def validate(trace):
    sessions = trace["sessions"]
    ids = {s["id"] for s in sessions}
    roots = [s["id"] for s in sessions if not s["parent"]]
    if len(ids) != len(sessions) or len(roots) != 1 or not trace["events"]:
        raise ValueError("trajectory identity")
    parents = {s["id"]: s["parent"] for s in sessions}
    for s in sessions:
        current = s["id"]
        seen = set()
        while current != roots[0]:
            if current in seen or current not in parents:
                raise ValueError("broken parent link")
            seen.add(current)
            current = parents[current]
        if not s["contexts"] or not s["messages"] or len(s["sha256"]) != 64:
            raise ValueError("missing session context")
        contexts = {x["hash"] for x in s["contexts"]}
        if not s["requests"] or any(
            r["context"] not in contexts for r in s["requests"]
        ):
            raise ValueError("missing request context")
        calls = {}
        used = set()
        for m in s["messages"]:
            if m["role"] == "assistant":
                for block in m["content"]:
                    if block["type"] == "toolCall":
                        key = block["id"]
                        if key in used:
                            raise ValueError("duplicate tool call")
                        used.add(key)
                        calls[key] = block["name"]
            elif m["role"] == "toolResult":
                if calls.pop(m["toolCallId"], None) != m["toolName"]:
                    raise ValueError("unmatched tool result")
        if calls:
            # Pi may append an aborted tool result and an empty error turn
            # after the harness stops a multi-call turn. Only a trailing suffix
            # of that turn can lack results. Earlier holes remain fatal.
            messages = s["messages"]
            end = len(messages) - 1
            last = messages[end]
            if (
                last["role"] == "assistant"
                and not last.get("content")
                and last.get("stopReason") in ("error", "aborted", "cancelled")
            ):
                end -= 1
            while end >= 0 and messages[end]["role"] == "toolResult":
                end -= 1
            if (
                not trace.get("interrupted")
                or end < 0
                or messages[end]["role"] != "assistant"
            ):
                raise ValueError("missing tool result")
            terminal = [
                x["id"]
                for x in messages[end]["content"]
                if isinstance(x, dict) and x.get("type") == "toolCall"
            ]
            if terminal[-len(calls) :] != list(calls):
                raise ValueError("missing tool result")
            s["unexecuted_at_stop"] = sorted(calls)


def summarize(trace, attempt, receipt):
    trace["interrupted"] = any(
        receipt.get(k) for k in ("budget_exhausted", "step_limit_reached")
    ) or receipt.get("stop_reason") in ("length", "max_tokens", "aborted", "cancelled")
    (primary,) = [s for s in trace["sessions"] if not s["parent"]]
    ref = dict(
        path=str(attempt),
        session=trace["session"],
        task=trace["task"],
        execution=trace["execution"],
        sources={
            name: value
            for s in trace["sessions"]
            for name, value in s.get("fragments", {s["id"]: s["sha256"]}).items()
        },
        events=trace["events"],
    )
    try:
        validate(trace)
        for session in trace["sessions"]:
            for ctx in session["contexts"]:
                raw = {
                    k: ctx[k] for k in ("instructions", "messages", "tools") if k in ctx
                }
                require(
                    sha(
                        json.dumps(
                            raw, ensure_ascii=False, separators=(",", ":")
                        ).encode()
                    )
                    == ctx["hash"]
                )
        ref["verified"] = True
    except (ValueError, KeyError, TypeError):
        ref["verified"] = False

    def digest(x):
        return sha(
            json.dumps(
                x, sort_keys=True, ensure_ascii=False, separators=(",", ":")
            ).encode()
        )

    ref["contexts"] = [
        dict(
            at=x["at"],
            sha256=digest(x["messages"]),
            tools=sorted(t.get("function", t)["name"] for t in x.get("tools", [])),
        )
        for x in primary["contexts"]
    ]
    actions = [
        dict(name=c["name"], arguments=c["arguments"])
        for m in primary["messages"]
        if m["role"] == "assistant"
        for c in m.get("content", [])
        if c.get("type") == "toolCall"
    ]
    ref["actions_sha256"] = digest(actions)
    ref["compactions"] = len(primary["compactions"])
    return ref


def collect(c):
    signals = {}
    try:
        return collect_attempt(c, signals) | signals
    except Exception as exc:
        return dict(collection_error=type(exc).__name__, **signals)


def collect_attempt(c, signals):
    sid, tid = c["sessionId"], c["taskId"]
    require(
        re.fullmatch("ses_[A-Za-z0-9_-]+", sid)
        and re.fullmatch("run_[A-Za-z0-9_-]+", tid)
    )
    session = Path(c["root"]).resolve() / sid
    require(session.resolve() == session)
    attempt = session
    eid = c.get("executionId")
    layout = "session"
    if (session / ".attempts").exists():
        layout = "attempt"
        if not eid:
            (attempt,) = (session / ".attempts").glob("exe_*")
            eid = attempt.name
        require(re.fullmatch("exe_[A-Za-z0-9_-]+", eid))
        attempt = session / ".attempts" / eid
    require(attempt.resolve() == attempt)

    def read(path):
        require(
            path.resolve() == path and path.is_relative_to(session) and path.is_file()
        )
        return path.read_bytes()

    def lines(path):
        return [json.loads(x) for x in read(path).splitlines() if x.strip()]

    # Even a failed attempt without a receipt can carry a provider quota error.
    logs = []
    trace_error = None
    for path in sorted((attempt / "state").glob("*.jsonl")):
        if path.name in ("runner.jsonl", "events.jsonl"):
            continue
        try:
            raw = read(path)
            rows = []
            for line in raw.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                rows.append(row)
                m = row.get("message") or {}
                if (
                    c.get("quota_pattern")
                    and row.get("customType") in ("abra.http.headers", "abra.http")
                    and (row.get("data") or {}).get("status") == 402
                ):
                    signals["payment_required"] = True
                if (
                    c.get("quota_pattern")
                    and m.get("role") == "assistant"
                    and re.search(
                        c["quota_pattern"], str(m.get("errorMessage", "")), re.I
                    )
                ):
                    signals["quota_exhausted"] = True
            logs.append((path, sha(raw), rows))
        except Exception as exc:
            trace_error = type(exc).__name__

    output = attempt / "work/outputs"
    rp = output / "sandbox_receipt.json"
    r = json.loads(read(rp))
    require(
        r["status"] == "finished"
        and r["instance_id"] == c["spec"]["instance_id"]
        and r["prompt_sha256"] == c["spec"]["prompt_sha256"]
    )
    names = set(r.get("verifier_files", {}))
    if r.get("required_artifact") and r.get("export_ok"):
        names.add(r["required_artifact"])
    names.update(r.get("exports", {}))
    files = {}
    owners = {}
    for name in sorted(names | {rp.name}):
        require(
            re.fullmatch("[A-Za-z0-9_][-A-Za-z0-9_.]*", name)
            and (output / name).resolve().parent == output
        )
        st = (output / name).stat()
        owners[name] = [st.st_uid, st.st_gid]
        if name != rp.name and not c.get("skip_files"):
            files[name] = base64.b64encode(read(output / name)).decode()
    result = dict(execution=eid, layout=layout, receipt=r, files=files, owners=owners)
    if trace_error:
        return dict(result, trace_error=trace_error)
    try:
        result["inputs"] = (
            {n: sha(read(attempt / "inputs" / n)) for n in c["files"]}
            if (attempt / "inputs").exists()
            else None
        )
        journals = []
        sessions = []
        for path, digest, rows, sources in join_sessions(logs):
            if rows and rows[0].get("type") == "session":
                header = rows[0]
                parent = header.get("parentSession")
                messages = []
                for row in rows:
                    m = row.get("message", {})
                    if m.get("role") not in ("user", "assistant", "toolResult"):
                        continue
                    keep = {
                        k: m[k]
                        for k in (
                            "role",
                            "content",
                            "toolCallId",
                            "toolName",
                            "isError",
                            "usage",
                            "stopReason",
                            "timestamp",
                            "model",
                            "thinkingLevel",
                        )
                        if k in m
                    }
                    if m["role"] == "assistant":
                        blocks = m.get("content") or []
                        keep["thinking_status"] = (
                            "redacted"
                            if any(b.get("redacted") for b in blocks)
                            else "truncated"
                            if m.get("stopReason") == "length"
                            else "present"
                            if any(b.get("type") == "thinking" for b in blocks)
                            else "unavailable"
                        )
                    messages.append(
                        dict(
                            keep,
                            at=row["timestamp"],
                            entry_id=row.get("id"),
                            parent_id=row.get("parentId"),
                        )
                    )
                sessions.append(
                    dict(
                        id=path.name,
                        parent=Path(parent).name if parent else None,
                        session_id=header.get("id"),
                        **(dict(fragments=sources) if len(sources) > 1 else {}),
                        sha256=digest,
                        messages=messages,
                        **(
                            dict(
                                projection=[
                                    x
                                    for x in rows
                                    if x["type"] == "context_edit"
                                    or x.get("customType")
                                    in (
                                        "abra.projection",
                                        "abra.summary_request",
                                        "abra_compaction_trace",
                                        "abra.http.start",
                                        "abra.summary_http",
                                    )
                                ]
                            )
                            if not c.get("index_only")
                            and any(
                                x.get("customType") == "abra.projection" for x in rows
                            )
                            else {}
                        ),
                        compactions=[
                            {
                                k: row.get(k)
                                for k in (
                                    "id",
                                    "parentId",
                                    "timestamp",
                                    "firstKeptEntryId",
                                    "summary",
                                )
                            }
                            for row in rows
                            if row.get("type") == "compaction"
                        ],
                        requests=[
                            dict(
                                at=x["timestamp"],
                                context=x["data"].get("context"),
                                parent_id=x.get("parentId"),
                                output_limit=x["data"].get("output_limit"),
                                replay=x["data"].get("replay"),
                            )
                            for x in rows
                            if x.get("customType") == "abra.request"
                        ],
                        waits_ms=waits(rows, r["answer_finished_ms"]),
                        contexts=[
                            dict(at=x["timestamp"], **x["data"])
                            for x in rows
                            if x.get("customType") == "abra.context"
                        ],
                    )
                )
            if (
                rows
                and rows[0].get("type") == "session"
                and not rows[0].get("parentSession")
            ):
                journals.append(rows)
        require(len(journals) <= 1)
        rows = [row for journal in journals for row in journal]
        try:
            result["waits_ms"] = waits(rows, r["answer_finished_ms"])
        except (KeyError, TypeError, ValueError, OverflowError):
            result["waits_ms"] = None
        msgs = [x["message"] for x in rows if x.get("message")]
        users = [m for m in msgs if m.get("role") == "user"]
        assistants = [m for m in msgs if m.get("role") == "assistant"]
        result.update(
            journals=len(journals),
            users=[sha(visible(m).encode()) for m in users],
            images=[
                sha(base64.b64decode(p["data"], validate=True))
                for m in users
                for p in m.get("content", [])
                if isinstance(p, dict) and p.get("type") == "image"
            ],
            answer=visible(assistants[-1]) if assistants else "",
            assistants=[assistant_summary(m) for m in assistants],
            calls=[
                dict(id=part.get("id"), name=part.get("name"))
                for m in assistants
                for part in (m.get("content") or [])
                if isinstance(part, dict) and part.get("type") == "toolCall"
            ],
            tools=[
                dict(
                    id=m.get("toolCallId"),
                    name=m.get("toolName"),
                    error=m.get("isError"),
                )
                for m in msgs
                if m.get("role") == "toolResult"
            ],
            wire=wire_events(rows),
            context_estimates=context_estimates(rows),
            http_attempts=http_attempts(rows),
        )
        if c["spec"].get("instance_id", "").startswith("v4-"):
            # Bind each observed tool result to its requested parameters and original turn.
            received = {m["toolCallId"]: m for m in msgs if m["role"] == "toolResult"}
            audit = []
            for turn, m in enumerate(assistants):
                for part in m.get("content") or []:
                    if not isinstance(part, dict) or part.get("type") != "toolCall":
                        continue
                    reply = received.get(part["id"])
                    if reply is None:
                        continue
                    require(reply["toolName"] == part["name"])
                    audit.append(dict(
                        turn=turn, name=part["name"], args=part["arguments"],
                        error=bool(reply.get("isError")),
                        result=sha(visible(reply).strip().encode()),
                    ))
            result["tool_audit"] = audit
        last_answer = result["answer"]
        if c["spec"].get("followups"):
            dialogue = [
                m
                for m in msgs
                if m.get("role") in ("user", "assistant")
                and not (
                    m["role"] == "assistant"
                    and assistant_summary(m).get("empty_transport")
                )
            ]
            require([m["role"] for m in dialogue] == ["user", "assistant"] * len(users))
            result["answer"] = json.dumps(
                [visible(m) for m in dialogue[1::2]], ensure_ascii=False
            )
        events = [
            x["event"]
            for p in (session / ".puck/journal").glob("*.jsonl")
            for x in lines(p)
            if x["event"].get("runId") == tid
        ]
        if c["spec"]["mode"] == "solve":
            trace = dict(
                session=sid,
                task=tid,
                execution=eid,
                sessions=sessions,
                events={
                    p.name: sha(read(p))
                    for p in sorted((session / ".puck/journal").glob("*.jsonl"))
                },
                waits_ms=result["waits_ms"],
            )
            if c.get("index_only"):
                require(events)
                result["source"] = summarize(trace, attempt, r)
                result["answer_sha256"] = sha(result["answer"].encode())
            else:
                result["trajectory"] = trace
        answers = [e["data"] for e in events if e["type"] == "answer"]
        result["ready_conflict"] = bool(
            answers
            and answers[-1].get("status") == "ready"
            and answers[-1].get("text", "").strip() != last_answer.strip()
        )
        result["ready_matches"] = bool(
            answers
            and answers[-1].get("status") == "ready"
            and answers[-1].get("text", "").strip() == last_answer.strip()
        )
        result["stops"] = [
            e["data"].get("stopReason") for e in events if e["type"] == "run.completed"
        ]
        result["tool_events"] = sum(e["type"].startswith("tool.") for e in events)
    except Exception as exc:
        result["trace_error"] = type(exc).__name__
    if c.get("index_only") and not c.get("read_answer"):
        result.pop("answer", None)
    return result


if __name__ == "__main__":
    import gzip

    batch = json.load(sys.stdin)
    with gzip.GzipFile(fileobj=sys.stdout.buffer, mode="wb", compresslevel=3) as stream:
        for c in batch:
            result = collect(c)
            stream.write(json.dumps(result).encode() + b"\n")
