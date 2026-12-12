"""Package the pinned publisher search and compare it with raw Lucene hits."""

import ast
from shared import V, B, D, tree, read, freeze, sha, abra, os, subprocess, image_root
import json


def context(name):
    lock = read(B / name / "source.json")
    lib = V / "search-env/lib/python3.12/site-packages"
    for k in ("jdk4py", "jnius", "jnius_config", "tokenizers"):
        yield from tree(lib / k, "lib/" + k)
    yield lib / "pyserini/resources/jars/anserini-1.1.1-fatjar.jar", "anserini.jar"
    repo = "Tevatron/browsecomp-plus-indexes"
    receipt = read(D / "data/downloads.json")[repo]
    abra.require(receipt["verified"] == receipt["expected"] and not receipt["failed"])
    yield from tree(V / "data/raw" / repo / "bm25", "bm25")
    for filename, digest in read(D / "checks/qwen-tokenizer.json")["files"].items():
        path = V / "upstream/Qwen3-0.6B" / filename
        abra.require(sha(path.read_bytes()) == digest)
        yield path, "tokenizer/" + filename
    # Keep the upstream functions intact, omitting FastMCP registration and
    # the heavyweight Pyserini/Transformers loaders. The bridge binds Java
    # SimpleSearcher and the same tokenizer.json directly.
    methods = {}
    for filename, digest in lock["search_code"].items():
        path = V / "upstream/BrowseComp-Plus/searcher" / filename
        abra.require(sha(path.read_bytes()) == digest)
        (method,) = [
            n
            for n in ast.walk(ast.parse(path.read_text()))
            if isinstance(n, ast.FunctionDef) and n.name == "search"
        ]
        method.decorator_list = []
        methods[filename] = ast.unparse(method)
    import textwrap

    source = "from __future__ import annotations\nimport json\nk=5\nsnippet_max_tokens=512\nclass Searcher:\n"
    source += (
        textwrap.indent(methods["searchers/bm25_searcher.py"], "    ")
        + "\n"
        + methods["tools.py"]
        + "\n"
    )
    path = V / "retrieval.py"
    path.write_text(source)
    yield path, "retrieval.py"
    yield B / "browsecomp/bridge.py", "bridge.py"


probe = r"""
import json,bridge
r=bridge.load()
short=long=0
for q in ['history of mathematics','water','news','dictionary']:
    raw=r.searcher.search(q,5)
    hits=r.search(q)
    assert len(hits)==len(raw)==5
    for h,d in zip(hits,raw):
        tokens=r.tokenizer.encode(d['text'],add_special_tokens=False)
        if len(tokens)>512:
            long+=1
            expected=r.tokenizer.decode(tokens[:512],skip_special_tokens=True)
        else:
            short+=1
            expected=d['text']
        assert h==dict(docid=d['docid'],score=d['score'],snippet=expected)
assert long
sample="  Short text with preserved spacing.  "
r.searcher.search=lambda q,k:[dict(docid="control",score=1,text=sample)]
assert r.search("fixture")[0]["snippet"]==sample
print("CHECK="+json.dumps(dict(passed=True,long=long,short=short,short_fixture=True)))
"""


def check():
    root = image_root("browsecomp")
    image = read(root / "built.json")["id"]
    proc = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "2g",
            "--memory-swap",
            "2g",
            "-e",
            "JAVA_TOOL_OPTIONS=-XX:CompressedClassSpaceSize=128m -XX:ReservedCodeCacheSize=128m",
            image,
            "python3",
            "-c",
            probe,
        ],
        capture_output=True,
        timeout=480,
    )
    if proc.returncode:
        (V / "browsecomp-check.stderr").write_bytes(proc.stderr)
        raise RuntimeError("search check failed")
    freeze(root / "checked.json", dict(image=image, **json.loads(next(line[6:] for line in proc.stdout.splitlines() if line.startswith(b"CHECK=")))))


if __name__ == "__main__":
    os.umask(0o077)
    check()
