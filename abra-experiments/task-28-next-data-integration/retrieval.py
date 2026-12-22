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
            elif re.fullmatch(r"const_(?:m1|[0-9]+(?:\.[0-9]+)?)", arg):
                vals.append(-1.0 if arg == "const_m1" else float(arg[6:]))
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


def finqa(*, full=False):
    rows = release("finqa", "dataset/train.json")
    for row in rows:
        qa = row["qa"]
        loc = row["filename"]
        if not full and not re.fullmatch(r"\w+/\d{4}/page_\d+\.pdf", loc):
            yield "unmapped_report"
            continue
        program = qa["program"]
        evidence = qa["gold_inds"]
        kinds = {k.split("_")[0] for k in evidence}
        if not full and not isinstance(qa["exe_ans"], float):
            yield "non_numeric"
            continue
        text = row["pre_text"] + row["post_text"]
        table = row["table"]
        page = (
            text[: len(row["pre_text"])]
            + [" | ".join(r) for r in table]
            + row["post_text"]
        )
        if full:
            value, nums = qa["exe_ans"], []
            if (
                not loc
                or not page
                or not (
                    value in ("yes", "no")
                    or isinstance(value, (int, float))
                    and math.isfinite(value)
                )
            ):
                yield "incomplete"
                continue
        else:
            try:
                if not evidence or not set(kinds) <= {"text", "table"}:
                    raise ValueError()
                proof = []
                for key in evidence:
                    kind, idx = key.split("_")
                    idx = int(idx)
                    if idx < 0:
                        raise ValueError()
                    proof.append(
                        text[idx] if kind == "text" else " | ".join(table[idx])
                    )
                value, nums = recalculate(program, " ".join(proof).replace(",", ""))
                if not nums or not math.isfinite(value) or value != qa["exe_ans"]:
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


def hotpot(literal=False, *, full=False):
    from benchmarks.hotpot import normalize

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
                    (not full and len(pages) != 10)
                    or not pairs
                    or (not full and len(pairs) < 2)
                    or len(set(pairs)) != len(pairs)
                    or (not full and len(set(facts["title"])) != 2)
                    or any(
                        not (t in pages and 0 <= i < len(pages[t])) for t, i in pairs
                    )
                ):
                    yield "invalid_support_set"
                    continue
                gold = normalize(answer)
                if not gold or gold == "noanswer":
                    yield "empty_answer"
                    continue
                titles = list(dict.fromkeys(facts["title"]))
                sentences = [pages[t][i] for t, i in pairs]
                if not all(x.strip() for x in sentences):
                    yield "empty_support"
                    continue
                if full:
                    pass
                elif literal:
                    if gold in {"yes", "no"} or any(
                        (" " + gold + " ") in (" " + normalize(x) + " ")
                        for x in sentences + titles
                    ):
                        yield "already_checked"
                        continue
                    if sum(answer in s for s in sentences) != 1 or len(pairs) != 2:
                        yield "not_unique_literal"
                        continue
                    t0, t1 = titles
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
                elif gold in {"yes", "no"}:
                    if row["type"] != "comparison":
                        yield "unsupported_boolean"
                        continue
                elif not any(
                    (" " + gold + " ") in (" " + normalize(x) + " ")
                    for x in sentences + titles
                ):
                    yield "not_in_evidence"
                    continue
                links = {guard.normal(x) for x in titles}
                if not full and len(links) != 2:
                    yield "ambiguous_identity"
                    continue
                docs = [t + "\n" + " ".join(p) for t, p in pages.items()]
                if (
                    sensitive(" ".join(docs))
                    or not full
                    and any(re.search(r"<[^>]*>|https?://", x) for x in docs)
                ):
                    yield "page_quarantine"
                    continue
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
    from full_pool import screening

    screening(key)


def tatqa():
    """Original train tables and paragraphs. Neither report identifiers nor inferred issuers."""
    for group in release("tatqa", "dataset_raw/tatqa_dataset_train.json"):
        table = group["table"]["table"]
        paragraphs = sorted(group["paragraphs"], key=lambda x: x["order"])
        pages = {
            "Table": [" | ".join(row) for row in table],
            "Paragraphs": [str(x["order"]) + ". " + x["text"] for x in paragraphs],
        }
        evidence = "\n".join(pages["Table"] + pages["Paragraphs"])
        unsafe = sensitive(evidence)
        for q in group["questions"]:
            if unsafe:
                yield "sensitive_page"
                continue
            if (
                not table
                or not q["question"].strip()
                or not str(q["answer"]).strip()
                or (
                    isinstance(q["answer"], list)
                    and not all(str(v).strip() for v in q["answer"])
                )
                or q["answer"] in (None, [])
                or q["scale"] not in ("", "thousand", "million", "billion", "percent")
            ):
                yield "incomplete"
                continue
            if not set(q["rel_paragraphs"] or []) <= {
                str(p["order"]) for p in paragraphs
            }:
                yield "invalid_paragraph"
                continue
            if isinstance(q["answer"], list) and any(
                guard.normal(x) not in guard.normal(evidence) for x in q["answer"]
            ):
                yield "unmatched_span"
                continue
            ref = {k: q[k] for k in ("answer", "answer_type", "scale")}
            yield (
                dict(
                    prompt=q["question"],
                    origin=q["uid"],
                    family=guard.normal(q["question"]),
                    pages=pages,
                    reference=ref,
                    stratum=q["answer_type"],
                ),
                [evidence, json.dumps(q, ensure_ascii=False)],
            )
