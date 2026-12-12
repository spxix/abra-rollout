"""One guest per question. Only the official URL search and restricted webterminal are exposed."""

import json, os, sqlite3, subprocess, sys, time, urllib.request
from pathlib import Path

APP = Path(os.environ.get("DR_APP", "/app"))
URL = "http://127.0.0.1:1212"


class Documents:
    def __init__(self, folder):
        self.folder = folder
        from literegistry.services.bm25_server import normalize_url

        with sqlite3.connect(
            (folder / "docs.sqlite").resolve().as_uri() + "?mode=ro&immutable=1",
            uri=True,
        ) as db:
            self.locations = {}
            self.urls = {}
            for key, url, shard, group, row in db.execute(
                "SELECT id,url,shard,grp,idx FROM docs ORDER BY rowid"
            ):
                self.locations[key] = (shard, group, row)
                self.urls[normalize_url(url)] = key
        self.reads = 0

    def __len__(self):
        return len(self.locations)

    def get(self, key):
        import pyarrow.parquet as pq
        from drtulu2.services.bm25_server import parse_document

        if key not in self.locations:
            return None
        shard, group, row = self.locations[key]
        with pq.ParquetFile(self.folder / shard) as table:
            batch = table.read_row_group(group, use_threads=False)
            if len(batch) > 8:
                raise ValueError("unexpected row group")
            doc = parse_document(batch.slice(row, 1).to_pylist()[0], 0)
        if doc.docid != key:
            raise ValueError("document index mismatch")
        self.reads += 1
        return doc


class Search:
    def __init__(self, index):
        import jnius_config

        jnius_config.set_classpath(str(APP / "anserini.jar"))
        jnius_config.add_options(
            "-Xms256m",
            "-Xmx1024m",
            "-XX:ActiveProcessorCount=2",
            "-XX:CompressedClassSpaceSize=128m",
            "-XX:ReservedCodeCacheSize=128m",
        )
        from jnius import autoclass

        self.engine = autoclass("io.anserini.search.SimpleSearcher")(str(index))

    def search(self, query, k):
        return [(str(x.docid), float(x.score)) for x in self.engine.search(query, k)]


def serve(domain):
    os.environ.update(
        JAVA_HOME=str(APP / "lib/jdk4py/java-runtime"),
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        PATH=str(APP / "bin") + ":" + os.environ["PATH"],
    )
    import resource, uvicorn
    from drtulu2.services.bm25_server import Corpus, create_app
    from literegistry_tool_client import (
        FetchClient,
        SearchClient,
        TerminalExecutionClient,
        WebTerminalExecutionClient,
        terminal_output_to_tool_content,
    )
    from literegistry_tool_client.asset_store import WebAssetStore
    from render import _format_search_output

    folder = APP / "corpus" / domain
    docs = Documents(folder)
    corpus = Corpus.__new__(Corpus)
    corpus.by_id = docs
    corpus.id_by_url = docs.urls
    app = create_app(searcher=Search(folder / "index"), corpus=corpus)
    model = "localsearch:" + ("general-web" if domain == "web" else domain)
    search = SearchClient(URL + "/search", model_path=model, timeout=60, max_retries=1)
    fetch = FetchClient(
        local_search_server_url=URL + "/search",
        local_search_model_path=model,
        timeout=60,
        max_retries=1,
    )
    terminal = WebTerminalExecutionClient(
        TerminalExecutionClient(
            URL + "/terminal", truncation=10000, timeout=60, max_retries=1
        ),
        fetch,
    )
    assets = WebAssetStore()

    @app.get("/ready")
    def ready():
        return dict(
            domain=domain,
            documents=len(docs),
            reads=docs.reads,
            rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )

    @app.post("/tool/search")
    async def query(args: dict):
        if set(args) != {"query"}:
            raise ValueError("query only")
        return _format_search_output(
            await search.execute(query=args["query"], num_results=10)
        )

    @app.post("/tool/webterminal")
    async def inspect(args: dict):
        if set(args) != {"command"}:
            raise ValueError("command only")
        try:
            result = await terminal.execute(asset_store=assets, command=args["command"])
        except RuntimeError as exc:
            if not any(
                f"HTTP {code} at {URL}/" in str(exc) for code in (400, 404, 422)
            ):
                raise
            result = dict(
                success=False,
                stdout="",
                stderr="Invalid terminal pipeline or unavailable corpus URL.",
                exit_code=1,
            )
        return terminal_output_to_tool_content(result)

    uvicorn.run(app, host="127.0.0.1", port=1212, log_level="error", access_log=False)


def main(domain, name):
    if domain not in ("web", "finance", "science"):
        raise ValueError("unknown domain")
    if name == "serve":
        return serve(domain)
    if name == "init":
        p = subprocess.Popen(
            [sys.executable, __file__, domain, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(600):
            if p.poll() is not None:
                break
            try:
                with urllib.request.urlopen(URL + "/ready", timeout=1) as r:
                    if json.load(r)["domain"] == domain:
                        return
            except OSError:
                pass
            time.sleep(0.1)
        raise RuntimeError("search startup failed")
    if name not in ("search", "webterminal"):
        raise ValueError("unavailable tool")
    req = urllib.request.Request(
        URL + "/tool/" + name,
        sys.stdin.buffer.read(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=130) as r:
        print(json.load(r), end="")


if __name__ == "__main__":
    main(*sys.argv[1:])
