"""Prepare, run and score the frozen 18-case DeepSeek evaluation on eval-pre."""
import argparse
import fcntl
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

sys.dont_write_bytecode = True
import official

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
KEY_FILE = Path(os.environ.get("SUWEN_API_KEY_FILE", HERE.parents[1] / ".private/suwen.key"))
MODEL = "deepseek-v4.1-flash-1017"
BASE_URL = "https://suwen.chatfold.pro/suwen/v1"
COMMIT = "ff27eb4d386e38758c741aa6fae94750afba7985"
HOST = "106.14.5.245"
HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIH8NbdhBWbR/RhEo+CdK6mthqe7c9vbp6a6qr4SxOZU5"

read = official.read


def save(path, obj):
    data = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    if KEY_FILE.is_file():
        secret = KEY_FILE.read_text().strip()
        if secret and secret in data:
            raise ValueError("Refusing to persist credential-bearing output")
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as dst:
        dst.write(data)
        dst.flush()
        os.fsync(dst.fileno())
    os.replace(dst.name, path)


def abra(*args, pass_fds=()):
    return subprocess.run(["abra", *map(str, args)], capture_output=True, text=True, pass_fds=pass_fds)


def checked_json(*args):
    result = abra(*args)
    if result.returncode:
        raise RuntimeError(f"abra {args[0]} exited with {result.returncode}")
    return json.loads(result.stdout)


def check_endpoint():
    config = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    url = urlparse(read(config / "spx-lab-orchestrator/session.json")["baseUrl"])
    if (url.scheme, url.hostname) != ("https", "eval-pre.simplexfoundry.com"):
        raise ValueError("请按 docs/abra-login.md 登录 eval-pre")


def frozen_inputs():
    hashes = read(HERE / "hashes.json")
    for name in ("cases", "references"):
        if hashlib.sha256((HERE / f"{name}.json").read_bytes()).hexdigest() != hashes[name]:
            raise ValueError(f"{name}.json 偏离冻结版本")
    cases, refs = read(HERE / "cases.json"), read(HERE / "references.json")
    if (len(cases) != 18 or [c["id"] for c in cases] != list(refs)
            or any(set(c) != {"id", "query"} for c in cases)):
        raise ValueError("输入与答案表不一致")
    return cases, refs


def archive(cases):
    with tempfile.TemporaryDirectory() as tmp:
        keyfile = Path(tmp) / "known_hosts"
        keyfile.write_text(f"{HOST} {HOST_KEY}\n")
        askpass = Path(tmp) / "askpass"
        askpass.write_text(
            "#!/usr/bin/env python3\nimport os\nfrom pathlib import Path\n"
            "print(Path(os.environ['ABRA_SSH_KEY_FILE']).read_text().strip())\n"
        )
        askpass.chmod(0o700)
        ssh_key_file = os.environ.get(
            "ABRA_ANALYSIS_SSH_KEY_FILE",
            str(HERE.parents[1] / ".private/analysis-ssh.key"),
        )
        env = dict(os.environ, SSH_ASKPASS=str(askpass), SSH_ASKPASS_REQUIRE="force",
                   DISPLAY=":0", ABRA_SSH_KEY_FILE=ssh_key_file)
        command = ["ssh", "-F", "/dev/null", "-T", "-o", f"UserKnownHostsFile={keyfile}",
                   "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
                   "-o", "PreferredAuthentications=password", "-o", "NumberOfPasswordPrompts=1",
                   "-o", "ConnectTimeout=10", "wndai@" + HOST,
                   "python3 -c " + shlex.quote((HERE / "archive.py").read_text())]
        proc = subprocess.run(command, env=env, input=json.dumps(cases), capture_output=True,
                              text=True, timeout=180)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or "读取分析机归档失败")
        return json.loads(proc.stdout)


def public_payload(cases):
    return {"mode": "rollout", "sandbox": "v2", "commit": COMMIT, "buildFlags": {"disable-dag-filter": True},
            "samplesPerCase": 1, "concurrency": len(cases), "episodeTimeoutS": 10800, "cases": cases}


def check_thinking(definition, compat, harness):
    if (definition.get("reasoning") is not True or compat.get("supportsReasoningEffort") is not True
            or compat.get("requiresReasoningContentOnAssistantMessages") is not True
            or definition.get("thinkingLevelMap") != {"max": "max"}):
        raise ValueError("DeepSeek 需启用 reasoning、supportsReasoningEffort 和唯一的 max → max 档位及多轮推理历史回传")
    conflicts = {"reasoning_effort", "enable_thinking", "thinking", "reasoning", "chat_template_kwargs",
                 "chat_template_args", "thinking_token_budget", compat.get("thinkingTokenBudgetField")}
    for settings in (definition, harness):
        keys = conflicts.intersection(settings.get("samplingParams") or {})
        if keys:
            raise ValueError(f"samplingParams 与 thinkingLevelMap 冲突：{', '.join(sorted(keys))}")


def submit(run_id, payload, public_models):
    models = json.loads(json.dumps(public_models))
    secret = KEY_FILE.read_text().strip()
    if not secret:
        raise ValueError("DeepSeek credential is empty")
    models["providers"]["suwen"]["apiKey"] = secret
    encoded = json.dumps(models, separators=(",", ":"), ensure_ascii=False)
    provider = json.loads(encoded)["providers"]["suwen"]
    definition, = provider["models"]
    if provider["baseUrl"] != BASE_URL or definition["id"] != MODEL or len(encoded.encode()) > 4096:
        raise ValueError("Serialized DeepSeek configuration failed validation")
    check_thinking(definition, {**provider["compat"], **definition.get("compat", {})}, {})
    if "config" in payload:
        raise ValueError("DeepSeek 标准提交体只使用 models.json 选择模型及思考档位")
    request = {**payload, "env": {"ABRA_MODELS_JSON": encoded}}
    # The CLI accepts a filename. An anonymous in-memory descriptor keeps the
    # credential out of argv, persistent request files and captured receipts.
    with tempfile.TemporaryFile(mode="w+", dir="/dev/shm") as fd:
        json.dump(request, fd)
        fd.flush()
        fd.seek(0)
        result = abra("submit", run_id, f"/proc/self/fd/{fd.fileno()}", pass_fds=(fd.fileno(),))
    if result.returncode or result.stdout.strip() != run_id:
        diagnostic = result.stderr.replace(secret, "[redacted]").strip()
        raise RuntimeError(f"提交未确认，请先查 {run_id}。{diagnostic[:600]}")
    return sorted(request)


def run_batch(name, cases, results_dir):
    path = results_dir / f"{name}.receipt.json"
    receipt = read(path) if path.exists() else None
    payload = public_payload(cases)
    models = read(HERE / "models.json")
    public = {"runSettings": {k: v for k, v in payload.items() if k != "cases"},
              "caseIds": [c["id"] for c in cases],
              "casesSha256": official.digest(json.dumps(cases, ensure_ascii=False).encode()),
              "modelConfig": models}
    if receipt is not None:
        if any(receipt.get(k) != v for k, v in public.items()):
            raise ValueError(f"{name} 的回执参数与本次运行不符")
        if not receipt["accepted"]:
            prior = abra("status", receipt["runId"], "--json")
            if prior.returncode == 0:
                if json.loads(prior.stdout)["runId"] != receipt["runId"]:
                    raise ValueError("status 返回了非预期 Run ID")
                receipt["accepted"] = True
                save(path, receipt)
            elif "404" not in prior.stderr:
                raise RuntimeError("无法确认提交状态，请核对同一个 Run ID")
    else:
        receipt = {**public, "runId": str(uuid.uuid4()), "accepted": False}
        save(path, receipt)
    rid = receipt["runId"]
    if not receipt["accepted"]:
        receipt["submittedFields"] = submit(rid, payload, models)
        receipt["accepted"] = True
        save(path, receipt)
    print(f"{name} · {rid} · 并发 {len(cases)}", flush=True)
    result = abra("result", rid)
    status = checked_json("status", rid, "--json")
    if status["status"] not in {"COMPLETED", "FAILED", "CANCELED", "CANCELLED", "TIMED_OUT", "TERMINATED"}:
        raise RuntimeError(f"{rid} 状态为 {status['status']}，恢复时复用原回执")
    rows = json.loads(result.stdout) if result.returncode == 0 else status.get("result")
    if rows is None:
        rows = (status.get("progress") or {}).get("cases", [])
    mapped = {r["id"]: r for r in rows}
    if (len(rows) != len(mapped) or mapped.keys() - set(public["caseIds"])
            or any(r.get("sample") != 1 for r in rows)):
        raise ValueError("平台返回了意外的 case/sample")
    platform = [mapped.get(c["id"], {"id": c["id"], "sample": 1, "state": "no_terminal_row"}) for c in cases]
    save(results_dir / f"{name}.platform.json", platform)
    receipt["status"] = status["status"]
    save(path, receipt)
    for attempt in range(12):
        answers = archive(platform)
        if not any(r["state"] == "completed" and (r["answer_status"] != "ready" or not r["model_ids"])
                   for r in answers) or attempt == 11:
            break
        time.sleep(5)
    if [r["id"] for r in answers] != public["caseIds"]:
        raise ValueError("归档样本不完整")
    for row in answers:
        row["runId"] = rid
    save(results_dir / f"{name}.answers.json", answers)
    if any(r["state"] == "completed" for r in answers):
        profile = checked_json("profile", "--run", rid, "--json")
        configured = profile["agentConfig"]["model"]
        receipt["profile"] = {k: profile.get(k) for k in ("name", "revision", "image")}
        harness = profile["agentConfig"]["harnessSettings"]
        expected = next((m for m in harness["models"] if m["id"] == MODEL), {})
        check_thinking(expected, expected.get("compat", {}), harness)
        receipt["profile"]["model"] = {k: configured.get(k) for k in ("provider", "id", "baseUrl", "thinkingLevel")}
        receipt["profile"]["thinkingLevelMap"] = expected.get("thinkingLevelMap")
        receipt["profile"]["reasoning"] = expected.get("reasoning")
        receipt["profile"]["supportsReasoningEffort"] = expected.get("compat", {}).get("supportsReasoningEffort")
        receipt["profile"]["requiresReasoningContentOnAssistantMessages"] = expected["compat"]["requiresReasoningContentOnAssistantMessages"]
        save(path, receipt)
        if (configured.get("provider") != "openai-compatible" or configured.get("baseUrl") != BASE_URL
                or configured.get("id") != MODEL or configured.get("thinkingLevel") not in {None, "max"}):
            raise ValueError("Run profile 与指定服务或 thinking 配置不符")
    return answers


def verify_models(rows):
    for r in rows:
        if r["state"] == "completed" and (r["model_ids"] != [MODEL] or r["providers"] != ["spx-llm"]):
            raise ValueError(f"{r['id']} 的归档模型与指定 DeepSeek 服务不符")


def verify_probe(row):
    verify_models([row])
    if (row["state"] != "completed" or row["answer_status"] != "ready" or not row["answer"]
            or row.get("model_errors") != 0 or row.get("tool_errors") != 0):
        raise ValueError("定向验收未成功结束，请核对 Run 和平台错误")
    for trace in row.get("pi_traces", []):
        events = trace["events"]
        if not events or events[-1]["role"] != "assistant" or events[-1]["stop"] != "stop":
            continue
        final = events[-1]
        if not any(e.get("reasoning_content_signature") and e["calls"] for e in events[:-1]):
            continue
        for first, draw_result, second, hash_result in zip(events, events[1:], events[2:], events[3:]):
            if [e["role"] for e in (first, draw_result, second, hash_result)] != [
                    "assistant", "toolResult", "assistant", "toolResult"]:
                continue
            if (draw_result["error"] or hash_result["error"] or not second["response_id"]
                    or second["stop"] != "toolUse" or row["thinking_levels"] != ["max"]):
                continue
            if not any(c["id"] == draw_result["call_id"] and c["name"] == draw_result["name"] == "bash"
                       for c in first["calls"]):
                continue
            for draw in draw_result["tokens"]:
                if len(draw) != 20 or not draw.isdigit():
                    continue
                digest = hashlib.sha256(draw.encode("ascii")).hexdigest()
                dependent = any(c["id"] == hash_result["call_id"] and c["name"] == hash_result["name"] == "bash"
                                and draw in c["tokens"] for c in second["calls"])
                if (dependent and digest in hash_result["tokens"]
                        and {draw, digest} <= set(final["tokens"])
                        and all(value in row["answer"] for value in (draw, digest))):
                    print(f"多轮验收通过 · {row['model_calls']} 次模型调用 · 随机数与独立计算的 SHA-256 一致", flush=True)
                    return
    raise ValueError("未能从同一 Task 的连续工具调用、返回、后续模型消息和 ready 回答验证随机数与 SHA-256")


def assemble(cases, generated):
    by_id = {r["id"]: r for r in generated}
    if len(by_id) != len(generated) or set(by_id) != {c["id"] for c in cases}:
        raise ValueError("正式样本存在遗漏或重复")
    ordered = [by_id[c["id"]] for c in cases]
    for case, row in zip(cases, ordered):
        if row["state"] == "completed" and row.get("query_sha256") != [official.digest(case["query"].encode())]:
            raise ValueError(f"归档 user 题面与冻结输入不一致：{case['id']}")
    return ordered


def score(rows, refs, api, results_dir):
    verify_models(rows)
    grades, summary = official.score(rows, refs, api)
    save(results_dir / "grades.json", grades)
    save(results_dir / "summary.json", summary)
    for bench, result in summary.items():
        print(f"{bench} · {result['correct']}/{result['planned']}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "start", "score", "harness"])
    parser.add_argument("--results-dir", type=Path, default=RESULTS, help="回执、回答与评分目录")
    args = parser.parse_args()
    results_dir = args.results_dir.resolve()
    venv = official.CACHE / "venv"
    if venv.is_dir() and Path(sys.prefix) != venv:
        os.execv(str(venv / "bin/python"), [str(venv / "bin/python"), __file__, *sys.argv[1:]])
    if args.action == "prepare":
        return official.prepare()
    if args.action == "harness":
        check_endpoint()
        results_dir.mkdir(exist_ok=True)
        with (results_dir / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            row, = run_batch("harness", read(HERE / "harness-check.json"), results_dir)
            verify_models([row])
            digest = hashlib.sha256(b"bravo\n").hexdigest()
            results = row.get("tool_results", [])
            if (row["answer_status"] != "ready" or digest not in row["answer"]
                    or not {"write", "edit", "read", "bash"} <= {t["name"] for t in results if not t["error"]}
                    or not any(t["name"] == "read" and t["has_bravo"] for t in results)
                    or not any(t["name"] == "bash" and digest in t["digests"] for t in results)):
                raise ValueError("文件工具补查缺少成功回执、修改后的文件内容或正确摘要")
            print("工作区 write/edit/read/bash 的执行和摘要均已核验", flush=True)
        return
    official.sources()
    cases, refs = frozen_inputs()
    api = official.Benchmarks()
    if args.action == "score":
        rows = [r for batch in ("pilot", "main") for r in read(results_dir / f"{batch}.answers.json")]
        return score(assemble(cases, rows), refs, api, results_dir)
    check_endpoint()
    results_dir.mkdir(exist_ok=True)
    with (results_dir / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        probes = read(HERE.parents[1] / "examples/deepseek/cases.json")
        probe, = run_batch("probe", probes, results_dir)
        verify_probe(probe)
        pilot = run_batch("pilot", cases[:1], results_dir)
        verify_models(pilot)
        r = pilot[0]
        if r["state"] != "completed" or r["answer_status"] != "ready" or not r["answer"]:
            raise RuntimeError("首题缺少完整回答，请核对本次回执与归档")
        official.score(pilot, {r["id"]: refs[r["id"]]}, api)
        print(f"首题已回收，归档非空 thinking 块 {r['thinking_blocks']} 个", flush=True)
        if r["thinking_levels"] != ["max"]:
            raise RuntimeError("首题实际思考档位与指定 max 不符")
        main_rows = run_batch("main", cases[1:], results_dir)
        score(assemble(cases, pilot + main_rows), refs, api, results_dir)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
