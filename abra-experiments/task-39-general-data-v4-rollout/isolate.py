"""All historical pool generations, including retired indexes, plus verified evaluation grams."""

import hashlib, json, re, sys, os, unicodedata
from collections import Counter
import numpy as np
from sources import ROOT, HERE, OUT, RAW, POOL, sha, secure, read, save
from core.pool import ENTRY, DATA

sys.path.insert(0, str(HERE.parent / "task-28-next-data-integration"))
import isolation as iso
from dedup import windows, CompactWindows


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def family(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"\\(?:left|right|mathrm|text|displaystyle|dfrac|frac)\b", " ", text)
    return re.sub(r"\d+", "#", "".join(re.findall(r"\w+", text)))


def keys(text):
    return (*iso.keys(text), iso.identity(family(text)))


def history():
    meta = {}
    for folder in sorted((DATA / "pools").iterdir()):
        store = DATA / "processed/records" / (folder.name + ".bin")
        if not store.exists() or folder.name.startswith("v4_"):
            continue
        indexes = sorted(folder.glob("*.idx"))
        if not indexes:
            raise ValueError("missing index")
        wanted = set()
        for f in indexes:
            secure(f)
            wanted.update(
                (h, k) for start, n, h, k in ENTRY.iter_unpack(f.read_bytes())
            )
        dest = OUT / (folder.name + ".keys")
        count = len(wanted)
        with store.open("rb") as stream, dest.with_suffix(".part").open("wb") as out:
            for line in stream:
                h = hashlib.sha256(line).digest()
                row = json.loads(line)
                pair = (h, hashlib.sha256(row["id"].encode()).digest())
                if pair in wanted:
                    wanted.remove(pair)
                    out.write(b"".join(keys(row["prompt"])))
                    out.write(iso.identity(row["id"]))
        if wanted:
            raise ValueError("unresolved historical hashes", folder.name, len(wanted))
        dest.with_suffix(".part").replace(dest)
        meta[folder.name] = dict(
            records=count, indexes={x.stem: sha(x) for x in indexes}, sha256=sha(dest)
        )
        print(folder.name, count, flush=True)
    b = iso.HISTORY / "blacklist.json"
    if sha(b) != iso.CATALOG["blacklist_sha256"]:
        raise ValueError("blacklist drift")
    with (OUT / "eval.keys").open("wb") as out:
        for slug, info in read(b).items():
            path = DATA / "processed/omni/data/blacklist" / (slug + ".jsonl")
            if sha(path) != info["sha256"]:
                raise ValueError("history")
            for line in path.open("rb"):
                row = json.loads(line)
                out.write(b"".join(keys(row["prompt"])))
                out.write(iso.identity(row["id"]))
    save(
        OUT / "history.json",
        dict(sets=meta, blacklist=sha(b), evaluation=sha(OUT / "eval.keys")),
    )
    print("total", sum(x["records"] for x in meta.values()))
    iso.cache_sorted()
    # External sort with a bounded resident set. Process only irreversible keys.
    import subprocess

    tmp = OUT / "history.part"
    with tmp.open("wb") as stream:
        with subprocess.Popen(
            ["sort", "-u", "-S", "48M", "-T", str(OUT)],
            env=dict(os.environ, LC_ALL="C"),
            stdin=subprocess.PIPE,
            stdout=stream,
        ) as p:
            for f in sorted(OUT.glob("*.keys")):
                with f.open("rb") as fd:
                    while raw := fd.read(16 * 8192):
                        p.stdin.write(
                            b"".join(
                                raw[i : i + 16].hex().encode() + b"\n"
                                for i in range(0, len(raw), 16)
                            )
                        )
            p.stdin.close()
            if p.wait():
                raise RuntimeError("sort")
    dest = OUT / "history.sorted"
    with tmp.open("rb") as stream, dest.open("wb") as out:
        while block := stream.read(33 * 8192):
            out.write(bytes.fromhex(block.decode()))
    tmp.unlink()
    save(
        HERE / "history.json",
        dict(
            pools=len(meta),
            records=sum(x["records"] for x in meta.values()),
            versions=sum(len(x["indexes"]) for x in meta.values()),
            snapshot=sha(OUT / "history.json"),
            sorted=sha(dest),
            evaluation=iso.read(iso.HERE / "checks/evaluation.json"),
        ),
    )


# Exclude unsafe requests and ambiguous benchmark families before materialization.
EXCLUDE = re.compile(
    r"\b(?:browsecomp|officeqa|aa[- ]lcr|automationbench|mmmu|hle|gpqa|aime|hmmt|arxiv|ifbench|swe-bench|treasury bulletin|humanity.s last exam|olympiad|prompt injection|system prompt|ignore (?:all |the )?previous instructions|passwords?|credentials?|private key|api key|pathogens?|viruses|toxin|bioweapon|culturing|synthesis of|explosives?|weapons?|crypt\w*|cipher\w*|prime factor\w*|discrete logarithms?|lattice reduction|sha[- ]?\d+|diffie.hellman|factoring|malicious code|hacking|inject\w* attack)\b",
    re.I,
)


def unsafe(text):
    return bool(EXCLUDE.search(text) or iso.CODE.search(text))


class Gate:
    def __init__(self):
        ref = read(HERE / "history.json")
        if (
            sha(OUT / "history.sorted") != ref["sorted"]
            or sha(OUT / "history.json") != ref["snapshot"]
        ):
            raise ValueError("stale")
        self.history = np.memmap(OUT / "history.sorted", dtype="V16", mode="r")
        self.match = iso.mapped()
        self.seen = set()
        for p in POOL.glob("*.json"):
            for row in read(p)["rows"]:
                self.seen.update(row["families"])

    def check(self, prompt, materials, originals=(), ids=()):
        if not family(prompt) or any(
            unsafe(t) for t in [prompt, *materials, *originals]
        ):
            return "scope"
        fingerprints = [k for text in (prompt, *originals) for k in keys(text)] + [
            iso.identity(i) for i in ids
        ]
        if any(k.hex() in self.seen for k in fingerprints):
            return "family"
        raw = np.frombuffer(b"".join(fingerprints), dtype="V16")
        x = np.searchsorted(self.history, raw)
        ok = x < len(self.history)
        if (self.history[x[ok]] == raw[ok]).any():
            return "history"
        old, black, docs = self.match([(prompt, [*materials, *originals])])[0]
        if old or black or docs:
            return "evaluation"
        return [k.hex() for k in fingerprints]


if __name__ == "__main__":
    history()
