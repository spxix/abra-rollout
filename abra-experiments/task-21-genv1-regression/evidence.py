"""Bind Task 20 to the selected KD, GenBio and Suwen samples. No rollout or judging."""

import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CACHE = HERE / "derived"
T20 = HERE.parent / "task-20-deepseek-1214-genv1"
sys.dont_write_bytecode = True
sys.path[:0] = [str(T20), str(REPO / "general-rollout")]
import results as report
from backends import analysis_host
from backends.abra import require
from core import archive, campaign, decisions, ledger
from core.files import encoded, read, sha, write

MAIN = report.MAIN
OLD = report.prior
LANES = ("genv1", "kd", "genbio", "suwen")
ORDER = report.ORDER
CONFIG = read(MAIN / "config.json")
HOST_ROOT = analysis_host.sessions(CONFIG)
DS = Path("/SPXvePFS/model/DeepSeek-V4.1-Flash-1214")
DELIVERY = REPO.parent / "general-rollout-traj/legacy/2026-12-16-v1"


def now():
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def save(path, obj):
    write(path, encoded(obj), replace=True)


def sample_key(s):
    return sha(encoded(vars(s)))


@lru_cache
def samples():
    rows = ledger.manifest(MAIN, campaign.BASE, archived=True)
    alignment = read(report.CHECKS / "alignment.json")
    require(
        len(rows) == alignment["rows"] == 2679
        and sha(encoded([vars(s) for s in rows])) == alignment["order"]
    )
    require(sha(encoded(list(rows.values()))) == alignment["materials"])
    require(alignment["manifest"] == read(MAIN / "manifest.sha256"))
    return rows


@lru_cache
def lookup():
    return {sample_key(s): s for s in samples()}


def grade_only(root, s):
    raw = (root / s.path / "answer.json").read_bytes()
    a = json.loads(raw)
    sc = read(root / s.path / "score.json")
    require(sc["sample"] == a["sample"] == vars(s) and sc["answer_sha256"] == sha(raw))
    p = a["artifacts"]
    return {
        "result": sc["result"],
        "identity": a["identity"],
        "archive": p["archive_sha256"],
        "sample": s.index,
        "case": sha(s.case.encode()),
    }


def history():
    require(
        (OLD.CHECKS / "kd-source.json").is_file()
        and (OLD.CHECKS / "suwen-source.json").is_file()
    )
    hist = report.history(samples())
    for lane in ("kd", "suwen"):
        base = OLD.OLD / ("t17-" + lane)
        by_sid = {}
        for suffix in ("pilot", "main", *(["45"] if lane == "suwen" else [])):
            path = (base if suffix != "45" else OLD.OLD / "t17-suwen-retry") / (
                "t17-" + lane + "-" + suffix
            )
            dec = read(path / "decisions.json")
            for item in dec:
                by_sid[item["identity"]["session"]] = path
        for r in hist[lane].values():
            r["folder"] = by_sid[r["identity"]["session"]]
    for r in hist["genbio"].values():
        r["folder"] = OLD.MAIN
    return hist


def folder(lane):
    if lane == "genv1":
        return {s: MAIN for s in samples()}
    if lane == "genbio":
        return {s: OLD.MAIN for s in samples()}
    base = OLD.OLD / ("t17-" + lane)
    out = {}
    for part in ("pilot", "main"):
        path = base / (base.name + "-" + part)
        subs = ledger.manifest(path, campaign.BASE, archived=True)
        require(not (out.keys() & subs.keys()))
        out.update(dict.fromkeys(subs, path))
    return out


@lru_cache
def settings(root):
    cfg = read(root / "config.json")
    require(analysis_host.sessions(cfg) == HOST_ROOT)
    require(
        all(
            cfg[k] == CONFIG[k]
            for k in (
                "commit",
                "owner",
                "tenant",
                "image",
                "thinking_level",
                "solve_timeout_sec",
            )
        )
    )
    return cfg


def patch_metrics(root, s, sub, ident, artifacts, receipt):
    result = {}
    patch = sub / "files/model.patch"
    if patch.is_file():
        data = patch.read_bytes()
        require(
            sha(data) == artifacts["files"]["model.patch"] == receipt["patch_sha256"]
        )
        files = re.findall(rb"(?m)^diff --git a/(.+?) b/.*$", data)
        lines = data.splitlines()
        result.update(
            files=len(files),
            testfiles=sum(
                bool(re.search(rb"(^|[/_.-])tests?([/_.-]|$)", f, re.IGNORECASE))
                for f in files
            ),
            adds=sum(
                line.startswith(b"+") and not line.startswith(b"+++") for line in lines
            ),
            deletes=sum(
                line.startswith(b"-") and not line.startswith(b"---") for line in lines
            ),
        )
    for name in ("patch_bytes", "worktree_bytes"):
        result[name] = receipt.get(name)
    verified = root / s.path / "verification.json"
    if verified.exists():
        vr = read(verified)
        result["verify"] = vr["identity"]
        reward = (
            archive.packet(root, s, "verify")
            / vr["identity"]["run"]
            / "files/reward.json"
        )
        if reward.exists():
            data = reward.read_bytes()
            require(sha(data) == vr["files"]["reward.json"])
            d = json.loads(data)
            for pre in ("f2p", "p2p"):
                if pre + "_total" in d:
                    result[pre] = [d[pre + "_passed"], d[pre + "_total"]]
    return result


def replay_audit(wire):
    history = []
    prev = []
    mismatches = references = 0
    for what, obj in wire:
        if what == "abra.compaction":
            prev = [history[i] for i in obj]
        elif what == "abra.request":
            references += len(obj["replay"])
            mismatches += obj["replay"] != prev
        elif what == "abra.response":
            item = obj.get("reasoning") or {"reasoning_content": sha(b"")}
            prev.append(item)
            history.append(item)
    return {"refs": references, "unequal": mismatches}


def detail(root, s, row):
    cfg = settings(root)
    ident = row["identity"]
    raw = read(root / s.path / "answer.json")
    art = raw["artifacts"]
    require(
        raw["identity"] == ident
        and all(art["identity"][k] == ident[k] for k in ("run", "session", "task"))
    )
    require(row["case"] == sha(s.case.encode()) and s.index == row["sample"])
    sub = archive.packet(root, s, "answer") / ident["run"]
    body = (sub / "archive.json").read_bytes()
    require(sha(body) == art["archive_sha256"] == row["archive"])
    a = json.loads(body)
    r = a["receipt"]
    src = a["source"]
    require(art["source"] == src)
    expect = HOST_ROOT + "/" + ident["session"]
    if ident.get("execution") and ident.get("layout") == "attempt":
        expect += "/.attempts/" + ident["execution"]
    require(
        src["path"] == expect
        and all(src[k] == ident[k] for k in ("session", "task", "execution"))
    )
    rec = read(root / "runs" / ident["run"] / "receipt.json")
    require(
        all(rec[k] == CONFIG[k] for k in ("commit", "tenant", "owner"))
        and rec["run_id"] == ident["run"]
    )
    require(sum(meta["sample"] == vars(s) for meta in rec["inputs"].values()) == 1)
    turns = a["assistants"]
    require(
        all(m["model"] == cfg["model"] and m["thinkingLevel"] == "max" for m in turns)
    )
    req = [d for k, d in a["wire"] if k == "abra.request"]
    resp = [d for k, d in a["wire"] if k == "abra.response"]
    count = []
    for m, w in zip(turns, resp):
        u = m.get("usage") or {}
        prompt = [u.get(k) for k in ("input", "cacheRead", "cacheWrite")]
        ip = w.get("prompt_tokens")
        if ip is None and all(type(n) is int and n >= 0 for n in prompt):
            ip = sum(prompt)
        op = w.get("completion_tokens")
        if op is None:
            op = u.get("output")
        if type(ip) is int and type(op) is int and ip + op > 0 and min(ip, op) >= 0:
            count.append(op)
    out = sum(count) if count else None
    if row.get("result") is not None and "output" in row:
        require(row["output"] == out)
    calls = a["calls"]
    http = a.get("http_attempts", [])
    waits = [v[1] for v in a["waits_ms"] or [] if not v[2]]
    ends = r["answer_finished_ms"]
    start = min([h["started_ms"] for h in http] or [r.get("started_ms", ends)])
    params = {
        sha(
            encoded(
                dict(
                    sorted(
                        (k, v)
                        for k, v in x["params"].items()
                        if k not in ("model", "max_completion_tokens", "max_tokens")
                    )
                )
            )
        )
        for x in req
    }
    result = row["result"] or {}
    label = result.get("label")
    if s.dataset == "mmmu_pro" and label and len(label) == 1:
        label = "correct" if result["score"] else "wrong_choice"
    first, last = (resp[0], resp[-1]) if resp else ({}, {})
    max_prompt = max((m.get("prompt_tokens") or 0 for m in resp), default=0)
    waits_http = [
        e["headers_ms"] - e["started_ms"] for e in http if e.get("headers_ms")
    ]
    pub = {
        "score": result.get("score"),
        "label": label,
        "term": raw["termination"],
        "output": out,
        "turns": len(turns),
        "request_context": req[0]["context"] if req else None,
        "request_tools": req[0]["tools"] if req else None,
        "prompt_tokens": first.get("prompt_tokens"),
        "last_prompt": last.get("prompt_tokens"),
        "max_prompt": max_prompt,
        "replay_check": replay_audit(a["wire"]),
        "finish": last.get("finish_reason"),
        "wire_stops": Counter(e.get("finish_reason") or "absent" for e in resp),
        "reasoning_count": sum(
            "reasoning_content" in (e.get("reasoning") or {}) for e in resp
        ),
        "headers_ms": sum(waits_http),
        "max_header_ms": max(waits_http, default=None),
        "sandbox": {
            n: r.get(n)
            for n in (
                "oom_observed",
                "steps",
                "budget_exhausted",
                "command_interrupted",
                "docker_transport_errors",
                "export_ok",
            )
            if isinstance(r.get(n), (int, bool))
        },
        "calls": len(calls),
        "errors": sum(bool(t.get("error")) for t in a["tools"]),
        "unpaired": len(calls) - len(a["tools"]),
        "strict": result.get("strict", result.get("exact")),
        "first_limit": req[0].get("output_limit") if req else None,
        "last_limit": req[-1].get("output_limit") if req else None,
        "last_out": count[-1] if count else None,
        "nreq": len(req),
        "nresp": len(resp),
        "params": sorted(params),
        "replayed": sum(bool(x.get("replay")) for x in req),
        "http": Counter(str(e.get("status")) for e in http),
        "head_ms": sum(waits),
        "elapsed_ms": ends - start,
        "tool_ms": (art.get("tool_stats") or {}).get("durationMs"),
        "conflict": a["ready_conflict"],
        "ready": a["ready_matches"],
        "stops": a["stops"],
        "compactions": src["compactions"],
        "verified": src["verified"],
        "first": src["contexts"][0]["sha256"] if src["contexts"] else None,
        "input": sha(
            encoded(
                [
                    a["users"],
                    a["images"],
                    r.get("system_prompt_sha256"),
                    r.get("active_tools"),
                ]
            )
        ),
        "images": len(a["images"]),
        "answer_hash": a["answer_sha256"],
        "archive": row["archive"],
        "identity": ident,
        "model": cfg["model"],
        "endpoint": rec.get("endpoint_sha256"),
        "sources": src["sources"],
        "source_hash": sha(encoded(src)),
        "platform": art["platform"] if type(art["platform"]) == str else None,
    }
    if s.dataset == "deepswe":
        pub["patch"] = patch_metrics(root, s, sub, ident, art, r)
    return pub


def snapshot(final, lanes):
    import concurrent.futures

    rows = samples()
    selected = decisions.effective(MAIN, rows) if final else None
    if final:
        require(selected is not None)
    hist = history()
    for lane in lanes:
        print(now(), lane, flush=True)

        def bind(s, lane=lane):
            if lane != "genv1":
                r = hist[lane][s]
                root = r["folder"]
            else:
                root = MAIN
                if not final and not (root / s.path / "score.json").is_file():
                    return None
                if final:
                    r = report.inspect_sample((s, selected[s]))[0]
                else:
                    r = grade_only(root, s)
            return dict(
                key=sample_key(s),
                case=r["case"],
                sample=s.index,
                unit=s.dataset,
                **detail(root, s, r),
            )

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            info = [x for x in pool.map(bind, rows) if x is not None]
        require(len({r["identity"]["session"] for r in info}) == len(info))
        save(
            CACHE / (lane + ".json"),
            {"when": now(), "certified": lane != "genv1" or final, "rows": info},
        )
        print(
            "observed",
            len(info),
            "verified",
            sum(r["verified"] for r in info),
            flush=True,
        )
    if final:
        comp = read(T20 / "comparison.json")
        for lane in LANES:
            book = read(CACHE / (lane + ".json"))
            require(book["certified"] and len(book["rows"]) == len(rows))
            for unit in ORDER:
                group = [r for r in book["rows"] if r["unit"] == unit]
                col = comp["results"][unit][lane]
                require(
                    sum(r["score"] for r in group if r["score"] is not None)
                    == col["score"]
                )
                require(
                    OLD.distribution(
                        r["output"] if r["score"] is not None else None for r in group
                    )
                    == col["lengths"]
                )
        print("verified against Task 20")


def by_lane(lanes=LANES):
    return {
        l: {r["key"]: r for r in read(CACHE / (l + ".json"))["rows"]} for l in lanes
    }


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--final", action="store_true")
    p.add_argument("--lanes", nargs="+", choices=LANES, default=LANES)
    args = p.parse_args()
    try:
        snapshot(args.final, args.lanes)
    except Exception as exc:  # noqa: BLE001  # Redact raw input and report only failure metadata.
        import traceback

        print(
            type(exc).__name__,
            [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-6:]],
            file=sys.stderr,
        )
        sys.exit(1)
