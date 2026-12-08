"""Reduce original owner journals in place. Only numeric telemetry leaves the host."""

import sys, json, concurrent.futures as cf
from release import H, q

F = H / "office"


def metrics():
    import sys, json, collections, re
    from pathlib import Path

    cfg = json.load(sys.stdin)
    root = (
        Path("/mnt/agenticfs/eval-pre")
        / cfg["tenant_id"]
        / cfg["owner_user_id"]
        / "sessions"
    )
    sid = cfg["sid"]
    assert re.fullmatch(r"ses_[A-Za-z0-9_-]+", sid)
    session = root / sid
    assert session.resolve().parent == root.resolve()
    paths = list(session.glob(".attempts/*/state/*.jsonl")) or list(
        session.glob("state/*.jsonl")
    )
    results = []
    for path in paths:
        with path.open() as stream:
            head = json.loads(next(stream, "{}"))
            if head.get("type") != "session" or head.get("parentSession"):
                continue
            usage = []
            images = []
            joined = 0
            times = []
            errors = 0
            reads = 0
            thoughts = 0
            calls = {}
            latencies = []
            stops = collections.Counter()
            for line in stream:
                try:
                    m = json.loads(line).get("message") or {}
                except ValueError:
                    if cfg["final"]:
                        raise
                    continue
                if m.get("role") not in ("assistant", "toolResult"):
                    continue
                ts = m.get("timestamp")
                if isinstance(ts, int):
                    times.append(ts)
                parts = m.get("content") or []
                if m["role"] == "assistant":
                    usage.append(m.get("usage") or {})
                    joined += len(images)
                    stops[str(m.get("stopReason"))] += 1
                    for x in parts:
                        if x.get("type") == "thinking" and x.get("thinking"):
                            thoughts += 1
                        if x.get("type") == "toolCall" and x.get("name") == "bash":
                            cmd = (x.get("arguments") or {}).get("command", "")
                            if "corpus" in cmd or "pdf-page" in cmd:
                                calls[x["id"]] = ts
                else:
                    errors += int(bool(m.get("isError")))
                    if m.get("toolCallId") in calls and not m.get("isError"):
                        start = calls[m["toolCallId"]]
                        if (
                            isinstance(ts, int)
                            and isinstance(start, int)
                            and ts >= start
                        ):
                            latencies.append(ts - start)
                    if m.get("toolName") == "read":
                        reads += 1
                    for x in parts:
                        if x.get("type") == "image":
                            images.append(len(x.get("data", "")))
            keys = (
                "input",
                "output",
                "cacheRead",
                "cacheWrite",
                "reasoning",
                "totalTokens",
                "imageTokens",
            )
            sums = {
                k: sum(x[k] for x in usage)
                if usage and all(isinstance(x.get(k), int) for x in usage)
                else None
                for k in keys
            }
            results.append(
                dict(
                    turns=len(usage),
                    thought_blocks=thoughts,
                    images=len(images),
                    read_calls=reads,
                    base64_bytes=sum(images),
                    cumulative_image_occurrences=joined,
                    tool_errors=errors,
                    stop_counts=dict(stops),
                    usage=sums,
                    first_ms=min(times, default=None),
                    last_ms=max(times, default=None),
                    corpus_turn_elapsed_ms=latencies,
                )
            )
    (result,) = results
    print(json.dumps(result))


def collect(folder, final):
    env = q.read(H.parents[1] / "abra-ops/state.json")["environment"]
    rid = q.read(folder / "receipt.json")["run_id"]
    s = q.abra_json("status", rid, "--json")
    rows = s.get("result") or s.get("progress", {}).get("cases", [])
    if final:
        assert s["status"] in ("COMPLETED", "FAILED", "TIMED_OUT") and all(
            x.get("sessionId") for x in rows
        )

    def one(row):
        if not row.get("sessionId"):
            return None
        path = folder / "usage" / (row["id"] + ".json")
        if path.exists():
            return q.read(path)
        info = q.remote(metrics, dict(**env, sid=row["sessionId"], final=final))
        info.update(
            id=row["id"], session_id=row["sessionId"], task_id=row.get("taskId")
        )
        if final:
            q.save(path, info, True)
        return info

    with cf.ThreadPoolExecutor(4) as pool:
        for x in pool.map(one, rows):
            if x:
                print(
                    x["id"],
                    x["turns"],
                    x["images"],
                    x["base64_bytes"],
                    x["usage"],
                    flush=True,
                )


if __name__ == "__main__":
    try:
        collect(F / "waves" / sys.argv[1], "--final" in sys.argv)
    except Exception as e:
        raise SystemExit(type(e).__name__) from None
