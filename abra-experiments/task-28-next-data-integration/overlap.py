"""Check evidence coverage and document identity, without sending tasks to an external search service."""

import json, re, os
from urllib.parse import urlsplit, unquote
from compatibility import records, Counter, finish
from admit import HERE, DATA, release, guard, require, read
from core.files import freeze, sha, encoded


def norm(s):
    return " ".join(re.findall(r"\w+", s.casefold()))


def orbit():
    c = Counter()
    hotpot = set()
    for line in (DATA / "prepared/hotpot/rows.bin").open("rb"):
        x = json.loads(line)
        hotpot.update(norm(t) for t, i in x["reference"]["support"])
    for x in records(
        "orbit",
        [
            "_id",
            "external_judge",
            "question",
            "answer",
            "verification_checklist",
            "citation_urls",
            "scraped_documents",
            "seed",
        ],
    ):
        c["total"] += 1
        if not x["external_judge"] or x["external_judge"].casefold() == "human":
            continue
        c["model"] += 1
        if norm(x["seed"]) in hotpot:
            c["shared_seed"] += 1
            continue
        docs = {
            doc["url"]: doc["text"] for doc in x["scraped_documents"] if doc["text"]
        }
        facts = x["verification_checklist"]
        if not facts or not all(f["citations"] and f["text"] for f in facts):
            continue
        refs = [
            [x["citation_urls"].get(cid.strip("[]")) for cid in f["citations"]]
            for f in facts
        ]
        c["all_cited_urls_present"] += all(url in docs for row in refs for url in row)
        if not all(any(u in docs for u in urls) for urls in refs):
            continue
        c["at_least_one_page_per_fact"] += 1
        if not all(
            any(norm(f["text"]) in norm(docs[u]) for u in urls if u in docs)
            for f, urls in zip(facts, refs)
        ):
            continue
        c["literal_all_facts"] += 1
    finish("orbit", c)


def tatqa():
    rows = release("tatqa", "dataset_raw/tatqa_dataset_train.json")
    c = Counter()
    for row in rows:
        text = " ".join(x["text"] for x in row["paragraphs"])
        c["total"] += 1
        c["annualreports_link"] += int("annualreports.com" in text.lower())
        c["report_or_pdf"] += bool(
            re.search(r"https?://[^\s]+(?:\.pdf|annual[\-_]?report)", text, re.I)
        )
        c["embedded_unique_id"] += bool(
            re.search(r"\b(?:ISIN|ticker|CIK|SEDOL)\b", text, re.I)
        )
    tagop = release("tatqa", "dataset_tagop/tatqa_dataset_train.json")
    c["tagop_issuer_fields"] = sum(
        bool(set(x) | set(x["table"]))
        and bool(
            (set(x) | set(x["table"]))
            & {"ticker", "company", "filename", "report_id", "url"}
        )
        for x in tagop
    )
    freeze(HERE / "checks/tatqa.location.json", c)
    print(c, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    tatqa()
    orbit()
