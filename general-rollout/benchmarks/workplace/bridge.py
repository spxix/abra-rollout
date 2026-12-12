"""One loopback NeMo Gym session. Expose only the current case's business tools."""

import asyncio, json, os, sys, subprocess, time, urllib.request
from pathlib import Path
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, HTTPServer

folder = Path("/tmp/abra-guest")
url = "http://127.0.0.1:18543/"


def service(port):
    from resources_servers.workplace_assistant import app as gym

    server = gym.WorkbenchResourcesServer.model_construct(session_id_to_tool_env={})
    request = SimpleNamespace(session={gym.SESSION_ID_KEY: "local"})
    asyncio.run(server.seed_session(request, None))
    env = server.session_id_to_tool_env["local"]
    allow = set(json.loads((folder / "allow.json").read_bytes()))
    if not allow or not allow <= env["functions"].keys():
        raise ValueError("tool whitelist")
    actions = []

    def save():
        tmp = folder / "next.tmp"
        tmp.write_text(json.dumps(dict(actions=actions), allow_nan=False))
        tmp.replace(folder / "actions.json")

    save()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            name = self.path[1:]
            if name == "verify":
                from score import verify

                ref = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                raw = json.dumps(
                    dict(score=verify(server, request, ref, actions))
                ).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(raw)
                return
            if name not in allow:
                return self.send_error(403)
            args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            result = asyncio.run(
                server.route_to_python_function(
                    name, gym.WorkbenchRequest.model_validate(args), request
                )
            )
            actions.append(
                dict(name=name, arguments=json.dumps(args, ensure_ascii=False))
            )
            save()
            raw = result.model_dump_json().encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(raw)

    return HTTPServer(("127.0.0.1", port), Handler)


def main(name):
    if name == "serve":
        return service(18543).serve_forever()
    if name == "init":
        p = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(600):
            if p.poll() is not None:
                break
            if (folder / "actions.json").exists():
                return
            time.sleep(0.1)
        raise RuntimeError("workplace startup failed")
    if name not in json.loads((folder / "allow.json").read_bytes()):
        raise ValueError("not allowed")
    with urllib.request.urlopen(
        url + name, sys.stdin.buffer.read(), timeout=60
    ) as response:
        print(response.read().decode(), end="")


if __name__ == "__main__":
    main(sys.argv[1])
