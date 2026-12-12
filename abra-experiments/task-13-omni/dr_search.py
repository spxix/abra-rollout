"""Build and verify the three DR Tulu 2 offline domains.

Run from the experiment directory after the data freeze and train-pool audit.
The host needs Python 3.12, uv, Docker, dpkg-deb and the locked rg executable.
Restore the pinned dependencies before reconstructing the small Parquet row groups.
Use an empty search-env or the matching dependencies already shared with search.py.

    python -B dr_search.py restore
    ../../.private/task-13-omni/search-env/bin/python -B dr_search.py finance science web
    ../../.private/task-13-omni/dr-env/bin/python -B dr_search.py controls
    python -B shared.py dr_tulu2
    python -B dr_search.py check

The shared build uses the frozen tag receipt only once. Reuse built.json for checks.
The host check runs trusted synthetic controls with an address-space cap and JVM heap cap.
The eval-pre guest check independently measures the platform-enforced memory limit.
"""

import ast, hashlib, json, os, sqlite3, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
V = BASE / ".private/task-13-omni"
B = BASE / "general-rollout/benchmarks/dr_tulu2"
UP = V / "upstream/dr-tulu2/drtulu2-client"
ASSETS = V / "dr-assets"
LIB = Path("lib/python3.12/site-packages")
DOMAINS = ("finance", "web", "science")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(value):
    if not value:
        raise ValueError("DR Tulu prerequisite mismatch")


def sources(domain):
    repo = "allenai/dr-tulu2-" + domain
    meta = json.loads((V / "data/meta" / repo.replace("/", "__")).read_text())
    result = {}
    for row in meta["siblings"]:
        rel = row["rfilename"]
        if not rel.startswith(("corpus/", "index/")):
            continue
        path = V / "data/raw" / repo / rel
        sha = digest(path)
        if "lfs" in row:
            require(sha == row["lfs"]["sha256"])
        else:
            require(
                hashlib.sha1(
                    f"blob {row['size']}\0".encode() + path.read_bytes()
                ).hexdigest()
                == row["blobId"]
            )
        result[rel] = path
    return result


def index(domain):
    import pyarrow.parquet as pq

    require(domain in DOMAINS)
    root = ASSETS / "corpus" / domain
    root.mkdir(parents=True, exist_ok=True)
    src = sources(domain)
    db = root / "docs.partial"
    db.unlink(missing_ok=True)
    conn = sqlite3.connect(db)
    conn.execute(
        "create table docs(id text primary key,url text,shard text,grp integer,idx integer)"
    )
    h = hashlib.sha256()
    count = 0
    for rel, p in sorted(src.items()):
        if not rel.startswith("corpus/"):
            continue
        with pq.ParquetFile(p) as original:
            with pq.ParquetWriter(
                root / p.name, original.schema_arrow, compression="zstd"
            ) as out:
                for group, batch in enumerate(
                    original.iter_batches(batch_size=8, use_threads=False)
                ):
                    out.write_batch(batch, row_group_size=8)
                    for i, row in enumerate(batch.to_pylist()):
                        require(
                            set(row) == {"id", "url", "contents"}
                            and row["url"]
                            and row["contents"]
                            and row["id"] is not None
                        )
                        conn.execute(
                            "insert into docs values(?,?,?,?,?)",
                            (str(row["id"]), row["url"], p.name, group, i),
                        )
                        h.update(
                            hashlib.sha256(
                                json.dumps(row, sort_keys=True).encode()
                            ).digest()
                        )
                        count += 1
    conn.commit()
    conn.close()
    replay = hashlib.sha256()
    for p in sorted(root.glob("*.parquet")):
        with pq.ParquetFile(p) as table:
            for b in table.iter_batches(batch_size=8, use_threads=False):
                for row in b.to_pylist():
                    replay.update(
                        hashlib.sha256(
                            json.dumps(row, sort_keys=True).encode()
                        ).digest()
                    )
    require(count and replay.digest() == h.digest())
    db.replace(root / "docs.sqlite")
    for rel, p in src.items():
        if not rel.startswith("index/"):
            continue
        link = root / rel
        link.parent.mkdir(exist_ok=True)
        if not link.exists():
            link.symlink_to(p)
        require(link.resolve() == p)
    result = dict(
        count=count,
        rows_sha256=h.hexdigest(),
        lookup_sha256=digest(root / "docs.sqlite"),
        index_files=sum(k.startswith("index/") for k in src),
    )
    (HERE / "checks" / f"dr-{domain}.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(domain, count)


def render():
    path = UP / "drtulu2/environment.py"
    lock = json.loads((B / "source.json").read_text())
    require(digest(path) == lock["files"]["drtulu2/environment.py"])
    tree = ast.parse(path.read_text())
    funcs = [
        x
        for x in tree.body
        if getattr(x, "name", "") in ("_search_results", "_format_search_output")
    ]
    require(len(funcs) == 2)
    (ASSETS / "render.py").write_text(
        "from __future__ import annotations\nfrom collections.abc import Mapping\nimport json\n"
        + "\n".join(map(ast.unparse, funcs))
        + "\n"
    )


def restore():
    """Recover locked runtime dependencies. No network is needed during the Docker build."""
    import shutil, tarfile

    lock = json.loads((HERE / "checks/dr-assets.json").read_text())
    ASSETS.mkdir(exist_ok=True)

    def fetch(name, url, expected):
        path = ASSETS / name
        if not path.exists():
            tmp = path.with_suffix(".download")
            subprocess.run(
                ["curl", "-fsSL", "--retry", "3", "-o", tmp, url], check=True
            )
            require(digest(tmp) == expected)
            tmp.replace(path)
        require(digest(path) == expected)
        return path

    for name, (rel, expected) in lock["debian"].items():
        path = fetch(name + ".deb", "https://deb.debian.org/debian/" + rel, expected)
        subprocess.run(["dpkg-deb", "-x", path, ASSETS / "unpacked"], check=True)
    for name, (url, expected, member, dest) in lock["archives"].items():
        with (
            tarfile.open(fetch(name, url, expected)) as archive,
            (ASSETS / dest).open("wb") as out,
        ):
            shutil.copyfileobj(archive.extractfile(member), out)
    for key, env in [("python", "dr-env"), ("search", "search-env")]:
        folder = V / env
        if not folder.exists():
            subprocess.run(["uv", "venv", "--python", "3.12", folder], check=True)
        python = folder / "bin/python"
        installed = set(
            subprocess.check_output(
                ["uv", "pip", "freeze", "--python", python], text=True
            ).splitlines()
        )
        missing = set(lock[key]) - installed
        if missing:
            # Never replace packages in the search environment shared by other guests.
            require(key != "search" or not installed)
            subprocess.run(
                [
                    "uv",
                    "pip",
                    "install",
                    "--no-deps",
                    "--python",
                    python,
                    *sorted(missing),
                ],
                check=True,
            )
    render()


def native():
    """Stage only the binaries required by LiteRegistry's command whitelist."""
    import shutil

    require(
        digest(Path(shutil.which("rg")))
        == json.loads((HERE / "checks/dr-assets.json").read_text())["rg_16_sha256"]
    )
    bin = ASSETS / "bin"
    lib = ASSETS / "native"
    bin.mkdir(exist_ok=True)
    lib.mkdir(exist_ok=True)
    src = ASSETS / "unpacked/usr"
    for path in (src / "lib/x86_64-linux-gnu").glob("lib*.so.*"):
        shutil.copyfile(path, lib / path.name)
    for name, path in [("rg", shutil.which("rg")), ("xsv", ASSETS / "xsv")]:
        shutil.copyfile(path, bin / name)
        (bin / name).chmod(0o700)
    for name, exe in [("awk", "gawk"), ("jq", "jq"), ("pandoc", "pandoc")]:
        shutil.copyfile(src / "bin" / exe, lib / exe)
        (lib / exe).chmod(0o700)
        (bin / name).write_text(
            "#!/bin/sh\nexport LD_LIBRARY_PATH=/app/native pandoc_datadir=/app/native/pandoc-data\nexec /app/native/"
            + exe
            + ' "$@"\n'
        )
        (bin / name).chmod(0o700)
    shutil.copytree(src / "share/pandoc", lib / "pandoc-data", dirs_exist_ok=True)


def context(name):
    from shared import tree

    require(name == "dr_tulu2")
    render()
    native()
    for domain in DOMAINS:
        root = ASSETS / "corpus" / domain
        proof = json.loads((HERE / "checks" / f"dr-{domain}.json").read_text())
        require(proof["lookup_sha256"] == digest(root / "docs.sqlite"))
        yield from tree(root, "corpus/" + domain)
    lib = V / "search-env" / LIB
    for k in ("jdk4py", "jnius", "jnius_config", "pyarrow"):
        yield from tree(lib / k, "lib/" + k)
    for src, dst in tree(V / "dr-env" / LIB, "lib"):
        if not dst.startswith("lib/pyserini"):
            yield src, dst
    for rel, expected in json.loads((B / "source.json").read_text())["files"].items():
        if rel == "drtulu2/__init__.py" or rel.startswith("drtulu2/services/"):
            require(digest(UP / rel) == expected)
            yield UP / rel, rel
    yield from tree(ASSETS / "bin", "bin")
    yield from tree(ASSETS / "native", "native")
    yield ASSETS / "anserini.jar", "anserini.jar"
    yield ASSETS / "render.py", "render.py"
    yield B / "bridge.py", "bridge.py"


probe = r"""
import json,os,pathlib,re,subprocess,sys,time,urllib.request
from pathlib import Path
app=Path('/app')
assert os.getuid()==1001 and not os.access(app,os.W_OK)
for tool in ('rg','awk','jq','pandoc','xsv'):
    subprocess.run(['/app/bin/'+tool,'--version'],check=True,stdout=subprocess.DEVNULL,timeout=10)
assert not any(p.name in ('questions.jsonl','source.json','judge-prompts.json') or os.access(p,os.W_OK) for p in (app/'corpus').rglob('*'))
result={}
def ready():
    with urllib.request.urlopen('http://127.0.0.1:1212/ready',timeout=1) as r:return json.load(r)
for domain,query in [('finance','financial statements'),('web','history of mathematics'),('science','astronomy')]:
    cmd=[sys.executable,'/app/bridge.py',domain]
    p=subprocess.Popen(cmd+['serve'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(600):
            assert p.poll() is None
            try:
                if ready()['domain']==domain:break
            except OSError:pass
            time.sleep(.1)
        else:raise RuntimeError('service startup')
        def call(tool,**args):
            return subprocess.run(cmd+[tool],input=json.dumps(args).encode(),capture_output=True,timeout=135,check=True).stdout.decode()
        hits=call('search',query=query)
        urls=re.findall(r'^Source: (.+)$',hits,re.M)
        assert len(urls)==10
        out=json.loads(call('webterminal',command='browse '+urls[0]+' | head -n 3'))
        assert out['stdout'] and not out['stderr']
        bad=json.loads(call('webterminal',command='browse '+urls[0]+' | cat /etc/passwd'))
        assert bad['stderr'] and not bad['stdout']
        result[domain]=ready()
        assert result[domain]['reads']>=11
    finally:
        p.terminate()
        p.wait(timeout=20)
print(json.dumps(dict(passed=True,domains=result)))
"""


def check():
    from shared import freeze, read

    root = HERE / "images/dr_tulu2"
    image = read(root / "built.json")["id"]
    p = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "--memory=6g",
            "--memory-swap=6g",
            "--pids-limit=256",
            "--read-only",
            "--tmpfs=/tmp:size=256m",
            image,
            "sh",
            "-c",
            'ulimit -v 8388608; exec python3 -c "$1"',
            "sh",
            probe,
        ],
        capture_output=True,
        timeout=600,
    )
    if p.returncode:
        (ASSETS / "probe.log").write_bytes(p.stderr)
        raise RuntimeError("guest check failed")
    freeze(root / "checked.json", dict(image=image, **json.loads(p.stdout)))


def controls():
    from collections import Counter

    sys.path.insert(0, str(BASE / "general-rollout"))
    from benchmarks import adapter

    mod, lock, _ = adapter("dr_tulu2")
    ref = dict(
        question="What is two plus two?",
        rubrics=[
            dict(text=t, weight=w)
            for t, w in [
                ("Returns four", 2),
                ("Spells the number", 1),
                ("Contains an unrelated claim", -1),
            ]
        ],
    )

    def judgments(labels):
        return json.dumps(
            dict(
                judgments=[
                    dict(rubric_id=i, label=v, feedback="synthetic")
                    for i, v in enumerate(labels)
                ]
            )
        )

    scores = []
    for labels, expected in [
        (["pass", "pass", "fail"], 1),
        (["fail", "fail", "fail"], 0),
        (["pass", "fail", "pass"], 1 / 3),
        (["fail", "fail", "pass"], -1 / 3),
    ]:
        result = mod.verdict_with_reference(ref, judgments(labels))
        require(mod.valid_metric("score", result) and result["score"] == expected)
        scores.append(expected)
    try:
        mod.verdict_with_reference(ref, judgments(["pass"]))
    except ValueError:
        pass
    else:
        raise ValueError("missing rubric accepted")
    counts = Counter()
    _, api = mod.official()
    for cid, (files, spec, reference) in mod.prepare(None, lock):
        require(
            set(files) == {"instruction.md", "system_prompt.md", "tools.json"}
            and not spec["tools"]
        )
        require(
            [t["name"] for t in json.loads(files["tools.json"])]
            == ["search", "webterminal"]
        )
        domain = spec["guest"]["custom_tools"]["invoke"].split()[-1]
        counts[domain] += 1
        row = json.loads(reference)
        if domain == "science":
            api.normalize_rubrics(row["rubrics"])
        else:
            require(row["answer"].strip())
    require(set(counts) == set(DOMAINS))
    from core.files import freeze

    freeze(
        HERE / "checks/dr-clean-controls.json",
        dict(
            pool_sha256=lock["pool_sha256"],
            domains=counts,
            signed_scores=scores,
            incomplete_rejected=True,
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "controls":
        controls()
    elif sys.argv[1] == "check":
        check()
    elif sys.argv[1] == "restore":
        restore()
    else:
        render()
        for domain in sys.argv[1:]:
            index(domain)
