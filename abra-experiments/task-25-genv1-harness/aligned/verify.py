"""Independently replay archived grades and check the four model adapters."""

import sys
from collections import Counter

from backends import analysis_host, audit
from core import archive, decisions

from study import (
    OUT,
    PEER,
    abra,
    bind,
    campaign,
    cohort,
    encoded,
    freeze,
    ledger,
    read,
    require,
    sha,
)

import runpy
import types

# Task-19 also uses a module named compare inside its evidence reader.
matched = types.SimpleNamespace(**runpy.run_path(str(OUT.parent / "compare.py")))

import finish
import gates

LOCAL = {
    "edit_file",
    "manage_task",
    "read_file",
    "run_command",
    "update_steps",
    "write_file",
}
PARAMS = ("stream", "stream_options", "store", "reasoning_effort")
COMMON = (
    "image",
    "image_id",
    "image_user",
    "task_cwd",
    "base_sha",
    "initial_diff",
    "network",
    "solve_user",
    "prompt_sha256",
    "timeout_sec",
    "memory_bytes",
    "nano_cpus",
    "required_artifact",
)


def certify(b, c, s, row):
    ans, x = gates.packet(b, s)
    ident = ans["identity"]
    r = x["receipt"]
    proof = decisions.resolve(
        b,
        s,
        row,
        dict(source_sha256=sha(encoded(x["source"]))),
        "deepswe",
        c,
        read(b / "schedule.json"),
    )
    score = read(b / s.path / "score.json")
    require(
        proof["archive_verified"]
        and proof["replay_verified"]
        and proof["identity"] == ident
        and proof["state"] == "scored"
        and proof["archive_sha256"] == ans["artifacts"]["archive_sha256"]
        and proof["score"] == proof["recorded_score"] == score["result"]["score"]
    )
    work = archive.packet(b, s, "answer") / ident["run"]
    patch = finish.ev.patch_metrics(b, s, work, ident, ans["artifacts"], r)
    before, pi = gates.packet(PEER, s)
    require(all(before["identity"][k] != ident[k] for k in ("run", "session", "task")))
    require(all(r[k] == pi["receipt"][k] for k in COMMON))
    require(
        r["network"] == "none"
        and r["solve_user"] == r["image_user"]
        and r["kill_ok"]
        and r["export_ok"]
        and r["archive_verified"]
        and r["timeout_sec"] == 10800
        and r["initial_diff"] == sha(b"")
    )
    require(
        not r.get("max_steps")
        and not r.get("step_limit_reached")
        and not r["oom_observed"]
    )
    q = [d for k, d in x["wire"] if k == "abra.request"]
    turns = [d for k, d in x["wire"] if k == "abra.response"]
    first = next(d for k, d in pi["wire"] if k == "abra.request")
    require(
        q
        and q[0]["output_limit"] == 65536
        and all(m["model"] == c["model"] for m in x["assistants"])
    )
    measured = [
        v
        for v in turns
        if v.get("prompt_tokens") is not None and v.get("completion_tokens") is not None
    ]
    require(
        measured
        and (measured == turns or (measured == turns[:-1] and r["budget_exhausted"]))
    )
    native = r.get("native")
    if native:
        h = native["harness"]
        require(native["calls"] == len(turns) and not native["quota"])
        if not r["budget_exhausted"]:
            require(set(native["tools"]) == (LOCAL if h == "agy" else {"bash"}))
    else:
        h = "pi"
        require(
            q[0] == first
            and r["compaction"]
            == dict(enabled=True, reserveTokens=16384, keepRecentTokens=20000)
        )
    checkpoints = []
    for j, req in enumerate(q):
        params = req["params"]
        require(params["model"] == audit.fingerprint(c["model"]))
        require(all(params.get(k) == first["params"][k] for k in PARAMS))
        require(not set(params) & {"top_p", "top_k", "temperature"})
        if native:
            require(
                req.get("native")
                and req["roles"].count("assistant") == len(req["replay"])
            )
            if req["checkpoint"]:
                require(req["output_limit"] == (16384 if h == "agy" else 65536))
                checkpoints.append(
                    dict(
                        call=j + 1,
                        limit=req["output_limit"],
                        input_hash=req["input_sha256"],
                        prior=measured[j - 1]["total_tokens"]
                        if j and j <= len(measured)
                        else None,
                        prompt=measured[j]["prompt_tokens"]
                        if j < len(measured)
                        else None,
                        output=measured[j]["completion_tokens"]
                        if j < len(measured)
                        else None,
                        stop=measured[j]["finish_reason"]
                        if j < len(measured)
                        else None,
                        after=measured[j + 1]["prompt_tokens"]
                        if j + 1 < len(measured)
                        else None,
                    )
                )
            else:
                require(req["output_limit"] == 65536)
    item = dict(
        key=finish.ev.sample_key(s),
        case=sha(s.case.encode()),
        sample=s.index,
        identity=ident,
        commit=c["commit"],
        archive=proof["archive_sha256"],
        source=sha(encoded(x["source"]["sources"])),
        score=proof["score"],
        label=score["result"].get("label"),
        term=ans["termination"],
        checked=True,
        patch=patch,
        budget=r["budget_exhausted"],
        first_input=measured[0]["prompt_tokens"],
        max_input=max(v["prompt_tokens"] for v in measured),
        output=sum(v["completion_tokens"] for v in measured),
        input_tokens=sum(v["prompt_tokens"] for v in measured),
        missing_usage=len(turns) - len(measured),
        turns=len(x["assistants"]),
        calls=native["actions"] if native else len(x["calls"]),
        wall_ms=r["answer_finished_ms"]
        - min(t["started_ms"] for t in x["http_attempts"]),
        solve_ms=r["answer_finished_ms"] - r["started_ms"],
        headers_ms=[
            t["headers_ms"] - t["started_ms"]
            for t in x["http_attempts"]
            if t.get("headers_ms")
        ],
        usage=Counter(str(t.get("status")) for t in x["http_attempts"]),
        protocol=sha(encoded({k: r[k] for k in COMMON})),
        replayed=sum(len(v["replay"]) for v in q),
        reasoning=sum(
            bool(
                v.get("reasoning", {}).get("reasoning_content") not in (None, sha(b""))
            )
            for v in measured
        ),
        checkpoints=checkpoints,
        compact=len(checkpoints) if native else x["source"]["compactions"],
    )
    if native:
        item.update(native=native, native_initial=q[0]["context"])
    return item, (ans, x)


def group(b, c, items):
    pairs = [certify(b, c, s, row) for s, row in items]
    packets = [p for _, p in pairs]
    traces = (
        finish.native_trace(packets)
        if "native" in packets[0][1]["receipt"]
        else gates.trace(packets)
    )
    from inspect_wire import timing

    for (item, _), trace, pace in zip(pairs, traces, timing(packets), strict=True):
        item["timing"] = pace
        require(not trace["uses"] and not trace["errors"])
        if "native" in item:
            require(trace["actions"] == item["calls"])
        else:
            require(len(trace["cuts"]) == item["compact"])
        item["journal"] = trace
        yield item


def terminal(rid):
    x = abra.cli("status", rid, "--json")
    require(
        x["runId"] == rid
        and x["status"] in ("COMPLETED", "FAILED")
        and x["cleanup"]["state"] == "completed"
    )
    return x["status"]


def pilot(label):
    b, checks, c = bind(label)
    analysis_host.configure(c)
    s = read(b / "status.json")
    require(
        1 <= s["scored"] <= 3
        and not any(
            s[k]
            for k in (
                "holds",
                "unknown",
                "reserved_runs",
                "quota_paused",
                "quarantined",
                "verify_backlog",
            )
        )
    )
    require(c["independent_tool_runs"])
    manifest = ledger.manifest(b, campaign.BASE)
    rows = list(group(b, c, list(manifest.items())[: s["scored"]]))
    require(any(r["patch"].get("verify") for r in rows))
    for r in rows:
        require(
            r["reasoning"] and r["calls"] and r["replayed"] and not r["missing_usage"]
        )
        if "native" in r:
            require(r["journal"]["observations"])
    ids = [p.parent.name for p in b.glob("runs/*/receipt.json")]
    require(
        set(ids)
        == {
            i["run"]
            for r in rows
            for i in (r["identity"], r["patch"].get("verify"))
            if i
        }
    )
    for rid in ids:
        terminal(rid)
    live = read(OUT / "checks" / (label.split("-")[0] + "-wire.json"))["first"][label]
    require(
        all(live[k] == rows[0]["identity"][k] for k in ("session", "task", "run"))
        and live["first_input"] == rows[0]["first_input"]
    )
    if not label.startswith("pi-"):
        require(live["context"] == rows[0]["native_initial"] and live["replay"])
    freeze(checks / "pilot.json", rows)
    print(label, "accepted", len(rows), rows[0]["score"], len(ids), flush=True)


def compare(h):
    old = matched

    if h == "pi":
        checks = cohort("pi-bio")[1]
        rows = read(checks / "pilot.json")
        require(rows[0]["commit"] == read(PEER / "config.json")["commit"])
        pairs = {"pi": "matched_wire_and_material"}
    else:
        x = read(OUT / "checks" / f"{h}-wire.json")["first"]
        data = {}
        proofs = 0
        for m in ("kd", "bio"):
            label = h + "-" + m
            batch, checks = cohort(label)
            key = finish.ev.sample_key(
                next(iter(ledger.manifest(batch, campaign.BASE)))
            )
            live = x[label]
            require(
                read(checks / "launch.json")["run"] == live["run"] and live["replay"]
            )
            p = checks / "pilot.json"
            if p.is_file():
                row = read(p)[0]
                require(
                    row["key"] == key
                    and row["native_initial"] == live["context"]
                    and row["identity"]["session"] == live["session"]
                )
                proofs += 1
            data[h + ("-kd" if m == "kd" else "-gen")] = {
                key: dict(identity=live, native_initial=live["context"])
            }
        # The allocator separately requires a full answer, replay and cleanup for
        # each column. The pair check uses the first two live inputs of this harness.
        require(proofs > 0)
        analysis_host.configure(read(cohort(h + "-bio")[0] / "config.json"))
        pairs = old.contexts(data, h)
        require(
            pairs
            and all(
                t["tools"] == "exact"
                and t["context"]
                in (
                    ("exact",)
                    if h != "agy"
                    else ("exact", "temp_path", "path_uuid", "time_or_run_metadata")
                )
                for t in pairs.values()
            )
        )
    if h != "pi":
        require(
            next(iter(pairs.values()))
            == read(OUT / "checks" / f"{h}-wire.json")["pair"]
        )
    freeze(OUT / f"checks/{h}-admission.json", pairs)
    print(h, len(pairs), "aligned", flush=True)


if __name__ == "__main__":
    dict(pilot=pilot, compare=compare)[sys.argv[1]](sys.argv[2])
