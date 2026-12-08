"""Read one rollout's Puck answers on the analysis host. JSON list in, JSON list out."""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path


def session_roots(mounts):
    roots = []
    env = ""
    for line in mounts.read_text().splitlines():
        label, _, value = line.strip().partition(":")
        if label == "Environment":
            env = value.strip()
        elif label == "Sessions" and env == "eval-pre" and Path(value.strip()).is_absolute():
            roots.append(Path(value.strip()))
    return list(dict.fromkeys(roots))


def records(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def probe_tokens(value):
    return re.findall(r"(?<![0-9a-zA-Z])(?:[1-9][0-9]{19}|[0-9a-f]{64})(?![0-9a-zA-Z])", value)


def read_case(roots, case):
    sid, task = case.get("sessionId"), case.get("taskId")
    row = {k: case.get(k) for k in ("id", "sample", "state", "sessionId", "taskId")}
    row.update(answer=None, answer_status=None, model_ids=[], providers=[], thinking_blocks=0, tool_calls=None)
    if not sid or not task:
        return row
    if not re.fullmatch(r"ses_[\w-]+", sid) or not re.fullmatch(r"run_[\w-]+", task):
        raise ValueError("Unexpected Puck ID for " + str(case.get("id")))
    matches = [root / sid for root in roots if (root / sid).is_dir()]
    if len(matches) != 1:
        row["archive_status"] = "missing" if not matches else "ambiguous"
        return row

    session = matches[0]
    row["session_path"] = str(session)
    row["archive_status"] = "no_task_events"
    latest = -1
    for path in (session / ".puck/journal").glob("*.jsonl"):
        for entry in records(path):
            event = entry["event"]
            if event.get("runId") != task:
                continue
            row["archive_status"] = "read"
            data = event.get("data") or {}
            if event["type"] == "answer" and int(entry["localSeq"]) > latest:
                latest = int(entry["localSeq"])
                row["answer_event_seq"] = latest
                row["answer_status"] = data.get("status")
                row["answer"] = data.get("text") if data.get("status") == "ready" else None
            if event["type"] == "run.completed":
                row["tool_calls"] = ((data.get("stats") or {}).get("tools") or {}).get("calls")
    stats = case.get("stats") or {}
    row["model_calls"] = (stats.get("model") or {}).get("calls")
    row["model_errors"] = (stats.get("model") or {}).get("errors")
    row["tool_errors"] = (stats.get("tools") or {}).get("errors")
    row["tool_calls"] = (stats.get("tools") or {}).get("calls", row["tool_calls"])

    models, providers, tools = set(), set(), Counter()
    user_hashes, query_hashes, suffix_hashes = set(), set(), set()
    levels = set()
    row["assistant_turns"] = 0
    probe = case["id"] == "deepseek-tool-roundtrip"
    workspace_check = case["id"] == "harness-workspace-tools"
    if workspace_check:
        row["tool_results"] = []
    if probe:
        row["pi_traces"] = []
    logs = sorted((session / "state").glob("*.jsonl")) + sorted(session.glob(".attempts/*/state/*.jsonl"))
    seen = set()
    for path in logs:
        active = False
        events = []
        for entry in records(path):
            if entry.get("customType") == "runner_request_start":
                active = entry.get("data", {}).get("id") == task
            msg = entry.get("message") or {}
            role = msg.get("role")
            if active and role == "user":
                content = msg.get("content")
                parts = [content] if isinstance(content, str) else [b["text"] for b in content or [] if b.get("type") == "text"]
                if len(parts) == 1:
                    text = parts[0]
                    user_hashes.add(hashlib.sha256(text.encode()).hexdigest())
                    prefix, marker, remainder = text.rpartition("\n\nIf the user task produces deliverable files,")
                    if marker:
                        query_hashes.add(hashlib.sha256(prefix.encode()).hexdigest())
                        suffix_hashes.add(hashlib.sha256((marker + remainder).encode()).hexdigest())
            if not active or role not in {"assistant", "toolResult"}:
                continue
            content = msg.get("content") or []
            blocks = [b for b in content if isinstance(b, dict)]
            event = {"entry": entry.get("id"), "parent": entry.get("parentId"), "role": role}
            fresh = entry.get("id") not in seen
            seen.add(entry.get("id"))
            if role == "assistant":
                if msg.get("model"):
                    models.add(msg["model"])
                if msg.get("thinkingLevel"):
                    levels.add(msg["thinkingLevel"])
                if msg.get("provider"):
                    providers.add(msg["provider"])
                thinking = [b for b in blocks if b.get("type") == "thinking" and b.get("thinking")]
                calls = [b for b in blocks if b.get("type") == "toolCall"]
                if fresh:
                    row["assistant_turns"] += 1
                    row["thinking_blocks"] += len(thinking)
                    tools.update(b["name"] for b in calls)
                if probe:
                    event.update(model=msg.get("model"), stop=msg.get("stopReason"),
                                 response_id=msg.get("responseId"), thinking_level=msg.get("thinkingLevel"),
                                 thinking_blocks=len(thinking),
                                 reasoning_content_signature=any(b.get("thinkingSignature") == "reasoning_content" for b in thinking),
                                 calls=[{"id": b.get("id"), "name": b["name"],
                                         "tokens": probe_tokens(json.dumps(b.get("arguments")))} for b in calls])
            elif workspace_check and fresh:
                result_text = " ".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                row["tool_results"].append({"name": msg.get("toolName"), "id": msg.get("toolCallId"),
                                            "error": msg.get("isError"), "has_bravo": "bravo" in result_text,
                                            "digests": re.findall(r"\b[0-9a-f]{64}\b", result_text)})
            elif probe:
                event.update(call_id=msg.get("toolCallId"), name=msg.get("toolName"), error=msg.get("isError"))
            if probe:
                event["tokens"] = probe_tokens(" ".join(b.get("text", "") for b in blocks if b.get("type") == "text"))
                events.append(event)
        if events:
            row["pi_traces"].append({"log": str(path.relative_to(session)), "events": events})
    row.update(model_ids=sorted(models), providers=sorted(providers), tool_counts=dict(sorted(tools.items())),
               thinking_levels=sorted(levels), user_sha256=sorted(user_hashes), query_sha256=sorted(query_hashes),
               harness_suffix_sha256=sorted(suffix_hashes))
    return row


if __name__ == "__main__":
    available = session_roots(Path.home() / "MOUNTS.txt")
    if not available:
        sys.exit("分析机尚无 eval-pre Sessions 挂载。")
    print(json.dumps([read_case(available, c) for c in json.load(sys.stdin)], ensure_ascii=False))
