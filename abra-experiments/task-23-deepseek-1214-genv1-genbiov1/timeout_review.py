"""Read-only, per-attempt timing and repeated-action audit for Task-23."""

import csv
import gzip
import importlib.util
import inspect
import io
import json
import math
import os
import shlex
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from statistics import median

from backends import analysis_host
from backends.abra import require
from core import archive, campaign, ledger
from core.files import encoded, freeze, read, sha, write
from supplement import BASE, LOCAL, SUP, groups

OUT = SUP / "timing"
SKILL = (
    LOCAL.parents[2]
    / ".codex/plugins/cache/deoxys/domain-abra/1.0.13/skills/timeit-abra-trajectory/scripts/timeit_session.py"
)


def remote(job):
    """Run at the mounted source. Emit only timing, counts, flags and opaque call ordering."""
    import hashlib
    import json
    from datetime import datetime
    from pathlib import Path

    def ms(t):
        return round(
            datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() * 1000  # noqa: FURB162 (remote Python 3.10)
        )

    def check(b):
        if not b:
            raise ValueError("evidence")

    def digest(b):
        return hashlib.sha256(b).digest()

    def fingerprint(x):
        return digest(
            json.dumps(
                x, sort_keys=True, ensure_ascii=False, separators=(",", ":")
            ).encode()
        )

    def lines(folder, records):
        (item,) = records.items()
        name, expected = item
        p = Path(job["path"]) / folder / name
        check(
            p.parent == Path(job["path"]) / folder
            and p.resolve() == p
            and p.suffix == ".jsonl"
        )
        b = p.read_bytes()
        check(hashlib.sha256(b).hexdigest() == expected)
        return (json.loads(x) for x in b.splitlines() if x.strip())

    events = [
        e["event"]["type"]
        for e in lines(".puck/journal", job["events"])
        if e["event"].get("runId") == job["task"]
    ]
    check(
        events[0] == "run.started"
        and events[-1] in ("run.cancelled", "run.completed", "run.failed")
    )
    pending = None
    tools = []
    chosen = {}
    seen = {}
    pairs = set()
    queries = set()
    blocks = set()
    calls = []
    starts = []
    active = {}
    assistant = 0
    response = None
    for i, row in enumerate(lines("state", job["sources"])):
        if i == 0:
            check(row["type"] == "session" and not row.get("parentSession"))
        kind = row.get("customType")
        msg = row.get("message") or {}
        role = msg.get("role")
        if kind == "runner_request_start":
            starts.append(row["data"]["id"])
        if kind == "abra.request":
            check(pending is None)
            pending = "normal"
        if kind == "abra.http.start":
            check(not active)
            active = {
                "start": row["data"]["started_ms"],
                "compact": pending != "normal",
            }
        if kind == "abra.http.headers":
            check(active["start"] == row["data"]["started_ms"])
            active["head"] = row["data"]["headers_ms"]
        if kind == "abra.response":
            response = row["data"]
            check(bool(active) and not active["compact"])
        if row.get("type") == "compaction":
            check(active and active["compact"])
            active.update(end=ms(row["timestamp"]), out=None)
            calls.append(active)
            active = {}
        if role == "assistant":
            assistant += 1
            at = ms(row["timestamp"])
            content = msg.get("content") or []
            if active and active["compact"]:
                check(msg.get("stopReason") == "error" and not content)
                active.update(end=at, out=None, stop="error")
                calls.append(active)
                active = {}
            elif active:
                resp = response or {}
                tok = resp.get("completion_tokens")
                if tok is None:
                    tok = (msg.get("usage") or {}).get("output")
                active.update(
                    end=at,
                    out=tok or 0,
                    ip=resp.get("prompt_tokens"),
                    stop=msg["stopReason"],
                )
                # Fixed-size samples, independent of question or language. No text leaves the host.
                gen = "".join(
                    str(v.get("thinking") or v.get("text") or "")
                    for v in content
                    if v.get("type") in ("thinking", "text")
                )
                chunks = [
                    digest(gen[j : j + 96].encode())
                    for j in range(0, len(gen) - 95, 96)
                ]
                dup = 0
                for h in chunks:
                    dup += int(h in blocks)
                    blocks.add(h)
                active.update(chunks=len(chunks), dup=dup)
                calls.append(active)
                active = {}
            else:
                check(
                    msg.get("stopReason") in ("aborted", "error")
                    and not (msg.get("usage") or {}).get("output")
                )
            response = None
            pending = None
            for c in content:
                if c.get("type") != "toolCall":
                    continue
                name = c["name"]
                check(name in ("read", "write", "bash", "edit", "search"))
                args = c["arguments"]
                key = fingerprint([name, args])
                cid = c["id"]
                check(cid not in chosen)
                a = {
                    "start": at,
                    "name": name,
                    "turn": assistant,
                    "again": key in seen,
                    "near": key in seen and len(tools) - seen[key] <= 10,
                }
                if name == "search":
                    q = " ".join(str(args.get("query") or "").lower().split())
                    a["same_query"] = bool(q and q in queries)
                    if q:
                        queries.add(q)
                chosen[cid] = (len(tools), key)
                seen[key] = len(tools)
                tools.append(a)
        elif role == "toolResult":
            j, key = chosen.pop(msg["toolCallId"])
            tool = tools[j]
            check(tool["name"] == msg["toolName"])
            out = msg.get("content") or []
            pair = (key, fingerprint(out))
            tool.update(
                end=ms(row["timestamp"]),
                error=bool(msg.get("isError")),
                repeat_pair=bool(out and pair in pairs),
            )
            pairs.add(pair)
    if active:
        active.update(out=None, stop="open")
        calls.append(active)
    check(starts == [job["task"]])
    return {"http": calls, "tools": tools, "assistants": assistant}


def collect():
    cfg = read(BASE / "config.json")
    analysis_host.configure(cfg)
    root = Path(analysis_host.sessions(cfg))
    evidence = read(SUP / "settlement.json")
    proof = read(SUP / "replacements.json")
    require(evidence["verified"] and evidence["changes_sha256"] == sha(encoded(proof)))
    match = {r["case_sha256"]: r for r in proof if r["mode"] == "answer"}
    jobs = []
    meta = []
    for seal in groups():
        batch = seal.parent
        for s in ledger.manifest(batch, campaign.BASE, archived=True):
            case = sha(s.case.encode())
            r = match.pop(case)
            require(r["sample"] == s.index and r["dataset"] == s.dataset)
            for tag, b in [("first", BASE), ("selected", batch)]:
                entry = read(b / s.path / "answer.json")
                a = archive.packet(b, s, "answer") / r[tag]["run"] / "archive.json"
                require(
                    entry["identity"] == r[tag]
                    and sha(a.read_bytes())
                    == r[tag + "_archive"]
                    == entry["artifacts"]["archive_sha256"]
                )
                data = read(a)
                ref = data["source"]
                require(
                    ref["verified"]
                    and ref["execution"] is None
                    and Path(ref["path"]) == root / r[tag]["session"]
                    and ref["task"] == r[tag]["task"]
                )
                jobs.append({k: ref[k] for k in ("path", "sources", "events", "task")})
                receipt = data["receipt"]
                count = (
                    receipt["answer_finished_ms"]
                    - data["http_attempts"][0]["started_ms"]
                )
                m = r[tag + "_metrics"]
                require(count == round(m["seconds"] * 1000))
                meta.append(
                    {
                        "case": case,
                        "dataset": s.dataset,
                        "phase": tag,
                        "archive": r[tag + "_archive"],
                        "session": r[tag]["session"],
                        "run": r[tag]["run"],
                        "task": r[tag]["task"],
                        "start": data["http_attempts"][0]["started_ms"],
                        "end": receipt["answer_finished_ms"],
                        "output": m["output"],
                        "label": r["label"] if tag == "selected" else "timeout",
                        "complete": tag == "selected" and r["complete"],
                        "target": r["label"] == "timeout",
                        "oom": receipt.get("oom_observed"),
                        "oom_kill": receipt.get("oom_kill"),
                        "patch_bytes": receipt.get("patch_bytes"),
                        "compactions": ref["compactions"],
                        "turns": len(data["assistants"]),
                        "tools": len(data["calls"]),
                        "results": len(data["tools"]),
                        "errors": sum(bool(x["error"]) for x in data["tools"]),
                        "attempts": len(data["http_attempts"]),
                        "http_signature": sha(
                            encoded(
                                [
                                    (x["started_ms"], x.get("headers_ms"))
                                    for x in data["http_attempts"]
                                ]
                            )
                        ),
                    }
                )
    require(not match and len(jobs) == 118 and len({x["session"] for x in meta}) == 118)
    code = (
        inspect.getsource(remote)
        + """
import sys,json,gzip,traceback
out=[]
for job in json.load(sys.stdin):
    try:out.append(remote(job))
    except Exception as e:out.append({'error':type(e).__name__,'line':traceback.extract_tb(e.__traceback__)[-2].lineno})
sys.stdout.buffer.write(gzip.compress(json.dumps(out,separators=(',',':')).encode()))
"""
    )

    def run(chunk):
        return json.loads(
            gzip.decompress(
                analysis_host.ssh("python3 -c " + shlex.quote(code), encoded(chunk))
            )
        )

    with ThreadPoolExecutor(3) as pool:
        rows = [
            r
            for part in pool.map(run, [jobs[i : i + 6] for i in range(0, len(jobs), 6)])
            for r in part
        ]
    errors = Counter((x.get("error"), x.get("line")) for x in rows if "error" in x)
    if errors:
        raise ValueError(errors)
    for m, x in zip(meta, rows, strict=True):
        calls = x["http"]
        expected = (
            m["turns"],
            m["tools"],
            m["results"],
            m["errors"],
            m["attempts"],
            m["output"],
        )
        actual = (
            x["assistants"],
            len(x["tools"]),
            sum("end" in t for t in x["tools"]),
            sum(t.get("error", False) for t in x["tools"]),
            len(calls),
            sum(c["out"] or 0 for c in calls),
        )
        if actual != expected:
            raise ValueError("count mismatch", expected, actual)
        require(
            m["http_signature"]
            == sha(encoded([(v["start"], v.get("head")) for v in calls]))
        )
        m.update(requests=calls, actions=x["tools"])
    write(
        OUT / "attempts.json.gz",
        gzip.compress(json.dumps(meta, separators=(",", ":")).encode(), mtime=0),
    )
    print("bound", len(meta), "attempts")


def timekit():
    spec = importlib.util.spec_from_file_location("timeit_session", SKILL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def instant(hhmm):
    return (
        int(datetime.fromisoformat("2026-12-20T" + hhmm + ":00+00:00").timestamp())
        * 1000
    )


WINDOWS = [
    ("05:20", "06:10"),
    ("06:15", "07:00"),
    ("07:05", "07:50"),
    ("07:55", "08:10"),
]


def inside(c, w):
    return instant(w[0]) <= c["start"] and c["end"] <= instant(w[1])


def speed(cs):
    seconds = sum(c["end"] - c["head"] for c in cs) / 1000
    return sum(c["out"] for c in cs) / seconds if seconds else None


def timing(r, kit):
    spans = []
    http = r["requests"]
    tools = r["actions"]
    start, end = r["start"], r["end"]
    for c in http:
        a, b = c["start"], c.get("end", end)
        if c.get("stop") in ("aborted", "error", "open"):
            spans.append((a, b, "interrupted"))
        elif c["compact"]:
            spans.append((a, b, "compact"))
        else:
            require(c["head"] >= a and c["head"] <= b <= end)
            spans.extend([(a, c["head"], "wait"), (c["head"], b, "stream")])
    for t in tools:
        spans.append(
            (t["start"], t.get("end", end), "tool" if "end" in t else "interrupted")
        )
    parts, _ = kit.partition(spans, start, end)
    require(sum(parts.values()) == end - start)
    ms = Counter(parts)
    calls = [c for c in http if c["out"]]
    active = [t for t in tools if t["start"] >= end - 900000]
    x = {
        k: r[k]
        for k in [
            "case",
            "dataset",
            "phase",
            "target",
            "label",
            "complete",
            "output",
            "tools",
            "turns",
            "errors",
            "oom_kill",
            "compactions",
        ]
    }
    x.update(
        {
            k: ms[k] / 60000
            for k in ("wait", "stream", "tool", "compact", "interrupted", "overlap")
        }
    )
    x.update(
        other=sum(ms[k] for k in ["startup", "tail", "gap"]) / 60000,
        wall=(end - start) / 60000,
        rate=r["output"] * 1000 / (end - start),
        after=speed(calls),
        repeats=sum(t["again"] for t in tools),
        same_pair=sum(t.get("repeat_pair", 0) for t in tools),
        near=sum(t["near"] for t in tools),
        same_query=sum(t.get("same_query", 0) for t in tools),
        errors_by_tool=Counter(t["name"] for t in tools if t.get("error")),
        tool_kinds=Counter(t["name"] for t in tools),
        last_calls=len(active),
        last_errors=sum(t.get("error", 0) for t in active),
        last_repeat=sum(t.get("repeat_pair", 0) for t in active),
        last_edits=sum(t["name"] in ("edit", "write") for t in active),
        last_15min_output=sum(c["out"] for c in calls if c["start"] >= end - 900000),
        max_output=max(c["out"] for c in calls),
        chunks=sum(c.get("chunks", 0) for c in calls),
        duplicate_blocks=sum(c.get("dup", 0) for c in calls),
        longest_tool_s=max(
            ((t["end"] - t["start"]) / 1000 for t in tools if "end" in t), default=None
        ),
        unclosed_tools=sum("end" not in t for t in tools),
        waits60=sum(c.get("head", c["start"]) - c["start"] >= 60000 for c in calls),
    )
    require(
        abs(
            x["wall"]
            - sum(
                x[k]
                for k in [
                    "wait",
                    "stream",
                    "tool",
                    "compact",
                    "interrupted",
                    "overlap",
                    "other",
                ]
            )
        )
        < 1e-6
    )
    return x


def matched(calls, ref):
    # Match prompt size and output volume in log space, never compare across benchmarks.
    total = 0
    saved = 0
    observed = 0
    n = 0
    for c in calls:
        close = []
        for v in ref:
            if not (
                c["ip"] * 0.5 <= v["ip"] <= c["ip"] * 2
                and c["out"] * 0.5 <= v["out"] <= c["out"] * 2
            ):
                continue
            dist = abs(math.log(v["ip"] / c["ip"])) + abs(math.log(v["out"] / c["out"]))
            close.append((dist, v))
        near = [v for _, v in sorted(close, key=lambda x: x[0])[:5]]
        d = c["end"] - c["start"]
        total += d
        if len(near) < 3:
            continue
        n += 1
        observed += d
        estimate = median(v["head"] - v["start"] for v in near) + c["out"] * median(
            (v["end"] - v["head"]) / v["out"] for v in near
        )
        saved += d - estimate
    return {
        "n": n,
        "eligible": len(calls),
        "observed_min": observed / 60000,
        "total_min": total / 60000,
        "saved_min": saved / 60000,
    }


def evaluate():
    kit = timekit()
    rows = json.loads(gzip.decompress((OUT / "attempts.json.gz").read_bytes()))
    seal = read(SUP / "settlement.json")
    require(sha((SUP / "replacements.json").read_bytes()) == seal["changes_sha256"])
    selected = {
        q["case_sha256"]: q
        for q in read(SUP / "replacements.json")
        if q["mode"] == "answer"
    }
    require(len(rows) == 2 * len(selected) == 118)
    require(len({(r["case"], r["phase"]) for r in rows}) == len(rows))
    for r in rows:
        rec = selected[r["case"]]
        require(
            r["archive"] == rec[r["phase"] + "_archive"]
            and r["output"] == rec[r["phase"] + "_metrics"]["output"]
            and r["session"] == rec[r["phase"]]["session"]
        )
        require(r["target"] == (rec["label"] == "timeout"))
    result = [timing(r, kit) for r in rows]
    targets = [r for r in rows if r["phase"] == "selected" and r["target"]]
    require(len(targets) == 17)
    windows = []
    for dataset in ("deepswe", "browsecomp"):
        group = [r for r in targets if r["dataset"] == dataset]
        all_calls = [c for r in group for c in r["requests"] if c["out"]]
        control = []
        for win in WINDOWS:
            q = [c for c in all_calls if inside(c, win)]
            if win in (WINDOWS[0], WINDOWS[2]):
                control.extend(q)
            windows.append(
                {
                    "dataset": dataset,
                    "window": win,
                    "n": len(q),
                    "header_s": median((c["head"] - c["start"]) / 1000 for c in q),
                    "after_tps": speed(q),
                }
            )
        for i, r in enumerate(group, 1):
            g = next(
                x for x in result if x["case"] == r["case"] and x["phase"] == "selected"
            )
            g["id"] = ("D" if dataset == "deepswe" else "B") + f"{i:02}"
            slow = [c for c in r["requests"] if c["out"] and inside(c, WINDOWS[1])]
            g["matched"] = matched(slow, control)
            g["sensitivity"] = [
                matched(slow, [v for v in control if inside(v, window)])
                for window in (WINDOWS[0], WINDOWS[2])
            ]
    return {
        "attempts": result,
        "windows": windows,
        "source": seal["changes_sha256"],
        "timing_sha256": sha(SKILL.read_bytes()),
        "events_sha256": sha((OUT / "attempts.json.gz").read_bytes()),
    }


def reserved(windows):
    """Sample once per UTC minute. Do not carry a stale batch forward."""
    from bisect import bisect_right

    from impact import snapshots

    series = []
    for b in (BASE, groups()[0].parent):
        times = sorted(
            (
                int(datetime.fromisoformat(r["at"]).timestamp() * 1000),
                r["reserved"].get("answer", 0),
            )
            for r in snapshots(b)
        )
        series.append(list(zip(*times)))
    result = []
    for win in windows:
        values = []
        for at in range(instant(win[0]), instant(win[1]), 60000):
            slots = []
            for times, occ in series:
                j = bisect_right(times, at) - 1
                if j >= 0 and at - times[j] <= 60000:
                    slots.append(occ[j])
            if len(slots) == len(series):
                values.append(sum(slots))
        result.append(
            {
                "window": win,
                "minutes": len(values),
                "median": median(values),
                "low": min(values),
                "high": max(values),
            }
        )
    return result


def summarize(data):
    from statistics import quantiles

    rows = json.loads(gzip.decompress((OUT / "attempts.json.gz").read_bytes()))
    kit = timekit()
    stats = []
    bins = []
    items = [r for r in data["attempts"] if "id" in r]
    source = {(r["case"], r["phase"]): r for r in rows}
    for s in items:
        r = source[s["case"], "selected"]
        old = source[s["case"], "first"]
        require(r["output"] > old["output"] and r["tools"] > old["tools"])
        require(all(c["stop"] == "toolUse" for c in r["requests"] if c["out"]))
        s["calls"] = sum(bool(c["out"]) for c in r["requests"])
        s["first_output"] = old["output"]
        s["first_tools"] = old["tools"]
        for name in sorted(s["tool_kinds"]):
            ts = [t for t in r["actions"] if t["name"] == name]
            complete = [t for t in ts if "end" in t]
            seconds = [(t["end"] - t["start"]) / 1000 for t in complete]
            require(bool(seconds))
            stats.append(
                {
                    "id": s["id"],
                    "tool": name,
                    "calls": len(ts),
                    "closed": len(complete),
                    "open": len(ts) - len(complete),
                    "errors": sum(t["error"] for t in complete),
                    "repeat_pair": sum(t["repeat_pair"] for t in complete),
                    "mean_s": sum(seconds) / len(seconds),
                    "p50_s": median(seconds),
                    "p90_s": quantiles(seconds, n=10, method="inclusive")[8]
                    if len(seconds) > 1
                    else seconds[0],
                    "max_s": max(seconds),
                    "sum_s": sum(seconds),
                    "union_s": kit.union_seconds(
                        [(t["start"], t["end"]) for t in complete]
                    )
                    / 1000,
                }
            )
        for i in range(18):
            a = r["start"] + 600000 * i
            b = min(a + 600000, r["end"])
            cs = [c for c in r["requests"] if c["out"] and a <= c["end"] < b]
            ts = [t for t in r["actions"] if a <= min(t["start"], r["end"] - 1) < b]
            bins.append(
                {
                    "id": s["id"],
                    "minute": i * 10,
                    "calls": len(cs),
                    "output": sum(c["out"] for c in cs),
                    "actions": len(ts),
                    "repeat": sum(t.get("repeat_pair", 0) for t in ts),
                }
            )
        require(sum(b["output"] for b in bins if b["id"] == s["id"]) == s["output"])
        require(sum(b["actions"] for b in bins if b["id"] == s["id"]) == s["tools"])
    data["tools"] = stats
    data["bins"] = bins
    data["slots"] = reserved(WINDOWS)
    data["cohorts"] = []
    for d in ("deepswe", "browsecomp"):
        for label in ("timeout", "complete"):
            subset = [
                x
                for x in data["attempts"]
                if x["dataset"] == d
                and x["phase"] == "selected"
                and (x["target"] if label == "timeout" else x["complete"])
            ]
            data["cohorts"].append(
                dict(
                    dataset=d,
                    label=label,
                    n=len(subset),
                    **{
                        k: median(x[k] for x in subset)
                        for k in [
                            "rate",
                            "output",
                            "tools",
                            "turns",
                            "tool",
                            "wait",
                            "stream",
                            "after",
                        ]
                    },
                )
            )
    return data


def render(data):
    """A single standalone view with the same denominators for all filters."""

    group = [x for x in data["attempts"] if "id" in x]
    published = read(LOCAL / "results.json")
    for name, cnt in (("deepswe", 13), ("browsecomp", 4)):
        unit = published["results"][name]
        current = unit["genv1_genbiov1"]
        require(current["failures"]["timeout"] == cnt)
        for key in ("genv1", "genbio", "kd", "suwen"):
            other = unit[key]["score"]
            require(current["score"] > other or current["score"] + cnt < other)
    rows = []
    for v in group:
        matched = v["matched"]
        require(matched["n"] == matched["eligible"])
        bars = "".join(
            f'<span class="{k}" style="width:{v[k] * 100 / v["wall"]:.4f}%" title="{label} {v[k]:.1f} 分"></span>'
            for k, label in (
                ("stream", "响应"),
                ("wait", "等待"),
                ("tool", "工具"),
                ("compact", "压缩"),
            )
        )
        rows.append(f"""<tr data-id="{v["id"]}"><th>{v["id"]}</th><td>{v["output"]:,}</td><td>{v["rate"]:.1f}</td>
            <td><div class="bar">{bars}</div></td><td>{v["stream"]:.1f}</td><td>{v["wait"]:.1f}</td><td>{v["tool"]:.1f}</td>
            <td>{v["tools"]}</td><td>{v["same_pair"]}</td><td>{v["last_calls"]}</td><td>{matched["n"]}</td><td>{matched["saved_min"]:.1f}</td></tr>""")
    time_rows = []
    for i, s in enumerate(data["slots"]):
        ds, br = [w for w in data["windows"] if w["window"] == s["window"]]
        metrics = "".join(
            f"<td>{v['n']:,}</td><td>{v['header_s']:.2f}</td><td>{v['after_tps']:.1f}</td>"
            for v in (ds, br)
        )
        time_rows.append(
            f"<tr><th>{'–'.join(s['window'])}</th><td>{s['median']:g}</td>{metrics}</tr>"
        )
    names = {"deepswe": "DeepSWE", "browsecomp": "BrowseComp-Plus"}
    cohorts = "".join(
        f"""<tr><th>{names[g["dataset"]]}</th><td>{"再次超时" if g["label"] == "timeout" else "完整交付"}</td>
            <td>{g["n"]}</td><td>{g["output"]:,.0f}</td><td>{g["tools"]:g}</td><td>{g["rate"]:.1f}</td><td>{g["tool"]:.1f}</td></tr>"""
        for g in data["cohorts"]
    )
    detail = {k: data[k] for k in ("tools", "bins")}
    ids = "".join(f"<option>{x['id']}</option>" for x in group)
    return (
        """<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Task-23 · 17 道作答超时诊断</title><link rel="icon" href="data:,">
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f7fa;color:#182e47;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1200px;margin:auto;padding:35px 28px}section,header{padding:22px 28px;background:white;border:1px solid #dfe6ec;border-radius:12px;margin-bottom:18px}
header{border-top:4px solid #0e7164}h1{font-size:clamp(22px,3vw,32px);line-height:1.3;margin:6px 0 14px}h2{margin:0 0 10px;font-size:20px}
p{margin:10px 0 4px}small,.muted{font-size:13px;color:#546578}strong{color:#05695d}header small{letter-spacing:.07em;color:#176c64;font-weight:bold}
.scroll{overflow:auto;margin:12px 0}table{border-collapse:collapse;text-align:right;font-size:14px;width:100%;white-space:nowrap}th,td{padding:8px 9px;border-bottom:1px solid #e6ebf0}thead{background:#edf2f7;font-size:13px;color:#435670}
th:first-child{text-align:left;position:sticky;left:0;background:inherit}tr{background:white}thead tr{background:#edf2f7}tbody tr:hover{background:#f0f7fc}
#load tbody tr:nth-child(2),#compare tbody tr:nth-child(odd){background:#fff3df}
#items td:nth-child(4){width:21%;min-width:115px}#items td:last-child{font-weight:bold;color:#0d6b61}
.bar{display:flex;background:#d6dce6;height:12px;border-radius:3px;overflow:hidden}.stream{background:#3566a8}.wait{background:#d97d26}.tool{background:#12877a}.compact{background:#8564a8}
.legend i{width:10px;height:10px;display:inline-block;margin-right:4px;border-radius:2px}.legend{font-size:13px;color:#455872}
.controls,.legend{display:flex;align-items:center;flex-wrap:wrap;gap:8px 16px}
button,select{font:inherit;font-size:14px;padding:5px 11px;border:1px solid #bccad8;background:#fff;color:inherit;border-radius:6px}button{background:#086755;color:white;border-color:#086755;cursor:pointer}summary{cursor:pointer;font-weight:bold}
#buckets{display:grid;grid-template-columns:repeat(18,minmax(0,1fr));gap:3px;align-items:end;height:110px;border-bottom:1px solid #96aabb;margin-top:10px}#buckets div{background:#3566a8;border-radius:3px 3px 0 0}#buckets div:hover,#buckets div:focus{background:#0e806e}
.axis{display:flex;justify-content:space-between;color:#506378;font-size:12px}
@media(max-width:700px){main{padding:10px}header,section{padding:16px 13px}body{font-size:14px}h2{font-size:18px}th,td{padding:6px 7px}.scroll{border-right:1px solid #e0e8ef}}
@media print{main{padding:0}body{background:white}section,header{border:none;padding:8px 2px}table,thead{font-size:10px}td,th{padding:4px}button{display:none}tr,h2{break-inside:avoid}h2{break-after:avoid}.scroll{overflow:visible}*{print-color-adjust:exact}}
</style><main>
<header><small>TASK-23　/　运行诊断　·　2026-12-20 UTC</small>
<h1>17 道题都在提速后继续生成，直到用完 3 小时</h1>
<p><strong>建议保留正式成绩。</strong> 13 道 DeepSWE、4 道 BrowseComp-Plus 都遇到了约 45 分钟的服务减速。按相近请求估算，恢复常态速度后，每题可能节省的时间中位数分别为 26 分钟、15 分钟，但多数题临近结束时还在频繁修改或搜索，没有可靠的完成时间预测。</p>
<p>即使 17 题全部得分，DeepSWE 最高 71/113，仍低于 GenBio KDv1 的 77/113。BrowseComp-Plus 最高 103/150，仍低于 GenV1 的 104/150。与四路对照的分项胜负关系都不会改变。</p>
<p>若专门验证低负载下的完成率，可在空闲时独立跑这 17 题一次，从 8 路增至最多 17 路，保持 3 小时时限和相同工具配置。比较实际速度、正常交付数与得分，不将额外采样自动计入正式成绩。</p></header>
<section><h2>服务在两类任务上同时变慢</h2>
<p>中间时段本任务只保留约 60 路，等待反而更久。恢复到约 78 路后，响应头等待缩短，生成速度回升。本任务的并发数无法单独解释这次减速。</p>
<div class="scroll"><table id="load"><thead><tr><th rowspan="2">时段 UTC</th><th rowspan="2">保留路数</th><th colspan="3">DeepSWE</th><th colspan="3">BrowseComp-Plus</th></tr><tr><th>请求</th><th>等待 秒</th><th>响应 token/s</th><th>请求</th><th>等待 秒</th><th>响应 token/s</th></tr></thead>
<tbody>"""
        + "".join(time_rows)
        + """</tbody></table></div>
<p class="muted">两批作答保留槽位按整分钟取最近 60 秒内的快照，再取时段中位数。它包含排队和工具阶段，服务全局并发不可见。仅统计这 17 题中完整落在时段内的普通请求。等待为发出至收到响应头的中位秒数，响应速度为总输出除以响应头至消息落盘的总秒数，含网络和客户端开销。</p></section>
<section><h2>同批完整交付的题目用掉更少的输出和工具调用</h2>
<div class="scroll"><table id="compare"><thead><tr><th>基准</th><th>状态</th><th>题数</th><th>输出 tokens</th><th>工具次数</th><th>整题 token/s</th><th>工具分钟</th></tr></thead>
<tbody>"""
        + cohorts
        + """</tbody></table></div>
<p>这 17 题的整题输出速度、输出量和工具次数均高于各自首次作答。把 17 题的作答时间相加，约 51 小时中，收到响应头至消息落盘占 81.5%，等待响应头占 9.0%，工具执行与等待占 6.8%，其余为压缩、中断及间隙。4,707 个正常结束且计量到输出的普通请求全部以调用工具结束。最后 15 分钟每题仍发出 41 至 116 个工具请求，13 道 DeepSWE 中有 12 道还在请求编辑或写入。</p>
<p class="muted">表内按题取中位数。对照仅用同一批次、同一基准内正常提交的作答，包括未得分者。两组题目难度和运行时段不同。整题速度按已记录输出除以首次请求至作答结束的时间计算，包含等待和工具。中断时未回传的输出未估算。</p></section>
<section><h2>逐题分解与可节省时间估计</h2>
<div class="legend"><span><i class="stream"></i>响应</span><span><i class="wait"></i>等待响应头</span><span><i class="tool"></i>工具</span><span><i class="compact"></i>上下文压缩</span><span><i style="background:#d6dce6"></i>中断及间隙</span></div>
<div class="scroll"><table id="items"><thead><tr><th>编号</th><th>输出</th><th>token/s</th><th>180 分钟分布</th><th>响应分</th><th>等待分</th><th>工具分</th><th>调用</th><th>重复</th><th>末 15 分</th><th>匹配数</th><th>可省分钟</th></tr></thead>
<tbody>"""
        + "".join(rows)
        + """</tbody></table></div>
<p class="muted">D 为 DeepSWE，B 为 BrowseComp-Plus。输出以 tokens 计，速度采用整题时间。调用为发出的工具请求数，重复要求同题内工具、参数及非空返回内容完全相同。末 15 分为最后 15 分钟内的工具请求数。匹配数为减速时段内匹配成功的模型请求数。最后一列为按常态速度估计可节省的分钟数。</p>
<p><strong>D02、D03 重复读取较多。</strong> DeepSWE 的 7,036 次工具请求中，293 次参数与返回完全重复，其中 276 次为读取。D02、D03 合计占 222 次。再次检查同一对象可能合理。4 道检索题共 1,398 次搜索，统一大小写和空白后只有 5 次重复查询，语义近似的改写不在统计内。</p>
<p><strong>D10 还受到内存压力影响。</strong> 容器内存不足触发的进程终止计数从 0 增到 18。最后 15 分钟仍发出 48 次工具请求，其中 12 次编辑或写入。作答最终耗尽预算，无法量化内存压力的额外耗时。</p>
<details><summary>估算依据、敏感性与局限</summary>
<p>以 06:15–07:00 为减速窗口。对完整落在其中的 612 个普通请求，在 05:20–06:10 与 07:05–07:50 的同基准请求中匹配输入和输出量均在 0.5 至 2 倍内的样本。按两项对数比的绝对值之和选最近 5 个，至少 3 个才估算。用匹配样本的响应头等待中位数加上每个输出 token 的响应耗时中位数乘以实际输出量，逐题累加观测值减估计值，保留负差。</p>
<p>只用较早或较晚的对照窗口，DeepSWE 逐题预计可节省时间的中位数分别为 23.5 和 27.3 分钟，BrowseComp-Plus 为 13.8 和 16.8 分钟。检索题仅匹配 28 个请求，受跨窗长请求影响更大。工具、压缩、中断、跨窗请求及其他时间全部保持原值。这个估计只回答完成已观测工作量可能节省多久，无法推出还需多少步、能否交付或能得几分。再次采样也会改变作答路径。</p></details></section>
"""
        + tools_panel(detail, ids)
    )


def tools_panel(detail, ids):
    return (
        """<section><h2>工具调用时间与次数</h2>
<div class="controls"><label>范围 <select id="scope"><option value="">全部 17 题</option><option value="D">DeepSWE</option><option value="B">BrowseComp-Plus</option>"""
        + ids
        + """</select></label>
<label>工具 <select id="api"><option value="">全部</option><option>bash</option><option>read</option><option>edit</option><option>write</option><option>search</option></select></label>
<button type="button" id="export">导出筛选结果 CSV</button></div>
<p id="bucketinfo"></p><div id="buckets" aria-label="每十分钟发出的工具请求总数，按范围筛选"></div>
<div class="axis"><span>开始</span><span>60 分</span><span>120 分</span><span>180 分</span></div>
<p class="muted">按作答开始时间对齐，每 10 分钟一柱，柱高为该范围内全部工具请求数。工具筛选只作用于下表。表内按最长耗时降序，单位为秒。</p>
<div class="scroll" style="max-height:440px"><table id="stats"><thead style="position:sticky;top:0;z-index:1"><tr><th>编号</th><th>工具</th><th>次数</th><th>完成</th><th>未闭合</th><th>报错</th><th>重复</th><th>均值</th><th>P50</th><th>P90</th><th>最长</th><th>累计</th><th>并集</th></tr></thead><tbody></tbody></table></div>
<p class="muted">工具时间从模型发出一批调用的消息落盘到各自结果落盘，包含同批排队。完整调用中最长一条为 D05 的 bash，约 300.4 秒。单个工具的并集只合并该工具内部的重叠区间，逐题总时间会跨工具合并并裁至作答结束。部分命令的非零退出码记为工具报错。D06 结束时两次读取没有返回，计入末段次数，未纳入完整耗时。无子代理。</p>
</section></main>
<script>
const data="""
        + json.dumps(detail, separators=(",", ":"), allow_nan=False)
        + """;
const el=id=>document.getElementById(id);
let visible=[];
function update(){
 const test=x=>x.id.startsWith(el('scope').value);
 const counts=Array(18).fill(0);
 data.bins.filter(test).forEach(x=>counts[x.minute/10]+=x.actions);
 const peak=Math.max(...counts);
 el('bucketinfo').textContent='每 10 分钟的调用次数，峰值 '+peak+' 次。';
 el('buckets').replaceChildren(...counts.map((n,i)=>{
    const b=document.createElement('div');
    b.style.height=(100*n/peak)+'%';
    b.title=i*10+'–'+(i+1)*10+' 分钟，'+n+' 次';
    b.tabIndex=0;
    b.setAttribute('aria-label',b.title);
    b.onfocus=b.onmouseenter=()=>el('bucketinfo').textContent=b.title;
    return b;
 }));
 visible=data.tools.filter(x=>test(x)&&(!el('api').value||x.tool===el('api').value)).sort((x,y)=>y.max_s-x.max_s);
 const body=el('stats').tBodies[0];
 body.replaceChildren();
 visible.forEach(x=>{const row=body.insertRow(); Object.values(x).forEach((v,i)=>{row.insertCell().textContent=i<7?v:v.toFixed(2)})});
 if(!visible.length){let c=body.insertRow().insertCell();c.colSpan=13;c.textContent='该范围没有此工具的调用。'}
 el('export').disabled=!visible.length;
}
el('scope').onchange=el('api').onchange=update;
el('export').onclick=()=>{
 const csv=[Object.keys(visible[0]),...visible.map(Object.values)].map(row=>row.join(',')).join('\\r\\n');
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
 a.download='tool-stats.csv'; a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
update();
</script></html>"""
    )


def main():
    from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

    os.umask(0o077)
    require(sys.argv[1:] in ([], ["--collect"]))
    if sys.argv[1:]:
        collect()
    data = summarize(evaluate())
    rows = [x for x in data["attempts"] if "id" in x]
    require(
        data["events_sha256"]
        == "a986c64725929fdfe866a6a0573c59bd0de90eff9deb173af6330078049a0711"
    )
    require(
        sum(x["calls"] for x in rows) == 4707 and sum(x["tools"] for x in rows) == 8434
    )
    require(sum(x["matched"]["n"] for x in rows) == 612)
    freeze(OUT / "timing-data.json", data)
    stats = io.StringIO()
    writer = csv.DictWriter(
        stats, fieldnames=list(data["tools"][0]), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(data["tools"])
    write(OUT / "tool-stats.csv", stats.getvalue().encode())
    html = render(data).encode()
    docs = LOCAL.parents[1] / "abra-tasks" / LOCAL.name
    write(docs / "timing-analysis.html", html, replace=True)
    archive = io.BytesIO()
    with ZipFile(archive, "w") as z:
        z.writestr(
            ZipInfo("index.html", (2026, 12, 20, 0, 0, 0)),
            html,
            compress_type=ZIP_DEFLATED,
        )
    write(OUT / "timing-analysis-browser.zip", archive.getvalue(), replace=True)
    print(
        "Verified",
        len(data["attempts"]),
        "attempts,",
        len(rows),
        "repeated timeouts,",
        len(data["tools"]),
        "tool groups.",
    )


if __name__ == "__main__":
    main()
