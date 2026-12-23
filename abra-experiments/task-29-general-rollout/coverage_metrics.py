"""Reduce source-side behavior to counts and positions without retaining any text."""

import json, re
from collections import defaultdict, Counter


def measure(tok, row):
    import reader
    from behavior import callspec, visible

    records, _ = reader.source_rows(row["source"])
    messages, tools, trace = reader.project(records)
    reader.check(reader.fingerprint([messages, tools]) == row["projection_sha256"])
    turns = [m for m in messages if m["role"] == "assistant"]
    reader.check(len(turns) == row["k3"]["assistant_turns"])
    thoughts = [len(tok.model.encode_ordinary(m["reasoning_content"])) for m in turns]
    flags = {}
    actions = {}
    turn = 0
    last_write = last_error = last_edit = 0
    cut = False
    for rec in records:
        if rec.get("type") == "compaction":
            cut = True
        msg = rec.get("message") or {}
        if msg.get("role") == "assistant":
            turn += 1
            if cut:
                flags.setdefault("continued", turn)
                cut = False
            ops = []
            for call in turns[turn - 1].get("tool_calls", []):
                f = call["function"]
                tags = set(callspec(f["name"], f["arguments"]))
                ops.append((call["id"], tags))
            changed = any(tags & {"edit", "rewrite"} for _, tags in ops)
            for cid, tags in ops:
                actions[cid] = (turn, changed, tags)
        if msg.get("role") != "toolResult":
            continue
        t, changed, tags = actions.pop(msg["toolCallId"])
        if tags & {"edit", "rewrite"} and not msg.get("isError"):
            last_write = t
            flags.setdefault("modified", t)
            if last_error and last_error < t:
                last_edit = t
        if not changed and "test" in tags and 0 < last_write < t:
            flags.setdefault("retest", t)
            if last_error and last_error < last_edit < t:
                flags.setdefault("corrected_retest", t)
            if re.search(
                r"(?i)\b(?:[1-9]\d* failed|failures?\s*[:=]\s*[1-9]\d*)\b", visible(msg)
            ):
                last_error = t
    reader.check(turn == len(turns) and not actions)
    if cut:
        flags["terminal_cut"] = turn
    if trace["calls"]:
        flags["tool_use"] = trace["calls"]
    last = turns[-1]
    if (
        last["content"].strip()
        and not last.get("tool_calls")
        and row["termination"] in ("stop", "end_turn")
    ):
        if thoughts[-1] >= 8192:
            flags["long_final"] = thoughts[-1]
        if thoughts[-1] > 65536:
            flags["deep_final"] = thoughts[-1]
    return dict(flags=flags, thought=sum(thoughts), sample=row["sample_sha256"])


def summarize(d, rows):
    import base64, gzip, io, shlex, zipfile
    from pathlib import Path

    buf = io.BytesIO(base64.b64decode(d.bundle()))
    src = d.HERE.with_name("task-21-genv1-regression") / "behavior.py"
    with zipfile.ZipFile(buf, "a") as z:
        z.write(src, "behavior.py")
        z.write(__file__, "coverage_metrics.py")
    code = (
        d.old.REMOTE.split("    project =")[0]
        + """
    import coverage_metrics
    tok = reader.tokenizer(pathlib.Path(folder))
    for line in gzip.GzipFile(fileobj=sys.stdin.buffer,mode="rb"):
        print(json.dumps(coverage_metrics.measure(tok,json.loads(line))))
"""
    )
    fields = ("sample_sha256", "source", "projection_sha256", "k3", "termination")
    data = "\n".join(d.compact({k: r[k] for k in fields}) for r in rows).encode()
    raw = d.analysis_host.ssh(
        "umask 077; python3 -B -c " + shlex.quote(code),
        base64.b64encode(buf.getvalue()) + b"\n" + gzip.compress(data, compresslevel=2),
    )
    stats, examples = defaultdict(Counter), {}
    for r, v in zip(rows, map(json.loads, raw.splitlines()), strict=True):
        d.need(v["sample"] == r["sample_sha256"])
        c = stats[r["item"]]
        c["thought"] += v["thought"]
        c["tracks"] += 1
        for key, pos in v["flags"].items():
            c[key] += 1
            c[key + "_tokens"] += r["k3"]["supervision_tokens"]
            examples.setdefault(
                r["item"] + "/" + key,
                dict(
                    case_sha256=r["case_sha256"],
                    sample=r["sample"],
                    identity=r["identity"],
                    marker=pos,
                ),
            )
    return dict(
        sources=stats,
        examples=examples,
        reader=d.sha(Path(__file__).read_bytes()),
        classifier=d.sha(src.read_bytes()),
    )
