"""Diagnostic reads on matched samples. Only derived records leave the analysis pipeline."""

import json
import re
from collections import Counter

from behavior import need, visible
from traces import boxed, load, paired, thoughts


def norm(s):
    return re.sub(
        r"[\s$]|\\(?:left|right|,|;|!|quad|qquad)",
        "",
        s.replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac"),
    ).lower()


def tex_value(final):
    candidates = boxed(final)
    if not candidates:
        return ""
    x = candidates[-1][1]
    return norm(x[x.index("{") + 1 : -1])


def meaningful(x):
    return len(re.sub("[^0-9a-z]", "", x)) >= 6 or len(re.findall("[0-9]", x)) >= 4


def positions(text, value):
    if not value:
        return []
    pat = r"(?<!\d)" + re.escape(value) + r"(?!\d)"
    return [round(m.start() / max(1, len(text)), 4) for m in re.finditer(pat, text)]


def math_probe(root, unit, items):
    # Negative controls use another KD-correct final in this benchmark, never the hidden target.
    targets = {}
    for k, lanes in items.items():
        r = lanes["kd"]
        if r["score"] == 1:
            _, _, a = load(root, r)
            targets[k] = tex_value(visible(a[-1]))
    hard = {k: x for k, x in targets.items() if meaningful(x)}
    results = {}
    for k, lanes in items.items():
        results[k] = {}
        for lane, r in lanes.items():
            _events, _ms, a = load(root, r)
            text = thoughts(a[-1])
            final = visible(a[-1])
            normalized = norm(text)
            m = positions(normalized, targets.get(k, ""))
            target = targets.get(k, "")
            null = (
                [
                    bool(positions(normalized, x))
                    for j, x in hard.items()
                    if j != k and x != target
                ]
                if k in hard
                else []
            )
            guesses = boxed(text)
            probes = {}
            if guesses:
                probes["first"] = guesses[0][1]
                probes["last"] = guesses[-1][1]
                for i, (_, candidate) in enumerate(guesses):
                    probes["candidate_" + str(i)] = candidate
            if r["term"] == "stop" and final.strip() and lane in ("genv1", "kd"):
                probes["original"] = final
            if r["term"] == "length" and final.strip():
                probes["partial"] = final
            results[k][lane] = {
                "positions": [round(pos / max(len(text), 1), 4) for pos, _ in guesses],
                "target": bool(target),
                "distinctive": k in hard,
                "match": bool(m),
                "first_at": m[0] if m else None,
                "last_at": m[-1] if m else None,
                "count": len(m),
                "null_matches": sum(null),
                "null_n": len(null),
                "box_changes": len({norm(y) for x, y in guesses}),
                "visible_box": bool(boxed(final)),
                "same_last_box": bool(
                    guesses and final and tex_value(guesses[-1][1]) == tex_value(final)
                ),
                "controls": probes,
            }
    return results


def failure_type(output):
    for label, pattern in [
        ("index", r"IndexError|out of bounds|list index out of range"),
        ("key", r"KeyError"),
        (
            "conversion",
            r"ValueError|could not convert string|invalid literal|decimal.InvalidOperation",
        ),
        ("syntax", r"SyntaxError|IndentationError"),
        ("type", r"TypeError|AttributeError|NameError"),
        ("module", r"ModuleNotFoundError|ImportError"),
        ("not_found", r"no such file|command not found|permission denied"),
        ("offset", r"beyond end of file|offset .* beyond"),
        ("assert", r"AssertionError"),
        ("timeout", r"timed out|timeout after"),
        ("edit", r"could not find|must match|not unique|does not match"),
        ("python", r"Traceback"),
        ("exit", r"exited with code 1"),
    ]:
        if re.search(pattern, output, re.IGNORECASE):
            return label
    return "other"


def classify(steps):
    tags = Counter()
    errs = []
    for i, (turn, name, args, o, err) in enumerate(steps, 1):
        if err:
            t = failure_type(o)
            tags[t] += 1
            errs.append([i, turn, t])
    return {"errors": tags, "at": errs}


def office_field(text):
    a = re.findall(r"(?is)<FINAL_ANSWER>\s*(.*?)\s*</FINAL_ANSWER>", text)
    return (a[-1] if a else text).strip()


def numfmt(text):
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.replace("−", "-"))


def numeric(x):
    vals = re.findall(r"(?<![\w.])[-+]?\d+(?:\.\d+)?", numfmt(x))
    return vals[0].lstrip("+") if len(vals) == 1 else ""


def recover_office(value):
    # Blind rule, no selection against the answer key.
    text = office_field(value)
    if len(text.splitlines()) == 1 and len(text) <= 250:
        return text
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    clean = re.sub(
        r"(?i)^\s*(?:the )?(?:final )?answer(?: is|:)\s*",
        "",
        lines[-1] if lines else "",
    )
    return clean.strip(" *$")


def office_probe(lanes, both):
    win = next((l for l in ("kd", "genv1") if lanes[l]["score"] == 1), None)
    keyval = numeric(office_field(visible(both[win][2][-1]))) if win else ""
    result = {}
    for l, (events, ms, ans) in both.items():
        a = paired(ms)
        final = visible(ans[-1])
        v = numeric(office_field(final))
        t = "\n".join(thoughts(m) for m in ans)
        texts = re.findall(r"(?is)<FINAL_ANSWER>\s*(.*?)\s*</FINAL_ANSWER>", t)
        tokens = [(j, numfmt(o)) for j, (_, _, _, o, err) in enumerate(a, 1) if not err]
        calc = [
            (i, numfmt(o))
            for i, (_, n, args, o, e) in enumerate(a, 1)
            if not e
            and n == "bash"
            and re.search(r"\bpython", str(args.get("command", "")))
        ]
        target = (
            re.compile(r"(?<![\d.])" + re.escape(keyval) + r"(?![\d.])")
            if keyval
            else None
        )

        def hit(seq, target=target):
            return [i for i, x in seq if target and target.search(x)]

        out = classify(a)
        out.update(
            target=bool(keyval),
            long_num=len(re.sub(r"\D", "", keyval)) >= 4,
            hit_tools=hit(tokens),
            hit_calc=hit(calc),
            hit_think=hit([(i, numfmt(thoughts(m))) for i, m in enumerate(ans, 1)]),
            hit_prose=bool(target and target.search(numfmt(final))),
            answer_numeric=bool(v),
            ratio=(
                round(float(v) / float(keyval), 4)
                if v and keyval and float(keyval) and len(v) < 50 and len(keyval) < 50
                else None
            ),
            n_calc=len(calc),
            last_calc=calc[-1][0] if calc else None,
            controls={
                "original": final,
                "blind": recover_office(final),
                "last_think": ("<FINAL_ANSWER>" + texts[-1] + "</FINAL_ANSWER>")
                if texts
                else "",
            },
        )
        result[l] = out
    return result


def run(payload):
    root, unit, items = json.loads(payload)
    if unit in ("arxivmath", "apex"):
        return math_probe(root, unit, items)
    result = {}
    for k, lanes in items.items():
        both = {l: load(root, r) for l, r in lanes.items()}
        need(unit == "office")
        result[k] = office_probe(lanes, both)
    return result


def verified_reference(s):
    # Exactly the frozen adapter input used by core.grade. No question, reference or candidate is logged.
    from evidence import MAIN, archive, samples, sha

    raw = (archive.material(MAIN, s) / "reference.json").read_bytes()
    need(sha(raw) == samples()[s]["reference"])
    return json.loads(raw)


def math_score(data, *, workers=2, batch_size=16):
    from concurrent.futures import ThreadPoolExecutor

    from benchmarks import _matharena
    from evidence import lookup

    to_grade = {}
    for key, lanes in data.items():
        for record in lanes.values():
            record["replay"] = {}
            for kind, answer in record.pop("controls").items():
                to_grade.setdefault((key, answer), []).append((record["replay"], kind))
    items = list(to_grade)

    def batch(batch_keys):
        controls = [[verified_reference(lookup()[k]), x] for k, x in batch_keys]
        for key, res in zip(batch_keys, _matharena.grade_batch(controls), strict=True):
            for dest, name in to_grade[key]:
                dest[name] = None if isinstance(res, Exception) else res["score"]

    with ThreadPoolExecutor(workers) as pool:
        list(
            pool.map(
                batch,
                [items[i : i + batch_size] for i in range(0, len(items), batch_size)],
            )
        )


def office_score(data):
    from benchmarks import adapter
    from core.prepare import SOURCES
    from evidence import lookup

    mod, lock, _ = adapter("office")
    parser = mod.load(SOURCES, lock)
    for key, lanes in data.items():
        ref = verified_reference(lookup()[key])
        for record in lanes.values():
            controls = record.pop("controls")
            record["replay"] = {
                kind: mod.office(parser, ref["truth"], val, False)["score"]
                for kind, val in controls.items()
            }
            raw = parser.extract_final_answer(controls["original"])
            ok, reason = parser._is_direct_answer_only(ref["truth"], raw)
            record["direct"] = ok
            record["format"] = next(
                (
                    k
                    for k, word in (
                        ("lines", "multiple"),
                        ("length", "too long"),
                        ("empty", "empty"),
                        ("numbers", "exactly the expected"),
                        ("markup", "markup"),
                        ("text", "text"),
                    )
                    if word in reason.lower()
                ),
                "ok" if ok else "other",
            )


def launch(units):
    import remote
    from evidence import CACHE, HOST_ROOT, by_lane, now, save

    d = by_lane(["genv1", "kd"])
    for unit in units:
        items = {
            k: {l: g[k] for l, g in d.items()}
            for k, r in d["genv1"].items()
            if r["unit"] == unit
        }
        print(now(), "probes", unit, len(items), flush=True)
        if not items:
            continue
        data = remote.process(
            "probes", json.dumps([HOST_ROOT, unit, items]).encode(), tokenize=False
        )
        need(items.keys() == data.keys())
        if unit in ("apex", "arxivmath"):
            math_score(data)
        elif unit == "office":
            office_score(data)
        for k, lanes in data.items():
            for l, r in lanes.items():
                need("controls" not in r)
                if "original" in r.get("replay", {}) and d[l][k]["term"] == "stop":
                    need(r["replay"]["original"] == d[l][k]["score"])
        save(CACHE / "probes" / (unit + ".json"), data)
        print(now(), "verified", unit, flush=True)


if __name__ == "__main__":
    import os
    import sys
    import traceback

    os.umask(0o077)
    try:
        launch(sys.argv[1:] or ["office", "apex", "arxivmath"])
    except Exception as err:  # noqa: BLE001  # Redact raw input and report only failure metadata.
        print(
            type(err).__name__,
            [(x.name, x.lineno) for x in traceback.extract_tb(err.__traceback__)[-5:]],
            str(err)[:110] if type(err) == RuntimeError else "",
        )
        sys.exit(1)
