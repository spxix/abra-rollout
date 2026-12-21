"""Only verified public evidence is available to a read-only, single-case reader."""

import collections
import json
import math
import operator
import re
import sys

import pyarrow.parquet as pq
from admit import build, release, hf, guard, require, encoded, sha, HERE, freeze
from filters import sensitive

OPS = {
    "add": operator.add,
    "subtract": operator.sub,
    "multiply": operator.mul,
    "divide": operator.truediv,
}
STEP = re.compile(r"(add|subtract|multiply|divide)\(([^, ]+), ([^, ]+)\)")
NUM = re.compile(r"-?(?:\d+(?:\.\d+)?|\.\d+)%?")


def recalculate(program, evidence):
    result = []
    nums = []
    for i, step in enumerate(program.split("), ")):
        m = STEP.fullmatch(step if step.endswith(")") else step + ")")
        if not m:
            raise ValueError()
        op, a, b = m.groups()
        vals = []
        for arg in (a, b):
            if re.fullmatch("#[0-9]+", arg) and int(arg[1:]) < i:
                vals.append(result[int(arg[1:])])
            elif NUM.fullmatch(arg) and re.search(
                r"(?<![\d.])" + re.escape(arg) + r"(?![\d%]|\.\d)", evidence
            ):
                vals.append(
                    float(arg.removesuffix("%")) / (100 if arg.endswith("%") else 1)
                )
                nums.append(arg)
            else:
                raise ValueError()
        result.append(OPS[op](*vals))
    return round(result[-1], 5), nums


def finqa():
    rows = release("finqa", "dataset/train.json")
    for row in rows:
        qa = row["qa"]
        loc = row["filename"]
        if not re.fullmatch(r"\w+/\d{4}/page_\d+\.pdf", loc):
            yield "unmapped_report"
            continue
        program = qa["program"]
        evidence = qa["gold_inds"]
        kinds = {k.split("_")[0] for k in evidence}
        if (
            len(program.split("), ")) < 2
            or "#" not in program
            or not isinstance(qa["exe_ans"], float)
        ):
            yield "outside_multistep_numeric"
            continue
        text = row["pre_text"] + row["post_text"]
        table = row["table"]
        page = (
            text[: len(row["pre_text"])]
            + [" | ".join(r) for r in table]
            + row["post_text"]
        )
        try:
            if not evidence or not set(kinds) <= {"text", "table"}:
                raise ValueError()
            proof = []
            for key in evidence:
                kind, idx = key.split("_")
                idx = int(idx)
                if idx < 0:
                    raise ValueError()
                proof.append(text[idx] if kind == "text" else " | ".join(table[idx]))
            value, nums = recalculate(program, " ".join(proof).replace(",", ""))
            if not math.isfinite(value) or value != qa["exe_ans"]:
                raise ValueError()
        except (ValueError, IndexError, ArithmeticError):
            yield "unsupported_or_untraced_operands"
            continue
        # Keep the issuer, year, page and original rows, never annotations or generated summaries.
        prompt = qa["question"]
        extra = [*page, json.dumps(qa, ensure_ascii=False), loc]
        if sensitive(" ".join(page)):
            yield "sensitive_page"
            continue
        yield (
            dict(
                prompt=prompt,
                origin=row["id"],
                family=loc.rsplit("/", 1)[0],
                pages={loc: page},
                stratum="+".join(sorted(kinds)),
                reference=dict(
                    answer=value,
                    program=program,
                    source=loc,
                    operands=nums,
                    evidence=list(evidence),
                ),
            ),
            extra,
        )


def hotpot():
    seen = set()
    for path in hf("hotpot"):
        for batch in pq.ParquetFile(path).iter_batches(batch_size=100):
            for row in batch.to_pylist():
                q = row["question"]
                answer = row["answer"]
                ctx = row["context"]
                pages = dict(zip(ctx["title"], ctx["sentences"], strict=True))
                facts = row["supporting_facts"]
                pairs = list(zip(facts["title"], facts["sent_id"], strict=True))
                if (
                    len(pages) != 10
                    or len(pairs) != 2
                    or len(set(facts["title"])) != 2
                    or any(
                        not (t in pages and 0 <= i < len(pages[t])) for t, i in pairs
                    )
                ):
                    yield "not_two_unambiguous_supports"
                    continue
                if (
                    answer.casefold() in ("yes", "no", "noanswer")
                    or len(answer.split()) < 2
                ):
                    yield "outside_named_answers"
                    continue
                t0, t1 = facts["title"]
                sentences = [pages[t][i] for t, i in pairs]
                if sum(answer in s for s in sentences) != 1:
                    yield "unsupported_or_nonunique_text"
                    continue
                if row["type"] == "bridge":
                    if not any(
                        ta in q
                        and tb not in q
                        and tb in sentences[i]
                        and answer in sentences[1 - i]
                        for i, (ta, tb) in enumerate([(t0, t1), (t1, t0)])
                    ):
                        yield "implicit_link"
                        continue
                elif not (t0 in q and t1 in q and answer in (t0, t1)):
                    yield "implicit_comparison"
                    continue
                links = {guard.normal(x) for x in facts["title"]}
                if not links.isdisjoint(seen):
                    yield "reused_subject"
                    continue
                docs = [t + "\n" + " ".join(p) for t, p in pages.items()]
                if sensitive(" ".join(docs)) or any(
                    re.search(r"<[^>]*>|https?://", x) for x in docs
                ):
                    yield "page_quarantine"
                    continue
                seen.update(links)
                yield (
                    dict(
                        prompt=q,
                        origin=row["id"],
                        family=" | ".join(sorted(links)),
                        pages=pages,
                        reference=dict(answer=answer, support=pairs),
                        stratum=row["type"],
                    ),
                    [answer, *docs],
                )


if __name__ == "__main__":
    key = sys.argv[1]
    build(key, dict(finqa=finqa, hotpot=hotpot)[key], key)
