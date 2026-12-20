"""Real SDK pressure test using a synthetic local stream, with no provider calls."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import os
import runpy
import tempfile
import threading

from calibrate import G, MODELS, TEST, TOKEN, sha


class Pressure(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        state = self.server.trial
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["Authorization"] == "Bearer " + TOKEN
        assert body["model"] == state["model"] and body["reasoning_effort"] == "max"
        msgs = body["messages"]
        cp = "CHECKPOINT COMPACTION" in str(msgs[-1])
        assert [v["function"]["name"] for v in body["tools"]] == ["bash"]
        i = len(state["limits"]) + 1
        assert i <= 58
        if i == 1:
            assert TEST in str(msgs)
        if i == 2:
            assert "think" in str(msgs[-2]) and "a" in msgs[-1]["content"]
        limit = body["max_completion_tokens"]
        assert type(limit) is int and 0 < limit <= 65536
        state["limits"].append(limit)
        size = len(json.dumps(msgs, ensure_ascii=False).encode())
        state["max_bytes"] = max(state["max_bytes"], size)
        if cp:
            state["checkpoint"] = i
            reply = dict(content="synthetic checkpoint")
        elif i <= 55:
            reply = dict(
                tool_calls=[
                    dict(
                        index=0,
                        id=f"call_{i}",
                        type="function",
                        function=dict(
                            name="bash", arguments=json.dumps({"command": "printf a"})
                        ),
                    )
                ]
            )
        else:
            state["installed"] = "synthetic checkpoint" in str(msgs)
            reply = dict(content="42")
        reasoning = "think" + ("x" * 19000 if i <= 54 else "")
        total = (
            state["total"]
            if i == 55
            else 5500 * i
            if i < 55
            else (260000 if cp else 53000)
        )
        output = 5450 if i <= 54 else 20
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, finish in [
            (dict(role="assistant", reasoning_content=reasoning), None),
            (reply, None),
            ({}, "tool_calls" if "tool_calls" in reply else "stop"),
        ]:
            data = dict(
                model=body["model"],
                id="test",
                choices=[dict(index=0, delta=delta, finish_reason=finish)],
                usage=dict(
                    prompt_tokens=total - output,
                    completion_tokens=output,
                    total_tokens=total,
                ),
            )
            self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


def trial(server, model, total):
    server.trial = d = dict(
        model=model, total=total, limits=[], max_bytes=0, checkpoint=None
    )
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        bash = home / "docker"
        bash.write_text("#!/bin/bash\nexec bash --noprofile --norc -i\n")
        bash.chmod(0o700)
        runtime = runpy.run_path(str(G / "native.py"))
        solver = runtime["dsh"]
        observed = []

        def collect(tag, **data):
            if tag == "request":
                observed.append((data["checkpoint"], data["output_limit"]))

        solver.__globals__.update(DOCKER=str(bash), emit=collect)
        cfg = dict(
            harness="dsh",
            model=model,
            text=TEST,
            user="root",
            image_user="root",
            id="a" * 64,
            cwd="/testbed",
            apiKey=TOKEN,
            url=f"http://127.0.0.1:{server.server_port}/v1",
        )
        bridge = runtime["Bridge"](cfg)
        assert solver(cfg, bridge, home) == "completed" and not bridge.fatal
        assert [lim for _, lim in observed] == d["limits"]
        assert (
            d["limits"][0] == 65536
            and min(d["limits"]) < 65536
            and d["max_bytes"] > 1000000
        )
        expected = total + 18 > 303616
        assert (
            d["checkpoint"] == (56 if expected else None) and d["installed"] == expected
        )
        assert len(d["limits"]) == 56 + expected and sum(x for x, _ in observed) == int(
            expected
        )
        return d


if __name__ == "__main__":
    os.umask(0o077)
    with HTTPServer(("127.0.0.1", 0), Pressure) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        results = [trial(srv, m, n) for m in MODELS for n in (303598, 303599)]
        srv.shutdown()
    print(json.dumps(dict(runtime=sha(G / "native.py"), trials=results), indent=2))
