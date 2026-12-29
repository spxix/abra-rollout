"""Verify cited originals. Numeric periods, table IDs and chunks never stand in for pages."""

from evidence import *
from collections import Counter
import bs4
from urllib.parse import unquote
from isolate import digest, unsafe

UA = "AbraRollout/1.0 (research, publisher document verification) Python requests"


def retrieve(url, root, limit):
    root.mkdir(exist_ok=True)
    secure(root)
    path = root / (digest(url) + ".html")
    if path.exists():
        secure(path)
        return 200, path
    try:
        with requests.get(
            url,
            timeout=(10, 30),
            stream=True,
            allow_redirects=False,
            headers={"User-Agent": UA},
        ) as r:
            if r.status_code != 200:
                return r.status_code, None
            if "text/html" not in r.headers.get("Content-Type", ""):
                return -1, None
            b = bytearray()
            for chunk in r.iter_content(65536):
                b.extend(chunk)
                if len(b) > limit:
                    return -2, None
            path.write_bytes(b)
            secure(path)
            return 200, path
    except Exception:
        return -3, None


def sheet(row):
    try:
        ps = json.loads(row["predicates"])
        es = json.loads(row["entities"])
    except ValueError:
        return None
    if not ps or not es:
        return None
    urls = [
        sorted(
            {
                l.split("#")[0]
                for l in p["links"]
                if re.fullmatch(
                    r"https://en\.wikipedia\.org/wiki/[a-zA-Z0-9%_.,:()\x27\-]+(?:#.*)?",
                    l,
                )
            }
        )
        for p in ps
    ]
    return ps, es, urls


def clean(s):
    return " ".join(re.findall(r"\w+", s.casefold()))


def entis():
    stats = Counter()
    cases = []
    root = RAW / "enti"
    file = next(root.rglob("*.parquet"))
    urls = set()
    rows = pq.read_table(
        file, columns=["id", "version", "entities", "predicates", "question", "answer"]
    ).to_pylist()
    for row in rows:
        stats["train"] += 1
        if row["version"] != 4:
            continue
        stats["v4"] += 1
        z = sheet(row)
        if not z:
            continue
        ps, es, wiki = z
        stats["structured"] += 1
        stats["complete_links"] += all(p["links"] for p in ps)
        if not all(wiki):
            continue
        stats["all_wiki"] += 1
        links = {u for v in wiki for u in v}
        if len(links) < 2:
            continue
        stats["multi_page"] += 1
        if unsafe(row["question"]):
            continue
        urls.update(links)
        cases.append(row)
    pages = {}
    print(stats, "requests", len(urls), flush=True)
    for url in sorted(urls):
        status, path = retrieve(url, root / "web", 12 * 2**20)
        stats["http_" + str(status)] += 1
        if path:
            soup = bs4.BeautifulSoup(path.read_bytes(), "lxml")
            paragraphs = [
                " ".join(p.stripped_strings)
                for p in soup.select("p, li, tr")
                if len(p.get_text()) >= 40
            ]
            pages[url] = dict(sha256=sha(path), paragraphs=paragraphs)
        time.sleep(0.35)
    accepted = []
    for row in cases:
        ps, es, wiki = sheet(row)
        names = {e["id"]: clean(e["name"]) for e in es}
        ans = clean(row["answer"])
        if ans not in names.values():
            stats["unresolved_entity"] += 1
            continue
        support = []
        for pred, links in zip(ps, wiki, strict=True):
            need = {names.get(i, "") for i in (pred["input"], *pred["outputs"])}
            matches = []
            if len(need) >= 2 and "" not in need:
                for url in links:
                    if url not in pages:
                        continue
                    for n, text in enumerate(pages[url]["paragraphs"]):
                        if all(" " + s + " " in " " + clean(text) + " " for s in need):
                            matches.append([url, n])
            support.append(matches)
        if not all(support):
            stats["missing_relation"] += 1
            continue
        if set.intersection(*[{u for u, _ in m} for m in support]):
            stats["single_page_sufficient"] += 1
            continue
        accepted.append(dict(row=row, support=support))
    stats["grounded"] = len(accepted)
    save(OUT / "enti-linked.json", dict(pages=pages, accepted=accepted))
    print(stats, flush=True)
    save(
        HERE / "enti.json",
        dict(
            revision=inspect_tree("enti")["revision"],
            sha256=sha(file),
            counters=stats,
            snapshot=sha(OUT / "enti-linked.json"),
        ),
    )


def sec():
    f = RAW / "finance/data/train.jsonl"
    c = Counter()
    urls = set()
    records = []
    for i, line in enumerate(f.open()):
        x = json.loads(line)
        a = sorted(
            set(
                "https://www.sec.gov/Archives/edgar/data/" + p
                for p in re.findall(
                    r"https?://(?:www\.)?sec\.gov/Archives/edgar/data/(\d+/\d{18}/[a-zA-Z0-9._-]+\.html?)",
                    x["generation"],
                    re.I,
                )
            )
        )
        c["train"] += 1
        c["archive_links"] += bool(a)
        c["multiple_accessions"] += len({u.split("/")[-2] for u in a}) >= 2
        c["page_reference"] += bool(
            re.search(r"(page|p\.)\s*\d+", x["generation"], re.I)
        )
        if a:
            records.append([i, a])
            urls.update(a)
    c["urls"] = len(urls)
    save(OUT / "sec-urls.json", dict(rows=records, stats=c))
    for url in sorted(urls, key=digest)[:3]:
        status, path = retrieve(url, RAW / "finance/html", 20 * 2**20)
        c["http_" + str(status)] += 1
        if status in (403, 429):
            break
        time.sleep(0.5)
    print(c, flush=True)


if __name__ == "__main__":
    for op in sys.argv[1:]:
        dict(sec=sec, enti=entis)[op]()


def entity_links():
    """Use both predicate citations and the publisher's own entity citations."""
    root = RAW / "enti"
    counts = Counter()
    cases = []
    pages = {}
    urls = set()
    rows = pq.read_table(
        next(root.rglob("*.parquet")),
        columns=["id", "version", "entities", "predicates", "question", "answer"],
    ).to_pylist()
    for row in rows:
        if row["version"] != 4 or not row["answer"] or not row["question"]:
            continue
        z = sheet(row)
        if not z:
            continue
        ps, es, wiki = z
        locations = {
            e["id"]: {
                u.split("#")[0]
                for u in (e.get("links") or [])
                if isinstance(u, str)
                and re.fullmatch(
                    r"https://en\.wikipedia\.org/wiki/[a-zA-Z0-9%_.,:()\x27\-]+(?:#.*)?",
                    u,
                )
            }
            for e in es
        }
        evidence = [
            sorted(
                set(v)
                | locations.get(p["input"], set())
                | set().union(*(locations.get(k, set()) for k in p["outputs"]))
            )
            for v, p in zip(wiki, ps)
        ]
        available = set().union(*evidence)
        if not all(evidence) or len(available) < 2:
            continue
        counts["coverage"] += 1
        if clean(row["answer"]) not in [clean(e["name"]) for e in es]:
            continue
        counts["entity_answer"] += 1
        if not all(p["outputs"] for p in ps):
            continue
        counts["relations"] += 1
        if unsafe(row["question"]):
            continue
        cases.append((row, evidence))
        urls.update(available)
    print(counts, len(urls), flush=True)
    for url in sorted(urls):
        if not (root / "web" / (digest(url) + ".html")).exists():
            time.sleep(0.6)
        code, path = retrieve(url, root / "web", 12 * 2**20)
        counts["http_" + str(code)] += 1
        if code == 429:
            time.sleep(60)
        if path:
            soup = bs4.BeautifulSoup(path.read_bytes(), "lxml")
            title = unquote(url.split("/wiki/")[-1]).replace("_", " ")
            for el in soup.select("script,style,sup,.navbox,.reference"):
                el.decompose()
            paragraphs = [
                " ".join(p.stripped_strings)
                for p in soup.select("p, tr")
                if 30 <= len(p.get_text()) <= 2800
            ]
            pages[url] = dict(sha256=sha(path), paragraphs=paragraphs, title=title)
    accepted = []
    for row, wiki in cases:
        ps, es, _ = sheet(row)
        names = {e["id"]: clean(e["name"]) for e in es}
        support = []
        for pred, links in zip(ps, wiki, strict=True):
            need = {names.get(i, "") for i in (pred["input"], *pred["outputs"])}
            matches = []
            words = {
                k
                for k in clean(pred["content"]).split()
                if len(k) >= 5 and all(k not in name for name in need)
            }
            if len(need) >= 2 and "" not in need:
                for url in links:
                    if url not in pages:
                        continue
                    for n, text in enumerate(pages[url]["paragraphs"]):
                        normalized = " " + clean(pages[url]["title"] + " " + text) + " "
                        if all(
                            " " + s + " " in normalized for s in need
                        ) and words.intersection(normalized.split()):
                            matches.append([url, n])
            support.append(matches)
        if not all(support):
            counts["missing_relation"] += 1
            continue
        if set.intersection(*[{u for u, _ in m} for m in support]):
            counts["one_sufficient"] += 1
            continue
        accepted.append(dict(row=row, support=support))
    counts["grounded"] = len(accepted)
    save(OUT / "enti-entities.json", dict(pages=pages, accepted=accepted))
    save(
        HERE / "enti-entities.json",
        dict(stats=counts, sha256=sha(OUT / "enti-entities.json")),
    )
    print(counts, flush=True)
