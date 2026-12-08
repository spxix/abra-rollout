"""Resume Task-7 with explicit provider filtering recorded as a closed-book zero."""
import os
import shlex
import sys
import traceback
from pathlib import Path

OUT = Path(__file__).resolve().parent
BASE = OUT.parent / "task-5-frontier-bench"
sys.path.insert(0, str(BASE))

import suite
import workflow
from suite import g1_collect as collect

original_archive = collect.archive_one
FILTER = "Provider finish_reason: content_filter"


def journal_filtered(path):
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
                errors.append((m.get('stopReason'), m.get('errorMessage')))
print(int(errors == [('error', sys.argv[2])]))
"""
    command = shlex.join(["python3", "-c", code, path, FILTER])
    return collect.ssh(command, b"").strip() == b"1"


def filtered(row, data):
    trace, extra, receipt = data["trace"], data["extra"], data["receipt"] or {}
    if row["state"] != "failed" or trace["stop_reasons"] != ["error"]:
        return False
    failure = row.get("failure") or {}
    if failure and failure != {"source": "sandbox", "code": "harness_error"}:
        return False
    error = row.get("error")
    if error and error != "harness_error: " + FILTER:
        return False
    if not journal_filtered(trace["path"]):
        return False
    if (receipt.get("stop_reason") != "error" or extra["ready"] or extra["answer"]
            or extra["pi_visible"] or extra["infra_cause"]
            or extra["puck_stop"] not in (None, "error")):
        raise ValueError("Conflicting provider filter evidence")
    return True


def archive_one(record, row, meta, data, output):
    if not filtered(row, data):
        return original_archive(record, row, meta, data, output)

    # Keep the frozen collector's identity, input, isolation and single-call checks.
    cid, bench = meta["id"], meta["benchmark"]
    t, x, r = data["trace"], data["extra"], data["receipt"]
    stats = row["stats"]
    model = stats["model"]
    spec = collect.read(collect.PRIVATE / bench / "cases" / cid / "task_spec.json")
    assert cid == row["id"] == data["case_id"] and cid in record["case_ids"]
    assert row["sample"] == 1 and row["image"] == record["image"]
    assert stats["tools"]["calls"] == 0 and not (t["tools"] or t.get("tool_results") or x["puck_tools"])
    assert r["uid"] == 1001 and r["status"] == "finished" and r["active_tools"] == []
    assert r["execution_env"] == "local" and r["artifact_mode"] == "final_message" and not r.get("sandbox_id")
    assert r["prompt_sha256"] == spec["prompt_sha256"] and t["user_hashes"] == [spec["prompt_sha256"]]
    assert r.get("system_prompt_sha256") == spec.get("system_prompt_sha256")
    assert r["image_sha256s"] == data["image_hashes"] == [i["sha256"] for i in spec.get("images", [])]
    assert t["root_journals"] == 1 and not t["has_final_answer_forks"]
    assert t["model_ids"] == [record["model"]["id"]] and x["thinking_levels"] == ["max"]
    assert model["calls"] - model["errors"] == r["steps"] == 1
    answer = dict(
        id=cid, run_id=record["run_id"], session_id=row["sessionId"], task_id=row["taskId"],
        sample=1, answer="", sha256=collect.sha(b""), disposition="model_zero",
        reason="content_filter", stop_reason="error", provider_finish_reason="content_filter",
        model_calls=model["calls"], provider_errors=model["errors"], tool_calls=0,
        output_tokens=model["outputTokens"], input_tokens=model["inputTokens"],
        run_ms=stats.get("runMs"), image_hashes=data["image_hashes"],
    )
    collect.store_private(output / bench / "answers" / (cid + ".json"), collect.encoded(answer))


def main():
    if not __debug__ or len(sys.argv) != 1:
        raise ValueError("Run resume.py without arguments or optimization")
    os.umask(0o077)
    os.chdir(BASE)
    script = Path(__file__).resolve()
    suite.save(OUT / "operations/decisions/content-filter.json", dict(
        scope="Task-7 closed book", reason="content_filter", score=0, resample=False,
        entry=script.name, sha256=collect.sha(script.read_bytes()),
        manifest_sha256=collect.sha((OUT / "experiment.json").read_bytes()),
    ), True)
    collect.archive_one = archive_one
    env = suite.ROOT / ".private/models/kimi-k31-pro-official.env"
    sys.argv[1:] = ["resume", "--env", str(env), "--output", str(OUT)]
    suite.main(workflow.stage)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(type(exc).__name__, [(Path(f.filename).name, f.lineno)
                                  for f in traceback.extract_tb(exc.__traceback__)[-8:]], file=sys.stderr)
        sys.exit(1)
