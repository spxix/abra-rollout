#!/usr/bin/env python3
"""Local Harbor 0.25 Offline Docker Rollout Runner (`ds_flash_1214_gateway` + `AbraNext` general-mode tools).

Architecture (mirrors `abra-rollout` / `AbraNext` general DinD two-layer isolation):
1. Loads the `ds_flash_1214_gateway` (`deepseek-v4.1-flash-1214`) specification from `configs/models.json`
   (when running inside `abra-rollout/general-rollout`) or built-in defaults (when running standalone),
   and loads credentials from `/SPXvePFS/users/wndai/llm-gateway/credential.env` (in-memory only, never logged).
2. Starts the Harbor 0.25 `environment` Docker container with `--network=none` (`WORKDIR=/app/repo`).
3. Runs the outer `deepseek-v4.1-flash-1214` agent loop with `X-Digest-Session-ID` affinity,
   `stream=True`, verbatim `reasoning_content` + `tool_calls` multi-turn replay, and the 4
   `AbraNext` general-mode tools (`read`, `bash`, `edit`, `write`) bridged via `docker exec -i -u agent`.
4. After `stop` (or `max_turns` / `rollout_timeout_sec`), executes `/opt/task/collect.sh` as `root` inside the
   environment container, extracts `/logs/artifacts/model.patch` via `docker cp` (zero host volume bind mounts),
   tears down the environment container, and grades `model.patch` inside a fresh `--network=none` Harbor 0.25
   `verifier` container (`bash /tests/test.sh`).
"""

from __future__ import annotations

import argparse
import base64
import collections
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_CANDIDATE_MODELS_SPEC_PATHS = (
    _HERE / "configs" / "models.json",
    _HERE / "general-rollout" / "configs" / "models.json",
    _HERE.parent / "configs" / "models.json",
)
DEFAULT_CRED_PATH = Path(
    os.environ.get("SPX_LLM_CRED_PATH", "/SPXvePFS/users/wndai/llm-gateway/credential.env")
)
DEFAULT_PROVIDER_KEY = "ds_flash_1214_gateway"
_FALLBACK_MODEL_ENTRY: dict[str, Any] = {
    "id": "deepseek-v4.1-flash-1214",
    "reasoning": True,
    "thinkingLevelMap": {"max": "max"},
    "compat": {
        "requiresReasoningContentOnAssistantMessages": True,
        "maxTokensField": "max_tokens",
    },
    "samplingParams": {"temperature": 1.0, "top_p": 1.0},
    "maxTokens": 262144,
    "contextWindow": 400000,
}


def _resolve_model_entry(provider_key: str = DEFAULT_PROVIDER_KEY) -> dict[str, Any]:
    for cand in _CANDIDATE_MODELS_SPEC_PATHS:
        if cand.is_file():
            specs = json.loads(cand.read_text(encoding="utf-8"))
            prov = (specs.get("providers") or {}).get(provider_key)
            if prov and prov.get("models"):
                return dict(prov["models"][0])
    if provider_key == DEFAULT_PROVIDER_KEY:
        return dict(_FALLBACK_MODEL_ENTRY)
    raise FileNotFoundError(f"Provider {provider_key!r} not found in models.json")


def _load_gateway_spec_and_creds(
    cred_path: Path | None = None,
    provider_key: str = DEFAULT_PROVIDER_KEY,
) -> tuple[str, str, dict[str, Any]]:
    model_entry = _resolve_model_entry(provider_key)
    cpath = cred_path or DEFAULT_CRED_PATH

    env_vars: dict[str, str] = {}
    for raw in cpath.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            env_vars[k.strip()] = v.strip().strip('"').strip("'")
    api_key = env_vars.get("api_key") or env_vars.get("SPX_LLM_API_KEY") or env_vars.get("OPENAI_API_KEY") or ""
    if not api_key:
        raise RuntimeError(f"Missing API key in {cpath}")
    base_url = (env_vars.get("base_url") or "https://llm-gw-pre.simplexfoundry.com/v1").rstrip("/")
    return base_url, api_key, model_entry


ABRANEXT_GENERAL_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Execute a bash command in /app/repo inside the offline task container.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command string to execute."},
                    "timeout": {"type": "integer", "description": "Optional timeout in seconds (default 180)."},
                },
                "required": ["command"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a UTF-8 file from /app/repo (relative or absolute path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to /app/repo or absolute."},
                    "offset": {"type": "integer", "description": "1-indexed starting line number (optional)."},
                    "limit": {"type": "integer", "description": "Maximum number of lines to return (optional)."},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": "Replace exact text `oldText` with `newText` in a file under /app/repo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to /app/repo or absolute."},
                    "oldText": {"type": "string", "description": "Exact existing substring to replace (must match uniquely)."},
                    "newText": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "oldText", "newText"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": "Create or overwrite a file under /app/repo with `content`.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to /app/repo or absolute."},
                    "content": {"type": "string", "description": "Full file text to write."},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are an expert autonomous software engineering agent running in an offline Linux container (/app/repo). "
    "Use `read`, `bash`, `edit`, and `write` to inspect the codebase, implement all required fixes cleanly, "
    "and verify your work with tests before finishing. Do not modify or delete existing tests solely to force a pass; "
    "an independent hidden verifier will grade your production code changes against `/app/repo`."
)


def _stream_turn(
    base_url: str,
    api_key: str,
    model_entry: dict[str, Any],
    session_id: str,
    messages: list[dict[str, Any]],
    reasoning_effort: str,
    *,
    turn_wall_timeout_sec: float = 360.0,
    deadline_monotonic: float | None = None,
) -> dict[str, Any]:
    sampling = model_entry.get("samplingParams") or {"temperature": 1.0, "top_p": 1.0}
    body = {
        "model": model_entry["id"],
        "messages": messages,
        "tools": ABRANEXT_GENERAL_TOOLS,
        "reasoning_effort": reasoning_effort,
        "temperature": sampling.get("temperature", 1.0),
        "top_p": sampling.get("top_p", 1.0),
        "max_tokens": max(int(model_entry.get("maxTokens", 262144)), 262144),
        "stream": True,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")

    overall_deadline = time.monotonic() + turn_wall_timeout_sec
    if deadline_monotonic is not None:
        overall_deadline = min(overall_deadline, deadline_monotonic)

    last_exc: Exception | None = None
    for attempt in range(4):
        now = time.monotonic()
        rem = overall_deadline - now
        if rem <= 3.0:
            raise TimeoutError(f"Rollout LLM turn exceeded wall-clock deadline ({turn_wall_timeout_sec}s)")
        t_turn = now
        sock_timeout = max(5.0, min(180.0, rem))
        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "X-Digest-Session-ID": session_id,
            },
            method="POST",
        )
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tcalls_by_idx: dict[int, dict[str, Any]] = {}
        finish_reason = ""
        try:
            with urllib.request.urlopen(req, timeout=sock_timeout) as resp:
                for raw_line in resp:
                    if time.monotonic() > overall_deadline:
                        resp.close()
                        raise TimeoutError("Rollout LLM stream exceeded turn/rollout wall-clock deadline")
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload_s = line[5:].strip()
                    if payload_s == "[DONE]" or not payload_s:
                        continue
                    chunk = json.loads(payload_s)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    ch = choices[0]
                    delta = ch.get("delta") or {}
                    if delta.get("reasoning_content"):
                        reasoning_parts.append(delta["reasoning_content"])
                    if delta.get("content"):
                        content_parts.append(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0))
                        cur = tcalls_by_idx.setdefault(
                            idx,
                            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                        )
                        if tc.get("id"):
                            cur["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            cur["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            cur["function"]["arguments"] += fn["arguments"]
                    if ch.get("finish_reason"):
                        finish_reason = ch["finish_reason"]

            ordered_tcalls = [tcalls_by_idx[i] for i in sorted(tcalls_by_idx)]
            for idx, tc in enumerate(ordered_tcalls):
                if not tc["id"]:
                    tc["id"] = f"call_{uuid.uuid4().hex[:16]}_{idx}"
            msg: dict[str, Any] = {
                "role": "assistant",
                "content": "".join(content_parts) or "",
                "reasoning_content": "".join(reasoning_parts) or "",
            }
            if ordered_tcalls:
                msg["tool_calls"] = ordered_tcalls
            return {
                "message": msg,
                "finish_reason": finish_reason,
                "elapsed_sec": round(time.monotonic() - t_turn, 2),
            }
        except Exception as exc:
            last_exc = exc
            print(f"[rollout] LLM turn attempt {attempt+1}/4 error: {type(exc).__name__}: {exc}", flush=True)
            if isinstance(exc, TimeoutError) and (overall_deadline - time.monotonic()) <= 5.0:
                raise
            if attempt == 3 or (overall_deadline - time.monotonic()) <= 8.0:
                if isinstance(exc, TimeoutError):
                    raise
                raise RuntimeError(f"Rollout LLM request failed: {type(exc).__name__}") from None
            time.sleep(min(3 * (attempt + 1), max(0.1, overall_deadline - time.monotonic() - 3.0)))
    raise last_exc or RuntimeError("Unreachable")


def _exec_in_container(
    container_name: str,
    py_code: str,
    payload: dict[str, Any],
    *,
    user: str = "agent",
    timeout: int = 180,
) -> str:
    b64 = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    try:
        proc = subprocess.run(
            ["docker", "exec", "-i", "-u", user, "-w", "/app/repo", container_name, "python3", "-c", py_code],
            input=b64,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        return out[:32768]
    except subprocess.TimeoutExpired:
        return f"Error: Tool timed out after {timeout}s"


_CONTAINER_TOOL_DISPATCH_PY = r"""
import base64, json, os, pathlib, subprocess, sys

raw_b64 = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read().strip()
req = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
tool = req["tool"]
args = req["args"]
cwd = pathlib.Path("/app/repo")

def resolve_p(raw):
    p = pathlib.Path(raw)
    if not p.is_absolute():
        p = (cwd / p).resolve()
    else:
        p = p.resolve()
    return p

try:
    if tool == "read":
        p = resolve_p(args["path"])
        if not p.is_file():
            print(f"Error: File does not exist: {p}")
            sys.exit(0)
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(0, int(args.get("offset") or 1) - 1)
        lim = int(args.get("limit") or min(len(lines), 400))
        stop = min(len(lines), start + lim)
        out = "\n".join(f"{i+1}: {lines[i]}" for i in range(start, stop))
        if stop < len(lines):
            out += f"\n[Continue reading at offset {stop + 1} (total {len(lines)} lines)]"
        print(out)
    elif tool == "write":
        p = resolve_p(args["path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(args["content"], encoding="utf-8")
        print(f"Wrote {len(args['content'])} chars to {p}")
    elif tool == "edit":
        p = resolve_p(args["path"])
        if not p.is_file():
            print(f"Error: File does not exist: {p}")
            sys.exit(0)
        src = p.read_text(encoding="utf-8")
        old = args["oldText"]
        new = args["newText"]
        cnt = src.count(old)
        if cnt == 0:
            print(f"Error: oldText not found in {p}")
        elif cnt > 1:
            print(f"Error: oldText matched {cnt} times in {p}; provide more surrounding context")
        else:
            p.write_text(src.replace(old, new, 1), encoding="utf-8")
            print(f"Edited {p} successfully")
    elif tool == "bash":
        t = int(args.get("timeout") or 180)
        r = subprocess.run(
            ["bash", "-lc", args["command"]],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=t,
        )
        out = (r.stdout or "") + (("\n" + r.stderr) if r.stderr else "")
        if len(out) > 30000:
            out = out[-30000:] + "\n[Output truncated to last 30000 chars]"
        print(out)
        if r.returncode != 0:
            print(f"\n[Command exited with code {r.returncode}]")
except Exception as e:
    print(f"Tool execution error: {type(e).__name__}: {e}")
"""


def run_task_rollout(
    outer_task_dir: Path,
    out_dir: Path,
    *,
    reasoning_effort: str = "high",
    max_turns: int = 35,
    rollout_timeout_sec: float = 1200.0,
    turn_timeout_sec: float = 360.0,
    cred_path: Path | None = None,
    provider_key: str = DEFAULT_PROVIDER_KEY,
    cleanup_images: bool = True,
) -> dict[str, Any]:
    base_url, api_key, model_entry = _load_gateway_spec_and_creds(cred_path=cred_path, provider_key=provider_key)
    slug = outer_task_dir.name
    inner_dir = outer_task_dir / slug
    cfg = tomllib.loads((inner_dir / "task.toml").read_text(encoding="utf-8"))
    instruction = (inner_dir / "instruction.md").read_text(encoding="utf-8")

    out_dir.mkdir(parents=True, exist_ok=True)
    env_img = f"recon-env-{slug}:rollout"
    ver_img = f"recon-ver-{slug}:rollout"

    print(f"[rollout:{slug}] Building Harbor environment & verifier images...", flush=True)
    subprocess.run(["docker", "build", "-q", "-t", env_img, str(inner_dir / "environment")], check=True, timeout=300)
    subprocess.run(["docker", "build", "-q", "-t", ver_img, str(inner_dir / "tests")], check=True, timeout=300)

    run_uuid = str(uuid.uuid4())
    session_id = str(uuid.uuid4())
    cname = f"abra_rollout_{slug}_{run_uuid[:8]}"
    artifacts_host = out_dir / "artifacts"
    verifier_host = out_dir / "verifier"
    for d in (artifacts_host, verifier_host):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()
    rollout_deadline = t0 + rollout_timeout_sec
    container_ttl = max(300, int(rollout_timeout_sec) + 180)
    try:
        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                cname,
                "--network=none",
                "--memory=4g",
                "--cpus=2",
                env_img,
                "sleep",
                str(container_ttl),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=60,
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": instruction},
        ]
        tool_counter: collections.Counter[str] = collections.Counter()
        turns_completed = 0
        stop_reason = "max_turns"

        try:
            for turn in range(1, max_turns + 1):
                rem = rollout_deadline - time.monotonic()
                if rem <= 5.0:
                    stop_reason = "wall_clock_timeout"
                    print(
                        f"[rollout:{slug}] Wall-clock timeout ({rollout_timeout_sec}s) reached before turn {turn}; collecting partial work.",
                        flush=True,
                    )
                    break
                try:
                    res = _stream_turn(
                        base_url,
                        api_key,
                        model_entry,
                        session_id,
                        messages,
                        reasoning_effort,
                        turn_wall_timeout_sec=turn_timeout_sec,
                        deadline_monotonic=rollout_deadline,
                    )
                except TimeoutError as exc:
                    stop_reason = "wall_clock_timeout"
                    print(
                        f"[rollout:{slug}] Turn {turn:02d} hit wall-clock timeout ({exc}); collecting partial work.",
                        flush=True,
                    )
                    break
                amsg = res["message"]
                messages.append(amsg)
                turns_completed = turn
                tcalls = amsg.get("tool_calls") or []
                print(
                    f"[rollout:{slug}] Turn {turn:02d} ({res.get('elapsed_sec', 0)}s): finish={res['finish_reason']} "
                    f"think={len(amsg.get('reasoning_content') or '')}c tool_calls={[tc['function']['name'] for tc in tcalls]}",
                    flush=True,
                )
                if not tcalls:
                    stop_reason = res["finish_reason"] or "stop"
                    break

                for tc in tcalls:
                    rem_tool = rollout_deadline - time.monotonic()
                    if rem_tool <= 3.0:
                        stop_reason = "wall_clock_timeout"
                        break
                    fn_name = tc["function"]["name"]
                    tool_counter[fn_name] += 1
                    try:
                        fn_args = json.loads(tc["function"]["arguments"] or "{}")
                    except Exception as exc:
                        tool_out = f"Error parsing JSON tool arguments: {exc}"
                    else:
                        if fn_name not in {"bash", "read", "edit", "write"}:
                            tool_out = f"Error: Unknown tool {fn_name!r}"
                        else:
                            t_lim = int(fn_args.get("timeout") or 180) if fn_name == "bash" else 60
                            capped_t = int(min(max(t_lim, 10), 300, max(5.0, rem_tool)))
                            tool_out = _exec_in_container(
                                cname,
                                _CONTAINER_TOOL_DISPATCH_PY,
                                {"tool": fn_name, "args": fn_args},
                                user=cfg.get("agent", {}).get("user", "agent"),
                                timeout=capped_t + 5,
                            )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": tool_out or "(empty output)",
                        }
                    )
                if stop_reason == "wall_clock_timeout":
                    break

            subprocess.run(
                ["docker", "exec", "-u", "root", cname, "bash", "/opt/task/collect.sh"],
                check=True,
                timeout=120,
            )
            subprocess.run(
                ["docker", "cp", f"{cname}:/logs/artifacts/.", str(artifacts_host)],
                check=True,
                timeout=60,
            )
        finally:
            subprocess.run(
                ["docker", "rm", "-f", cname],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )

        solve_sec = round(time.monotonic() - t0, 2)
        patch_file = artifacts_host / "model.patch"
        patch_bytes = patch_file.stat().st_size if patch_file.is_file() else 0

        # Run independent Harbor 0.25 separate verifier container (--network=none, hard bounded timeout)
        t_ver = time.monotonic()
        vname = f"abra_ver_{slug[:27]}_{run_uuid[:8]}"
        ver_timeout = int(cfg.get("verifier", {}).get("timeout_sec", 300) or 300)
        ver_timeout = min(max(ver_timeout, 60), 360)
        try:
            subprocess.run(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    vname,
                    "--network=none",
                    "--memory=4g",
                    "--cpus=2",
                    ver_img,
                    "sleep",
                    str(ver_timeout + 60),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=60,
            )
            subprocess.run(
                ["docker", "exec", "-u", "root", vname, "mkdir", "-p", "/logs/artifacts", "/logs/verifier"],
                check=True,
                timeout=30,
            )
            subprocess.run(
                ["docker", "cp", f"{artifacts_host}/.", f"{vname}:/logs/artifacts/"],
                check=True,
                timeout=60,
            )
            subprocess.run(
                ["docker", "exec", "-u", "root", vname, "bash", "/tests/test.sh"],
                check=True,
                timeout=ver_timeout,
            )
            subprocess.run(
                ["docker", "cp", f"{vname}:/logs/verifier/.", str(verifier_host)],
                check=True,
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            (verifier_host / "reward.json").write_text('{"reward": 0, "all_pass": 0, "score": 0}\n', encoding="utf-8")
            (verifier_host / "reward_detail.json").write_text('{"outcome": "verifier_timeout"}\n', encoding="utf-8")
        finally:
            subprocess.run(
                ["docker", "rm", "-f", vname],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        verify_sec = round(time.monotonic() - t_ver, 2)
    finally:
        if cleanup_images:
            subprocess.run(
                ["docker", "rmi", "-f", env_img, ver_img],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    reward_data = json.loads((verifier_host / "reward.json").read_text(encoding="utf-8"))
    detail_data = json.loads((verifier_host / "reward_detail.json").read_text(encoding="utf-8"))

    # Persist full trajectory & rollout receipt (zero credentials included)
    (out_dir / "trajectory.json").write_text(json.dumps(messages, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    receipt = {
        "task_slug": slug,
        "run_uuid": run_uuid,
        "digest_session_id": session_id,
        "model": model_entry["id"],
        "service_spec": provider_key,
        "reasoning_effort": reasoning_effort,
        "turns": turns_completed,
        "stop_reason": stop_reason,
        "tool_calls": dict(tool_counter),
        "patch_bytes": patch_bytes,
        "solve_elapsed_sec": solve_sec,
        "verify_elapsed_sec": verify_sec,
        "reward": reward_data,
        "verifier_outcome": detail_data.get("outcome"),
    }
    (out_dir / "rollout_receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[rollout:{slug}] RESULT -> {json.dumps(receipt, ensure_ascii=False)}", flush=True)
    return receipt


def main() -> int:
    ap = argparse.ArgumentParser(description="Run local Harbor 0.25 offline Docker rollouts via LLM gateway.")
    ap.add_argument("--tasks-root", default="/SPXvePFS/users/wndai/openrouter/tasks")
    ap.add_argument("--output-root", default="/SPXvePFS/users/wndai/openrouter/work/rollouts")
    ap.add_argument("--provider", default=DEFAULT_PROVIDER_KEY)
    ap.add_argument("--cred-path", default="")
    ap.add_argument("--effort", default="high", choices=["low", "high", "max"])
    ap.add_argument("--max-turns", type=int, default=35)
    ap.add_argument("--keep-images", action="store_true")
    ap.add_argument("slugs", nargs="+")
    args = ap.parse_args()

    cred_p = Path(args.cred_path) if args.cred_path else None
    results = []
    for slug in args.slugs:
        tdir = Path(args.tasks_root) / slug
        odir = Path(args.output_root) / slug
        results.append(
            run_task_rollout(
                tdir,
                odir,
                reasoning_effort=args.effort,
                max_turns=args.max_turns,
                cred_path=cred_p,
                provider_key=args.provider,
                cleanup_images=not args.keep_images,
            )
        )
    print("\n=== ROLLOUT SUMMARY ===")
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
