"""Incremental, redacted per-session metrics on the analysis host."""

import json, sys, time, re
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor


def scan(pair):
    sid, prior = pair
    try:
        assert re.fullmatch(r"ses_[a-zA-Z0-9_-]+", sid)
        session = root / sid
        assert session.resolve() == root.resolve() / sid
        v = prior.copy()
        offsets = dict(v.get("offsets", {}))
        paths = [
            *session.glob("state/*.jsonl"),
            *session.glob(".attempts/exe_*/state/*.jsonl"),
        ]
        points = []
        for f in sorted(paths, key=lambda f: f.stat().st_mtime):
            if f.name in ("runner.jsonl", "events.jsonl"):
                continue
            assert f.resolve().is_relative_to(session.resolve())
            key = str(f.relative_to(session))
            pos = offsets.get(key, 0)
            assert pos <= f.stat().st_size
            with f.open("rb") as stream:
                stream.seek(pos)
                while (line := stream.readline()).endswith(b"\n"):
                    x = json.loads(line)
                    offsets[key] = stream.tell()
                    t = x.get("timestamp")
                    if not t:
                        continue
                    ts = datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
                    k = x.get("customType")
                    d = x.get("data") or {}
                    m = x.get("message") or {}
                    if k == "abra.request":
                        v.setdefault("first", ts)
                        v.update(pending=ts, header=None, last=ts)
                    elif k == "abra.http" and v.get("pending"):
                        v.update(header=ts, last=ts)
                        points.append(
                            [ts, "h", round(ts - v["pending"], 3), d.get("status")]
                        )
                    elif k == "abra.response":
                        if (
                            d.get("finish_reason")
                            or d.get("completion_tokens") is not None
                        ):
                            points.append(
                                [
                                    ts,
                                    "r",
                                    d.get("completion_tokens"),
                                    round(ts - (v.get("pending") or ts), 3),
                                ]
                            )
                        v.update(pending=None, last=ts)
                    if m.get("role") == "toolResult":
                        v["last"] = ts
                        points.append([ts, "t", 1, None])
                    if m.get("role") == "assistant":
                        v["stop"] = m.get("stopReason")
                        v["last"] = ts
                        if v["stop"] in ("stop", "length", "end_turn", "max_tokens"):
                            v["final"] = True
        v.pop("error", None)
        v.update(offsets=offsets, points=points, sampled=time.time())
        return sid, v
    except Exception as exc:
        return sid, dict(prior, error=type(exc).__name__, points=[])


if __name__ == "__main__":
    req = json.load(sys.stdin)
    root = Path(req["root"])
    with ThreadPoolExecutor(8) as workers:
        print(json.dumps(dict(workers.map(scan, req["sessions"].items()))))
