"""Check exceptional closed-book terminations against the original root journal."""

import shlex
import g1_collect as collect

original_archive = collect.archive_one
FILTER = "Provider finish_reason: content_filter"


def journal_matches(path, prior=0, final="error"):
    # Live progress can omit the terminal error. Match the root assistant event
    # on the analysis host and return only a boolean.
    code = """
import json, pathlib, sys
errors = []
for path in (pathlib.Path(sys.argv[1]) / 'state').glob('*.jsonl'):
    with path.open() as stream:
        header = json.loads(next(stream, '{}'))
        if header.get('type') != 'session' or header.get('parentSession'):
            continue
        for line in stream:
            m = json.loads(line).get('message') or {}
            if m.get('role') == 'assistant':
                errors.append((m.get('stopReason'), m.get('errorMessage')==sys.argv[2],
                               not m.get('content') and not (m.get('usage') or {}).get('output')))
prior=int(sys.argv[3])
print(int(len(errors)==prior+1 and all(stop=='error' and empty and not filtered
                                      for stop,filtered,empty in errors[:-1])
          and errors[-1][0]==sys.argv[4] and errors[-1][1]==(sys.argv[4]=='error')))
"""
    command = shlex.join(["python3", "-c", code, path, FILTER, str(prior), final])
    return collect.ssh(command, b"").strip() == b"1"


def filtered(row, data):
    trace, extra, receipt = data["trace"], data["extra"], data["receipt"] or {}
    stops = trace["stop_reasons"]
    if row["state"] != "failed" or not stops or set(stops) != {"error"}:
        return False
    failure = row.get("failure") or {}
    if failure and failure != {"source": "sandbox", "code": "harness_error"}:
        return False
    error = row.get("error")
    if error and error != "harness_error: " + FILTER:
        return False
    if not journal_matches(trace["path"], len(stops) - 1):
        return False
    if (
        receipt.get("stop_reason") != "error"
        or extra["ready"]
        or extra["answer"]
        or extra["pi_visible"]
        or extra["infra_cause"]
        or extra["puck_stop"] not in (None, "error")
    ):
        raise ValueError("Conflicting provider filter evidence")
    return True


def consistent_answer(row, data):
    t, x, r = data["trace"], data["extra"], data["receipt"] or {}
    stops = t["stop_reasons"]
    if (
        not stops
        or not isinstance(stops[-1], str)
        or any(v != "error" for v in stops[:-1])
    ):
        return False
    final = stops[-1]
    if len(stops) == 1 and final in ("stop", "end_turn"):
        return False
    equivalent = {"stop", "end_turn"} if final in ("stop", "end_turn") else {final}
    return (
        row["state"] == "completed"
        and final not in ("", "error", "length", "max_tokens", "content_filter")
        and r.get("stop_reason") in equivalent
        and (x["puck_stop"] is None or x["puck_stop"] in equivalent)
        and x["ready"]
        # The collector reports transport errors across the whole journal.
        # Earlier empty errors are independently attested below.
        and (
            not x["infra_cause"]
            or (len(stops) > 1 and x["infra_cause"] == "gateway_error")
        )
        and bool((x["answer"] or "").strip())
        and x["answer"].strip() == (x["pi_visible"] or "").strip()
        and (len(stops) == 1 or journal_matches(t["path"], len(stops) - 1, final))
    )


def archive_one(record, row, meta, data, output):
    zero = filtered(row, data)
    if not zero and not consistent_answer(row, data):
        return original_archive(record, row, meta, data, output)

    # Keep the frozen collector's identity, input, isolation and single-call checks.
    cid, bench = meta["id"], meta["benchmark"]
    t, x, r = data["trace"], data["extra"], data["receipt"]
    stats = row["stats"]
    model = stats["model"]
    spec = collect.read(collect.PRIVATE / bench / "cases" / cid / "task_spec.json")
    assert cid == row["id"] == data["case_id"] and cid in record["case_ids"]
    assert row["sample"] == 1 and row["image"] == record["image"]
    assert stats["tools"]["calls"] == 0 and not (
        t["tools"] or t.get("tool_results") or x["puck_tools"]
    )
    assert r["uid"] == 1001 and r["status"] == "finished" and r["active_tools"] == []
    assert (
        r["execution_env"] == "local"
        and r["artifact_mode"] == "final_message"
        and not r.get("sandbox_id")
    )
    assert r["prompt_sha256"] == spec["prompt_sha256"] and t["user_hashes"] == [
        spec["prompt_sha256"]
    ]
    assert r.get("system_prompt_sha256") == spec.get("system_prompt_sha256")
    assert (
        r["image_sha256s"]
        == data["image_hashes"]
        == [i["sha256"] for i in spec.get("images", [])]
    )
    assert t["root_journals"] == 1 and not t["has_final_answer_forks"]
    assert t["model_ids"] == [record["model"]["id"]] and x["thinking_levels"] == ["max"]
    steps = len(t["stop_reasons"])
    assert r["steps"] == steps and model["calls"] >= steps
    assert model["calls"] - steps <= model["errors"] < model["calls"]
    body = "" if zero else x["pi_visible"]
    stop = t["stop_reasons"][-1]
    label = stop if stop in ("stop", "end_turn", "error") else "other"
    answer = dict(
        id=cid,
        run_id=record["run_id"],
        session_id=row["sessionId"],
        task_id=row["taskId"],
        sample=1,
        answer=body,
        sha256=collect.sha(body.encode()),
        disposition="model_zero" if zero else "grade",
        reason="content_filter" if zero else "ready",
        stop_reason=label,
        empty_transport_events=steps - 1,
        transport_warning=bool(x["infra_cause"]),
        provider_finish_reason="content_filter" if zero else label,
        finish_sha256=collect.sha(stop.encode()),
        model_calls=model["calls"],
        provider_errors=model["errors"],
        tool_calls=0,
        output_tokens=model["outputTokens"],
        input_tokens=model["inputTokens"],
        run_ms=stats.get("runMs"),
        image_hashes=data["image_hashes"],
    )
    collect.store_private(
        output / bench / "answers" / (cid + ".json"), collect.encoded(answer)
    )
