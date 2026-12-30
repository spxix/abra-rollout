"""Uniform sampling over the complete isolated OpenResearcher question release."""

import sys, random
from sources import HERE, read, save, sha
from rank import files, scan
from selection import Selection
from core.files import encoded, sha as content_sha
from benchmarks import openresearcher as adapter
from backends.abra import require


def select():
    paths, src = files("researcher", "seed_42/*.parquet", 3)
    selected = Selection("researcher")
    candidates = []
    ids = set()
    incomplete = 0
    for _, _, r in scan(paths, ["qid", "question", "answer"]):
        require(r["qid"] not in ids)
        ids.add(r["qid"])
        if not (r["question"] or "").strip() or not (r["answer"] or "").strip():
            incomplete += 1
            continue
        row = dict(
            prompt=r["question"],
            source_id="openresearcher:" + str(r["qid"]),
            reference=dict(answer=r["answer"]),
        )
        rendered = adapter.material(row)[0]
        inputs = {k: content_sha(b) for k, b in rendered.items()}
        ok = selected.screen(row, files=inputs)
        if ok:
            candidates.append((row, inputs, ok))
    require(
        len(ids) == 6102
        and len(ids) == len(candidates) + sum(selected.c.values()) + incomplete
    )
    eligible = content_sha(encoded([c[2] for c in candidates]))
    sample = random.Random(39).sample(candidates, 1000)
    stats = dict(
        raw=len(ids),
        incomplete=incomplete,
        excluded=dict(selected.c),
        eligible=len(candidates),
        seed=39,
        eligible_sha256=eligible,
        order_sha256=content_sha(encoded([c[2] for c in sample])),
    )
    for row, inputs, (cid, key) in sample:
        selected.seen.remove(key)
        require(selected.add(row, files=inputs) and selected.meta[-1]["id"] == cid)
    require(len(selected.rows) == 1000)
    return selected, src, stats


def main(action):
    sel, source, stats = select()
    print(len(sel.rows), stats, sel.c, flush=True)
    save(
        HERE / "researcher-draw.json",
        dict(source=source, **stats, selected=len(sel.rows)),
    )
    if action == "seal":
        proof = HERE / "search-image.json"
        image = read(proof)
        require(image["corpus_revision"] == "8367703babe6e080899a48782f365c284c32b668")
        sel.seal(
            source,
            stats,
            dict(image=image["image"], index_proof=sha(proof), browser=adapter.PIN),
        )
    else:
        require(action == "check")


if __name__ == "__main__":
    main(sys.argv[1])
