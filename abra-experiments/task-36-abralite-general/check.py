"""Synthetic ACP round trip with a loopback provider and an in-memory Docker transport."""

import base64, time, json, os, subprocess, sys, tempfile, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[2]
LITE = ROOT.parent / "AbraLite"
sys.path.insert(0, str(ROOT / "general-rollout"))
from training import reader, occ_gate, segments
from training.occ import ingest, line
from core.files import sha

# No production hooks. Intercept only the container boundary inside the test process.
STUB = """
import {DockerGuest} from './packages/pi/abra-core/general/dind.ts';
import {writeFile, readFile, mkdir} from 'node:fs/promises';
import {dirname} from 'node:path';
Object.assign(DockerGuest.prototype,{
  async start(_image,cwd,_limits,_net,_expected,dir){
    this.files.exists=async()=>false;
    this.commands.run=async cmd=>({stdout:cmd.includes('overcommit_memory')?'1':'/bin'});
    this.files.read=async path=>readFile(path);
    this.files.makeDir=async path=>mkdir(path,{recursive:true});
    this.files.write=async (path,data)=>writeFile(path,data);
    return {user:'1001',path:'/bin',cwd};
  },
  async checkContext(){}, async sample(){},
  async shell(_cmd,_opts,_stop,stream){
    stream(Buffer.from("START\\n"+("x".repeat(100)+"\\n").repeat(700)+"\\nEND"));
    return {exitCode:0};
  },
  async kill(){return true;}
});
"""
SUMMARY = "\n".join(
    "## " + h + "\nchecked"
    for h in [
        "Goal & Constraints",
        "Verified Facts & Exact Values",
        "Progress & Workspace Artifacts",
        "Dead Ends & Ruled-out Paths",
        "Pending Work & Exact Next Steps",
        "Memory & References",
    ]
)


def readback(rows, root):
    gated = occ_gate.check_structural_track(rows)
    if not gated["ok"]:
        return gated
    ms, tools, trace = reader.project(rows)
    parts, _ = segments.split(rows, ms, tools, trace)
    return roundtrip(gated, root, ms, tools, parts)


def roundtrip(gated, root, ms, tools, parts):
    assert occ_gate._whole_from_parts(parts) == ms
    info = dict(gated["info"], name="task36", segments=[])
    raw = b""
    for i, (msgs, lo, start, end, *extra) in enumerate(parts):
        offered = extra[0] if extra else tools
        rid = reader.fingerprint([msgs, offered])
        info["segments"].append(
            dict(
                segment=i,
                retained_from=lo,
                target_start=start,
                target_end=end,
                id=rid,
                tools_changed=bool(extra),
                original_id=info["source"]["id"],
            )
        )
        raw += line(dict(id=rid, dataset=info["name"], messages=msgs, tools=offered))
    track = root / "segments.jsonl"
    track.write_bytes(raw)
    [(_, whole, _, records)] = ingest.tracks(dict(file=track, sha256=sha(raw), records=[info]))
    assert ms == whole and b"".join(map(line, records)) == gated["raw"]
    ingest.audit(info, whole, tools, {info["source"]["id"]: gated["events"]})
    return gated


def run(root, mode):
    tools = mode in ("tools", "fold", "compact", "guard")
    files = {"instruction.md": b"check", "system_prompt.md": b"Exact fixture"}
    spec = dict(
        mode="solve",
        execution_env="dind" if tools else "local",
        tools=["bash", "read", "write"] if tools else [],
        instance_id="fixture",
        cwd="/app" if tools else "/workspace/work",
        artifact_mode="final_message",
        prompt_sha256=sha(files["instruction.md"]),
        system_prompt_sha256=sha(files["system_prompt.md"]),
        timeout_sec=60,
    )
    if tools:
        spec.update(
            image="example.org/task@sha256:" + "a" * 64,
            limits={"cpu": 2, "memory_mib": 8192},
            allow_internet=False,
            enable_subagent=True,
        )
        if mode == "guard":
            spec.update(timeout_sec=8, enable_subagent=False)
    elif mode == "image":
        files["pixel.png"] = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        spec.update(
            images=[
                dict(
                    filename="pixel.png",
                    mime_type="image/png",
                    sha256=sha(files["pixel.png"]),
                )
            ]
        )
    else:
        turns = ["second"] if mode == "closed" else [str(i) for i in range(2, 8)]
        files["followups.json"] = json.dumps(turns).encode()
        spec["followups"] = dict(
            sha256=sha(files["followups.json"]), turns=[sha(x.encode()) for x in turns]
        )
    files["task_spec.json"] = json.dumps(spec).encode()
    for d in ["inputs", "work", "home"]:
        (root / d).mkdir()
    for k, v in files.items():
        (root / "inputs" / k).write_bytes(v)
    if mode != "closed":
        (root / "work/.pi").mkdir()
        (root / "work/.pi/settings.json").write_text(
            json.dumps(dict(compaction=dict(keepRecentTokens=10)))
        )
    requests = []
    turn = 0
    memory = None
    summaries = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            nonlocal turn, memory, summaries
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(request)
            ms = request["messages"]
            last = str(ms[-1]["content"])
            names = [x["function"]["name"] for x in request.get("tools", [])]
            summary = (
                "structured handoff" in last or "6 English section" in last or "<conversation>" in last
            )
            child = "delegated subagent" in str(ms[0])
            delta = dict(role="assistant", reasoning_content=f"checked {len(requests)}")
            tokens = 200
            if summary:
                summaries += 1
                delta.update(
                    content="" if mode in ("fallback", "no_fallback") and summaries == 1 else SUMMARY
                )
            elif child:
                assert names == ["read"], names
                delta.update(content="child result")
            else:
                turn += 1
                assert str(ms[0]["content"]).startswith("Exact fixture")
                if mode == "guard":
                    if turn == 1:
                        time.sleep(7)
                        return
                    assert (
                        ms[0] == requests[0]["messages"][0] and request["tools"] == requests[0]["tools"]
                    )
                    assert "Time notice" in last and turn == 2
                    assert (
                        json.loads((root / "work/outputs/sandbox_receipt.json").read_text())["status"]
                        == "running"
                    )
                    delta.update(content="resumed")
                elif not tools:
                    assert not names and ms[0]["content"] == "Exact fixture"
                    if mode in ("dialogue", "fallback", "no_fallback") and turn == 5:
                        tokens = 100000
                    if mode == "image":
                        assert "data:image/png;base64," in last
                    delta.update(content=f"closed answer {turn}")
                elif turn <= 6:
                    import re

                    memory = re.search(r"`([^`]+/memory/INDEX.md)`", ms[0]["content"])[1]
                    if turn == 1:
                        name, args = "write", dict(path=memory, content="anchor")
                    elif turn == 2:
                        assert Path(memory).read_text() == "anchor"
                        name, args = "bash", dict(command="fixture")
                    elif turn == 3:
                        path = next(Path(memory).parents[1].glob("spill/*"))
                        assert (
                            str(path) in last
                            and path.read_bytes() == b"START\n" + (b"x" * 100 + b"\n") * 700 + b"\nEND"
                        )
                        name, args = "read", dict(path=str(path), offset=703)
                    elif turn == 4:
                        assert "END" in last
                        name, args = (
                            "subagent",
                            dict(task="check child", tools=["read"]),
                        )
                    else:
                        if turn == 5:
                            assert "child result" in last
                            if mode == "compact":
                                tokens = 100000
                        if mode == "fold" and turn == 6:
                            tokens = 95400
                        name, args = "read", dict(path=memory)
                    delta.update(
                        tool_calls=[
                            dict(
                                index=0,
                                id=f"call{turn}",
                                type="function",
                                function=dict(name=name, arguments=json.dumps(args)),
                            )
                        ]
                    )
                else:
                    assert "anchor" in last
                    delta.update(content="done")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            body = dict(
                id="test",
                object="chat.completion.chunk",
                created=1,
                model="fixture",
                choices=[
                    dict(
                        index=0,
                        delta=delta,
                        finish_reason="tool_calls" if "tool_calls" in delta else "stop",
                    )
                ],
                usage=dict(prompt_tokens=tokens, completion_tokens=10, total_tokens=tokens + 10),
            )
            self.wfile.write(("data: " + json.dumps(body) + "\n\ndata: [DONE]\n\n").encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    model = dict(
        id="fixture",
        provider="openai-compatible",
        apiKey="offline",
        baseUrl=f"http://127.0.0.1:{server.server_port}/v1",
    )
    entry = dict(
        id="fixture",
        reasoning=True,
        thinkingLevelMap=dict(max="high"),
        compat=dict(requiresReasoningContentOnAssistantMessages=True),
    )
    if mode != "closed":
        entry.update(contextWindow=128000, maxTokens=16384)
    if mode == "image":
        entry.update(input=["text", "image"])
    env = dict(
        HOME=str(root / "home"),
        ABRA_HARNESS_MODE="general",
        ABRA_GENERAL_TRACE="1",
        ABRA_GENERAL_REQUEST_AUDIT="1",
        ABRA_MICROCOMPACT_ENABLED="1" if mode == "fold" else "0",
    )
    if mode in ("fallback", "no_fallback"):
        env.update(
            ABRA_COMPACT_WARM_CACHE="0",
            ABRA_COMPACT_FALLBACK=str(int(mode == "fallback")),
        )
    if mode == "guard":
        env.update(ABRA_TIME_GUARD="1")
    if mode == "fold":
        env.update(ABRA_COMPACTION_ENABLED="0")
    if mode == "closed":
        env.update(ABRA_TIME_GUARD="1", ABRA_MEMORY_ENABLED="1", ABRA_TOOL_SPILL_ENABLED="1")
    config = dict(schemaVersion=1, model=model, harnessSettings=dict(models=[entry]))
    stub = root / "transport.mjs"
    stub.write_text(STUB.replace("'./packages/", "'" + LITE.as_uri() + "/packages/"))
    args = [
        "node",
        *(["--import", str(stub)] if tools else []),
        "acp/main.ts",
        "--state=" + str(root / "state"),
        "--prompts=packages/prompts",
        "--pi-packages=packages/pi",
    ]
    with (
        (root / "stderr").open("w") as log,
        subprocess.Popen(
            args,
            cwd=LITE,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            env=dict(HOME=env["HOME"], PATH=os.environ["PATH"]),
        ) as proc,
    ):

        def rpc(i, method, params):
            print(
                json.dumps(dict(jsonrpc="2.0", id=i, method=method, params=params)),
                file=proc.stdin,
                flush=True,
            )
            for line in proc.stdout:
                reply = json.loads(line)
                if reply.get("id") == i:
                    assert "error" not in reply, reply.get("error", {}).get("code")
                    return reply["result"]
            raise ValueError("ACP closed")

        try:
            rpc(
                1,
                "initialize",
                dict(
                    protocolVersion=2,
                    info=dict(name="check", version="1"),
                    capabilities={},
                ),
            )
            sid = rpc(
                2,
                "session/new",
                dict(
                    cwd=str(root / "work"),
                    mcpServers=[],
                    _meta={"com.simplexfoundry/session": dict(env=env, config=config)},
                ),
            )["sessionId"]
            rpc(
                3,
                "session/prompt",
                dict(sessionId=sid, prompt=[dict(type="text", text="placeholder")]),
            )
            for line in proc.stdout:
                update = json.loads(line).get("params", {}).get("update", {})
                if update.get("state") == "idle":
                    assert update.get("stopReason") == "end_turn", update.get("stopReason")
                    break
            rpc(4, "session/close", dict(sessionId=sid))
        finally:
            proc.terminate()
            server.shutdown()
            server.server_close()
    receipt = json.loads((root / "work/outputs/sandbox_receipt.json").read_text())
    assert receipt["status"] == "finished" and receipt["stop_reason"] == "stop"
    actual = []
    for p in (root / "state").glob("*.jsonl"):
        rows = list(map(json.loads, p.read_bytes().splitlines()))
        restored = list(reader.lite_requests(rows))
        actual.extend(payload for _, payload in restored)
        gated = readback(rows, root) if mode != "guard" else {}
        child = bool(rows[0].get("parentSession"))
        assert [v for _, v in restored] == [
            r for r in requests if ("delegated subagent" in str(r["messages"][0])) == child
        ]
        if mode == "closed":
            # Simulate a corrupted request after the Pi hook.
            attempt = next(x["data"] for x in rows if x.get("customType") == "abra.http.start")
            attempt["hash"] = "mismatch"
            assert occ_gate.check_structural_track(rows)["projection_sha256"] is None
        if mode == "guard":
            assert receipt["kill_ok"] and turn == 2
            print("guard resumed before cleanup")
            continue
        if mode == "fallback":
            assert summaries == 2 and any(
                x.get("customType") == "abra_compaction_trace" and x["data"]["trainingExclude"]
                for x in rows
            )
        if mode == "no_fallback":
            assert summaries and all(
                x["data"]["path"] == "cold_max"
                for x in rows
                if x.get("customType") == "abra.summary_request"
            )
        if mode in ("compact", "dialogue") and not child:
            assert any(
                x.get("customType") == "abra_compaction_trace" and x["data"]["path"] == "warm_max"
                for x in rows
            )
        if mode == "fold" and not child:
            edit = next(x for x in rows if x["type"] == "context_edit")
            assert any("Previous bash output omitted" in str(r["messages"]) for _, r in restored)
            assert (
                occ_gate.check_structural_track([x for x in rows if x is not edit])["projection_sha256"]
                is None
            )
        if any(x["type"] == "compaction" for x in rows):
            trace = next(x["data"] for x in rows if x.get("customType") == "abra_compaction_trace")
            trace["traceNonce"] = "mismatch"
            assert occ_gate.check_structural_track(rows)["projection_sha256"] is None
        if not child and mode in ("compact", "fold"):
            assert gated["errors"] == {"conversation_not_ending_on_assistant": 1}
            print(mode, "faithful replay, OCC isolated")
            continue
        assert gated["ok"], gated["errors"]
        records = list(map(json.loads, gated["raw"].splitlines()))
        assert sum(
            1 for r in records for m in r["messages"] if m["role"] == "assistant" and not m.get("mask")
        ) == sum(kind == "answer" for kind, _ in restored)
        print(
            mode,
            "child" if rows[0].get("parentSession") else "root",
            len(restored),
            "requests",
            len(records),
            "OCC segments",
        )
    digest = lambda xs: sorted(sha(json.dumps(x, sort_keys=True).encode()) for x in xs)
    assert digest(actual) == digest(requests)
    assert turn == {"closed": 2, "guard": 2, "image": 1}.get(mode, 7)
    if mode in ("compact", "dialogue"):
        assert any("structured handoff" in str(r) for r in requests)


if __name__ == "__main__":
    for mode in sys.argv[1:] or [
        "closed",
        "image",
        "tools",
        "compact",
        "dialogue",
        "fold",
        "fallback",
        "no_fallback",
        "guard",
    ]:
        with tempfile.TemporaryDirectory() as folder:
            run(Path(folder), mode)
