"""Deterministic hard-example selection. No answer format or response length gate."""

from rank import BUDGET, files, scan
from selection import Selection
from sources import OUT, read
from isolate import digest
from collections import Counter
from backends.abra import require
import sys, heapq, re


def mathv4():
    info = read(OUT / "mathv4.ranked")
    parts = [
        read(OUT / (k.split("/")[-1].split(".")[0] + ".rank"))
        for k in info["source"]["files"]
    ]
    require(len(parts) == 12)
    for f, p in zip(info["source"]["files"], parts):
        require(p["source"] == info["source"]["files"][f])
    sel = Selection("mathv4")
    shards = Counter()
    for rank, _, r in heapq.merge(
        *(p["rows"] for p in parts), key=lambda x: x[0], reverse=True
    ):
        q = r["prompt"]
        ref = dict(question=q, answer=r.pop("answer"))
        if sel.add(dict(r, reference=ref)):
            shards[r["shard"]] += 1
        if len(sel.rows) == BUDGET[sel.name]:
            break
    sel.seal(info["source"], dict(**info["counts"], shards=shards))


def poly():
    paths, src = files("poly", "normal/*.parquet", 1)

    def rank(r):
        m = r["metadata"]
        return (
            m["gemini_3_flash_low_pass_rate"] == m["oss_20b_medium_pass_rate"] == 0,
            bool(m["original_problem"] and m["original_solution"]),
            not m["converted"],
            len(r["solution"] or ""),
            digest("39:" + str(r["id"])),
        )

    rows = sorted((r for _, _, r in scan(paths)), key=rank, reverse=True)
    sel = Selection("poly")
    summary = Counter()
    for r in rows:
        m = r["metadata"]
        q = r["problem"]
        ref = dict(question=q, answer=r["answer"], solution=r["solution"])
        original = [m["original_problem"]] if m["original_problem"] else []
        if sel.add(
            dict(prompt=q, reference=ref, source_id=r["id"], subject=m["problem_type"]),
            original=original,
        ):
            summary["both_unsolved"] += rank(r)[0]
            summary["original"] += rank(r)[1]
        if len(sel.rows) == BUDGET[sel.name]:
            break
    sel.seal(src, dict(total=len(rows), **summary))


def science(name, src, rows):
    sel = Selection(name)
    domains = Counter()
    formats = Counter()

    # Prefer questions with explicit evidence, reasoning and nontrivial constraints.
    def priority(r):
        q = r["prompt"]
        reasoning = len(
            set(
                re.findall(
                    r"\b(?:derive|compare|predict|why|assum\w*|explain|deduce|mechanism|infer\w*|justify|calculate|evaluate|evidence|conclude|hypothes\w*)\b",
                    q.lower(),
                )
            )
        )
        return (reasoning, len(q), digest("39:" + str(r["source_id"])))

    ordered = sorted(rows, key=priority, reverse=True)
    used = set()
    for first in (True, False):
        for r in ordered:
            if len(sel.rows) == BUDGET[name]:
                break
            if first and domains[r["domain"]]:
                continue
            if r["source_id"] in used:
                continue
            used.add(r["source_id"])
            if sel.add(r):
                domains[r["domain"]] += 1
                formats[r["format"]] += 1
    sel.seal(src, dict(total=len(rows), domains=domains, formats=formats))


def cisco():
    paths, src = files("sci266", "rl-reasoning/*.parquet", 1)
    rows = [
        dict(
            source_id=r["id"],
            prompt=r["question"],
            domain=r["domain"],
            format=r["format"],
            reference=dict(
                question=r["question"], answer=r["answer"], rubric=r["rubric"]
            ),
        )
        for _, _, r in scan(paths)
    ]
    science("sci266", src, rows)


if __name__ == "__main__":
    for source in sys.argv[1:]:
        dict(mathv4=mathv4, poly=poly, sci266=cisco)[source]()
