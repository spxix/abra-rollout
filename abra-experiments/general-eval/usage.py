"""Incrementally reduce owned Pi journals on the archive host. No response text leaves it."""

import time
from collections import Counter
from suite import probe, read, save, now, ops


def reduce_journals():
    import json, sys, re, datetime
    from pathlib import Path

    root = Path(
        "/mnt/agenticfs/eval-pre/0a4caf7c-87e8-4e3c-9846-20f6be66c2c8/bcc019e4-1701-49ef-a291-87a51b5ea189/sessions"
    )
    batch = json.load(sys.stdin)
    out = {}
    for sid, old in batch.items():
        try:
            assert re.fullmatch(r"ses_[A-Za-z0-9_-]+", sid)
            session = root / sid
            assert session.resolve() == root.resolve() / sid
            files = dict(old.get("files", {}))
            events = []
            for f in [
                *session.glob("state/*.jsonl"),
                *session.glob(".attempts/exe_*/state/*.jsonl"),
            ]:
                if not f.resolve().is_relative_to(session):
                    continue
                key = str(f.relative_to(session))
                offset, retry = files.get(key, [0, False])
                with f.open("rb") as stream:
                    if f.stat().st_size < offset:
                        raise ValueError("Journal truncated")
                    stream.seek(offset)
                    while True:
                        line = stream.readline()
                        if not line.endswith(b"\n"):
                            break
                        x = json.loads(line)
                        offset = stream.tell()
                        kind = x.get("customType")
                        msg = x.get("message") or {}
                        data = x.get("data") or {}
                        metric = {}
                        if kind == "abra.http":
                            metric["http"] = 1
                            if data["status"] == 429:
                                metric["http_429"] = 1
                        elif kind == "abra.request":
                            metric["requests"] = 1
                            if retry:
                                metric["observed_retries"] = 1
                            retry = False
                        elif kind == "abra.response":
                            if "total_tokens" in data:
                                metric.update(
                                    tokens=int(data["total_tokens"]), responses=1
                                )
                                if data.get("provider") not in batch[sid].get(
                                    "only", [data.get("provider")]
                                ) or data.get("service_tier") != batch[sid].get(
                                    "tier", data.get("service_tier")
                                ):
                                    metric["route_mismatch"] = 1
                        elif (
                            msg.get("role") == "assistant"
                            and msg.get("stopReason") == "error"
                        ):
                            retry = True
                            metric["errors"] = 1
                            error = str(msg.get("errorMessage", "")).lower()
                            if re.search(r"\b429\b", error):
                                metric["error_429"] = 1
                            if re.search(
                                r"\b(insufficient_quota|quota_exceeded|quota (?:is )?exhausted)\b",
                                error,
                            ):
                                metric["quota"] = 1
                        if metric:
                            at = datetime.datetime.fromisoformat(
                                x["timestamp"].replace("Z", "+00:00")
                            ).timestamp()
                            events.append([at, metric])
                    files[key] = [offset, retry]
            out[sid] = dict(files=files, events=events)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            AssertionError,
        ) as exc:
            out[sid] = dict(unavailable=type(exc).__name__)
    print(json.dumps(out))


def observe(folder, rows, route):
    path = folder / "usage-state.json"
    state = (
        read(path)
        if path.exists()
        else dict(sessions={}, recent=[], total={}, alerts={})
    )
    sessions = state["sessions"]
    todo = {
        sid: dict(files=sessions.get(sid, {}).get("files", {}), **route)
        for sid in rows
        if not sessions.get(sid, {}).get("done")
    }
    total = Counter(state["total"])
    ids = list(todo)
    for start in range(0, len(ids), 64):
        chunk = {k: todo[k] for k in ids[start : start + 64]}
        for sid, result in probe.remote(reduce_journals, chunk).items():
            if "unavailable" in result:
                sessions.setdefault(sid, {})["unavailable"] = result["unavailable"]
                continue
            files = result["files"]
            sessions[sid] = dict(files=files, done=bool(files and rows[sid]))
            for at, metric in result["events"]:
                total.update(metric)
                state["recent"].append([at, metric])
                for flag in ("quota", "route_mismatch"):
                    if metric.get(flag):
                        state["alerts"].setdefault(flag, sid)
    end = time.time()
    state["recent"] = [e for e in state["recent"] if e[0] > end - 60]
    state["total"] = dict(total)
    window = Counter()
    for _, metric in state["recent"]:
        window.update(metric)
    missing = sum(not sessions.get(sid, {}).get("files") for sid in rows)
    report = dict(
        at_utc=now(),
        sessions=len(rows),
        missing_journals=missing,
        unavailable={
            sid: v["unavailable"] for sid, v in sessions.items() if "unavailable" in v
        },
        observed_tpm=window["tokens"] if total["responses"] else None,
        last_60s=dict(window),
        total=dict(total),
        alerts=state["alerts"],
    )
    save(path, state)
    save(folder / "usage.json", report)
    ops.event("provider_usage", **report)
    return state["alerts"]
