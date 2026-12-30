"""Freeze selected Task-39 material and enroll the corresponding catalog and draw."""

import fcntl, hashlib, json, re
from collections import Counter
from sources import HERE, OUT, POOL, ROOT, read, save, secure, sha
from rank import BUDGET
from core.pool import ENTRY
from core.files import encoded, freeze, write
from backends.abra import require
from isolate import collected, evaluation, digest, file_key
from draw import draw

BASE = ROOT / "general-rollout"
ORDER = dict(
    mathv4="02", poly="03", sci266="04", spark="05", envfactory="06", researcher="07"
)
DATASETS = {
    "mathv4": "nemotron_sft_math_v4",
    "poly": "polymath",
    "sci266": "cisco_rl_reasoning",
    "envfactory": "envfactory_rl",
    "spark": "spark_234k",
    "researcher": "openresearcher",
}
RISK = re.compile(
    r"\b(?:cryptanaly\w*|cryptograph\w* (?:attack|break)|ecdlp|discrete logarithm problem|"
    r"rsa (?:attack|key recovery|modulus)|collision attack|password crack\w*|malware evasion|"
    r"reverse shell|weaponiz\w*|gain.of.function|infectious clone|pathogen engineering|"
    r"(?:enhanc\w+|increas\w+) (?:the )?(?:virulence|transmissibility)|"
    r"(?:protocol|procedure) (?:for|to) (?:culture|cultivate|transform|infect|transfect|synthesize|clone|amplify|grow)|"
    r"(?:design|optimize|provide) (?:an? )?(?:primers?|viral vector|guide rna|wet.lab protocol))\b",
    re.I,
)


def safe(prompt, *materials):
    return not any(RISK.search(s) for s in (prompt, *materials) if s)


class Selection:
    def __init__(self, name):
        self.name = name
        self.ds = DATASETS[name]
        self.run = "t39-" + ORDER[name] + "-" + name
        self.seen = {
            tuple(x["input_key"])
            for p in POOL.glob("t39-*.index")
            if p.stem != self.run
            for x in read(p)["rows"]
        }
        self.c = Counter()
        self.rows = []
        self.meta = []

    def screen(self, row, original=(), materials=(), files=None):
        prompt = row["prompt"]
        ident = str(row["source_id"])
        require(
            not ident.isdecimal()
        )  # Numeric ordinals require the publisher namespace.
        cid = digest(self.name + "\n" + ident)[:24]
        if not prompt.strip() or not safe(prompt, *original, *materials):
            self.c["safety_or_empty"] += 1
            return False
        key = file_key(
            files if files is not None else {"instruction.md": digest(prompt)}
        )
        if key in self.seen or collected(key):
            self.c["same_input"] += 1
            return False
        reason = evaluation(
            prompt, materials=materials, originals=original, ids=[ident, cid]
        )
        if reason:
            self.c[reason] += 1
            return False
        self.seen.add(key)
        return cid, key

    def add(self, row, original=(), materials=(), files=None):
        accepted = self.screen(row, original, materials, files)
        if not accepted:
            return False
        cid, key = accepted
        data = dict(row, id=cid)
        raw = (
            json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            + "\n"
        ).encode()
        self.rows.append(raw)
        self.meta.append(
            dict(
                dataset=self.ds,
                item=self.ds,
                id=cid,
                input_key=key,
                material_sha256=hashlib.sha256(raw).hexdigest(),
            )
        )
        return True

    def seal(self, source, details, extra=None):
        require(
            len(self.rows) == BUDGET[self.name] == len({x["id"] for x in self.meta})
        )
        with (POOL / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            idx = bytearray()
            size = 0
            for line, r in zip(self.rows, self.meta, strict=True):
                idx.extend(
                    ENTRY.pack(
                        size,
                        len(line),
                        bytes.fromhex(r["material_sha256"]),
                        bytes.fromhex(digest(r["id"])),
                    )
                )
                size += len(line)
            base = ROOT / ".data/processed/records"
            secure(base)
            store = base / (self.ds + ".bin")
            write(store, b"".join(self.rows))
            secure(store)
            index = ROOT / ".data/pools" / self.ds / (sha(store) + ".idx")
            write(index, idx)
            secure(index.parent)
            secure(index)
            audit = HERE / (self.name + ".json")
            save(
                audit,
                dict(
                    source=source,
                    selection=len(self.meta),
                    checks=self.c,
                    summary=details,
                    evaluation=sha(OUT / "eval.keys"),
                    history=sha(OUT / "carbon-history.json"),
                    pool_sha256=sha(store),
                    index_sha256=sha(index),
                ),
            )
            path = BASE / "benchmarks" / self.ds / "source.json"
            freeze(
                path,
                dict(
                    pool=self.ds,
                    revision=source["revision"],
                    audit_sha256=sha(audit),
                    **(extra or {}),
                ),
            )
            entry = dict(
                sha256=sha(store),
                index_sha256=sha(index),
                count=len(self.rows),
                bytes=size,
                source_sha256=sha(path),
                audit_sha256=sha(audit),
            )
            catalog = BASE / "configs/pools.json"
            cat = read(catalog)
            require(
                cat["pools"].setdefault(self.ds, entry) == entry
                and cat["sources"].setdefault(self.ds, sha(audit)) == sha(audit)
            )
            write(catalog, encoded(cat), replace=True)
            draw(self.run, self.meta)
