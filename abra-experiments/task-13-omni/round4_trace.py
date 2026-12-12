"""Count trajectory properties on the analysis host. Return no text or tool arguments."""

import inspect
import json
import os
import shlex
import sys
import traceback
from collections import Counter
from pathlib import Path

import accept
from live import D, encoded, freeze, ledger, need, private, read, sha
from backends import analysis_host, collect
from backends.collect import join_sessions

OUT = private / "round4/trace"


def scan(job):
    import hashlib
    import json
    import re
    from datetime import datetime
    from pathlib import Path

    root = Path(job["path"])
    if root.resolve() != root:
        raise ValueError("path")
    counts = dict(
        pi_input=0,
        pi_cache_read=0,
        pi_cache_write=0,
        pi_output=0,
        pi_missing_usage=0,
        pi_zero_usage=0,
        journal_bytes=0,
        assistant_turns=0,
        thinking_present=0,
        thinking_redacted=0,
        interrupted_turns=0,
        thinking_chars=0,
        assistant_chars=0,
        tool_calls=0,
        duplicate_calls=0,
        consecutive_max=0,
        credential_pattern_messages=0,
        post_limit_requests=0,
        post_limit_actions=0,
        post_limit_responses=0,
        post_limit_request_tokens=0,
    )
    secret = re.compile(
        r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|\b(?:sk-[A-Za-z0-9_-]{32,}|ghp_[A-Za-z0-9]{36}|AKIA[A-Z0-9]{16})\b"
    )
    seen = set()
    previous = None
    streak = 0
    cutoff = job.get("cutoff_ms")
    post_request = False
    missing_tokens = False

    def consume(row):
        nonlocal previous, streak, post_request, missing_tokens
        if row.get("type") == "compaction":
            u = row.get("usage") or {}
            for k in ("input", "output", "cacheRead", "cacheWrite"):
                if type(u.get(k)) is not int:
                    raise ValueError("compaction usage")
                field = "compact_" + k
                counts[field] = counts.get(field, 0) + u[k]
            counts["compact_count"] = counts.get("compact_count", 0) + 1
        m = row.get("message") or {}
        role = m.get("role")
        kind = row.get("customType")
        after = False
        if cutoff is not None and row.get("timestamp"):
            after = (
                datetime.fromisoformat(
                    row["timestamp"].replace("Z", "+00:00")
                ).timestamp()
                * 1000
                > cutoff
            )
        if kind == "abra.request":
            post_request = after
            counts["post_limit_requests"] += int(after)
        if kind == "abra.response" and post_request:
            post_request = False
            counts["post_limit_responses"] += 1
            n = (row.get("data") or {}).get("total_tokens")
            if type(n) is int:
                counts["post_limit_request_tokens"] += n
            else:
                missing_tokens = True
        if role not in ("assistant", "toolResult"):
            return
        content = m.get("content") or []
        if secret.search(json.dumps(content, ensure_ascii=False)):
            counts["credential_pattern_messages"] += 1
            if job.get("structure"):
                text = json.dumps(content, ensure_ascii=False)
                pairs = re.findall(
                    r"-----BEGIN ((?:RSA |OPENSSH |EC )?PRIVATE KEY)-----(.{1,10000}?)-----END \1-----",
                    text,
                )
                counts.setdefault("structure", []).append(
                    dict(
                        assistant=role == "assistant",
                        markers=len(secret.findall(text)),
                        pem_lengths=[len(body) for _, body in pairs],
                        ellipses=sum("..." in body for _, body in pairs),
                        test_context=bool(re.search(r"(?i)test|fixture|mock", text)),
                        key_types=sorted(
                            "pem"
                            if x.startswith("-----")
                            else "aws"
                            if x.startswith("AKIA")
                            else "github"
                            if x.startswith("ghp_")
                            else "api"
                            for x in secret.findall(text)
                        ),
                    )
                )
        if role != "assistant":
            return
        counts["assistant_turns"] += 1
        u = m.get("usage") or {}
        fields = {
            "input": "pi_input",
            "output": "pi_output",
            "cacheRead": "pi_cache_read",
            "cacheWrite": "pi_cache_write",
        }
        if all(type(u.get(k)) is int and u[k] >= 0 for k in fields):
            for k, key in fields.items():
                counts[key] += u[k]
            counts["pi_zero_usage"] += int(not any(u[k] for k in fields))
        else:
            counts["pi_missing_usage"] += 1
        counts["interrupted_turns"] += int(
            m.get("stopReason")
            in ("length", "error", "aborted", "cancelled", "max_tokens")
        )
        if isinstance(content, str):
            content = [dict(type="text", text=content)]
        thoughts = [b for b in content if b.get("type") == "thinking"]
        counts["thinking_present"] += int(
            any((b.get("thinking") or "").strip() for b in thoughts)
        )
        counts["thinking_redacted"] += int(any(b.get("redacted") for b in content))
        for b in content:
            if b.get("type") in ("text", "thinking"):
                n = len(b.get(b["type"]) or "")
                counts["assistant_chars"] += n
                if b["type"] == "thinking":
                    counts["thinking_chars"] += n
            elif b.get("type") == "toolCall":
                args = json.dumps(
                    [b.get("name"), b.get("arguments")],
                    sort_keys=True,
                    ensure_ascii=False,
                )
                counts["assistant_chars"] += len(args)
                key = hashlib.sha256(args.encode()).digest()
                counts["tool_calls"] += 1
                counts["post_limit_actions"] += int(after)
                counts["duplicate_calls"] += int(key in seen)
                streak = streak + 1 if key == previous else 1
                previous = key
                counts["consecutive_max"] = max(counts["consecutive_max"], streak)
                seen.add(key)

    paths = sorted(
        p
        for p in (root / "state").glob("*.jsonl")
        if p.name not in ("events.jsonl", "runner.jsonl")
    )
    if not paths or any(p.resolve() != p for p in paths):
        raise ValueError("logs")
    if len(paths) == 1:
        p = paths[0]
        digest = hashlib.sha256()
        with p.open("rb") as stream:
            for line in stream:
                digest.update(line)
                counts["journal_bytes"] += len(line)
                if line.strip():
                    consume(json.loads(line))
        actual = {p.name: digest.hexdigest()}
    else:
        logs = []
        for p in paths:
            raw = p.read_bytes()
            counts["journal_bytes"] += len(raw)
            logs.append(
                (
                    p,
                    hashlib.sha256(raw).hexdigest(),
                    [json.loads(line) for line in raw.splitlines() if line.strip()],
                )
            )
        actual = {}
        for p, digest, rows, _ in join_sessions(logs):
            actual[p.name] = digest
            for row in rows:
                consume(row)
    if actual != job["sources"] or not counts["assistant_turns"]:
        raise ValueError("digest")
    if cutoff is None:
        for k in counts:
            if k.startswith("post_limit_"):
                counts[k] = None
    elif (
        missing_tokens
        or counts["post_limit_requests"] != counts["post_limit_responses"]
    ):
        counts["post_limit_request_tokens"] = None
    return counts


def jobs():
    digest, rows = accept.expansion()
    for root in sorted(set(accept.selections(digest, rows).values())):
        if not (root / "runtime.json").exists():
            continue
        base = Path(analysis_host.sessions(read(root / "config.json")))
        for g in read(root / "manifest.json")["cases"]:
            s = ledger.Sample(g["dataset"], g["case"], 1)
            path = accept.answer_path(root, s)
            if not path.exists():
                continue
            a = read(path)
            proof = a["artifacts"]
            ref = proof["source"]
            identity = a["identity"]
            need(
                a["sample"] == vars(s)
                and ref["verified"]
                and identity == proof["identity"]
            )
            expected = base / identity["session"]
            if identity.get("layout") == "attempt":
                expected = expected / ".attempts" / identity["execution"]
            need(expected.is_relative_to(base) and str(expected) == ref["path"])
            out = OUT / (sha(path.read_bytes()) + ".json")
            if (
                out.exists()
                and (OUT.parent / "usage" / out.name).exists()
                and (
                    not ref.get("compactions")
                    or (OUT.parent / "compaction-usage" / out.name).exists()
                )
            ):
                continue
            previous = g["inputs"].get("previous_timeout_sec")
            start = proof["observation"].get("initialization_finished_ms")
            cutoff = start + previous * 1000 if previous and start else None
            yield (
                out,
                dict(path=str(expected), sources=ref["sources"], cutoff_ms=cutoff),
            )


def python_state(source):
    import hashlib, json, symtable
    from pathlib import Path

    prior = set()
    pending = {}
    evidence = []
    for name, h in source["sources"].items():
        path = Path(source["path"]) / "state" / name
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != h:
            raise ValueError("digest")
        for line in raw.splitlines():
            if not line.strip():
                continue
            m = json.loads(line).get("message") or {}
            if m.get("role") == "assistant":
                for block in m.get("content") or []:
                    if block.get("type") != "toolCall":
                        continue
                    if block["name"] != "stateful_python_code_exec":
                        raise ValueError("tool")
                    args = block["arguments"]
                    code = (json.loads(args) if isinstance(args, str) else args)["code"]
                    try:
                        table = symtable.symtable(code, "<audit>", "exec")
                        defined = {
                            s.get_name()
                            for s in table.get_symbols()
                            if s.is_assigned() or s.is_imported()
                        }
                        read = {
                            s.get_name()
                            for s in table.get_symbols()
                            if s.is_referenced()
                        } - defined
                        pending[block["id"]] = (defined, read, True)
                    except SyntaxError:
                        pending[block["id"]] = (set(), set(), False)
            elif m.get("role") == "toolResult":
                defined, read, parsed = pending.pop(m["toolCallId"])
                text = json.dumps(m.get("content"))
                error = (
                    bool(m.get("isError"))
                    or "Traceback (most recent call last)" in text
                )
                evidence.append(
                    dict(parsed=parsed, error=error, prior_names=len(read & prior))
                )
                if not error:
                    prior.update(defined)
    return dict(calls=evidence, unpaired=len(pending))


def check_python():
    digest, manifest = accept.expansion()
    allocated = accept.selections(digest, manifest)
    rows = []
    total = 0
    for row in manifest:
        if row["item"] != "science_python" or row["reuse"]:
            continue
        s = ledger.Sample(row["dataset"], row["id"], 1)
        root = allocated.get((s.dataset, s.case))
        if not root or not accept.answer_path(root, s).exists():
            continue
        proof = read(accept.answer_path(root, s))["artifacts"]
        total += 1
        n = proof["tool_stats"].get("calls")
        if n == 0:
            continue
        source = proof["source"]
        need(source["verified"] and len(source["sources"]) == 1)
        script = (
            inspect.getsource(python_state)
            + "\nimport json,sys\nprint(json.dumps(python_state(json.load(sys.stdin))))"
        )
        evidence = json.loads(
            analysis_host.ssh("python3 -c " + shlex.quote(script), encoded(source))
        )
        need(n is None or len(evidence["calls"]) == n)
        rows.append(
            dict(
                sample_sha256=sha(encoded(vars(s))),
                archive_sha256=proof["archive_sha256"],
                **evidence,
            )
        )
    out = dict(manifest_sha256=digest, answered=total, rows=rows)
    h = sha(encoded(out))
    freeze(D / "checks/round4" / ("python-state-" + h + ".json"), out)
    print(h, total, [dict(calls=r["calls"], unpaired=r["unpaired"]) for r in rows])


def credential_structure(snapshot):
    import round4_analysis as a

    code = (
        "import json,hashlib,sys\nfrom pathlib import Path\n"
        + "\n".join(
            inspect.getsource(fn)
            for fn in (collect.require, collect.sha, collect.join_sessions, scan)
        )
        + "\nprint(json.dumps(scan(json.load(sys.stdin))['structure']))"
    )
    for r in a.snapshot_rows(snapshot):
        if not r["flags"].get("credential_pattern"):
            continue
        s = ledger.Sample(**r["sample"])
        proof = read(accept.answer_path(D / r["batch"], s))["artifacts"]
        findings = json.loads(
            analysis_host.ssh(
                "python3 -c " + shlex.quote(code),
                encoded(dict(proof["source"], structure=True)),
            )
        )
        freeze(
            a.BASE / "credential-review" / (r["key"] + "-signals.json"),
            dict(archive_sha256=proof["archive_sha256"], findings=findings),
        )
        print(r["item"], findings)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--credentials":
        return credential_structure(Path(sys.argv[2]))
    if sys.argv[1:] == ["--python"]:
        return check_python()
    need(len(sys.argv) == 1)
    script = (
        "import json,sys\nfrom pathlib import Path\n"
        + "\n".join(
            inspect.getsource(fn)
            for fn in (collect.require, collect.sha, collect.join_sessions, scan)
        )
        + """
for job in json.load(sys.stdin):
    try:
        print(json.dumps(scan(job)))
    except Exception as exc:
        print(json.dumps(dict(error=type(exc).__name__)))
"""
    )
    pending = list(jobs())
    status = Counter()
    for i in range(0, len(pending), 32):
        chunk = pending[i : i + 32]
        raw = analysis_host.ssh(
            "python3 -c " + shlex.quote(script),
            encoded([x for _, x in chunk]),
            timeout=300,
        )
        for (path, _), line in zip(chunk, raw.splitlines(), strict=True):
            data = json.loads(line)
            if "error" in data:
                status[data["error"]] += 1
                continue
            need(all(v is None or type(v) is int for v in data.values()))
            compact = {k: data.pop(k) for k in list(data) if k.startswith("compact_")}
            if compact:
                freeze(OUT.parent / "compaction-usage" / path.name, compact)
            usage = {k: data.pop(k) for k in list(data) if k.startswith("pi_")}
            if path.exists():
                need(read(path) == data)
            else:
                freeze(path, data)
            freeze(OUT.parent / "usage" / path.name, usage)
            status["verified"] += 1
        print(dict(status), flush=True)
    if len(status) > int("verified" in status):
        raise ValueError("unresolved trace")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-8:]
            ],
        )
        sys.exit(1)
