"""Reconstruct archived Pi message payloads in memory. No network model calls."""

import json, subprocess
from release import H, D, q


def transcript():
    import sys, json
    from pathlib import Path

    p = Path(json.load(sys.stdin)["attempt"])
    journals = []
    for path in (p / "state").glob("*.jsonl"):
        with path.open() as f:
            head = json.loads(next(f, "{}"))
            if head.get("type") != "session" or head.get("parentSession"):
                continue
            messages = []
            for line in f:
                row = json.loads(line)
                if row.get("type") == "compaction":
                    raise ValueError("review compacted history")
                m = row.get("message") or {}
                if m.get("role") in ("user", "assistant", "toolResult"):
                    messages.append(m)
            journals.append(messages)
    (messages,) = journals
    print(json.dumps(messages, ensure_ascii=False))


def replay(attempt):
    messages = q.remote(transcript, dict(attempt=attempt))
    first = next(m for m in messages if m["role"] == "assistant")
    model = dict(
        q.read(D / "receipt.json")["model"],
        api=first["api"],
        provider=first["provider"],
    )
    assert first["model"] == model["id"]
    p = subprocess.run(
        ["node", H / "replay.mjs"],
        input=json.dumps(
            dict(model=model, messages=messages), ensure_ascii=False
        ).encode(),
        capture_output=True,
        timeout=300,
    )
    if p.returncode:
        raise RuntimeError("offline Pi serialization failed")
    return json.loads(p.stdout)
