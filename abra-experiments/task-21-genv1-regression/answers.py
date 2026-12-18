"""Bind explicit choices to subsequent decisions and track quantities in submitted answers."""

import json
import re

from behavior import need, visible
from judgment import ok_value, simplify
from traces import load, thoughts

STANCE = re.compile(
    r"(?i:\b(?:the (?:correct|best|final) )?(?:answer|choice)(?:\s+(?:is|must be|will be|would be|should be|is likely|is probably|seems to be)|\s*[:=])|\b(?:i (?:choose|select|pick)|let['’]?s (?:choose|select|pick)|my pick is|go with))\s*(?i:(?:answer|option|choice|letter)\s+)?(?:[(*\[\]{:$\s]|\\(?:boxed|text|mathrm)\s*\{)*([A-Z])\b"
)
PREFIX = re.compile(r"^(?:[(*\s$\[]|\\boxed\{)*(?:Option\s+)?([A-Z])\b")
DECLARED = re.compile(
    r"(?ims)^\s*[*#_ \t]*(?:(?:exact|final)\s+)?answer\s*:(.*?)(?=^\s*[*#_ \t]*confidence(?:\s*score)?\s*:|\Z)"
)
NUMBER = re.compile(r"(?<![\d.\w])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d|\.\d)")


def field(final):
    z = DECLARED.findall(final)
    return z[-1].strip("* _\n\t") if z else ""


def choice(text):
    z = PREFIX.search(text.strip())
    return z[1] if z else None


def negated(t):
    return bool(
        re.search(
            r"(?i)(?:\b(?:not|never|rather than|instead of|isn.t|exclude|eliminate|unlikely|impossible|wrong|incorrect|issue|contradiction|disagree)\b)",
            t,
        )
    )


def hits(s, other):
    if not ok_value(s):
        return None
    p = " " + other + " "
    key = " " + s + " "
    n = p.count(key)
    return {
        "seen": bool(n),
        "n": n,
        "first_at": round(p.index(key) / len(p), 4) if n else None,
        "last_at": round(p.rindex(key) / len(p), 4) if n else None,
    }


def quantities(text):
    return [
        m[0].lstrip("+").replace(",", "")
        for m in NUMBER.finditer(text.replace("−", "-"))
        if len(m[0]) <= 40
    ]


def relation(a, b):
    from decimal import Decimal

    if len(a) != 1 or len(b) != 1:
        return None
    x, y = Decimal(a[0]), Decimal(b[0])
    if x == y:
        return "same_number"
    if not x or not y:
        return "one_zero"
    if x == -y:
        return "opposite"
    if x * y < 0:
        return "different_sign"
    if any(x == y.scaleb(v) for v in (2, 3, 6, 9, -2, -3, -6, -9)):
        return "scale"
    if abs(x - y) / abs(y) <= Decimal(".01"):
        return "within_one_percent"
    return "different"


def observation(root, r):
    _events, _ms, a = load(root, r)
    t = "\n".join(thoughts(m) for m in a)
    final = visible(a[-1])
    declared = field(final) if r["unit"] in ("hle_diamond", "browsecomp") else final
    return t, final, declared


def pair(root, records):
    z = {l: observation(root, r) for l, r in records.items()}
    out = {}
    for l, r in records.items():
        t, f, answer = z[l]
        other = "kd" if l == "genv1" else "genv1"
        _t2, _f2, target = z[other]
        numbers = quantities(answer)
        nums = quantities(target)
        act = [
            (
                m[1],
                round(m.start() / max(1, len(t)), 5),
                negated(t[max(m.start() - 50, 0) : m.start()]),
            )
            for m in STANCE.finditer(t)
        ]
        # Locally resolve the labels, then discard them. The JSON cache never contains an answer.
        n_target = {v for v in nums if len(re.sub(r"\D", "", v)) >= 4}
        shared = n_target & set(numbers)
        traces = set(quantities(t)) & n_target if n_target else set()
        detail = {
            "archive": r["archive"],
            "field": bool(answer),
            "field_chars": len(answer),
            "numeric_count": len(numbers),
            "scalar_relation": relation(numbers, nums),
            "eligible_numbers": len(n_target),
            "shared": len(shared),
            "in_thought": len(traces),
            "in_thought_not_final": len(traces - shared),
            "sentence_hint": bool(
                re.search(
                    r"(?i)\b(?:i don['’]t know|cannot determine|not (?:known|available|provided)|unknown|unable|no definitive|not enough|cannot (?:find|verify)|insufficient)\b",
                    answer,
                )
            ),
            "mentions_alternatives": bool(
                re.search(
                    r"(?i)\b(?:either|possibly|perhaps|or|alternatively|maybe)\b",
                    answer,
                )
            ),
            "same_normalized": bool(
                simplify(answer) and simplify(answer) == simplify(target)
            ),
            "other_answer_in_thought": hits(simplify(target), simplify(t)),
            "other_answer_in_final": hits(simplify(target), simplify(f)),
            "same_first_letter": bool(
                choice(answer) and choice(answer) == choice(target)
            ),
        }
        if r["unit"] in ("hle_diamond", "mmmu_pro"):
            raw = answer if r["unit"] == "hle_diamond" else field(f)
            detail.update(candidates=act, declared=choice(raw))
        out[l] = detail
    return out


def run(payload):
    root, group = json.loads(payload)
    return {k: pair(root, p) for k, p in group.items()}


def verified_choice(k, l, r, metadata, comparisons):
    from evidence import MAIN, OLD, archive, campaign, lookup, read
    from probes import verified_reference

    s = lookup()[k]
    if r["unit"] == "mmmu_pro":
        gold = verified_reference(s)["answer"]
        return gold, None
    if metadata[k]["answer_type"] != "multipleChoice":
        return None, None
    gold = verified_reference(s)["answer"].strip()
    need(re.fullmatch("[A-Z]", gold))
    des = comparisons[k][l]
    if not des["replayed"]:
        return gold, None
    logs = (
        campaign.private(OLD.ROOT) / "rejudge/kd" / k / "calls"
        if l == "kd"
        else archive.material(MAIN, s) / s.path.name / "judge"
    )
    content = read(logs / f"{des['tries'] - 1}.json")["content"]
    judge = choice(json.loads(content)["extracted_final_answer"])
    return gold, judge


def audit(u, d):
    from concurrent import futures

    from evidence import CACHE, HOST_ROOT, now, read, save
    from remote import process
    from strata import metadata

    dest = CACHE / "probes" / (u + "_answers.json")
    prev = read(dest) if dest.exists() and u != "browsecomp" else {}
    keys = [k for k, r in d["genv1"].items() if r["unit"] == u]
    meta = metadata(u) if u == "hle_diamond" else {}
    comparisons = (
        read(CACHE / "probes" / (u + ".json")) if u == "hle_diamond" and keys else None
    )
    ids = [k for k in keys if k not in prev]

    def process_group(batch):
        pairs = {k: {l: g[k] for l, g in d.items()} for k in batch}
        records = process(
            "answers", json.dumps([HOST_ROOT, pairs]).encode(), tokenize=False
        )
        need(records.keys() == pairs.keys())
        for k, p in records.items():
            for l, z in p.items():
                if u not in ("mmmu_pro", "hle_diamond"):
                    continue
                r = d[l][k]
                gold, judge = verified_choice(k, l, r, meta, comparisons)
                act = z.pop("candidates")
                choice_final = z.pop("declared")
                if not gold:
                    continue
                # The grader parser may include a name in addition to the letter.
                j = judge or choice_final
                trial = [(c, pos) for c, pos, neg in act if not neg]
                changes = [
                    (c, pos)
                    for i, (c, pos) in enumerate(trial)
                    if i == 0 or c != trial[i - 1][0]
                ]
                z["decision"] = {
                    "parsed": bool(judge),
                    "judge_disagrees": bool(judge and (judge == gold) != r["score"]),
                    "field_letter": bool(choice_final),
                    "field_disagrees": bool(
                        choice_final and (choice_final == gold) != r["score"]
                    ),
                    "judge_vs_field": bool(
                        judge and choice_final and judge != choice_final
                    ),
                    "proposed": len(trial),
                    "first_correct": bool(trial and trial[0][0] == gold),
                    "last_correct": bool(trial and trial[-1][0] == gold),
                    "ever_correct": any(c == gold for c, pos in trial),
                    "first_taken": bool(trial and trial[0][0] == j),
                    "last_taken": bool(trial and trial[-1][0] == j),
                    "switches": max(0, len(changes) - 1),
                    "timeline": [[pos, c == gold, c == j] for c, pos in changes],
                }
        return records

    with futures.ThreadPoolExecutor(2) as pool:
        for res in pool.map(
            process_group, [ids[i : i + 90] for i in range(0, len(ids), 90)]
        ):
            prev.update(res)
            save(dest, prev)
            print(now(), u, len(prev), flush=True)
    for k in keys:
        need(all(prev[k][l]["archive"] == g[k]["archive"] for l, g in d.items()))


if __name__ == "__main__":
    import os
    import sys
    import traceback

    from evidence import by_lane

    os.umask(0o077)
    d = by_lane(("genv1", "kd"))
    try:
        for u in sys.argv[1:] or (
            "hle_diamond",
            "browsecomp",
            "mmmu_pro",
            "aa_lcr",
            "aa",
        ):
            audit(u, d)
    except Exception as ex:  # noqa: BLE001  # Redact raw input and report only failure metadata.
        print(
            type(ex).__name__,
            [(x.name, x.lineno) for x in traceback.extract_tb(ex.__traceback__)[-6:]],
            str(ex)[:110] if type(ex) == RuntimeError else "",
        )
        sys.exit(1)
