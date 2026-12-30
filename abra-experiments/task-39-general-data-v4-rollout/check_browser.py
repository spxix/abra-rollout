"""Offline contract checks using a synthetic corpus. No network, provider or rollout."""

from sources import OUT, ROOT
from benchmarks import openresearcher as adapter
from core.files import sha
from backends.abra import require
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, json, struct, hashlib, gzip, os

ENV = ROOT / ".local/omni/search-env"
LIB = ENV / "lib/python3.12/site-packages"
JAR = ROOT / ".local/omni/dr-assets/anserini.jar"


def browser_check():
    import pyarrow as pa
    import bridge

    docs = [
        (
            "https://example.org/item",
            "---\ntitle: Alpha\n---\nobservatory astronomy telescope [other](https://example.com/item)\nSecond line with a moon.",
        ),
        (
            "https://example.com/item",
            "---\ntitle: Beta\n---\ntelescope astronomy beyond the horizon",
        ),
    ]
    block = json.dumps(docs).encode()
    packed = pa.compress(block, codec="zstd").to_pybytes()
    (bridge.ROOT / "pages").mkdir()
    (bridge.ROOT / "pages/0.zst").write_bytes(
        struct.pack(">II", len(packed), len(block)) + packed
    )
    (bridge.ROOT / "urls.bin").write_bytes(
        b"".join(
            sorted(
                struct.pack(
                    ">16sBQB", hashlib.sha256(u.encode()).digest()[:16], 0, 0, j
                )
                for j, (u, _) in enumerate(docs)
            )
        )
    )
    db = bridge.Corpus()
    api = bridge.Browser(db)
    assert db.fetch(docs[0][0])[1] == "Alpha"
    assert "Alpha" in api.search("observatory", 2)
    assert "Second line" in api.open(0)
    assert "1 matches" in api.find("moon")
    assert "Beta" in api.open(0, cursor=1)
    assert "moon" in api.open(cursor=1, loc=1, num_lines=1)
    assert "No matches" in api.find("missing")
    try:
        api.open("file:///etc/hosts")
    except ValueError:
        pass
    else:
        raise AssertionError()
    print("search open find scroll unavailable passed")


def test():
    require(
        [adapter.verdict("correct: " + x)["score"] for x in ("yes", "no")] == [1, 0]
    )
    prompt, spec, ref = adapter.material(
        dict(prompt="public instruction", reference=dict(answer="hidden-example"))
    )
    require(
        b"hidden-example" in ref
        and all(b"hidden-example" not in x for x in prompt.values())
    )
    with TemporaryDirectory(dir=OUT) as tmp:
        app = Path(tmp)
        (app / "anserini.jar").symlink_to(JAR)
        (app / "lib").symlink_to(LIB)
        (app / "research").mkdir()
        (app / "collection").mkdir()
        for k, v in prompt.items():
            (app / k).write_bytes(v)
        with gzip.open(app / "collection/0.jsonl.gz", "wt") as f:
            for i, txt in enumerate(
                ["astronomy telescope observatory", "astronomy telescope"]
            ):
                print(json.dumps(dict(id="0-0-" + str(i), contents=txt)), file=f)
        command = [
            LIB / "jdk4py/java-runtime/bin/java",
            "-Xmx400m",
            "-XX:ActiveProcessorCount=2",
            "-cp",
            JAR,
            "io.anserini.index.IndexCollection",
            "-collection",
            "JsonCollection",
            "-input",
            "collection",
            "-index",
            "research/lucene",
            "-threads",
            "1",
            "-memoryBuffer",
            "64",
        ]
        proc = subprocess.run(command, cwd=app, capture_output=True)
        require(proc.returncode == 0)
        proc = subprocess.run(
            [
                ENV / "bin/python",
                "-B",
                "-c",
                "from check_browser import browser_check; browser_check()",
            ],
            env=dict(
                os.environ,
                RESEARCH_APP=str(app),
                PYTHONPATH=str(app)
                + ":"
                + str(Path(__file__).parent.resolve())
                + ":"
                + str(ROOT / "general-rollout")
                + ":"
                + os.environ["PYTHONPATH"],
            ),
            capture_output=True,
            cwd=ROOT,
        )
        if proc.returncode:
            import re

            print(
                re.findall(
                    r'File "[^"]*/([\w.]+)", line (\d+)',
                    proc.stderr.decode(errors="replace"),
                )[-8:]
            )
            print(
                re.findall(
                    r"^(\w*(?:Error|Exception))",
                    proc.stderr.decode(errors="replace"),
                    re.M,
                )[-5:]
            )
        require(proc.returncode == 0)
        print("synthetic search, judge, isolation passed", sha(prompt["bridge.py"]))


if __name__ == "__main__":
    test()
