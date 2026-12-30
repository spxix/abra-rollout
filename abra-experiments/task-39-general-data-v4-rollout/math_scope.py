"""Audit final-answer objectives, retaining original references even when parsing fails."""

import json, re, collections
from sources import HERE, OUT, POOL, ROOT, secure, sha, save, read
from core import controller, pool, assets
from core.files import sha as digest, write, encoded
from selection import DATASETS, Selection
from backends.abra import require
from isolate import digest as cid_hash
from rank import files, scan

NAMES = {"mathv4": "t39-02-mathv4", "poly": "t39-03-poly"}
LEGACY = "v4_mathv4"
BUILD = OUT / "math-scope"
PROOF = re.compile(
    r"\b(?:prove|proof|show|demonstrate|establish|verify|justify|confirm that|check that|disprove|proving|deduce that|explain why)\b|证明|求证",
    re.I,
)
RESULT = re.compile(
    r"\b(?:find|evaluate|compute|determine|calculate|give|list|solve|decide|whether|express|return|report|identify|construct|derive|write|obtain|classify|simplify|indicate|what|how many|which)\b|求出|计算",
    re.I,
)
OBJECT = re.compile(
    r"\b(?:provide|give|produce|exhibit)\b[^.;]{0,60}\b(?:example|conditions?|values?|formula|equations?|functions?|intervals?|bounds?|terms?|set|range|solution|parameters?|convergence|series|sequence|coefficients?|limit|expressions?)\b",
    re.I,
)
PROSE = re.compile(
    r"^(?:q\.?e\.?d\.?|proof|proved|shown|see (?:the )?(?:proof|solution)|as (?:required|stated)|no answer|n/a|证毕)[.! ]*$",
    re.I,
)


def canonical(t):
    t = t.strip().removeprefix(r"\(").removesuffix(r"\)")
    return (
        re.sub(r"\s+|\$|\\(?:left|right|displaystyle|quad|,|;|!)|[{}]", "", t)
        .strip("., ")
        .casefold()
    )


def objective(q, a):
    # Inspect the assigned task, never the pre-conversion task or the reasoning length.
    if not PROOF.search(q):
        return "answer_task"
    if RESULT.search(q) or OBJECT.search(q):
        return "mixed_objective"
    normalized = canonical(a)
    supplied = any(
        canonical(x) == normalized
        for x in re.findall(r"\$[^$]+\$|\\\[.*?\\\]|\\\(.*?\\\)", q, re.S)
    )
    verify_given = re.search(
        r"\b(?:verify|show|prove|establish)\s+that\b.*\bgiven\b", q, re.I | re.S
    )
    if (supplied and verify_given) or PROSE.fullmatch(a.strip()):
        return "proof_only"
    return "inspect"


def review(key, rows):
    name = NAMES[key]
    root = HERE / name
    rec = controller.receipts(root / (name + "-carbon"))
    used = {
        r["sample"]["case"] for entry in rec.values() for r in entry["inputs"].values()
    }
    types = collections.Counter()
    issued = []
    release = []
    audits = []
    for i, r in enumerate(rows):
        question, answer = r["prompt"], r["reference"]["answer"]
        reason = objective(question, answer)
        types[reason] += 1
        if reason == "proof_only":
            (issued if r["id"] in used else release).append(i)
        audits.append([r["id"], reason])
    print(
        key,
        len(rows),
        types,
        "issued_proofs",
        len(issued),
        "unissued_proofs",
        len(release),
        flush=True,
    )
    return dict(
        original=len(rows),
        objectives=types,
        proof_dispatched=len(issued),
        replace=len(release),
        decisions=digest(encoded(audits)),
    ), release


def stage():
    BUILD.mkdir(mode=0o700, exist_ok=True)
    secure(BUILD)
    totals = {}
    for key, name in NAMES.items():
        old = read(POOL / (name + ".index"))
        ds = DATASETS[key]
        lines = list(pool.records(ds, assets.binding(ds)["pool_index"]))
        rows = list(map(json.loads, lines))
        require(
            len(rows) == 800
            and all(
                x["id"] == y["id"] and digest(z) == y["material_sha256"]
                for x, y, z in zip(rows, old["rows"], lines, strict=True)
            )
        )
        info, indices = review(key, rows)
        totals[ds] = info
        if key == "poly":
            paths, _ = files(key, "normal/*.parquet", 1)
            converted = {
                str(r["id"]): r["metadata"]["converted"]
                for _, _, r in scan(paths, ["id", "metadata"])
            }
            info["publisher_converted"] = sum(
                bool(converted[r["source_id"].split(":")[1]]) for r in rows
            )
            require(not indices)
            continue
        require(len(indices) == 1)
        from closed import candidates

        selection = Selection("mathv4")
        selection.seen.update(tuple(r["input_key"]) for r in old["rows"])
        for r in candidates():
            if objective(r["prompt"], r["reference"]["answer"]) == "proof_only":
                continue
            if selection.add(r):
                break
        require(len(selection.rows) == 1)
        pos = indices[0]
        line = selection.rows[0]
        lines[pos] = line
        meta = dict(selection.meta[0], dataset=LEGACY, item=LEGACY)
        old["rows"][pos] = meta
        req = read(HERE / "mathv4.json")
        prior = req["pool_sha256"]
        data = ROOT / ".data/processed/records" / (ds + ".bin")
        secure(data)
        old_store = data.read_bytes()
        require(sha(data) == prior and data.samefile(data.with_name(LEGACY + ".bin")))
        ix = ROOT / ".data/pools" / ds / (prior + ".idx")
        idx = bytearray(ix.read_bytes())
        require(sha(ix) == req["index_sha256"])
        pool.ENTRY.pack_into(
            idx,
            pos * pool.ENTRY.size,
            len(old_store),
            len(line),
            bytes.fromhex(digest(line)),
            bytes.fromhex(cid_hash(meta["id"])),
        )
        pool_hash = digest(b"".join(lines))
        info.update(
            pool_before=prior,
            pool_after=pool_hash,
            replacement_inputs_sha256=digest(encoded(selection.meta)),
            replaced=1,
        )
        req["pool_sha256"] = pool_hash
        req["index_sha256"] = digest(idx)
        counts = collections.Counter(json.loads(line)["shard"] for line in lines)
        req["summary"]["shards"] = counts
        req["summary"]["proof_replacements"] = 1
        save(BUILD / "mathv4.json", req)
        audit = sha(BUILD / "mathv4.json")
        old["sources"][LEGACY] = audit
        save(BUILD / "index.json", old)
        write(BUILD / "append.bin", line)
        write(BUILD / "pool.idx", idx)
        for label in (LEGACY, ds):
            source = dict(
                pool=label, revision=req["source"]["revision"], audit_sha256=audit
            )
            write(BUILD / (label + ".json"), encoded(source))
            entry = dict(
                sha256=pool_hash,
                index_sha256=digest(idx),
                count=800,
                bytes=sum(map(len, lines)),
                source_sha256=digest(encoded(source)),
                audit_sha256=audit,
            )
            save(BUILD / (label + ".entry"), entry)
    save(HERE / "math-scope.json", totals)
    require(
        all(
            not r["objectives"]["inspect"] and not r["proof_dispatched"]
            for r in totals.values()
        )
    )


if __name__ == "__main__":
    stage()
