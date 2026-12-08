"""Collect the task-specific Puck and Pi evidence without exporting raw trajectories."""

import argparse
import base64
import inspect
import json
import re
import shlex
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evidence import (
    HERE,
    MATH,
    RESTRICTED,
    MODEL,
    closed_archive_outcome,
    encoded,
    now,
    read,
    save,
    sha,
    write,
)
from runtime import abra_json, ssh
from regrade import archive_sample


def extra_sample():
    import hashlib, json, sys
    from pathlib import Path

    c = json.load(sys.stdin)
    s = Path(c["session"])
    attempt = Path(c["attempt"])
    if attempt != s and not attempt.resolve().is_relative_to(s.resolve()):
        raise ValueError("Wrong attempt path")
    stats = dict(
        thinking_blocks=0,
        thinking_levels=[],
        pi_visible=None,
        puck_stop=None,
        ready=False,
        answer=None,
        puck_tools=0,
        mode_rejected=False,
        infra_cause=None,
    )
    latest_answer = -1
    for journal in (s / ".puck/journal").glob("*.jsonl"):
        for line in journal.open():
            entry = json.loads(line)
            event = entry["event"]
            if event.get("runId") != c["taskId"]:
                continue
            d = event.get("data") or {}
            kind = event.get("type", "")
            if kind == "answer" and int(entry["localSeq"]) > latest_answer:
                latest_answer = int(entry["localSeq"])
                ready = d.get("status") == "ready"
                stats.update(
                    ready=ready, answer=(d.get("text") or "") if ready else None
                )
            if kind.startswith("tool."):
                stats["puck_tools"] += 1
            if kind == "run.completed":
                stats["puck_stop"] = d.get("stopReason")
            if "Invalid ABRA_HARNESS_MODE" in json.dumps(d):
                stats["mode_rejected"] = True
    for journal in (attempt / "state").glob("*.jsonl"):
        with journal.open() as f:
            h = json.loads(next(f, "{}"))
            if h.get("type") != "session" or h.get("parentSession"):
                continue
            for line in f:
                m = json.loads(line).get("message") or {}
                if m.get("role") != "assistant":
                    continue
                if m.get("thinkingLevel"):
                    stats["thinking_levels"].append(m["thinkingLevel"])
                parts = m.get("content") or []
                stats["pi_visible"] = "".join(
                    p.get("text", "") for p in parts if p.get("type") == "text"
                )
                stats["thinking_blocks"] += sum(
                    bool(p.get("thinking"))
                    for p in parts
                    if p.get("type") == "thinking"
                )
                if m.get("stopReason") == "error" and any(
                    k in str(m.get("errorMessage", "")).lower()
                    for k in (
                        "502",
                        "503",
                        "504",
                        "429",
                        "connection refused",
                        "connection reset",
                        "timed out",
                        "gateway timeout",
                    )
                ):
                    stats["infra_cause"] = "gateway_error"
    stats["thinking_levels"] = sorted(set(stats["thinking_levels"]))
    print(json.dumps(stats))


def remote(func, args):
    return json.loads(
        ssh(
            "python3 -c "
            + shlex.quote(inspect.getsource(func) + "\n" + func.__name__ + "()"),
            encoded(args),
            timeout=180,
        )
    )


def collect(name):
    from sync_and_build import image_identity

    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise ValueError("Invalid run name")
    folder = HERE / "runs" / name
    rec = read(folder / "receipt.json")
    rid = rec["run_id"]
    platform = abra_json("status", rid, "--json")
    if platform["status"] not in (
        "COMPLETED",
        "FAILED",
        "TIMED_OUT",
        "CANCELED",
        "TERMINATED",
    ):
        raise ValueError("Run still active")
    profile = abra_json("profile", "--run", rid, "--json")
    oci = image_identity(profile["image"])
    if (
        oci.get("revision"),
        oci.get("architecture"),
        oci.get("os"),
        oci.get("contract"),
    ) != (rec["commit"], "amd64", "linux", "1"):
        raise ValueError("Unexpected image identity")
    effective = profile["agentConfig"]
    for field, receipt_key, count in [
        ("env", "template_env_removed", 29),
        ("secretEnv", "template_secrets_removed", 24),
    ]:
        names = rec[receipt_key]
        if len(names) != count or any(
            (effective.get(field) or {}).get(k) is not None for k in names
        ):
            raise ValueError("Default profile environment survived")
    if rec["stage"] != "coding" and any(
        (area or {}).get("E2B_SANDBOX_API_KEY")
        for area in [
            effective.get("env"),
            effective.get("secretEnv"),
            profile.get("startupEnv"),
        ]
    ):
        raise ValueError("Unexpected FC credential in profile")
    if rec["stage"] != "negative":
        models = [
            m
            for m in effective["harnessSettings"]["models"]
            if m["id"] == rec["model_id"]
        ]
        if len(models) != 1:
            raise ValueError("Effective model list mismatch")
        m = models[0]
        if (
            effective["model"]["id"] != rec["model_id"]
            or effective["model"].get("provider") != "openai-compatible"
            or effective["model"].get("baseUrl") != rec["base_url"]
            or m["maxTokens"] != 65536
            or m["contextWindow"] != 262144
            or not m.get("reasoning")
            or m.get("thinkingLevelMap") != {"max": "max"}
            or m.get("compat", {}).get("requiresReasoningContentOnAssistantMessages")
            is not True
        ):
            raise ValueError("Effective model capabilities changed")
    cases = platform.get("result") or platform.get("progress", {}).get("cases", [])
    inputs = {c["id"]: c for c in rec["submission"]["cases"]}
    if {(c["id"], c["sample"]) for c in cases} != {(k, 1) for k in inputs} or len(
        cases
    ) != len(inputs):
        raise ValueError("Unexpected platform sample set")

    def one(c):
        cid = c["id"]
        row = {
            k: c.get(k)
            for k in [
                "id",
                "sample",
                "state",
                "sessionId",
                "taskId",
                "executionId",
                "image",
                "profileVersion",
                "revision",
                "stats",
            ]
        }
        if row["image"] != profile["image"] or row["revision"] != profile["revision"]:
            raise ValueError("Sample image mismatch")
        failure = json.dumps(
            {k: c.get(k) for k in ("error", "message", "failure", "reason")}
        )
        if not row["sessionId"] and rec["stage"] != "negative":
            if any(
                k in failure.lower()
                for k in (
                    "sandbox_create_failed",
                    "runner_unavailable",
                    "gateway timeout",
                    "failed to allocate",
                    "failed to create sandbox",
                )
            ):
                row.update(disposition="infrastructure", reason="platform_error")
                return row
            raise ValueError("Missing session without verified platform cause: " + cid)
        if row["sessionId"]:
            ar = remote(archive_sample, row)
            trace = ar["trace"]
            attempt = Path(trace["path"])
            session = (
                attempt.parents[1] if attempt.parent.name == ".attempts" else attempt
            )
            extra = remote(
                extra_sample,
                dict(
                    session=str(session), attempt=str(attempt), taskId=c.get("taskId")
                ),
            )
        else:
            ar = {}
            trace = {}
            extra = {}
        stats = c.get("stats") or {}
        row.update(
            model_calls=(stats.get("model") or {}).get("calls"),
            tool_calls=(stats.get("tools") or {}).get("calls"),
        )
        if rec["stage"] == "negative":
            row["mode_rejected"] = bool(
                "Invalid ABRA_HARNESS_MODE" in failure or extra.get("mode_rejected")
            )
            if (
                not row["mode_rejected"]
                or trace.get("model_ids")
                or trace.get("tools")
                or row["model_calls"] not in (None, 0)
                or row["tool_calls"] not in (None, 0)
            ):
                raise ValueError("Missing pre-session mode rejection proof")
            return row
        rid_dir = HERE / "collected" / rid / "attempt_1" / "sample_1" / cid
        spec = read(
            next(
                Path(f["src"])
                for f in inputs[cid]["files"]
                if f["dest"] == "task_spec.json"
            )
        )
        r = ar.get("receipt") or {}
        stop = trace.get("stop_reasons", [])
        visible = extra.pop("pi_visible", None)
        ready = extra.get("ready", False)
        answer = extra.pop("answer")
        decision, why, body = closed_archive_outcome(
            stop,
            r.get("stop_reason"),
            extra.get("puck_stop"),
            visible,
            answer,
            ready,
            extra.get("infra_cause"),
        )
        if decision == "infrastructure" and (ar.get("patch64") or r.get("export_ok")):
            decision = "review"
        if decision == "infrastructure":
            save(
                rid_dir / "termination.json",
                {
                    "pi_stops": stop,
                    "receipt_stop": r.get("stop_reason"),
                    "puck_stop": extra.get("puck_stop"),
                    "valid_final_message": bool(body or visible),
                    "cause": why,
                },
                frozen=True,
            )
            row.update(disposition=decision, reason=why)
            return row
        if (
            r.get("status") != "finished"
            or r.get("uid") != 1001
            or r.get("execution_env") != spec["execution_env"]
            or r.get("artifact_mode") != spec["artifact_mode"]
            or r.get("active_tools") != spec["tools"]
            or r.get("prompt_sha256") != spec["prompt_sha256"]
            or trace.get("user_hashes") != [spec["prompt_sha256"]]
            or trace.get("input_sha256", {}).get(
                "instruction.md", spec["prompt_sha256"]
            )
            != spec["prompt_sha256"]
            or trace.get("has_final_answer_forks")
            or trace.get("root_journals") != 1
            or trace.get("model_ids") != [rec["model_id"]]
            or extra["thinking_levels"] != ["max"]
        ):
            raise ValueError("Trajectory or receipt identity mismatch: " + cid)
        if not spec["tools"] and (
            trace["tools"]
            or extra["puck_tools"]
            or row["tool_calls"] != 0
            or r.get("sandbox_id")
        ):
            raise ValueError("Closed-book isolation failed")
        if spec["mode"] == "connectivity_probe" and r.get("probe_http_status") != 401:
            raise ValueError("FC probe did not reject anonymous request")
        if rec["stage"] in {"probe", "closed"}:
            if decision == "review":
                raise ValueError("Unresolved answer state: " + cid)
            write(
                RESTRICTED / "answers" / rid / (cid + ".txt"),
                (body or "").encode(),
                frozen=True,
            )
            row.update(
                disposition=decision,
                reason=why,
                answer_sha256=sha((body or "").encode()),
            )
        if rec["stage"] == "coding":
            if trace["work_names"] != ["outputs"] or set(trace["output_names"]) - {
                "model.patch",
                "sandbox_receipt.json",
            }:
                raise ValueError("Unexpected outer work artifact")
            if ar.get("patch64") is not None:
                data = base64.b64decode(ar["patch64"], validate=True)
                if (
                    len(data) > 32 * 1024 * 1024
                    or sha(data) != r["patch_sha256"]
                    or len(data) != r["patch_bytes"]
                ):
                    raise ValueError("Patch transfer integrity mismatch")
                write(rid_dir / "agent/model.patch", data, frozen=True)
                save(rid_dir / "result.json", {"task_name": cid}, frozen=True)
        save(rid_dir / "sandbox_receipt.json", r, frozen=True)
        save(rid_dir / "trace.json", {**trace, **extra}, frozen=True)
        row.update(
            artifact=str(rid_dir.relative_to(HERE)),
            thinking_blocks=extra["thinking_blocks"],
        )
        return row

    with ThreadPoolExecutor(min(4, len(cases))) as pool:
        results = list(pool.map(one, cases))
    report = dict(
        run_id=rid,
        observed_at=now(),
        stage=rec["stage"],
        status=platform["status"],
        image=profile["image"],
        oci=oci,
        profile_revision=profile["revision"],
        env_removed=29,
        secrets_removed=24,
        cases=results,
    )
    if rec["stage"] == "probe" and any(
        r.get("state") != "completed"
        or not r.get("thinking_blocks")
        or r.get("disposition") != "grade"
        for r in results
    ):
        raise ValueError("Gateway reasoning or trace verification failed")
    save(folder / "verified.json", report)
    print(name, report["status"], len(results), "verified")


def grade(name):
    sys.path.insert(0, str(MATH))
    from protocol import common, grade_math, load_inputs, math_grader, verify

    verify()
    _, _, refs = load_inputs()
    grade_fn = math_grader()
    pattern = common()["ANSWER_PATTERN_MULTICHOICE"]
    summary = read(HERE / "runs" / name / "verified.json")
    scores = []
    for row in summary["cases"]:
        cid = row["id"]
        category = row["disposition"]
        reason = row["reason"]
        score = None
        if category == "model_zero":
            score = 0
        if category == "grade":
            raw = (
                RESTRICTED / "answers" / summary["run_id"] / (cid + ".txt")
            ).read_bytes()
            if sha(raw) != row["answer_sha256"]:
                raise ValueError("Answer changed")
            gold = refs[cid]["gold"]
            answer = raw.decode()
            if cid.startswith("gpqa_"):
                choice = re.search(pattern, answer)
                score = int(bool(choice and choice[1] == gold))
                reason = "graded" if choice else "no_extraction"
            else:
                bench = cid.rsplit("-", 1)[0]
                v, ok, warning = grade_math(
                    grade_fn, bench, answer, gold, row["stats"]["model"]["outputTokens"]
                )
                score = int(ok)
                reason = warning if v is not None else "no_extraction"
        scores.append(
            {
                **{
                    k: row.get(k)
                    for k in [
                        "id",
                        "sample",
                        "sessionId",
                        "taskId",
                        "thinking_blocks",
                        "model_calls",
                        "tool_calls",
                    ]
                },
                "category": category,
                "reason": reason,
                "score": score,
            }
        )
    save(
        HERE / "runs" / name / "grades.json",
        {"run_id": summary["run_id"], "rows": scores},
        frozen=True,
    )
    print(name, len(scores), "scored", sum(r["score"] or 0 for r in scores))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["collect", "grade"])
    parser.add_argument("name")
    a = parser.parse_args()
    if a.action == "collect":
        collect(a.name)
    else:
        grade(a.name)
