"""Read-only analytic workers. Send only pinned code/assets and in-memory batches to the mounted owner."""

import gzip
import io
import json
import shlex
import zipfile
from functools import lru_cache
from pathlib import Path

from evidence import DS, HERE, analysis_host, require, sha

PINS = {
    "tokenizer.json": "c90dfa01249db1be4245780a052ede752e1361c612ac6d08e2bdada7d599476b",
    "encoding/encoding.py": "bd194ea0bb5f65f0ceb16d9c7264edcc78e7abfee39b3722d943813626c5487f",
    "chat_template.jinja": "fdcec095c496ddd4f7bf5272d906814a2f59c781a9a5075feefa6eae337b9910",
    "inference/image_processor.py": "a7879f4e2459d35f23f6aa61d6eaa8d287e8a7c501bfe304864237b18ed2efe6",
    "inference/config.json": "2e84f45cf1dac8c7fcbb200e96667d4b913275690668ed496f24c7747207a809",
}
ABI = "ceb9ccd6aaa1223b1345827064142aaf9d35a1786ac44c3277bf0a72ff32ea49"
SKILL = Path(
    "/SPXvePFS/users/wndai/.codex/plugins/cache/deoxys/domain-abra/1.0.13/skills"
)
READERS = {
    "analyze-abra-trajectory/scripts/analyze_session.py": "804d53e6d4b2c3eb15ed903f432d20098e0aa0681c1820f0d4ed17ff91a6b962",
    "trajectory-reasoning-tagger/scripts/trace_input.py": "16ad469431afa00d9a270470f41bb57f65a12e53399cd901b383611058d943b2",
}
LIBS = {
    "jinja2": "a622fb2e2f2b8df6facde5454953684c30d7b32ae34b0b206779424669905ddb",
    "markupsafe": "e0e266d2079f2eec355819c724ef315b579c414c7c2f2d5be996f53ec0959ecb",
}

BOOT = r"""
import gzip,io,json,sys,os,tempfile,zipfile,traceback,importlib
try:
    with tempfile.TemporaryDirectory(prefix='t21-code-') as scratch:
        src=sys.stdin.buffer
        n=int(src.readline())
        with zipfile.ZipFile(io.BytesIO(src.read(n))) as z: z.extractall(scratch)
        sys.path.insert(0,scratch)
        worker=importlib.import_module(sys.argv[1])
        result=worker.run(src.read())
    out={'result':result}
except Exception as exc:
    out={'error':type(exc).__name__,'where':[(x.name,x.lineno) for x in traceback.extract_tb(exc.__traceback__)[-6:]]}
sys.stdout.buffer.write(gzip.compress(json.dumps(out,allow_nan=False,separators=(',',':')).encode(),compresslevel=3))
"""


@lru_cache(None)
def bundle(module, tokenize=True, k3=False):
    stream = io.BytesIO()
    with zipfile.ZipFile(
        stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3
    ) as z:
        if k3:
            import base64

            import training

            require(module == "protocol" and not tokenize)
            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(training.bundle()))
            ) as assets:
                for name in assets.namelist():
                    z.writestr(name, assets.read(name))
        if tokenize:
            import tokenizers

            binary = Path(tokenizers.tokenizers.__file__).read_bytes()
            require(sha(binary) == ABI)
            z.writestr("tokenizers.abi3.so", binary)
            for path, expected in PINS.items():
                data = (DS / path).read_bytes()
                require(sha(data) == expected)
                z.writestr(Path(path).name, data)
        if module == "contract":
            import importlib

            z.write(HERE / "loader_gate.py", "loader_gate.py")
            z.write(HERE / "ablation.py", "ablation.py")
            for lib, expect in LIBS.items():
                base = Path(importlib.import_module(lib).__file__).parent
                sources = {p.name: p.read_bytes() for p in sorted(base.glob("*.py"))}
                require(
                    sha(b"".join(name.encode() + b for name, b in sources.items()))
                    == expect
                )
                for name, b in sources.items():
                    z.writestr(lib + "/" + name, b)
        if module in ("phases", "compact"):
            import base64

            import training

            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(training.bundle(screen=True)))
            ) as release:
                for source in ("reader.py", "joined.py"):
                    z.writestr(source, release.read(source))
            z.write(HERE / "execution.py", "execution.py")
        if module == "compact":
            for source in ("phases.py", "protocol.py"):
                z.write(HERE / source, source)
        if module in ("contract", "protocol", "phases", "compact"):
            z.write(HERE / "delivery.py", "delivery.py")
        if module == "closure":
            z.write(HERE / "probes.py", "probes.py")
        if module == "answers":
            z.write(HERE / "judgment.py", "judgment.py")
        if module == "trail":
            for path, expect in READERS.items():
                data = (SKILL / path).read_bytes()
                require(sha(data) == expect)
                z.writestr(Path(path).name, data)
        for name in {module, "behavior", "traces"}:
            z.write(HERE / (name + ".py"), name + ".py")
    return stream.getvalue()


def process(module, payload, tokenize=True, timeout=1800, *, k3=False):
    code = bundle(module, tokenize, k3)
    data = str(len(code)).encode() + b"\n" + code + payload
    cmd = (
        "umask 077; export TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=1; nice -n 8 python3 -B -c "
        + shlex.quote(BOOT)
        + " "
        + shlex.quote(module)
    )
    result = json.loads(gzip.decompress(analysis_host.ssh(cmd, data, timeout=timeout)))
    if "error" in result:
        raise RuntimeError(result["error"], result["where"])
    return result["result"]
