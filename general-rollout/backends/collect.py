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
        elif row.get("customType") in ("abra.request", "abra.response", "abra.http"):
            wire.append((row["customType"], row["data"]))
    return wire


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
    for path in (attempt / "state").glob("*.jsonl"):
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
        if name != rp.name:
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
            assistants=[
                {k: m.get(k) for k in ("model", "thinkingLevel", "stopReason", "usage")}
                for m in assistants
            ],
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
        )
        events = [
            x["event"]
            for p in (session / ".puck/journal").glob("*.jsonl")
            for x in lines(p)
            if x["event"].get("runId") == tid
        ]
        if c["spec"]["mode"] == "solve":
            result["trajectory"] = dict(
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
        answers = [e["data"] for e in events if e["type"] == "answer"]
        result["ready_conflict"] = bool(
            answers
            and answers[-1].get("status") == "ready"
            and answers[-1].get("text", "").strip() != result["answer"].strip()
        )
        result["ready_matches"] = bool(
            answers
            and answers[-1].get("status") == "ready"
            and answers[-1].get("text", "").strip() == result["answer"].strip()
        )
        result["stops"] = [
            e["data"].get("stopReason") for e in events if e["type"] == "run.completed"
        ]
        result["tool_events"] = sum(e["type"].startswith("tool.") for e in events)
    except Exception as exc:
        result["trace_error"] = type(exc).__name__
    return result


if __name__ == "__main__":
    import gzip

    batch = json.load(sys.stdin)
    with gzip.GzipFile(fileobj=sys.stdout.buffer, mode="wb", compresslevel=3) as stream:
        for c in batch:
            result = collect(c)
            stream.write(json.dumps(result).encode() + b"\n")
