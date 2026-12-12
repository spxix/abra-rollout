"""Guest-only Python session. Never replay earlier cells or restart a lost kernel."""

import ast, contextlib, io, json, os, signal, socket, socketserver, subprocess, sys, time, traceback
from pathlib import Path

address = str(Path(__file__).with_name("python.sock"))


def expired(*_):
    raise TimeoutError("Python call exceeded 60 seconds")


def execute(code, namespace):
    output = io.StringIO()
    signal.signal(signal.SIGALRM, expired)
    signal.alarm(60)
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            tree = ast.parse(code, "<cell>")
            last = (
                tree.body.pop().value
                if tree.body and isinstance(tree.body[-1], ast.Expr)
                else None
            )
            exec(compile(tree, "<cell>", "exec"), namespace)
            if last is not None:
                value = eval(compile(ast.Expression(last), "<cell>", "eval"), namespace)
                if value is not None:
                    namespace["_"] = value
                    print(repr(value))
    except BaseException as exc:
        traceback.print_exception(exc, file=output)
    finally:
        signal.alarm(0)
    return output.getvalue()


class Cell(socketserver.StreamRequestHandler):
    def handle(self):
        code = json.loads(self.rfile.readline())
        if not isinstance(code, str):
            raise ValueError("expected code")
        self.wfile.write(
            json.dumps(execute(code, self.server.namespace)).encode() + b"\n"
        )


def main(action):
    if action == "serve":
        os.umask(0o077)
        with socketserver.UnixStreamServer(address, Cell) as server:
            server.namespace = {"__name__": "__main__"}
            server.serve_forever()
    elif action == "init":
        if Path(address).exists():
            raise RuntimeError("session already initialized")
        proc = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(200):
            if proc.poll() is not None:
                break
            if Path(address).is_socket():
                return
            time.sleep(0.05)
        raise RuntimeError("Python session startup failed")
    elif action == "stateful_python_code_exec":
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(70)
            client.connect(address)
            client.sendall(json.dumps(json.load(sys.stdin)["code"]).encode() + b"\n")
            with client.makefile("rb") as response:
                print(json.loads(response.readline()), end="")
    else:
        raise ValueError("unknown tool")


if __name__ == "__main__":
    main(sys.argv[1])
