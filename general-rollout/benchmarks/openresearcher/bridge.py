"""Private per-episode BM25 browser. The guest can only read the frozen corpus."""

import hashlib, json, mmap, os, re, runpy, socket, socketserver, struct, subprocess, sys, textwrap, time
from pathlib import Path
from threading import Lock
from typing import Dict, Any
from urllib.parse import urljoin

HOME = Path(__file__).resolve().parent
APP = Path(os.environ.get("RESEARCH_APP", "/app"))
ROOT = APP / "research"
SOCKET = str(HOME / "browser.sock")
RECORD = struct.Struct(">16sBQB")
LINK = re.compile(r"\[([^\]]*)\]\(([^)]+)\)|(https?://[^\s\]>)]+)")
TOOLS = {"browser_search", "browser_open", "browser_find"}


class Corpus:
    def __init__(self):
        import jnius_config

        os.environ.update(
            JAVA_HOME=str(APP / "lib/jdk4py/java-runtime"),
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
        )
        jnius_config.set_classpath(str(APP / "anserini.jar"))
        jnius_config.add_options("-Xms128m", "-Xmx1536m", "-XX:ActiveProcessorCount=2")
        from jnius import autoclass

        self.engine = autoclass("io.anserini.search.SimpleSearcher")(
            str(ROOT / "lucene")
        )
        with (ROOT / "urls.bin").open("rb") as f:
            self.urls = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        self.renderer = runpy.run_path(
            str(HOME / "renderer.py"),
            init_globals=dict(
                re=re,
                Dict=Dict,
                Any=Any,
                autoclass=autoclass,
                _INIT_LOCK=Lock(),
                _ANALYZER=None,
                _UH=None,
                _QP=None,
            ),
        )

    def read(self, doc):
        import pyarrow as pa

        shard, offset, index = map(int, doc.split("-"))
        with (ROOT / "pages" / f"{shard}.zst").open("rb") as f:
            f.seek(offset)
            size, length = struct.unpack(">II", f.read(8))
            block = pa.decompress(f.read(size), length, codec="zstd", asbytes=True)
        url, raw = json.loads(block)[index]
        doc = self.renderer["_parse_content"](doc, raw)
        return url, doc["title"], doc["content"]

    def fetch(self, url):
        key = hashlib.sha256(url.encode()).digest()[:16]
        lo, hi = 0, len(self.urls) // RECORD.size
        while lo < hi:
            mid = (lo + hi) // 2
            loc = mid * RECORD.size
            if self.urls[loc : loc + 16] < key:
                lo = mid + 1
            else:
                hi = mid
        if lo < len(self.urls) // RECORD.size:
            h, s, pos, j = RECORD.unpack_from(self.urls, lo * RECORD.size)
            if h == key:
                data = self.read(f"{s}-{pos}-{j}")
                if data[0] == url:
                    return data
        raise ValueError("URL not available in the offline corpus")

    def search(self, query, k):
        for hit in self.engine.search(query, k):
            url, title, body = self.read(str(hit.docid))
            try:
                snippet = self.renderer["highlight_snippet_en"](
                    query, body, max_passages=50
                )
            except Exception:
                snippet = body
            yield url, title, snippet[:180]


class Browser:
    def __init__(self, corpus):
        self.db = corpus
        self.pages = []

    def page(self, cursor):
        if not -1 <= cursor < len(self.pages) or not self.pages:
            raise ValueError("Unknown page cursor")
        return self.pages[cursor]

    def display(self, title, lines, links, loc=0, count=-1):
        cursor = len(self.pages)
        self.pages.append((title, lines, links))
        start = max(0, loc)
        if count < 0:
            count = 80
        if start >= len(lines):
            return f"[{cursor}] {title} ({len(lines)} lines). Location out of range."
        return "\n".join(
            [
                f"[{cursor}] {title} ({len(lines)} lines)",
                *(
                    f"L{i}: {lines[i]}"
                    for i in range(start, min(start + count, len(lines)))
                ),
            ]
        )

    def search(self, query, topn=10):
        if not query.strip() or topn < 1:
            raise ValueError("Expected a nonempty query and positive topn")
        links = []
        lines = []
        for url, title, summary in self.db.search(query, topn):
            lines.extend([f"【{len(links)}†{title}】 {url}", *summary.splitlines()])
            links.append(url)
        return self.display(
            "Search results",
            lines or ["No matching documents"],
            links,
            count=len(lines) or 1,
        )

    def open(
        self, id=-1, cursor=-1, loc=-1, num_lines=-1, view_source=False, source="web"
    ):
        if id in (-1, "-1"):
            title, lines, links = self.page(cursor)
        else:
            if isinstance(id, int) or id.isdecimal():
                urls = self.page(cursor)[2]
                if not 0 <= int(id) < len(urls):
                    raise ValueError("Unknown link id")
                id = urls[int(id)]
            url, title, body = self.db.fetch(id)
            title = f"{title} ({url})"
            links = []

            def link(m):
                target = urljoin(url, m[2] or m[3])
                result = f"【{len(links)}†{m[1] or target}】"
                links.append(target)
                return result

            text = body if view_source else LINK.sub(link, body)
            lines = [
                line
                for chunk in text.splitlines()
                for line in textwrap.wrap(chunk, 110)
            ] or [""]
        return self.display(title, lines, links, loc, num_lines)

    def find(self, pattern, cursor=-1):
        title, lines, links = self.page(cursor)
        key = pattern.casefold()
        if not key:
            raise ValueError("Empty pattern")
        hits = [i for i, line in enumerate(lines) if key in line.casefold()]
        src = cursor if cursor >= 0 else len(self.pages) - 1
        shown = sorted(
            {i for h in hits[:20] for i in range(max(0, h - 1), min(len(lines), h + 2))}
        )
        return self.display(
            f"{len(hits)} matches on [{src}] {title}",
            [f"【{src}†L{i}】 {lines[i]}" for i in shown] or ["No matches"],
            links,
        )

    def invoke(self, name, args):
        if name not in TOOLS:
            raise ValueError("Unknown action")
        return getattr(self, name.removeprefix("browser_"))(**args)


def serve():
    browser = Browser(Corpus())

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            name, args = json.loads(self.rfile.readline())
            try:
                response = "ready" if name == "init" else browser.invoke(name, args)
            except (ValueError, TypeError, IndexError, KeyError) as e:
                response = "Invalid browser request: " + str(e)[:160]
            self.wfile.write(json.dumps(response).encode() + b"\n")

    with socketserver.UnixStreamServer(SOCKET, Handler) as server:
        server.serve_forever()


def call(name, args):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(150)
        sock.connect(SOCKET)
        sock.sendall(json.dumps([name, args]).encode() + b"\n")
        return json.loads(sock.makefile("rb").readline())


def main(action):
    if action == "serve":
        return serve()
    if action == "init":
        child = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(1200):
            if child.poll() is not None:
                break
            if os.path.exists(SOCKET) and call("init", {}) == "ready":
                return
            time.sleep(0.1)
        raise RuntimeError("Browser failed to initialize")
    if action not in TOOLS:
        raise ValueError("Unknown action")
    print(call(action, json.load(sys.stdin)), end="")


if __name__ == "__main__":
    main(sys.argv[1])
