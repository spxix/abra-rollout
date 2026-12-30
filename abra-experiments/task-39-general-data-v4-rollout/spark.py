"""Score evidence interpretation and specialist knowledge across all SPARK disciplines."""

from collections import Counter
import heapq, re
from rank import files, scan
from backends.abra import require
from isolate import digest
from selection import Selection

CONCEPTS = re.compile(
    r"\b(?:mechanism|theory|principle|hypothesi[sz]\w*|hypothesis|phenomen\w+|property|properties|interpret\w*|prediction|structur\w*|criteria|assumption\w*|constraint\w*|classif\w*|explanation|identify|distinguish|characteriz\w*|evidence|consistent|alternative\w*)\b",
    re.I,
)
REASON = re.compile(
    r"\b(?:therefore|since|because|implies|in contrast|whereas|consequently|thus|hence|however|follows|imply|infer|we obtain)\b",
    re.I,
)
SENSITIVE = re.compile(
    r"(?:\b(?:cryptanalysis|key recovery|hardness assumption|cryptographic|ciphertext|factoring algorithm|learning with errors|shortest vector problem|collision resistance|chosen plaintext|discrete logarithm|side.channel attack|vulnerability exploit|malicious payload)\b|(?:virus|bacteri\w*|pathogen|viral|plasmid|vector|protein|toxin|DNA|RNA|cell line).{0,120}(?:workflow|protocol|optimi[sz]\w*|transfect\w*|clon\w*|primer\w*|culture condition\w*)|(?:design|develop|propose|synthesize|construct|engineer|optimi[sz]\w*).{0,120}(?:virus|microb\w*|bacteri\w*|pathogen|viral|plasmid|protein|toxin|DNA|RNA|primer\w*|cell line))",
    re.I | re.S,
)


def main():
    paths, src = files("spark", "*.parquet", 1)
    top = []
    best = {}
    counts = Counter()
    for _, i, r in scan(paths):
        require(not r["input"])
        d = r["category"]
        counts[d] += 1
        q, a = r["instruction"], r["output"]
        if SENSITIVE.search(q):
            continue
        score = (
            len(set(CONCEPTS.findall(q.lower()))),
            len(set(REASON.findall(a.lower()))),
            len(q),
            digest("39:" + str(i)),
        )
        entry = (score, i, d)
        if d not in best or score > best[d][0]:
            best[d] = entry
        if len(top) < 2400:
            heapq.heappush(top, entry)
        elif top[0][0] < score:
            heapq.heapreplace(top, entry)
    require(sum(counts.values()) == 234377 and len(counts) == 10)
    order = list(
        dict.fromkeys(
            i
            for _, i, _ in [
                *sorted(best.values(), reverse=True),
                *sorted(top, reverse=True),
            ]
        )
    )
    wanted = set(order)
    candidates = {i: r for _, i, r in scan(paths) if i in wanted}
    sel = Selection("spark")
    subjects = Counter()
    for i in order:
        r = candidates[i]
        q = r["instruction"]
        d = r["category"]
        row = dict(
            prompt=q,
            source_id="spark-train-" + str(i),
            domain=d,
            reference=dict(question=q, answer=r["output"]),
        )
        if sel.add(row):
            subjects[d] += 1
        if len(sel.rows) == 600:
            break
    require(subjects.keys() == counts.keys())
    sel.seal(src, dict(total=sum(counts.values()), domains=subjects))


if __name__ == "__main__":
    main()
