"""Read only new complete journal records. Never return messages or HTTP bodies."""

import json, re, sys
from pathlib import Path


def scan(root, sid, state, pattern):
    if not re.fullmatch(r"ses_[A-Za-z0-9_-]+", sid):
        raise ValueError("session")
    folder = root / sid
    if folder.resolve() != root.resolve() / sid:
        raise ValueError("session path")
    state.pop("guest_status", None)
    receipts = [
        *folder.glob("work/outputs/sandbox_receipt.json"),
        *folder.glob(".attempts/exe_*/work/outputs/sandbox_receipt.json"),
    ]
    if receipts:
        path = max(receipts, key=lambda p: p.stat().st_mtime_ns)
        if path.resolve().is_relative_to(folder.resolve()):
            try:
                status = json.loads(path.read_bytes()).get("status")
                if status in (
                    "preparing",
                    "running",
                    "finished",
                    "failed",
                    "cancelled",
                ):
                    state["guest_status"] = status
            except (OSError, ValueError):
                pass
    offsets = state.setdefault("offsets", {})
    for f in [
        *folder.glob("state/*.jsonl"),
        *folder.glob(".attempts/exe_*/state/*.jsonl"),
    ]:
        if f.name in ("runner.jsonl", "events.jsonl"):
            continue
        key = str(f.relative_to(folder))
        offset = offsets.get(key, 0)
        if (
            not f.resolve().is_relative_to(folder.resolve())
            or f.stat().st_size < offset
        ):
            raise ValueError("journal changed")
        with f.open("rb") as stream:
            stream.seek(offset)
            while (line := stream.readline()).endswith(b"\n"):
                x = json.loads(line)
                kind = x.get("customType")
                data = x.get("data") or {}
                msg = x.get("message") or {}
                if kind == "abra.request":
                    state["requests"] = state.get("requests", 0) + 1
                    state["pending"] = True
                elif kind == "abra.response":
                    state["tokens"] = state.get("tokens", 0) + int(
                        data.get("total_tokens", 0)
                    )
                    state["pending"] = False
                elif kind == "abra.http":
                    status = int(data["status"])
                    if status >= 400:
                        state["pending"] = False
                        state["http_errors"] = state.get("http_errors", 0) + 1
                        if status == 429:
                            state["limited"] = state.get("limited", 0) + 1
                if msg.get("role") == "assistant":
                    state["pending"] = False
                    if re.search(pattern, str(msg.get("errorMessage", "")), re.I):
                        state["quota"] = True
                offsets[key] = stream.tell()
    return state


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    result = {}
    for sid, state in payload["sessions"].items():
        try:
            result[sid] = scan(Path(payload["root"]), sid, state, payload["pattern"])
        except Exception as error:
            result[sid] = {"unavailable": type(error).__name__}
    print(json.dumps(result))
