"""Paired Task-22 evidence. Return only counts, hashes, and joinable case references."""

import math
import os
import statistics
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import context_metrics as cm
import remote
from backends import analysis_host, audit
from backends.abra import require
from context_metrics import ev
from core import archive, campaign, decisions, ledger
from core.files import encoded, freeze, read, sha
from experiment import BASE, LOCAL, ORIGINAL, read_packet

TOOL = ORIGINAL["order"][:4]
REF = "genv1"


def inspect(batch, s, row, effort, threshold):
    answer, a, requests = read_packet(batch, s)
    proof = answer["artifacts"]
    rec = a["receipt"]
    require(
        row["archive_sha256"] == proof["archive_sha256"]
        and row["identity"] == answer["identity"]
    )
    require(
        row["archive_verified"]
        and row["replay_verified"]
        and row["score"] == row["recorded_score"]
    )
    require(row["state"] == "scored" and s.index == 1)
    model = ORIGINAL["teachers"]["genv1"]["provider"]["model"]
    require(
        all(
            m["model"] == model and m["thinkingLevel"] == effort
            for m in a["assistants"]
        )
    )
    require(
        rec["compaction"]
        == {"enabled": True, "reserveTokens": 16384, "keepRecentTokens": 20000}
    )
    require(rec.get("compact_threshold", 303616) == threshold)
    require(
        requests
        and all(
            q["params"]["reasoning_effort"] == audit.fingerprint(effort)
            for q in requests
        )
    )
    require(
        all(
            0 < q["output_limit"] <= (65536 if s.dataset in TOOL else 131072)
            for q in requests
        )
    )
    packet = archive.packet(batch, s, "answer") / row["identity"]["run"]
    turns, cuts = cm.responses(packet / "archive.json", row["archive_sha256"])
    total = sum(d for p, d in turns)
    platform_total = row["usage"].get("outputTokens")
    resp = [v for k, v in a["wire"] if k == "abra.response"]
    source = a["source"]
    require(
        source["verified"]
        and source["path"] == ev.HOST_ROOT + "/" + row["identity"]["session"]
    )
    require(len(cuts) == source["compactions"])
    replay = ev.replay_audit(a["wire"])
    waits = [
        h["headers_ms"] - h["started_ms"]
        for h in a["http_attempts"]
        if h.get("headers_ms")
    ]
    primary = {
        "key": ev.sample_key(s),
        "unit": s.dataset,
        "sample": s.index,
        "case": row["case_sha256"],
        "identity": row["identity"],
        "sources": source["sources"],
        "archive": row["archive_sha256"],
        "turns": len(a["assistants"]),
        "model": model,
        "answer_hash": a["answer_sha256"],
        "calls": len(a["calls"]),
        "unpaired": len(a["calls"]) - len(a["tools"]),
    }
    if s.dataset == "deepswe":
        primary["patch"] = ev.patch_metrics(
            batch, s, packet, row["identity"], proof, rec
        )
    return dict(
        **primary,
        score=row["score"],
        label=row["result"].get("label"),
        term=row["termination"],
        output=total,
        platform_total=platform_total,
        inputs=sum(p for p, d in turns),
        input=sha(
            encoded(
                [
                    a["users"],
                    a["images"],
                    rec.get("system_prompt_sha256"),
                    rec.get("active_tools"),
                ]
            )
        ),
        first=sha(
            encoded(
                dict(
                    requests[0],
                    params={
                        k: v
                        for k, v in requests[0]["params"].items()
                        if k != "reasoning_effort"
                    },
                )
            )
        ),
        requests=len(requests),
        reasoning=sum(
            bool(v.get("reasoning", {}).get("reasoning_content"))
            and v["reasoning"]["reasoning_content"] != sha(b"")
            for v in resp
        ),
        replay=replay,
        compact=len(cuts),
        before=[sum(turns[i - 1]) for i in cuts if i],
        after=[turns[i][0] for i in cuts if i < len(turns)],
        reached=any(p + d > 200000 for p, d in turns),
        limit_min=min(q["output_limit"] for q in requests),
        first_moment=cm.metrics(turns)["mean"] if turns else None,
        header_ms=sum(waits),
        long_wait=sum(x >= 60000 for x in waits),
        duration_ms=rec["answer_finished_ms"]
        - min(h["started_ms"] for h in a["http_attempts"]),
        http=Counter(str(h.get("status")) for h in a["http_attempts"]),
        positions=turns if s.dataset in TOOL else [],
    )


def extract(name):
    root = LOCAL / ("t22-" + name)
    batch = BASE if name == REF else root / (root.name + "-main")
    cfg = read(batch / "config.json")
    analysis_host.configure(cfg)
    require(analysis_host.sessions(cfg) == ev.HOST_ROOT)
    rows = ledger.manifest(batch, campaign.BASE, archived=True)
    eff = decisions.effective(batch, rows)
    require(eff is not None and len(rows) == len(eff) == (2679 if name == REF else 113))
    effort = name if name in ("high", "medium") else "max"
    threshold = {"200k": 200000, "380k": 380000}.get(name, 303616)
    require(
        cfg["thinking_level"] == effort
        and cfg.get("compact_threshold", 303616) == threshold
    )

    def one(s):
        return inspect(batch, s, eff[s], effort, threshold)

    with ThreadPoolExecutor(3) as pool:
        records = list(pool.map(one, rows))
    require(len({r["key"] for r in records}) == len(records))
    out = LOCAL / "derived" / name
    freeze(out / "samples.json", records)
    print(name, len(records), sum(r["output"] for r in records), flush=True)
    return records


def behavior(name, records):
    """Use Task-21's pinned tokenization, per-turn pairing and reading windows."""
    out = LOCAL / "derived" / name / "behavior"
    archive = read(ev.CACHE / "probes/deepswe_actions.json") if name == REF else {}
    chunks = []
    for u in dict.fromkeys(r["unit"] for r in records):
        group = [r for r in records if r["unit"] == u]
        for i in range(0, len(group), 40):
            chunks.append((u, i, group[i : i + 40]))

    def part(chunk):
        u, i, group = chunk
        target = out / f"{u}-{i:04d}.json"
        if not target.exists():
            if name == REF:
                traces = read(ev.CACHE / "traces/genv1" / (u + ".json"))
                detail = {k: v[REF] for k, v in archive.items()}
            else:
                traces = {
                    r["key"]: r
                    for r in remote.process("traces", encoded([ev.HOST_ROOT, group]))
                }
                detail = {}
                if u == "deepswe":
                    bindings = {r["key"]: {name: r} for r in group}
                    detailed = remote.process(
                        "execution", encoded([ev.HOST_ROOT, bindings]), tokenize=False
                    )
                    detail = {k: v[name] for k, v in detailed.items()}
            features = {}
            for r in group:
                key = r["key"]
                t = traces[key]
                require(t["archive"] == r["archive"])
                item = {
                    "archive": r["archive"],
                    "thought": t["thought"]["tokens"],
                    "visible": t["visible_tokens"],
                    "first_thought": t["first_tokens"],
                    "repeat": t["thought"]["repeat"],
                }
                if u == "deepswe":
                    e = detail[key]
                    require(
                        e["archive"] == r["archive"]
                        and len(e["compactions"]) == r["compact"]
                    )
                    reads = e["follow"]["reading"]
                    item.update(
                        {
                            k: e[k]
                            for k in (
                                "commit_attempts",
                                "commit_index",
                                "test_signals",
                                "post_edit_test",
                                "post_edit_clean",
                                "first_edit",
                                "last_edit",
                                "absent",
                                "after_cut",
                                "summaries",
                                "failure_signals",
                                "first_failure",
                                "last_failure",
                                "compactions",
                                "edit_mismatches",
                            )
                        }
                    )
                    item.update(
                        reads=reads["counts"].get("read", 0),
                        same=reads["by_kind"].get("same_text", 0),
                        around=reads["first_cut"].get("5"),
                        blocks=reads["new_argument_blocks"],
                        pass_follow=e["follow"]["local_pass"],
                    )
                features[key] = item
            freeze(target, features)
        data = read(target)
        require(all(data[r["key"]]["archive"] == r["archive"] for r in group))
        return data

    with ThreadPoolExecutor(2) as pool:
        data = {k: v for chunk in pool.map(part, chunks) for k, v in chunk.items()}
    require(len(data) == len(records))
    return [dict(r, **data[r["key"]]) for r in records]


def summary(rows):
    result = {
        "n": len(rows),
        "net": sum(r["score"] for r in rows),
        "full": sum(r["score"] == 1 for r in rows),
        "zero": sum(r["score"] == 0 for r in rows),
        "negative": sum(r["score"] < 0 for r in rows),
        "failures": Counter(r["label"] or r["term"] for r in rows if r["score"] != 1),
        "length": sum(r["label"] == "length" for r in rows),
        "compacted": sum(bool(r["compact"]) for r in rows),
        "replay_errors": sum(r["replay"]["unequal"] for r in rows),
        "median_duration": statistics.median(r["duration_ms"] for r in rows) / 1000,
        "no_visible": sum(r["visible"] == 0 for r in rows),
    }
    for key in (
        "output",
        "platform_total",
        "inputs",
        "calls",
        "compact",
        "requests",
        "reasoning",
        "thought",
        "visible",
        "first_thought",
        "duration_ms",
        "header_ms",
        "long_wait",
    ):
        result[key] = sum(r[key] for r in rows)
    if rows[0]["unit"] in TOOL:
        result.update(cm.metrics([t for r in rows for t in r["positions"]]))
        result["case_mean"] = statistics.mean(r["first_moment"] for r in rows)
        for key in ("before", "after"):
            values = [n for r in rows for n in r[key]]
            result[key] = {
                "n": len(values),
                "median": statistics.median(values) if values else None,
            }
    return result


def swe(rows):
    patches = [r for r in rows if r["patch"]["patch_bytes"]]
    failed = [r for r in rows if r["label"] == "tests_failed"]
    attempted = [r for r in rows if r["commit_attempts"]]
    windows = [r["around"] for r in rows if r["around"]]
    cut = [r for r in rows if r["compact"]]
    missed = [r for r in rows if r["label"] == "empty_patch"]
    return {
        "attempts": len(attempted),
        "submitted": len(patches),
        "tested": sum("verify" in r["patch"] for r in rows),
        "tested_nonempty": sum("verify" in r["patch"] for r in patches),
        "empty": len(missed),
        "empty_with_work": sum(bool(r["patch"]["worktree_bytes"]) for r in missed),
        "edited": sum(bool(r["first_edit"]) for r in rows),
        "post_edit_test": sum(bool(r["post_edit_test"]) for r in rows),
        "post_edit_clean": sum(bool(r["post_edit_clean"]) for r in rows),
        "failed": len(failed),
        "failed_after_clean": sum(bool(r["post_edit_clean"]) for r in failed),
        "f2p": sum(
            r["patch"]["f2p"][0] < r["patch"]["f2p"][1]
            for r in failed
            if "f2p" in r["patch"]
        ),
        "p2p": sum(
            r["patch"]["p2p"][0] < r["patch"]["p2p"][1]
            for r in failed
            if "p2p" in r["patch"]
        ),
        "reads": sum(r["reads"] for r in rows),
        "same": sum(r["same"] for r in rows),
        "blocks": sum((Counter(r["blocks"]) for r in rows), Counter()),
        "paired": len(windows),
        "periods": [sum((Counter(w[j]) for w in windows), Counter()) for j in range(3)],
        "no_commit_cue": sum(r["absent"] for r in cut),
        "last_omits": sum(not r["summaries"][-1][1] for r in cut),
        "lost_cue": sum(
            any(x[1] and not y[1] for x, y in zip(r["summaries"], r["summaries"][1:]))
            for r in cut
        ),
        "missing_empty": sum(r["absent"] for r in missed),
        "after_cut": sum(bool(r["after_cut"]) for r in cut),
    }


def compare(a, b):
    import random

    require([r["key"] for r in a] == [r["key"] for r in b] and len(a))
    require(all(x["input"] == y["input"] for x, y in zip(a, b)))
    deltas = [y["score"] - x["score"] for x, y in zip(a, b)]
    n = len(deltas)
    w = sum(d > 0 for d in deltas)
    l = sum(d < 0 for d in deltas)
    rng = random.Random(22)
    # Sampling paired score differences (including +/-2 on AA).
    histogram = Counter(deltas)
    support = sorted(histogram)
    weights = [histogram[k] for k in support]
    boot = sorted(
        100 * sum(rng.choices(support, weights, k=n)) / n for _ in range(10000)
    )
    p = min(
        1, 2 * sum(math.comb(w + l, i) for i in range(min(w, l) + 1)) / 2 ** (w + l)
    )
    return {
        "n": n,
        "win": w,
        "tie": n - w - l,
        "loss": l,
        "net": sum(deltas),
        "pp": 100 * sum(deltas) / n,
        "ci": [boot[250], boot[9749]],
        "sign_p": p,
        "first_equal": sum(x["first"] == y["first"] for x, y in zip(a, b)),
        "lower": {
            k: sum(x[k] > y[k] for x, y in zip(a, b))
            for k in (
                "output",
                "thought",
                "first_thought",
                "first_moment",
                "calls",
                "compact",
            )
        },
        "unchanged": {
            k: sum(x[k] == y[k] for x, y in zip(a, b))
            for k in ("output", "thought", "calls", "compact")
        },
    }


def gate(wins, losses):
    """One-sided exact McNemar probability for more solved pairs under the new arm."""
    n = wins + losses
    p = sum(math.comb(n, k) for k in range(wins, n + 1)) / 2**n
    return {"p_improvement": p, "expand": wins - losses >= 6 and p <= 0.05}


def group(rows):
    units = list(dict.fromkeys(r["unit"] for r in rows))
    results = {}
    for u in units:
        part = [r for r in rows if r["unit"] == u]
        results[u] = summary(part)
        if u == "deepswe":
            results[u]["swe"] = swe(part)
    return results


def main(name):
    records = extract(name)
    merged = behavior(name, records)
    results = group(merged)
    if name == REF:
        require(sum(r["output"] for r in merged) == 181249028)
        require(
            results["deepswe"]["net"] == 51 and results["deepswe"]["compact"] == 171
        )
        require(
            [r["half"] for r in results["deepswe"]["swe"]["periods"]] == [103, 95, 249]
        )
    else:
        old = behavior(REF, read(LOCAL / "derived/genv1/samples.json"))
        for u, result in results.items():
            a = [r for r in old if r["unit"] == u]
            b = [r for r in merged if r["unit"] == u]
            result["paired"] = compare(a, b)
            if u not in TOOL:
                continue
            prefixes = [[], []]
            for x, y in zip(a, b, strict=True):
                n = min(x["output"], y["output"])
                for j, v in enumerate((x, y)):
                    prefixes[j].extend(cm.prefix(v["positions"], n))
            result["matched"] = list(map(cm.metrics, prefixes))
            if u == "deepswe":
                require(len(a) == len(b) == 113 and sum(r["score"] for r in a) == 51)
                require(all(r["score"] in (0, 1) for r in a + b))
                pair = result["paired"]
                result["gate"] = gate(pair["win"], pair["loss"])
                result["strata"] = {}
                for reached in (True, False):
                    x, y = zip(
                        *[(r, s) for r, s in zip(a, b) if r["reached"] == reached]
                    )
                    result["strata"][str(reached)] = {
                        "base": summary(x),
                        "new": summary(y),
                        "paired": compare(x, y),
                    }
                transitions = Counter((r["label"], s["label"]) for r, s in zip(a, b))
                result["transitions"] = [
                    [*k, n] for k, n in sorted(transitions.items())
                ]
    freeze(LOCAL / (name + ".json"), results)
    print({u: r["net"] for u, r in results.items()}, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    main(sys.argv[1])
