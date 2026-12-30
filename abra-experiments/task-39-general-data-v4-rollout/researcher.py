"""Prefer repeated search after reading and confirmation across independent hosts."""

import re, sys
from collections import Counter
from rank import files, scan
from sources import OUT, HERE, save, read, sha
from selection import Selection
from isolate import digest
from backends.abra import require
from core.files import sha as content_sha
from benchmarks import openresearcher as adapter

HOST = re.compile(r"https?://(?:www\.)?([\w.-]+)", re.I)
PRIORITY = OUT / "researcher.rank"


def evidence(messages):
    seen = set()
    opens = 0
    discoveries = 0
    after = False
    for m in messages:
        if m["role"] == "assistant" and m.get("recipient") == "browser.search":
            discoveries += int(after)
            after = False
        if m["role"] == "tool" and m.get("name") == "browser.open":
            hosts = HOST.findall(str(m["content"]))
            if hosts:
                opens += 1
                after = True
                seen.add(hosts[0].casefold())
    return [min(discoveries, len(seen)), len(seen), discoveries, opens]


def rank():
    paths, src = files("researcher", "seed_42/*.parquet", 3)
    rows = []
    for _, __, r in scan(paths):
        rows.append(dict(id=r["qid"], key=evidence(r["messages"])))
    require(len(rows) == len({r["id"] for r in rows}) == 6102)
    rows.sort(key=lambda x: (x["key"], digest("39:" + str(x["id"]))), reverse=True)
    save(PRIORITY, dict(source=src, rows=rows))
    print(
        "ranked",
        len(rows),
        sum(row["key"][0] > 0 for row in rows),
        sha(PRIORITY),
        flush=True,
    )


def select():
    paths, src = files("researcher", "seed_42/*.parquet", 3)
    ranking = read(PRIORITY)
    require(src == ranking["source"])
    data = {r["qid"]: r for _, __, r in scan(paths, ["qid", "question", "answer"])}
    selected = Selection("researcher")
    c = Counter()
    for item in ranking["rows"]:
        r = data[item["id"]]
        row = dict(
            prompt=r["question"],
            source_id="openresearcher:" + str(r["qid"]),
            reference=dict(answer=r["answer"]),
        )
        rendered = adapter.material(row)[0]
        if selected.add(row, files={k: content_sha(b) for k, b in rendered.items()}):
            c["followup_search"] += int(item["key"][2] > 0)
            c["multiple_hosts"] += int(item["key"][1] > 1)
        if len(selected.rows) == 1000:
            break
    require(len(selected.rows) == 1000)
    return selected, src, dict(c, rank_sha256=sha(PRIORITY), eligible_input=len(data))


def main(action):
    if action == "rank":
        return rank()
    sel, source, stats = select()
    print(len(sel.rows), stats, sel.c, flush=True)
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
