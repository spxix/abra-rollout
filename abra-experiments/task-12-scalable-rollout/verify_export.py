"""Reconstruct conversations offline, then independently inventory the source journals."""

import base64, collections, gzip, hashlib, json, os, re, shlex, sys, traceback
from pathlib import Path
from execute import D, G
from core import ledger, trajectories
from core.archive import material
from core.files import read, sha, encoded, freeze
from backends import analysis_host as host

REMOTE = """
import json,hashlib,sys
from pathlib import Path
def digest(p):
 with p.open('rb') as f:
  h=hashlib.sha256()
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
  return h.hexdigest()
def inspect(base,i):
 s=Path(base)/i['session']
 a=s if i['layout']=='session' else s/'.attempts'/i['execution']
 sessions={}
 for p in (a/'state').glob('*.jsonl'):
  if p.name in ('events.jsonl','runner.jsonl'):continue
  with p.open('rb') as f:first=next((x for x in f if x.strip()),None)
  if first and json.loads(first).get('type')=='session':sessions[p.name]=digest(p)
 return [sessions,{p.name:digest(p) for p in (s/'.puck/journal').glob('*.jsonl')}]
base,items=json.load(sys.stdin)
print(json.dumps([inspect(base,i) for i in items]))
"""


def check(ok, field):
    if not ok:
        raise ValueError(field)


def conversation(row, counts):
    t = row["trajectory"]
    check(sha(trajectories.line(t)) == row["trajectory_sha256"], "trajectory")
    trajectories.validate(t)
    primary = next(s for s in t["sessions"] if not s["parent"])
    check(
        row["messages"] == primary["messages"]
        and row["contexts"] == primary["contexts"],
        "primary",
    )
    for s in t["sessions"]:
        calls = {}
        for ctx in s["contexts"]:
            raw = {k: ctx[k] for k in ("instructions", "messages", "tools") if k in ctx}
            check(
                sha(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode())
                == ctx["hash"],
                "context",
            )
        for m in s["messages"]:
            counts[m["role"]] += 1
            if m["role"] == "assistant":
                counts["thinking_" + m["thinking_status"]] += 1
                for b in m["content"]:
                    if b["type"] == "toolCall":
                        check("arguments" in b, "arguments")
                        calls[b["id"]] = b["name"]
            if m["role"] == "toolResult":
                check(
                    calls.pop(m["toolCallId"]) == m["toolName"] and "content" in m,
                    "return",
                )
        check(sorted(calls) == s.get("unexecuted_at_stop", []), "calls")
    user = next(m for m in row["messages"] if m["role"] == "user")["content"]
    if isinstance(user, str):
        user = [dict(type="text", text=user)]
    text = "".join(b["text"] for b in user if b["type"] == "text")
    images = [
        (b["mimeType"], sha(base64.b64decode(b["data"], validate=True)))
        for b in user
        if b["type"] == "image"
    ]
    counts["images"] += len(images)
    return sha(text.encode()), images


def verify(root, filename, remote):
    c = read(root / "config.json")
    rows = ledger.manifest(root, G)
    base = material(root, next(iter(rows))).parents[1]
    check(re.fullmatch("[0-9a-f]{64}[.]jsonl[.]gz", filename), "filename")
    path = base / "exports" / filename
    check(path.resolve() == path and not path.stat().st_mode & 0o077, "permissions")
    with path.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == filename[:64], "export")
    expected = {
        s
        for s in rows
        if (root / s.path / "score.json").exists()
        and not read(root / s.path / "score.json")["result"].get("audit")
    }
    seen = set()
    sources = []
    counts = collections.Counter()
    with gzip.open(path, "rb") as f:
        for line in f:
            row = json.loads(line)
            s = ledger.Sample(**row["sample"])
            check(s in expected - seen, "sample")
            seen.add(s)
            prompt, images = conversation(row, counts)
            spec = read(material(root, s) / "inputs/task_spec.json")
            check(prompt == spec["prompt_sha256"], "prompt")
            check(
                images
                == [(x["mime_type"], x["sha256"]) for x in spec.get("images", [])],
                "images",
            )
            check(row == trajectories.scored(root, s), "score_chain")
            t = row["trajectory"]
            sources.append(
                (
                    row["identity"],
                    [{x["id"]: x["sha256"] for x in t["sessions"]}, t["events"]],
                )
            )
    check(seen == expected, "coverage")
    if remote:
        host.configure(c)
        for n in range(0, len(sources), 24):
            chunk = sources[n : n + 24]
            actual = json.loads(
                host.ssh(
                    "python3 -c " + shlex.quote(REMOTE),
                    encoded([host.sessions(c), [i for i, _ in chunk]]),
                )
            )
            check(actual == [v for _, v in chunk], "source")
    result = dict(
        file=filename,
        planned=len(rows),
        verified=len(seen),
        remote=remote,
        counts=dict(counts),
        journals_sha256=sha(encoded(sources)),
    )
    freeze(
        root
        / "checks"
        / (filename[:64] + ("-source" if remote else "-offline") + ".json"),
        result,
    )
    print(json.dumps(result))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        verify(Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3:] == ["--source"])
    except Exception as e:
        print(
            type(e).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(e.__traceback__)[-5:]
            ],
        )
        sys.exit(1)
