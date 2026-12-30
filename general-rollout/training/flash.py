"""Measure original projections in memory before eligibility, using the OCC encoder."""

import gzip
import json
import shlex
from itertools import batched

from backends.analysis_host import ssh
from core.files import encoded, freeze, read, sha
from . import HERE, bundle
from .occ import MODEL, check
from .occ.ingest import project
from .occ.measure import ABI, PINS, measure
from .reader import fingerprint

BOOT = """
import base64,gzip,io,json,sys,tempfile,zipfile
with tempfile.TemporaryDirectory() as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.buffer.readline()))) as z:
        z.extractall(folder)
    sys.path.insert(0,folder)
    import reader
    with gzip.GzipFile(fileobj=sys.stdout.buffer,mode="wb",compresslevel=2) as stream:
        for source in json.load(sys.stdin):
            rows,events=reader.source_rows(source)
            ms,tools,trace=reader.project(rows)
            delivery=[e["type"] for e in events if e["type"] in ("answer","run.started","run.completed","run.failed")]
            stream.write(json.dumps([source,ms,tools,trace,delivery],ensure_ascii=False).encode()+b"\\n")
"""


def version():
    return dict(
        model=MODEL,
        assets=PINS,
        abi=ABI,
        code={
            k: sha((HERE / k).read_bytes())
            for k in ("reader.py", "flash.py", "occ/ingest.py", "occ/measure.py")
        },
    )


def original(ms, tools, trace):
    h = fingerprint([ms, tools])
    result = dict(trace=trace, projection_sha256=h, flash1214={})
    if trace.get("unpaired") or not trace.get("turns"):
        return result
    meta = dict(
        id=h,
        original_id=h,
        retained_from=0,
        target_start=0,
        target_end=trace["turns"],
        segment=0,
    )
    row = project(ms, tools, meta, dict(question=h, item="", batch="", policy=""))
    try:
        info = measure(row, details=True)
    except ValueError:
        # A failed assistant turn can lack a closing token. Never reconstruct
        # a span or supply a zero token count for a malformed projection.
        if trace.get("error_turns"):
            return result
        raise
    result.update(spans=info.pop("spans"), token_sha256=info.pop("digest"))
    info.update(
        assistant_turns=info.pop("turns"),
        missing_thinking_turns=trace["missing"],
        redacted=trace["redacted"],
    )
    result["flash1214"] = info
    return result


def fetch(sources):
    payload = bundle(screen=True).encode() + b"\n" + encoded(sources)
    raw = ssh("umask 077; python3 -B -c " + shlex.quote(BOOT), payload, timeout=1800)
    for src, line in zip(sources, gzip.decompress(raw).splitlines(), strict=True):
        got, ms, tools, trace, delivery = json.loads(line)
        check(src == got)
        yield dict(
            **original(ms, tools, trace),
            delivery=delivery,
            source_sha256=sha(encoded(src)),
        )


def counts(sources, cache):
    v = version()
    paths = {k: cache / (sha(encoded([v, s])) + ".json") for k, s in sources.items()}
    for group in batched((k for k, p in paths.items() if not p.exists()), 4):
        for key, result in zip(group, fetch([sources[k] for k in group]), strict=True):
            freeze(paths[key], dict(**result, version=v))
    for k, p in paths.items():
        result = read(p)
        check(
            result["version"] == v
            and result["source_sha256"] == sha(encoded(sources[k]))
        )
        yield k, result


def verify(rows, expected):
    v = version()
    for group in batched(rows, 4):
        for row, proof in zip(group, fetch([r["source"] for r in group]), strict=True):
            check(
                row["version"] == v
                and all(row[k] == value for k, value in proof.items())
            )
    return dict(
        rows=len(rows),
        sha256=expected,
        tokenizer=MODEL,
        **{
            k: sum(r["flash1214"][k] for r in rows)
            for k in ("full_tokens", "supervision_tokens", "images")
        },
    )
