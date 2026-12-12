"""Audit response/session/K3 presence on AgenticFS. Return metadata only."""

import argparse
import collections
import hashlib
import inspect
import json
import os
import shlex
import sys
import traceback
from pathlib import Path

import round4_tokens as k3
from live import D, encoded, freeze, need, private, read, sha
from core import ledger
from backends import analysis_host, collect
from core.files import write


HISTORY = "0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51"


def puck_405(source):
    import re

    count = 0
    failed = 0
    traceids = set()
    events = source["events"]
    require(bool(events))
    for name, expected in events.items():
        path = Path(source["session_dir"]) / ".puck/journal" / name
        require(Path(name).name == name and path.resolve() == path)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for raw in stream:
                digest.update(raw)
                if not raw.strip():
                    continue
                event = json.loads(raw)["event"]
                if event.get("runId") != source["task"]:
                    continue
                count += 1
                if event.get("type") != "run.failed":
                    continue
                error = (event.get("data") or {}).get("message") or ""
                if re.search(r"\b405\b", error):
                    failed += 1
                    traceids.update(
                        re.findall(r'"traceid"\s*:\s*"([0-9a-f]{24,64})"', error)
                    )
        require(digest.hexdigest() == expected)
    require(count > 0)
    return dict(events=count, failed_405=failed, traceids=sorted(traceids))


def presence(source):
    """Keep one row per archived assistant and consume projections in journal order."""
    turns = []
    requests = []
    responses = []
    http = []
    starts = 0
    last_request = 0
    empty_digest = hashlib.sha256(b"").hexdigest()
    stream_fields = {
        "provider",
        "service_tier",
        "cost",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "finish_reason",
        "detailCount",
    }
    fingerprints = {
        "reasoning",
        "reasoning_content",
        "reasoning_text",
        "reasoning_details",
    }

    def tapped():
        nonlocal starts, last_request
        for line, row in enumerate(journal(source), 1):
            kind = row.get("customType")
            data = row.get("data") or {}
            if kind == "runner_request_start":
                require(data.get("id") == source["task"])
                starts += 1
            if kind == "abra.request":
                requests.append(line)
                last_request += 1
            elif kind == "abra.http":
                http.append(data.get("status"))
            elif kind == "abra.response":
                responses.append((line, data))
            message = row.get("message") or {}
            if message.get("role") == "assistant":
                blocks = message.get("content") or []
                if isinstance(blocks, str):
                    blocks = []
                pi = any(
                    b.get("type") == "thinking"
                    and not b.get("redacted")
                    and (b.get("thinking") or "").strip()
                    for b in blocks
                )
                reason = message.get("stopReason")
                error = reason in ("error", "aborted", "cancelled")
                is405 = error and str(
                    message.get("errorMessage") or ""
                ).lstrip().startswith("405")
                step = error and not requests and source["step_limit"]
                rec = dict(
                    turn=len(turns) + 1,
                    journal_entry=line,
                    pi=bool(pi),
                    turn_type="step_limit_append"
                    if step
                    else "http_405"
                    if is405
                    else "other_error"
                    if error
                    else "normal",
                    request_entries=list(requests),
                    response_entries=[n for n, _ in responses],
                    http_status=[v for v in http if type(v) is int],
                    last_request=last_request,
                    provider_stream_observed=False,
                    response_fields=None,
                    response_status="unaligned",
                )
                if (
                    len(requests) == len(responses) == 1
                    and requests[0] < responses[0][0]
                ):
                    response = responses[0][1]
                    hashes = response.get("reasoning") or {}
                    require(isinstance(hashes, dict) and set(hashes) <= fingerprints)
                    require(
                        all(
                            isinstance(h, str) and len(h) == 64 for h in hashes.values()
                        )
                    )
                    fields = sorted(k for k, h in hashes.items() if h != empty_digest)
                    details = response.get("detailCount") or 0
                    observed = bool(stream_fields.intersection(response) or hashes)
                    rec.update(
                        provider_stream_observed=observed,
                        response_fields=fields,
                        detail_count=details,
                        response_status=(
                            "nonempty_string_fingerprint"
                            if fields
                            else "array_details"
                            if details
                            else "no_captured_reasoning"
                            if observed
                            else "no_stream_witness"
                        ),
                    )
                if source.get("events") and is405:
                    import re

                    rec["gateway_traceids"] = sorted(
                        set(
                            re.findall(
                                r'"traceid"\s*:\s*"([0-9a-f]{24,64})"',
                                message.get("errorMessage") or "",
                            )
                        )
                    )
                turns.append(rec)
                requests.clear()
                responses.clear()
                http.clear()
            yield row

    messages, _, redacted, unpaired = project(tapped())
    require(starts == 1 and not requests and bool(turns))
    projected = [m for m in messages if m["role"] == "assistant"]
    require(len(projected) == len(turns))
    for rec, msg in zip(turns, projected):
        rec["projected"] = bool(msg["reasoning_content"].strip())
        if rec["turn_type"] != "normal":
            location = rec["turn_type"]
        elif rec["pi"]:
            location = "present" if rec["projected"] else "export_projection"
        elif rec["response_status"] == "no_captured_reasoning":
            location = "model_response_record"
        else:
            location = "unconfirmed"
        rec["earliest"] = location
    record = dict(turns=turns, unpaired=unpaired, redacted=redacted)
    if source.get("events"):
        record["puck"] = puck_405(source)
    return record


def script():
    # Reuse the exact projection used for K3 supervision. Joined journal input is
    # hash-checked in place. The remote process never returns a message or hash of its text.
    code = inspect.getsource(k3.journal).replace(
        "    from joined import join_sessions\n", ""
    )
    return (
        "import hashlib,json,sys\nfrom pathlib import Path\n"
        + "\n".join(
            [
                inspect.getsource(f)
                for f in (collect.require, collect.sha, collect.join_sessions)
            ]
            + [
                code,
                inspect.getsource(k3.project),
                inspect.getsource(puck_405),
                inspect.getsource(presence),
            ]
        )
        + """
for job in json.load(sys.stdin):
    try:
        result=presence(job)
    except Exception as exc:
        import traceback
        result=dict(error=type(exc).__name__, lines=[f.lineno for f in traceback.extract_tb(exc.__traceback__)[-4:]])
    print(json.dumps(result))
"""
    )


def from_archive(path, sample_hash, batch, unit, config, *, step=False):
    a = read(path)
    ident = a["identity"]
    source = a["source"]
    expected = Path(analysis_host.sessions(config)) / ident["session"]
    if ident.get("layout") == "attempt":
        expected = expected / ".attempts" / ident["execution"]
    need(
        config.get("platform_url", "https://eval-pre.simplexfoundry.com")
        == "https://eval-pre.simplexfoundry.com"
    )
    need(source["verified"] and str(expected) == source["path"])
    need(all(source[k] == ident[k] for k in ("session", "task", "execution")))
    need(
        all(
            Path(name).name == name and name.endswith(".jsonl")
            for name in source["sources"]
        )
    )
    meta = dict(
        batch=batch,
        item=unit,
        sample_sha256=sample_hash,
        commit=config["commit"],
        **{k: ident[k] for k in ("run", "session", "task", "execution")},
        archive_sha256=a["archive_sha256"],
        source_record_sha256=sha(encoded(source)),
    )
    return meta, dict(
        path=str(expected),
        task=ident["task"],
        sources=source["sources"],
        step_limit=step,
    )


def historical_jobs():
    path = D / "checks/round4" / ("traj-audit-attempts-" + HISTORY + ".jsonl")
    need(sha(path.read_bytes()) == HISTORY)
    matched = set()
    for line in path.open():
        row = json.loads(line)
        if not row.get("selected_score") or not row["missing_thought"]:
            continue
        need(row["sample_sha256"] not in matched)
        matched.add(row["sample_sha256"])
        root = D / row["batch"]
        (p,) = [
            p
            for p in (root / "runs" / row["run"]).glob("*.archive.json")
            if read(p)["identity"]["task"] == row["task"]
        ]
        m, job = from_archive(
            p,
            row["sample_sha256"],
            row["batch"],
            row["item"],
            read(root / "config.json"),
            step=row["step_limit"],
        )
        need(
            m["archive_sha256"] == row["archive_sha256"]
            and m["session"] == row["session"]
            and m["run"] == row["run"]
        )
        m.update(
            expected_turns=row["assistant"], expected_missing=row["missing_thought"]
        )
        yield m, job
    need(len(matched) == 161)


def batch_jobs(batch):
    import re

    need(re.fullmatch(r"round5-[a-z0-9-]+", batch) is not None)
    root = D / batch
    config = read(root / "config.json")
    frozen = (private / "round5/manifest.json").read_bytes()
    need(sha(frozen) == read(D / "data/round5.json")["manifest_sha256"])
    units = {(r["dataset"], r["id"]): r["item"] for r in json.loads(frozen)["rows"]}
    for receipt in sorted((root / "runs").glob("*/receipt.json")):
        r = read(receipt)
        if r["kind"] != "answer":
            continue
        for cid, sent in r["inputs"].items():
            p = receipt.with_name(cid + ".archive.json")
            if not p.is_file():
                continue
            sample = sent["sample"]
            d, case = sample["dataset"], sample["case"]
            item = units[d, case]
            need(r["experiment"] == batch and r["run_id"] == receipt.parent.name)
            proof = read(p)
            step = bool(proof["observation"]["receipt"]["step_limit_reached"])
            meta, job = from_archive(
                p,
                sha(encoded(vars(ledger.Sample(**sample)))),
                batch,
                item,
                config,
                step=step,
            )
            need(meta["run"] == r["run_id"])
            job.update(
                events=proof["source"]["events"],
                session_dir=str(Path(analysis_host.sessions(config)) / meta["session"]),
            )
            yield meta, job


def run(jobs, historical):
    from concurrent.futures import ThreadPoolExecutor

    jobs = list(jobs)
    command = "python3 -c " + shlex.quote(script())

    def fetch(chunk):
        raw = analysis_host.ssh(
            command, encoded([job for _, job in chunk]), timeout=480
        )
        return list(
            zip(
                [meta for meta, _ in chunk],
                map(json.loads, raw.splitlines()),
                strict=True,
            )
        )

    out = []
    chunks = [jobs[i : i + 4] for i in range(0, len(jobs), 4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for group in pool.map(fetch, chunks):
            for meta, record in group:
                if "error" in record:
                    # No raw exceptions or message values cross the analysis-host boundary.
                    print(
                        "unresolved",
                        meta["session"],
                        record["error"],
                        record["lines"],
                        flush=True,
                    )
                else:
                    turns = record["turns"]
                    if historical:
                        need(
                            len(turns) == meta["expected_turns"]
                            and sum(not x["pi"] for x in turns)
                            == meta["expected_missing"]
                        )
                out.append(dict(**meta, **record))
    raw = b"".join(
        (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()
        for x in out
    )
    folder = D / "checks/round5"
    prefix = "round4-thinking" if historical else "thinking"
    ledger_path = folder / (prefix + "-turns-" + sha(raw) + ".jsonl")
    write(ledger_path, raw)
    ok = [r for r in out if "turns" in r]
    turns = [t for r in ok for t in r["turns"]]

    def counts(seq):
        return dict(sorted(collections.Counter(seq).items()))

    groups = collections.Counter()
    for r in ok:
        missing = {t["turn_type"] for t in r["turns"] if not t["pi"]}
        groups[
            "normal" if "normal" in missing else "+".join(sorted(missing)) or "complete"
        ] += 1
    summary = dict(
        attempts=len(jobs),
        verified=len(ok),
        turns=len(turns),
        partially_missing=sum(
            0 < sum(not x["pi"] for x in r["turns"]) < len(r["turns"]) for r in ok
        ),
        entirely_missing=sum(not any(x["pi"] for x in r["turns"]) for r in ok),
        presence_by_commit=counts(r["commit"] for r in ok),
        missing_samples_by_type=dict(sorted(groups.items())),
        missing_normal_samples_by_evidence=counts(
            "+".join(
                sorted(
                    {
                        t["earliest"]
                        for t in r["turns"]
                        if not t["pi"] and t["turn_type"] == "normal"
                    }
                )
            )
            for r in ok
            if any(not t["pi"] and t["turn_type"] == "normal" for t in r["turns"])
        ),
        missing_turns_by_evidence=counts(t["earliest"] for t in turns if not t["pi"]),
        normal_missing_response_status=counts(
            t["response_status"]
            for t in turns
            if not t["pi"] and t["turn_type"] == "normal"
        ),
        response_status_all_turns=counts(t["response_status"] for t in turns),
        projected_presence_mismatch=sum(t["pi"] != t["projected"] for t in turns),
        traces_with_unpaired_tools=sum(bool(r["unpaired"]) for r in ok),
        provider_stream_observed=sum(t["provider_stream_observed"] for t in turns),
        worker_sha256=sha(script().encode()),
        index=ledger_path.name,
        index_sha256=sha(raw),
    )
    path = folder / (prefix + "-" + sha(encoded(summary)) + ".json")
    freeze(path, summary)
    print(path.name, json.dumps(summary), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    arg = parser.add_mutually_exclusive_group(required=True)
    arg.add_argument("--history", action="store_true")
    arg.add_argument("--batch")
    args = parser.parse_args()
    try:
        run(historical_jobs() if args.history else batch_jobs(args.batch), args.history)
    except Exception as exc:
        print(
            type(exc).__name__,
            [
                (Path(f.filename).name, f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-5:]
            ],
        )
        sys.exit(1)
