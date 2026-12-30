"""Deterministic hard-example selection. No answer format or response length gate."""

from rank import BUDGET, files, scan
from selection import Selection
from sources import OUT, read
from isolate import digest
from collections import Counter
from backends.abra import require
import sys, heapq


def candidates():
    info = read(OUT / "mathv4.ranked")
    parts = [
        read(OUT / (k.split("/")[-1].split(".")[0] + ".rank"))
        for k in info["source"]["files"]
    ]
    require(len(parts) == 12)
    for f, p in zip(info["source"]["files"], parts):
        require(p["source"] == info["source"]["files"][f])
    for rank, _, r in heapq.merge(
        *(p["rows"] for p in parts), key=lambda x: x[0], reverse=True
    ):
        q = r["prompt"]
        ref = dict(question=q, answer=r.pop("answer"))
        yield dict(r, reference=ref)


def mathv4():
    from math_scope import objective

    info = read(OUT / "mathv4.ranked")
    sel = Selection("mathv4")
    shards = Counter()
    for r in candidates():
        if objective(r["prompt"], r["reference"]["answer"]) == "proof_only":
            continue
        if sel.add(r):
            shards[r["shard"]] += 1
        if len(sel.rows) == BUDGET[sel.name]:
            break
    sel.seal(info["source"], dict(**info["counts"], shards=shards))


def poly():
    from math_scope import objective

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
        if objective(q, ref["answer"]) == "proof_only":
            continue
        if sel.add(
            dict(
                prompt=q,
                reference=ref,
                source_id="polymath:" + str(r["id"]),
                subject=m["problem_type"],
            ),
            original=original,
        ):
            summary["both_unsolved"] += rank(r)[0]
            summary["original"] += rank(r)[1]
        if len(sel.rows) == BUDGET[sel.name]:
            break
    sel.seal(src, dict(total=len(rows), **summary))


if __name__ == "__main__":
    for source in sys.argv[1:]:
        dict(mathv4=mathv4, poly=poly)[source]()
