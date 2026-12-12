"""Serve the publisher search function against the local Lucene index."""

import json, os, sys, subprocess, time, urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

host = ("127.0.0.1", 18544)
url = "http://127.0.0.1:18544/"


def load():
    root = Path("/app")
    java = root / "lib/jdk4py/java-runtime"
    os.environ.update(JAVA_HOME=str(java), JVM_PATH=str(java / "lib/server/libjvm.so"))
    import jnius_config

    jnius_config.set_classpath("/app/anserini.jar")
    jnius_config.add_options("-Xms256m", "-Xmx1024m", "-XX:ActiveProcessorCount=2")
    from jnius import autoclass
    from tokenizers import Tokenizer
    import retrieval

    raw = Tokenizer.from_file("/app/tokenizer/tokenizer.json")

    class Tokens:
        def encode(self, text, add_special_tokens=False):
            return raw.encode(text, add_special_tokens=add_special_tokens).ids

        decode = raw.decode

    retrieval.tokenizer = Tokens()
    retrieval.searcher = retrieval.Searcher()
    retrieval.searcher.searcher = autoclass("io.anserini.search.SimpleSearcher")(
        "/app/bm25"
    )
    return retrieval


def serve():
    retrieval = load()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/search":
                return self.send_error(403)
            args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            result = retrieval.search(**args)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(result, ensure_ascii=False).encode())

    server = HTTPServer(host, Handler)
    Path("/tmp/ready").touch()
    server.serve_forever()


def main(name):
    if name == "serve":
        return serve()
    if name == "init":
        p = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(1200):
            if p.poll() is not None:
                break
            if Path("/tmp/ready").exists():
                return
            time.sleep(0.1)
        raise RuntimeError("search startup failed")
    if name != "search":
        raise ValueError("tool")
    with urllib.request.urlopen(
        url + name, sys.stdin.buffer.read(), timeout=90
    ) as response:
        sys.stdout.buffer.write(response.read())


if __name__ == "__main__":
    main(sys.argv[1])
