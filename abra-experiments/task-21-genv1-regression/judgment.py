"""Audit the single recorded judge call chain. Search only verified submitted candidates, never gold."""

import json
import re
import unicodedata

from behavior import need, visible
from traces import load, paired, thoughts

JUDGED = {
    "browsecomp": {"correct", "incorrect"},
    "hle_diamond": {"yes", "no"},
    "aa": {"A", "B", "C", "D"},
    "aa_lcr": {"CORRECT", "INCORRECT"},
}


def simplify(s):
    # Token-level exact phrase with word boundaries. Keep digits, eliminate diacritics.
    normalized = unicodedata.normalize("NFKD", s.casefold())
    return " ".join(
        re.findall(
            r"[^\W_]+", "".join(x for x in normalized if not unicodedata.combining(x))
        )
    )


def ok_value(s):
    n = len(s.replace(" ", ""))
    return (
        5 <= n <= 120
        and not s.isnumeric()
        and s
        not in ("none", "no answer", "unknown", "no exact answer", "not specified")
    )


def candidate_kind(text):
    if text in (
        "true",
        "false",
        "yes",
        "no",
        "correct",
        "incorrect",
        "not enough information",
        "not applicable",
    ):
        return "generic"
    if not any(c.isalpha() for c in text):
        return "numeric"
    if any(c.isdigit() for c in text):
        return "mixed"
    return "text"


def classify_reason(txt):
    out = []
    for name, pattern in {
        "no_answer": r"no (?:exact |final |clear |specific )?answer|(?:does not|fails? to|did not) (?:give|provide|state|contain)|no (?:response|attempt)|refus",
        "partial": r"incomplete|missing|omit|partial|only one|not (?:mention|include|contain)|lacks? (?:the|a)|insufficient",
        "extra": r"extra|addition(?:al)?|contradict|ambiguous|alternative",
        "units": r"\b(?:units?|percent|conversion|precision|rounding|decimal|factor|sign|approximation|digits?)\b",
        "numeric": r"numerical|numeric|different (?:number|value)|\bvalues?\b",
        "format": r"format|style|notation|typographic|spelling|typo",
        "option": r"option|chosen letter|choice",
    }.items():
        if re.search(pattern, txt, re.IGNORECASE):
            out.append(name)
    return out


def check(s, r, l, k, orig):
    from benchmarks import adapter
    from benchmarks._llm_judge import judge_payload
    from evidence import MAIN, OLD, archive, campaign, encoded, read, report, sha
    from probes import verified_reference

    u = s.dataset
    need(sha(orig.encode()) == r["answer_hash"])
    model = report.JUDGE["model"]
    if l == "kd":
        logs = campaign.private(OLD.ROOT) / "rejudge" / "kd" / k / "calls"
        old = read(OLD.ROOT / "rejudge" / "kd" / (k + ".json"))
        need(
            old["result"]["score"] == r["score"]
            and old["result"]["label"] == r["label"]
        )
        need(
            old["evidence"]
            == {
                p.name: sha(p.read_bytes())
                for p in logs.iterdir()
                if p.suffix in (".request", ".http", ".json")
            }
        )
    else:
        logs = archive.material(MAIN, s) / s.path.name / "judge"
    body = sha(encoded(judge_payload(u, verified_reference(s), orig, model)))
    n = len(list(logs.glob("*.request")))
    need(n and len(list(logs.glob("*.json"))) == n)
    need(all((logs / f"{i}.request").read_bytes() == body.encode() for i in range(n)))
    obj = read(logs / f"{n - 1}.json")
    need(obj["finish"] == "stop" and obj["model"] == model)
    raw = obj["content"]
    mod = adapter(u)[0]
    result = mod.verdict(raw)
    need((result["label"], result["score"]) == (r["label"], r["score"]))
    meta = {"replayed": True, "tries": n}
    target = ""
    if u in ("browsecomp", "hle_diamond"):
        rec = (
            mod.official()["parse_judge_response"](raw)
            if u == "browsecomp"
            else json.loads(raw)
        )
        cand = simplify(rec["extracted_final_answer"] or "")
        match = bool(cand and (" " + cand + " ") in (" " + simplify(orig) + " "))
        meta.update(
            confidence=rec["confidence"],
            exact_extracted=match,
            n_cand=len(cand),
            short_option=bool(re.fullmatch("[a-l]", cand)),
            numeric=bool(re.fullmatch(r"[-+. \d]+", cand)),
            signals=classify_reason(rec["reasoning"] or "") if r["score"] == 0 else [],
        )
        if match and r["score"] and ok_value(cand):
            target = cand
    return meta, target


def analyze(r, obs, target, others):
    events, ms, a = obs
    texts = [simplify(thoughts(m)) for m in a]
    final = visible(a[-1])
    tools = paired(ms)
    outputs = [simplify(t[3]) for t in tools]
    inputs = [simplify(json.dumps(t[2], ensure_ascii=False)) for t in tools]

    def vals(x):
        return [" " + s + " " for s in x]

    outputs, inputs, texts = map(vals, (outputs, inputs, texts))
    key = " " + target + " "

    def hits(x):
        return [i for i, s in enumerate(x, 1) if key in s]

    mt = hits(texts)
    mo = hits(outputs)
    mi = hits(inputs)
    tab = {
        "tools": mo,
        "commands": mi,
        "thought": mt,
        "final": key in (" " + simplify(final) + " "),
        "null_n": len(others),
    }
    first = next(e["data"] for e in events if e.get("customType") == "abra.context")
    input_norm = [" " + simplify(visible(m)) + " " for m in first["messages"]]
    tab["in_input"] = any(key in s for s in input_norm)
    tab["kind"] = candidate_kind(target)
    tab["mentions"] = sum(
        len(list(re.finditer(r"(?=" + re.escape(key) + r")", text))) for text in texts
    )
    if r["unit"] == "browsecomp":
        summaries = [e["summary"] for e in events if e.get("type") == "compaction"]
        tab["summaries"] = hits(vals([simplify(s) for s in summaries]))
        tab["queries"] = hits(
            vals([simplify(str(step[2].get("query", ""))) for step in tools])
        )
    targets = {"tools": " ".join(outputs), "thought": " ".join(texts)}
    for name, text in targets.items():
        tab["null_" + name] = sum((" " + x + " ") in text for x in others)
    clean_others = [
        x
        for x in others
        if candidate_kind(x) in ("text", "mixed")
        and not any((" " + x + " ") in s for s in input_norm)
    ]
    tab["generic_filtered_n"] = len(clean_others)
    tab["generic_filtered_hits"] = sum(
        (" " + x + " ") in targets["thought"] for x in clean_others
    )
    if mo:
        turn = tools[mo[0] - 1][0]
        tab.update(
            first_result_turn=turn,
            post_tool=any(x > turn for x in mt),
            before_tool=any(x <= turn for x in mt),
            read_before_query=not mi or mi[0] > mo[0],
            subsequent_turns=len(a) - turn,
            subsequent_calls=len(tools) - mo[0],
        )
    if mt:
        i = mt[0] - 1
        tab["first_relative"] = round(
            (sum(map(len, texts[:i])) + texts[i].index(key))
            / max(1, sum(map(len, texts))),
            4,
        )
    return tab


def run(payload):
    root, items, selected, all_candidates = json.loads(payload)
    if selected is None:
        return [visible(load(root, r)[2][-1]) for r in items]
    out = {}
    for k, row in items.items():
        t = selected[k]
        null = [x for x in all_candidates if x != t]
        out[k] = {l: analyze(r, load(root, r), t, null) for l, r in row.items()}
    return out


def audit(u, d):
    from evidence import CACHE, HOST_ROOT, lookup, now, save
    from remote import process

    book = {}
    targets = {}
    queue = []
    for k, r in d["genv1"].items():
        if r["unit"] != u:
            continue
        book[k] = {}
        for l in ("kd", "genv1"):
            item = d[l][k]
            if item["label"] in JUDGED[u]:
                queue.append((k, l))
            else:
                need(
                    item["label"] in ("timeout", "length", "step_limit", "empty")
                    and item["score"] == 0
                )
                book[k][l] = {"replayed": False}
    for i in range(0, len(queue), 180):
        batch = queue[i : i + 180]
        payload = [HOST_ROOT, [d[l][k] for k, l in batch], None, None]
        words = process("judgment", json.dumps(payload).encode(), tokenize=False)
        for (k, l), word in zip(batch, words, strict=True):
            m, t = check(lookup()[k], d[l][k], l, k, word)
            if t:
                targets.setdefault(k, t)
            book[k][l] = m
    print(now(), u, len(book), "eligible", len(targets), flush=True)
    ids = list(targets)
    for i in range(0, len(ids), 50):
        selected = {k: targets[k] for k in ids[i : i + 50]}
        items = {k: {l: g[k] for l, g in d.items()} for k in selected}
        results = process(
            "judgment",
            json.dumps([HOST_ROOT, items, selected, list(targets.values())]).encode(),
            tokenize=False,
        )
        need(results.keys() == items.keys())
        for k, pair in results.items():
            for l, res in pair.items():
                book[k][l]["tracking"] = res
    if book:
        save(CACHE / "probes" / (u + ".json"), book)


if __name__ == "__main__":
    import os
    import sys
    import traceback

    from evidence import by_lane

    os.umask(0o077)
    d = by_lane(("genv1", "kd"))
    try:
        for u in sys.argv[1:] or JUDGED:
            audit(u, d)
    except Exception as err:  # noqa: BLE001  # Redact raw input and report only failure metadata.
        print(
            type(err).__name__,
            [(x.name, x.lineno) for x in traceback.extract_tb(err.__traceback__)[-6:]],
            str(err)[:120] if type(err) == RuntimeError else "",
        )
        sys.exit(1)
