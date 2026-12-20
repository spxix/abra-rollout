"""Exercise the actual SDK loops with synthetic SSE, fixed actions and no external model."""

import hashlib
import importlib.metadata
import json
import os
import runpy
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[3] / ".codex/worktrees"
SRC = WORK / "task-25-genv1-harness/AbraNext"
PI = WORK / "task-13-omni/AbraNext"
G = SRC / "packages/pi/abra-core/general"
MODELS = ["deepseek-v4.1-flash-1214", "deepseek-v4.1-flash-1214-genv1-genbiov1"]
TEST = "Return 42 after testing the local action. " + "Reference text. " * 100
TOKEN = "synthetic"
os.environ.update(MSWEA_SILENT_STARTUP="1")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        case = self.server.case
        h, model = case["h"], case["model"]
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert q["model"] == model and q["reasoning_effort"] == "max"
        assert q["stream"] and q["stream_options"]["include_usage"]
        assert not set(q) & {"temperature", "top_p", "top_k"}
        assert self.headers["Authorization"] == "Bearer " + TOKEN
        messages = q["messages"]
        tools = sorted(t["function"]["name"] for t in q.get("tools", []))
        assert tools == (
            [
                "edit_file",
                "manage_task",
                "read_file",
                "run_command",
                "update_steps",
                "write_file",
            ]
            if h == "agy"
            else ["bash"]
        )
        if not case["calls"]:
            assert TEST in str(messages)
            if h == "dsh":
                assert "/testbed" in str(messages) and "/tmp/tmp" not in str(messages)
        cp = (
            q.get("tool_choice") == "none"
            or "CHECKPOINT COMPACTION" in str(messages[-1])
            or "Write a continuation summary" in str(messages[-1])
        )
        limit = q["max_completion_tokens"]
        assert limit == (16384 if h == "agy" and cp else 65536)
        case["calls"].append([cp, limit])
        i = len(case["calls"])
        assert i <= 6
        if i == 2:
            assert any(
                v.get("reasoning_content", "").startswith("think") for v in messages
            )
            assert any(
                v["role"] == "tool" and case["answer"] in str(v["content"])
                for v in messages
            )
        if i == 4 and h == "mini":
            from minisweagent.context._utils import estimate_tokens

            case["observed_increment"] = estimate_tokens(messages[-2 if cp else -1])
        if i == 4 and h == "dsh" and not cp:
            assert (
                messages[-1]["content"]
                == case["answer"] + "\n[Command finished with exit code 0]"
            )
        if cp:
            assert i == 4
        if i == 5:
            assert "synthetic checkpoint" in str(messages)
        if cp:
            reply = {"content": "synthetic checkpoint"}
        elif i <= 3 or h == "mini":
            cmd = (
                "printf " + case["answer"]
                if i <= 3
                else "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
            )
            args = (
                {
                    "CommandLine": cmd,
                    "WaitMsBeforeAsync": 1000,
                    "toolSummary": "Test controlled output",
                }
                if h == "agy"
                else {"command": cmd}
            )
            reply = {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_" + str(i),
                        "type": "function",
                        "function": {
                            "name": "run_command" if h == "agy" else "bash",
                            "arguments": json.dumps(args),
                        },
                    }
                ]
            }
        else:
            reply = {"content": "42"}
        reasoning = "think" + ("x" * 108000 if h == "dsh" and i <= 2 else "")
        total = case["usage"] if i == 3 else 30000 * i
        output = 27010 if len(reasoning) > 100 else 20
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def chunk(delta, finish=None):
            d = {
                "model": model,
                "id": "fixture",
                "choices": [{"delta": delta, "index": 0, "finish_reason": finish}],
                "usage": {
                    "prompt_tokens": total - output,
                    "completion_tokens": output,
                    "total_tokens": total,
                },
            }
            self.wfile.write(b"data: " + json.dumps(d).encode() + b"\n\n")

        chunk({"role": "assistant", "reasoning_content": reasoning})
        chunk(reply)
        chunk({}, "tool_calls" if "tool_calls" in reply else "stop")
        self.wfile.write(b"data: [DONE]\n\n")


def run(server, cli, h, model, usage, answer):
    server.case = case = {
        "h": h,
        "model": model,
        "usage": usage,
        "calls": [],
        "answer": answer,
    }
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = folder
        mock = home / "docker"
        mock.write_text("""#!/bin/bash
if [ "$3" = "-it" ]; then exec bash --noprofile --norc -i; fi
case "${!#}" in
 "printf a") printf a ;;
 "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT") echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT ;;
 *) exit 1 ;;
esac
""")
        mock.chmod(0o700)
        native = runpy.run_path(str(G / "native.py"))
        tags = []
        native["Bridge"].exchange.__globals__["emit"] = lambda tag, **d: tags.append(
            (tag, d)
        )
        cfg = {
            "harness": h,
            "model": model,
            "text": TEST,
            "user": "root",
            "image_user": "root",
            "id": "a" * 64,
            "cwd": "/testbed",
            "apiKey": TOKEN,
            "url": f"http://127.0.0.1:{server.server_port}/v1",
        }
        b = native["Bridge"](cfg)
        if h == "agy":
            mod = runpy.run_path(str(G / "agy.py"))
            (home / "agy").symlink_to(cli)
            with subprocess.Popen(
                [
                    "timeout",
                    "25",
                    sys.executable,
                    "-I",
                    "-u",
                    "-c",
                    mod["INSIDE"],
                    folder,
                ],
                stdin=-1,
                stdout=-1,
                stderr=-3,
                cwd=folder,
                env={"PATH": "/usr/bin:/bin"},
            ) as p:
                try:
                    outcome = mod["conduit"](
                        p, b, cfg, ["command(printf " + answer + ")"]
                    )
                finally:
                    if p.poll() is None:
                        p.terminate()
        else:
            f = native[h]
            f.__globals__["DOCKER"] = str(mock)
            outcome = f(cfg, b, home)
        assert outcome in ("Submitted", "completed") and not b.fatal
        assert [
            [v["checkpoint"], v["output_limit"]] for k, v in tags if k == "request"
        ] == case["calls"]
        assert sum(k == "first" for k, v in tags) == len(case["calls"])
        cp = case["calls"][3][0]
        assert len(case["calls"]) == 4 + int(cp)
        print(
            h,
            model[-5:],
            usage,
            answer[:12],
            case.get("observed_increment"),
            cp,
            file=sys.stderr,
            flush=True,
        )
        return {
            "usage": usage,
            "summary": cp,
            "calls": len(case["calls"]),
            "summary_cap": case["calls"][3][1] if cp else None,
            "tool_result": True,
            "reasoning_replayed": True,
            "continuation_verified": cp,
            "increment": case.get("observed_increment"),
        }


def matrix(cli):
    import minisweagent

    assert (
        sha(cli)
        == json.loads((HERE.parent / "checks/agy-fixture.json").read_text())["binary"]
    )
    lib = (
        PI
        / "node_modules/@earendil-works/pi-coding-agent/dist/core/compaction/compaction.js"
    )
    js = """const mod=await import(process.argv[1]);console.log(JSON.stringify([303615,303616,303617].map(n=>mod.shouldCompact(n,320000,mod.DEFAULT_COMPACTION_SETTINGS))))"""
    pi = json.loads(
        subprocess.check_output(["node", "--input-type=module", "-e", js, str(lib)])
    )
    assert pi == [False, False, True]
    versions = {
        k: importlib.metadata.version(k)
        for k in (
            "deepseek-harness-sdk",
            "deepseek-harness-runtime-bin",
            "mini-swe-agent",
        )
    }
    assert list(versions.values()) == ["0.3.0rc2", "0.3.0rc2", "3.1.0"]
    versions["agy"] = subprocess.check_output([cli, "--version"], text=True).strip()
    assert versions["agy"] == "1.6.1"
    report = {
        "versions": versions,
        "files": {
            p.name: sha(p)
            for p in (
                cli,
                lib,
                G / "native.py",
                G / "agy.py",
                G / "native.ts",
                Path(minisweagent.package_dir) / "config/mini.yaml",
            )
        },
        "pi": pi,
        "models": {},
    }
    with HTTPServer(("127.0.0.1", 0), Mock) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for model in MODELS:
            x = report["models"][model] = {}
            for h, inc, answer in [
                ("dsh", 18, "a"),
                ("mini", None, "a"),
                ("agy", 24, "fixture_ok"),
                ("agy", 63, "f" * 128),
            ]:
                if inc is None:
                    inc = run(server, cli, h, model, 280000, answer)["increment"]
                rows = [
                    run(server, cli, h, model, n - inc, answer)
                    for n in (303616, 303617)
                ]
                assert [r["summary"] for r in rows] == [False, True]
                if h == "mini":
                    assert all(r["increment"] == inc for r in rows)
                x[h + str(len(answer))] = {
                    "output_chars": len(answer),
                    "increment": inc,
                    "tests": rows,
                }
        server.shutdown()
    return report


if __name__ == "__main__":
    print(json.dumps(matrix(Path(sys.argv[1]).resolve()), indent=2))
