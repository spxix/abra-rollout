"""Lightweight fingerprinting, with only nonreversible keys sent to the analysis host."""

import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

from core import pool
from core.files import encoded, freeze, read, sha

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / "general-rollout"
OUT = ROOT / ".data/processed" / HERE.name / "isolation"
HISTORY = HERE.parent / "task-13-omni/data"
sys.path.insert(0, str(HISTORY))
from dedup import Blacklist, CompactWindows, windows
from blacklist import require
from freeze import digest

CATALOG = read(BASE / "configs/pools.json")
OLD = (
    "arena deepcoder deepmath dr_tulu2 ifevalg nemotron_if science_open science_python "
    "swe_rebench tmax vqa workplace"
).split()
CODE = re.compile(
    r"\b(?:malware|exploits?|crypto(?:graph\w*|anal\w*)?|ransomware|pentest|phishing|vulnerabilit\w*|"
    r"rsa|ecdlp|elliptic curve|aes|discrete log\w*|hash collision|factorization of large|"
    r"key recovery|cve-\d+|password cracking|reverse shell|XSS|SQL injection)\b",
    re.I,
)


def normal(s):
    return " ".join(
        re.findall(r"\w+|[+<>^=*/%-]", unicodedata.normalize("NFKC", s).casefold())
    )


def identity(s):
    return hashlib.blake2b(s.encode(), digest_size=16).digest()


def keys(s):
    norm = normal(s)
    shape = re.sub(r"\d+", "#", norm)
    return (
        identity(norm),
        identity(shape),
        identity(" ".join(sorted(set(shape.split())))),
    )


def init():
    os.umask(0o077)
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(OUT.resolve() == OUT and OUT.stat().st_mode & 0o777 == 0o700)
    require(digest(HISTORY / "blacklist.json") == CATALOG["blacklist_sha256"])


def historical():
    init()
    meta = {}
    for name in OLD:
        item = CATALOG["pools"][name]
        path = OUT / (name + ".keys")
        tmp = path.with_suffix(".tmp")
        count = 0
        with tmp.open("wb") as stream:
            for line in pool.records(name, item):
                row = json.loads(line)
                stream.write(b"".join(keys(row["prompt"])))
                count += 1
        require(count == item["count"] and tmp.stat().st_size == count * 48)
        if path.exists():
            require(digest(tmp) == digest(path))
            tmp.unlink()
        else:
            tmp.rename(path)
        meta[name] = dict(
            count=count,
            sha256=digest(path),
            pool=item["sha256"],
            index=item["index_sha256"],
        )
        print(name, count, flush=True)
    require(sum(v["count"] for v in meta.values()) == 588766)
    freeze(HERE / "checks" / "historical.json", meta)


class WriteWindows:
    serial = 0

    def __init__(self):
        self.name = ("documents", "prompts")[WriteWindows.serial]
        WriteWindows.serial += 1
        self.path = OUT / (self.name + ".grams")
        self.output = self.path.with_suffix(".part").open("wb")
        self.size = 0

    def update(self, seq):
        for entry in seq:
            self.output.write(CompactWindows.key(entry))
            self.size += 1

    def __len__(self):
        return self.size

    def finish(self):
        self.output.close()
        tmp = self.path.with_suffix(".part")
        if self.path.exists():
            require(digest(tmp) == digest(self.path))
            tmp.unlink()
        else:
            tmp.rename(self.path)
        return dict(windows=self.size, sha256=digest(self.path))


def evaluation():
    init()
    b = Blacklist(WriteWindows)
    groups = read(HISTORY / "blacklist.json")
    proof = dict(
        blacklist=CATALOG["blacklist_sha256"],
        sources={k: v["count"] for k, v in groups.items()},
        repos=len(b.repos),
        documents=b.document_proof,
        files={x.name: x.finish() for x in (b.grams, b.documents)},
    )
    freeze(OUT / "repos.json", sorted(b.repos))
    freeze(HERE / "checks/evaluation.json", proof)
    print("windows", len(b.grams), len(b.documents), flush=True)


# Transfer only the irreversible comparison keys. Source bytes stay under .data.
def fingerprints():
    history = read(HERE / "checks/historical.json")
    check = read(HERE / "checks/evaluation.json")
    result = {k + ".keys": history[k]["sha256"] for k in OLD}
    result.update(
        {k + ".grams": check["files"][k]["sha256"] for k in ("prompts", "documents")}
    )
    return result


def remote(program, payload=b""):
    import shlex
    from backends.analysis_host import ssh

    refs = fingerprints()
    preamble = f"""import hashlib,sys,os,json,stat,pathlib
os.umask(0o077)
root=pathlib.Path.home()/'.data'/'task-28-next-data-integration'/'{sha(encoded(refs))}'
root.mkdir(mode=0o700,parents=True,exist_ok=True)
assert root.resolve()==root and all(stat.S_IMODE(p.stat().st_mode)==0o700 for p in (root,root.parent,root.parent.parent))
os.chdir(root)
refs={refs!r}
def checksum(path):
    with open(path,'rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()
"""
    return ssh("umask 077; python3 -B -c " + shlex.quote(preamble + program), payload)


def upload():
    init()
    for name, d in fingerprints().items():
        require(d == digest(OUT / name))
        if (
            remote(
                f"print(os.path.isfile('{name}') and checksum('{name}')==refs['{name}'])"
            ).strip()
            == b"True"
        ):
            continue
        with (OUT / name).open("rb") as f:
            offset = 0
            while chunk := f.read(16 * 1024**2):
                remote(
                    f"""
p='{name}.part'
with open(p,'wb' if {offset}==0 else 'ab') as f:
    assert f.tell()=={offset}
    f.write(sys.stdin.buffer.read())
""",
                    chunk,
                )
                offset += len(chunk)
        remote(
            f"assert checksum('{name}.part')==refs['{name}'];os.replace('{name}.part','{name}')"
        )
        print(name, flush=True)
    proof = json.loads(
        remote("""
import numpy as np
for key,v in refs.items(): assert checksum(key)==v
results={}
for out,ext in [('old','.keys'),('documents','documents.grams'),('prompts','prompts.grams')]:
    a=np.unique(np.concatenate([np.fromfile(key,dtype='V16') for key in refs if key.endswith(ext)]))
    dest=out+'.sorted'
    a.tofile(dest+'.part')
    os.replace(dest+'.part',dest)
    results[out]=dict(keys=len(a),sha256=checksum(dest))
print(json.dumps(results))
""")
    )
    freeze(HERE / "checks/matching.json", proof)
    print({k: v["keys"] for k, v in proof.items()})


def matches(rows):
    """Return one bit per row for old pool identity, blacklist and long document."""
    import struct

    checks = read(HERE / "checks/matching.json")
    payload = bytearray()
    for prompt, materials in rows:
        group = set(
            CompactWindows.key(g)
            for text in (prompt, *materials)
            for g in windows(text)
        )
        payload.extend(struct.pack(">I", len(group)))
        payload.extend(b"".join(keys(prompt)))
        payload.extend(b"".join(sorted(group)))
    result = remote(
        f"checks={checks!r}\n"
        + """
import numpy as np,struct
def load(key):
    path=key+'.sorted'
    assert checksum(path)==checks[key]['sha256']
    return np.memmap(path,dtype='V16',mode='r')
def hit(a,b):
    if not len(b):return 0
    x=np.searchsorted(a,b)
    mask=x<len(a)
    return int((a[x[mask]]==b[mask]).any())
old,black,docs=(load(k) for k in ('old','prompts','documents'))
f=sys.stdin.buffer
while head:=f.read(4):
    n,=struct.unpack('>I',head)
    k=np.frombuffer(f.read(48),dtype='V16')
    g=np.frombuffer(f.read(n*16),dtype='V16')
    assert len(k)==3 and len(g)==n
    sys.stdout.buffer.write(bytes([hit(old,k),hit(black,g),hit(docs,g)]))
""",
        payload,
    )
    require(len(result) == 3 * len(rows))
    return list(zip(*[iter(result)] * 3, strict=True))


if __name__ == "__main__":
    {"old": historical, "eval": evaluation, "upload": upload}[sys.argv[1]]()


def cache_sorted():
    """Mirror only the previously audited sorted hashes, with exact digest and permission checks."""
    from core.files import write

    init()
    for name, proof in read(HERE / "checks/matching.json").items():
        path = OUT / (name + ".sorted")
        if not path.exists():
            raw = remote(
                f"sys.stdout.buffer.write(pathlib.Path('{name}.sorted').read_bytes())"
            )
            require(sha(raw) == proof["sha256"])
            write(path, raw)
        require(
            path.stat().st_mode & 0o777 == 0o600 and digest(path) == proof["sha256"]
        )


def mapped(*, exact=False):
    """Same three searches as matches(), over read-only, digest-checked memory maps."""
    import numpy as np

    cache_sorted()
    old, blacklist, docs = (
        np.memmap(OUT / (k + ".sorted"), dtype="V16", mode="r")
        for k in ("old", "prompts", "documents")
    )

    def has(index, raw):
        b = np.frombuffer(raw, dtype="V16")
        if not len(b):
            return 0
        x = np.searchsorted(index, b)
        ok = x < len(index)
        return int((index[x[ok]] == b[ok]).any())

    def match(rows):
        flags = []
        for prompt, materials in rows:
            ks = identity(normal(prompt)) if exact else b"".join(keys(prompt))
            groups = b"".join(
                CompactWindows.key(g) for t in (prompt, *materials) for g in windows(t)
            )
            flags.append((has(old, ks), has(blacklist, groups), has(docs, groups)))
        return flags

    return match
