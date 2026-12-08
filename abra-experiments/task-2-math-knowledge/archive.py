"""Read only matching eval-pre owner/session/task records on the archive host."""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

OWNER = "bcc019e4-1701-49ef-a291-87a51b5ea189"
LOCAL = {"bash", "read", "write", "edit", "ls", "find", "grep"}
NETWORK = re.compile(r"https?://|\b(?:curl|wget|urllib\d*|requests|httpx|aiohttp|socket|http\.client|urlopen|urlretrieve|fetch|ssh|scp|sftp|ftp|ping|nslookup|dig|ncat|netcat)\b|\bgit\s+(?:clone|fetch|pull|ls-remote)\b|\b(?:pip\d*|npm)\s+install\b", re.I)


def network_features(name, args):
    if name not in LOCAL:
        return {"tool/" + name}
    if name != "bash":
        return set()
    command = args.get("command", "") if isinstance(args, dict) else str(args)
    return {"bash/" + m.group().lower() for m in NETWORK.finditer(command)}


def logs(paths):
    for path in paths:
        with path.open() as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def mounts():
    roots, env = [], None
    for line in (Path.home() / "MOUNTS.txt").read_text().splitlines():
        key, _, val = line.strip().partition(":")
        if key == "Environment":
            env = val.strip()
        if key == "Sessions" and env == "eval-pre":
            p = Path(val.strip())
            if p.name == "sessions" and p.parent.name == OWNER:
                roots.append(p)
    if len(set(roots)) != 1:
        raise ValueError("Expected one authorized owner mount")
    return roots[0]


def extract(root, case):
    sid, tid = case.get("sessionId"), case.get("taskId")
    row = {k: case.get(k) for k in ["id", "sessionId", "taskId", "state", "sample"]}
    row.update(answer=None, ready_seq=None, turns=0, thinking_blocks=0, tool_counts={},
               external_features=[], model_ids=[], providers=[], thinking_levels=[], stop_reasons=[], query_sha256=[])
    if not sid or not tid:
        return row
    if not re.fullmatch(r"ses_[\w-]+", sid) or not re.fullmatch(r"run_[\w-]+", tid):
        raise ValueError("Invalid archive identifier")
    session = root / sid
    for entry in logs((session / ".puck/journal").glob("*.jsonl")):
        e = entry["event"]
        d = e.get("data") or {}
        if e.get("runId") == tid and e["type"] == "answer" and d.get("status") == "ready":
            if row["ready_seq"] is None or int(entry["localSeq"]) > row["ready_seq"]:
                row.update(ready_seq=int(entry["localSeq"]), answer=d["text"])
    tools, seen, features, users = Counter(), set(), set(), set()
    models, providers, levels, turns = set(), set(), set(), []
    for path in sorted((session / "state").glob("*.jsonl")) + sorted(session.glob(".attempts/*/state/*.jsonl")):
        active = False
        for e in logs([path]):
            if e.get("customType") == "runner_request_start":
                active = e.get("data", {}).get("id") == tid
            m = e.get("message", {})
            if not active:
                continue
            parts = m.get("content") or []
            if m.get("role") == "user":
                parts = [dict(type="text", text=parts)] if isinstance(parts, str) else parts
                for b in parts:
                    if b.get("type") == "text":
                        query = b["text"].rsplit("\n\nIf the user task produces deliverable files,", 1)[0]
                        users.add(hashlib.sha256(query.encode()).hexdigest())
            if m.get("role") != "assistant" or e["id"] in seen:
                continue
            seen.add(e["id"])
            turns.append((e["timestamp"], m.get("stopReason")))
            if m.get("model"):
                models.add(m["model"])
            if m.get("provider"):
                providers.add(m["provider"])
            if m.get("thinkingLevel"):
                levels.add(m["thinkingLevel"])
            for b in parts:
                if b.get("type") == "thinking" and b.get("thinking"):
                    row["thinking_blocks"] += 1
                if b.get("type") == "toolCall":
                    name = b["name"]
                    tools[name] += 1
                    features.update(network_features(name, b.get("arguments", {})))
    row.update(turns=len(turns), model_ids=sorted(models), providers=sorted(providers), thinking_levels=sorted(levels),
               stop_reasons=[t[1] for t in sorted(turns)], tool_counts=dict(tools),
               external_features=sorted(features), query_sha256=sorted(users))
    return row


if __name__ == "__main__":
    root = mounts()
    print(json.dumps([extract(root, c) for c in json.load(sys.stdin)], ensure_ascii=False))
