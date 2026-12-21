"""Bounded frozen web and diagram panels. Judges only see isolated, filtered candidates."""

import collections, os, base64, json, re, sys
from admit import (
    HERE,
    DATA,
    guard,
    require,
    read,
    sha,
    freeze,
    encoded,
    digest,
    filter_rows,
    build,
)
from compatibility import records
from filters import sensitive, reject
from overlap import norm
from figures import originals


def web():
    hot = set()
    for line in (DATA / "prepared/hotpot/rows.bin").open("rb"):
        hot.update(norm(t) for t, i in json.loads(line)["reference"]["support"])
    counts = collections.Counter()
    chosen = []
    for x in records(
        "orbit",
        [
            "_id",
            "question",
            "answer",
            "external_judge",
            "seed",
            "scraped_documents",
            "verification_checklist",
            "citation_urls",
        ],
    ):
        counts["raw"] += 1
        if (
            not x["external_judge"]
            or x["external_judge"].casefold() == "human"
            or norm(x["seed"]) in hot
        ):
            continue
        facts = x["verification_checklist"]
        if (
            not 2 <= len(facts) <= 6
            or len(x["answer"]) > 90
            or any(not f["citations"] or not f["text"] for f in facts)
        ):
            continue
        urls = [
            [x["citation_urls"].get(cid.strip("[]")) for cid in f["citations"]]
            for f in facts
        ]
        used = set(sum(urls, []))
        if not 2 <= len(used) <= 5:
            continue
        docs = {d["url"]: d["text"] for d in x["scraped_documents"] if d["text"]}
        if not used.issubset(docs):
            continue
        counts["compact_links"] += 1
        if (
            max(len(docs[u]) for u in used) > 24000
            or sum(len(docs[u]) for u in used) > 55000
        ):
            continue
        counts["compact_pages"] += 1
        if norm(x["answer"]) == "" or not any(
            norm(x["answer"]) in norm(docs[u]) for u in used
        ):
            continue
        combined = "\n".join(
            [
                x["question"],
                x["answer"],
                x["seed"],
                *(f["text"] for f in facts),
                *(u + " " + docs[u] for u in used),
            ]
        )
        if sensitive(combined) or guard.CODE.search(combined) or reject(x["question"]):
            continue
        ratios = []
        for fact, group in zip(facts, urls):
            tokens = set(norm(fact["text"]).split())
            ratios.append(
                max(
                    len(tokens & set(norm(docs[u]).split())) / max(len(tokens), 1)
                    for u in group
                )
            )
        counts["precheck"] += 1
        titles = {u: f"Page {i}" for i, u in enumerate(sorted(used), 1)}
        pages = {
            titles[u]: [u] + [s.strip() for s in docs[u].splitlines() if s.strip()]
            for u in sorted(used)
        }
        ref = dict(
            question=x["question"],
            answer=x["answer"],
            pages=pages,
            facts=[f["text"] for f in facts],
            sources=[[titles[u] for u in group] for group in urls],
        )
        chosen.append(
            (
                min(ratios),
                dict(
                    origin=x["_id"],
                    family=norm(x["seed"]),
                    stratum=str(len(used)),
                    prompt=x["question"],
                    reference=ref,
                    pages=pages,
                ),
                [combined],
            )
        )
    chosen.sort(key=lambda x: (-x[0], sha(encoded(x[1]["origin"]))))
    seen = set()
    data = []
    for ratio, row, extra in chosen:
        urls = {doc[0] for doc in row["pages"].values()}
        if not urls.isdisjoint(seen) or ratio < 0.45:
            continue
        seen.update(urls)
        data.append([row, extra])
        if len(data) == 24:
            break
    print(counts, len(data), flush=True)
    freeze(DATA / "orbit-panel.json", data)
    freeze(
        HERE / "checks/orbit.scope.json",
        dict(
            counts=counts, selected=len(data), sha256=digest(DATA / "orbit-panel.json")
        ),
    )


def physics():
    path = DATA / "phys-figures.json"
    require(digest(path) == read(HERE / "checks/phys.figures.json")["sha256"])
    keep = read(path)
    panel = []
    c = collections.Counter()
    for n, r, raw in originals("phys"):
        c["raw"] += 1
        if keep.get(sha(n.encode())) != sha(raw):
            continue
        q = r["question_structure"]
        keys = ["sub_question_" + str(i + 1) for i in range(len(r["answer"]))]
        if (
            not 2 <= len(keys) <= 3
            or set(q) != {"context", *keys}
            or set(r["explanation_steps"]) != set(keys)
        ):
            continue
        prompt = "\n".join(
            [q["context"]] + [str(i + 1) + ". " + q[k] for i, k in enumerate(keys)]
        )
        texts = json.dumps(r, ensure_ascii=False)
        if (
            reject(prompt)
            or sensitive(texts)
            or guard.CODE.search(texts)
            or not all(isinstance(x, str) and x.strip() for x in r["answer"])
        ):
            continue
        if not re.search(r"(?i)fig(?:ure)?\b|diagram|graph|shown|如图", prompt):
            continue
        c["explicit"] += 1
        weights = [len(r["explanation_steps"][k]) for k in keys]
        if not all(weights) or not raw.startswith((b"\x89PNG", b"\xff\xd8")):
            continue
        ref = dict(
            question=prompt,
            answers=r["answer"],
            steps=[r["explanation_steps"][k] for k in keys],
            weights=weights,
        )
        panel.append(
            (
                sha(n.encode()),
                dict(
                    origin=n,
                    family=guard.normal(q["context"]),
                    stratum=r["difficulty"],
                    prompt=prompt,
                    reference=ref,
                    image_sha256=sha(raw),
                    image=base64.b64encode(raw).decode(),
                ),
                [texts],
            )
        )
    panel.sort(key=lambda x: x[0])
    data = [(row, extra) for _, row, extra in panel[:18]]
    freeze(DATA / "phys-panel.json", data)
    freeze(
        HERE / "checks/phys.scope.json",
        dict(counts=c, selected=len(data), sha256=digest(DATA / "phys-panel.json")),
    )
    print(c, len(data), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    for proc in sys.argv[1:]:
        globals()[proc]()
