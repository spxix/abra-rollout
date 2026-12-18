"""Blind math readouts and OfficeQA numeric checks, kept separate from the official grades."""

import json
import re

from behavior import need, visible
from probes import (
    math_score,
    norm,
    numeric,
    numfmt,
    office_field,
    tex_value,
    verified_reference,
)
from traces import boxed, load, paired, thoughts

SIMPLE = r"(?:[-+]?\d{1,24}(?:\.\d{1,18})?|[-+]?\\[dt]?frac\s*\{\s*[-+]?\d{1,20}\s*\}\s*\{\s*\d{1,20}\s*\}|\(\s*-?\d{1,18}\s*,\s*-?\d{1,18}\s*\))"
ANSWER = re.compile(
    r"(?i)\b(?:(?:final|correct|exact|desired|required|numerical|possible|proposed|likely|true|potential)\s+)?(?:answer|result|solution|value)\s*(?:should be|must be|could be|would be|will be|equals|is|[:=])[\t :\n*]{0,10}"
)
EQ = re.compile(
    r"(?<![=<>])=\s*(?:\$\s*)?(?P<num>"
    + SIMPLE
    + r")(?=\s*(?:\$|\\[\])]|[!?,;]|\.(?:\s|$)|$))"
)
FRACTION = re.compile(r"\\[dt]?frac\s*\{\s*(?:-?\d{1,20})\s*\}\s*\{\s*\d{1,20}\s*\}")


LATEX_FORMULA = re.compile(
    r"(?s)\\\[(.{1,420}?)\\\]|\$\$([^$]{1,420}?)\$\$|\\\((.{1,420}?)\\\)|(?<!\$)\$([^\n$]{1,300})\$(?!\$)"
)
LEAD = re.compile(
    r"(?i)\b(?:(?:answer|result|solution|value|probability|expectation|total)\s*(?:should be|must be|equals|is|[:=])|hence|therefore|thus|we (?:obtain|conclude|get))[\s:*,.]{0,10}$"
)


def bare_formula(value):
    """Return the rightmost top-level expression. Exclude prose and malformed fragments."""
    v = value.strip().rstrip(" .,;")
    if (
        not v
        or len(v) > 300
        or re.search(r"[^a-zA-Z0-9 \n\t{}[\]()*+/=^.,|\\_!~:<>-]", v)
    ):
        return None
    depth = 0
    start = 0
    for i, ch in enumerate(v):
        if i and v[i - 1] == "\\":
            continue
        if ch in "{([":
            depth += 1
        if ch in "})]":
            depth -= 1
        if depth < 0:
            return None
        if not depth and ch == "=":
            start = i + 1
    part = v[start:].strip()
    if depth or not part or len(part) > 160 or "..." in part or r"\boxed" in part:
        return None
    if not re.search("[A-Za-z0-9]", part) or re.search(
        r"[<>=]|(?<![a-zA-Z\\])[a-zA-Z]{4,}|\\(?:begin|end|text|input|write|operatorname)\b|\^\s*\{?\d{4,}",
        part,
    ):
        return None
    return part


def formula_readouts(text, *, observe=None):
    """Blind alternatives to numeric-only candidates. No question, outcome or label as input."""
    values = {}
    for match in LATEX_FORMULA.finditer(text):
        expr = bare_formula(next(g for g in match.groups() if g is not None))
        if not expr:
            continue
        candidate = r"\boxed{" + expr + "}"
        values["formula_last"] = candidate
        if match[1] or match[2]:
            values["display_last"] = candidate
        signaled = bool(LEAD.search(text[max(0, match.start() - 96) : match.start()]))
        if observe is not None:
            observe(match.start(), expr, signaled)
        if signaled:
            values["conclusion_last"] = candidate
    return values


def readouts(t, *, observe=None):
    def asbox(x):
        return r"\boxed{" + x.strip(" $") + "}"

    found = {}
    explicit = []
    matches = []
    for m in ANSWER.finditer(t):
        sub = t[m.end() : m.end() + 320]
        a = re.match(
            r"(?:\$+|\\\(|\\\[)?\s*(?:\\boxed\s*\{\s*)?("
            + SIMPLE
            + r")(?=\s*(?:[}$;!?.,]|\\[)\]]|$|\s))",
            sub,
        )
        if a:
            matches.append(m.start())
            explicit.append(a[1])
            if observe is not None:
                observe(m.start(), a[1], True)
    if explicit:
        found["cue_last"] = asbox(explicit[-1])
    eq = list(EQ.finditer(t))
    if eq:
        found["equality_last"] = asbox(eq[-1]["num"])
    c = boxed(t)
    nonempty = [val for pos, val in c if val[val.index("{") + 1 : -1].strip(" .…\n")]
    if nonempty:
        found["box_nonempty_last"] = nonempty[-1]
    frac = list(FRACTION.finditer(t))
    if frac:
        found["frac_last"] = asbox(frac[-1][0])
    if observe is not None:
        for at, val in c:
            observe(at, val[val.index("{") + 1 : -1], True)
        for candidate in eq:
            observe(candidate.start(), candidate["num"], False)
        for candidate in frac:
            observe(candidate.start(), candidate[0], False)
    return found, eq, frac, matches, len(nonempty)


def math_pair(data, root):
    all_obs = {}
    for l, r in data.items():
        m = load(root, r)[2][-1]
        all_obs[l] = (thoughts(m), visible(m))
    target = tex_value(all_obs["kd"][1]) if data["kd"]["score"] else ""
    out = {}
    for l, (t, ans) in all_obs.items():
        read, eq, frac, markers, nonempty = readouts(t)
        trace = {
            "controls": {**read, **formula_readouts(t)},
            "n_nonempty": nonempty,
            "eq": len(eq),
            "fraction": len(frac),
            "candidate_marks": len(markers),
            "cue_first": round(markers[0] / len(t), 5) if markers else None,
            "cue_last": round(markers[-1] / len(t), 5) if markers else None,
            "after_last_cue": len(t) - markers[-1] if markers else None,
            "checks_after_cue": len(
                re.findall(
                    r"(?i)\b(?:wait|hold on|double[- ]check|verify|recheck|check)\b",
                    t[markers[-1] + 60 :],
                )
            )
            if markers
            else None,
            "nontrivial": bool(re.fullmatch(SIMPLE, target))
            and len(re.findall(r"\d", target)) >= 3,
            "fractional": bool(FRACTION.fullmatch(target)),
        }
        for kind, group in (("eq", eq), ("fraction", frac)):
            seq = [
                p.start()
                for p in group
                if target and norm(p["num"] if kind == "eq" else p[0]) == target
            ]
            trace[kind + "_hits"] = len(seq)
            trace[kind + "_first"] = round(seq[0] / len(t), 5) if seq else None
            trace[kind + "_last"] = round(seq[-1] / len(t), 5) if seq else None
        trace["placeholder"] = len(boxed(t)) - nonempty
        trace["unresolved"] = sum("=" in box for _, box in boxed(t))
        out[l] = trace
    return out


def office_pair(data, root):
    obs = {}
    for l, r in data.items():
        _e, ms, a = load(root, r)
        obs[l] = (visible(a[-1]), paired(ms))
    winner = next((l for l in ("kd", "genv1") if data[l]["score"]), None)
    target = numeric(office_field(obs[winner][0])) if winner else ""
    out = {}
    for l, (ans, steps) in obs.items():
        candidates = []
        hit = []
        for i, (turn, name, args, o, err) in enumerate(steps, 1):
            if (
                err
                or name != "bash"
                or not re.search(r"\bpython", str(args.get("command", "")))
            ):
                continue
            vals = re.findall(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w.])", numfmt(o))
            v = numeric(o)
            if v and len(o) < 150:
                candidates.append((i, v))
            if target and any(x.lstrip("+") == target for x in vals):
                hit.append([i, len(vals), len(o), v == target])
        controls = {}
        if candidates:
            controls["short_scalar"] = candidates[-1][1]
        scalar = numeric(office_field(ans))
        if scalar:
            from decimal import Decimal

            for k, n in (
                ("m6", -6),
                ("m3", -3),
                ("m2", -2),
                ("p2", 2),
                ("p3", 3),
                ("p6", 6),
            ):
                controls[k] = format(Decimal(scalar).scaleb(n), "f")
        out[l] = {
            "controls": controls,
            "hits": hit,
            "scalars": len(candidates),
            "last_scalar": candidates[-1][0] if candidates else None,
        }
    return out


CHECKPOINTS = (16384, 32768, 65536, 98304)
TRIMS = (1024, 4096)


def windows(text):
    """Read a stopped prefix, never append to it. Missing windows stay missing."""
    from behavior import literal, tokenize

    ids = tokenize(text)
    n = len(ids)
    tok = literal()
    need(tok.decode(ids, skip_special_tokens=False) == text)
    indices = {str(j): j for j in CHECKPOINTS if j < n}
    indices.update({f"trim{j}": n - j for j in TRIMS if j < n})
    indices["full"] = n
    controls = {}
    signals = {}
    for name, at in indices.items():
        prefix = tok.decode(ids[:at], skip_special_tokens=False)
        seen = {**readouts(prefix)[0], **formula_readouts(prefix)}
        controls.update({name + "/" + k: v for k, v in seen.items()})
        signals[name] = {"at": at, "n": len(seen)}
    return {"windows": signals, "controls": controls}


def prefix_pair(data, root):
    out = {}
    for lane, r in data.items():
        assistants = load(root, r)[2]
        need(len(assistants) == 1)
        out[lane] = windows(thoughts(assistants[0]))
    return out


def scan_all(text, anchor, others):
    """Look at every candidate, including overwritten ones. Keep no candidate or target text."""

    def rhs(key):
        return (bare_formula(key) or key) if "=" in key else key

    series = {"any": set(), "signaled": set()}
    positions = {name: set() for name in series}

    def record(pos, value, signaled):
        key = norm(value)
        if not key or not key.strip(".…"):
            return
        for name in ("any", "signaled") if signaled else ("any",):
            series[name].add(key)
            if key == anchor:
                positions[name].add(pos)

    readouts(text, observe=record)
    formula_readouts(text, observe=record)
    out = {}
    for name, pool in series.items():
        p = positions[name]
        out[name] = {
            "values": len(pool),
            "hit": anchor in pool,
            "last_tenth": bool(p) and max(p) * 10 >= len(text) * 9,
            "null_hits": sum(v in pool for v in others),
            "null_n": len(others),
            "accept_rhs": anchor in pool or rhs(anchor) in pool,
            "null_with_rhs": sum(v in pool or rhs(v) in pool for v in others),
        }
        need(bool(p) == out[name]["hit"])
    return out


def scan_group(root, group):
    # All KD responses were accepted. Reuse only the observable last box,
    # with other accepted boxes in the same stratum as the negative controls.
    anchors = {}
    for k, lanes in group.items():
        kd = lanes["kd"]
        need(kd["score"] == 1)
        anchors[k] = tex_value(visible(load(root, kd)[2][-1]))
    need(all(anchors.values()) and len(anchors) > 1)
    out = {}
    for k, lanes in group.items():
        others = [v for j, v in anchors.items() if j != k]
        out[k] = {}
        for lane, r in lanes.items():
            m = load(root, r)[2][-1]
            out[k][lane] = scan_all(thoughts(m), anchors[k], others)
    return out


def signals_in(text):
    """Retain every answer cue or box and, separately, all formulae following a conclusion cue."""
    trials = []

    def take(at, value, signaled, category):
        if signaled and norm(value).strip(".…"):
            trials.append((at, category, r"\boxed{" + value + "}"))

    readouts(text, observe=lambda *x: take(*x, "direct"))
    formula_readouts(text, observe=lambda *x: take(*x, "formula"))
    controls = {}
    at = {}
    for j, (pos, kind, answer) in enumerate(sorted(trials)):
        tag = str(j)
        controls[tag] = answer
        at[tag] = {"channel": kind, "offset": pos}
    return {"at": at, "chars": len(text), "controls": controls}


def signaled_pair(data, root):
    return {
        lane: signals_in(thoughts(load(root, r)[2][-1])) for lane, r in data.items()
    }


def partial_pair(data, root):
    r = data["genv1"]
    reply = visible(load(root, r)[2][-1])
    need(r["label"] == "length" and reply.strip())
    return {"genv1": windows(reply)}


def retry_pair(pair, root):
    """Compare *independent* generations, including a fixed checkpoint on the new one."""
    from os.path import commonprefix

    from behavior import literal, tokenize

    old = load(root, pair["original"])[2]
    fresh = load(root, pair["trial"])[2]
    need(len(old) == len(fresh) == 1)
    t0, t = thoughts(old[0]), thoughts(fresh[0])
    ans = visible(fresh[0])
    prefix = len(commonprefix([t0, t]))
    # Never concatenate the two channels. An identical thought is not an identical answer.
    info = {
        "archive": pair["trial"]["archive"],
        "original": pair["original"]["archive"],
        "original_chars": len(t0),
        "chars": len(t),
        "prefix": prefix,
        "answer_chars": len(ans),
        "controls": {},
    }
    if pair["trial"]["unit"] in ("apex", "arxivmath"):
        ids = tokenize(t)
        need(literal().decode(ids, skip_special_tokens=False) == t)
        info.update(
            n=len(ids),
            visible=len(tokenize(ans)),
            boxes=len(boxed(t)),
            answer_boxes=len(boxed(ans)),
            wait_count=len(re.findall(r"(?i)\b(?:wait|hold on)\b", t)),
        )
        if pair["kd"]["score"] == 1 or pair["trial"]["score"] == 1:
            for name, text in [
                ("full", t),
                (
                    "at_128",
                    literal().decode(ids[:131072], skip_special_tokens=False)
                    if len(ids) > 131072
                    else "",
                ),
            ]:
                if text:
                    answers = {**readouts(text)[0], **formula_readouts(text)}
                    info["controls"].update(
                        {name + "/" + k: v for k, v in answers.items()}
                    )
                    info[name + "_boxes"] = len(boxed(text))
            if pair["trial"]["score"] == 1:
                info["controls"]["official"] = ans
    return {"trial": info}


def run(payload):
    root, unit, group = json.loads(payload)
    if unit == "anchors":
        return scan_group(root, group)
    if unit == "literal":
        return literal_pair_check(root, group)
    fn = {
        "math": math_pair,
        "office": office_pair,
        "prefix": prefix_pair,
        "partial": partial_pair,
        "signaled": signaled_pair,
        "retry": retry_pair,
    }[unit]
    return {k: fn(data, root) for k, data in group.items()}


def reassign(keys):
    """One negative control per row. Deterministic cyclic shift in sample hash order."""
    order = sorted(keys)
    need(len(order) > 1 and len(set(order)) == len(order))
    return dict(zip(order, order[1:] + order[:1], strict=True))


def prefix_audit():
    from evidence import CACHE, HOST_ROOT, by_lane, now, save
    from paired import MATH, feature
    from remote import process

    d = by_lane(("genv1", "kd"))
    g, q = d["genv1"], d["kd"]
    all_rows = {}
    for unit in MATH:
        items = {
            k: {l: z[k] for l, z in d.items()}
            for k, r in g.items()
            if r["unit"] == unit
        }
        book = process("closure", json.dumps([HOST_ROOT, "prefix", items]).encode())
        need(set(book) == set(items))
        for k, case in book.items():
            for lane, rec in case.items():
                n = feature(d[lane][k], lane)["max_think"]
                need(rec["windows"]["full"]["at"] == n)
        losses = [k for k in book if g[k]["label"] == "length" and q[k]["score"] == 1]
        for k, other in reassign(losses).items():
            other_data = book[other]["genv1"]
            book[k]["shifted"] = {
                "windows": other_data["windows"],
                "controls": other_data["controls"].copy(),
            }
        print(now(), unit, "histories", len(book), "shifted", len(losses), flush=True)
        # Keep values in RAM through original grading. Batch the one active grader
        # for this diagnostic and store only the outcome of each frozen rule.
        for ks in (list(book)[i : i + 16] for i in range(0, len(book), 16)):
            subset = {k: book[k] for k in ks}
            math_score(subset, workers=1, batch_size=64)
            for pair in subset.values():
                for x in pair.values():
                    need(
                        "controls" not in x
                        and sum(v["n"] for v in x["windows"].values())
                        == len(x["replay"])
                        and all(v in (None, 0, 1) for v in x["replay"].values())
                    )
            all_rows.update(subset)
            print(now(), "checked", len(all_rows), flush=True)
    need(len(all_rows) == 163 and sum("shifted" in r for r in all_rows.values()) == 104)
    save(CACHE / "probes" / "prefix_math.json", all_rows)


def anchors():
    from evidence import CACHE, HOST_ROOT, by_lane, now, save
    from paired import MATH, feature
    from remote import process

    d = by_lane(("genv1", "kd", "genbio"))
    g, q = d["genv1"], d["kd"]
    results = {}
    partial = {}
    for u in MATH:
        for passed in (False, True):
            cases = {
                k: {l: lane[k] for l, lane in d.items()}
                for k, r in g.items()
                if r["unit"] == u
                and q[k]["score"] == 1
                and (r["score"] == 1 if passed else r["label"] == "length")
            }
            if not cases:
                continue
            z = process(
                "closure",
                json.dumps([HOST_ROOT, "anchors", cases]).encode(),
                tokenize=False,
            )
            need(set(z) == set(cases) and not z.keys() & results.keys())
            results.update(z)
            if not passed:
                partial.update(
                    {
                        k: {"genv1": g[k]}
                        for k in cases
                        if feature(g[k], "genv1")["final_chars"]
                    }
                )
            print(now(), u, "anchor rows", len(z), flush=True)
    need(len(results) == 116 and len(partial) == 2)
    # Check a short intermediate expression against the separately accepted GenBio final.
    (selected,) = [
        k
        for k in results
        if g[k]["unit"] == "arxivmath" and g[k]["case"].startswith("23b592a9")
    ]
    test = {selected: {"genv1": g[selected]}}
    w = process("closure", json.dumps([HOST_ROOT, "prefix", test]).encode())[selected][
        "genv1"
    ]["controls"]
    peer = d["genbio"][selected]
    need(peer["score"] == 1)
    answer = process(
        "validation",
        json.dumps([HOST_ROOT, "arxivmath", [peer]]).encode(),
        tokenize=False,
    )[selected]["final"]
    value = tex_value(answer)
    need(len(value) == 1 and value.isalpha())
    results[selected]["genv1"]["same_single_symbol_as_genbio"] = {
        name: tex_value(w[name]) == value
        for name in (
            "16384/formula_last",
            "98304/conclusion_last",
            "full/formula_last",
            "full/conclusion_last",
        )
    }
    visible_rows = process(
        "closure", json.dumps([HOST_ROOT, "partial", partial]).encode()
    )
    need(set(visible_rows) == set(partial))
    math_score(visible_rows, workers=1)
    for k, pair in visible_rows.items():
        r = pair["genv1"]
        need(
            "controls" not in r
            and r["windows"]["full"]["at"] == feature(g[k], "genv1")["visible_tokens"]
        )
        results[k]["genv1"]["partial"] = r
    save(CACHE / "probes" / "anchors.json", results)
    print(now(), "partial replies", len(visible_rows), flush=True)


def signaled_audit(*, workers=2):
    from evidence import CACHE, HOST_ROOT, by_lane, now, read, save
    from paired import MATH
    from remote import process

    d = by_lane(("genv1", "kd", "genbio"))
    ref = read(CACHE / "probes" / "anchors.json")
    g = d["genv1"]
    all_rows = {}
    for unit in MATH:
        items = {
            k: {l: z[k] for l, z in d.items()} for k in ref if g[k]["unit"] == unit
        }
        book = process(
            "closure",
            json.dumps([HOST_ROOT, "signaled", items]).encode(),
            tokenize=False,
        )
        need(set(book) == set(items))
        for k, pair in book.items():
            for l, record in pair.items():
                need(record["at"].keys() == record["controls"].keys())
                unique = {
                    norm(s[s.index("{") + 1 : -1]) for s in record["controls"].values()
                }
                need(len(unique) == ref[k][l]["signaled"]["values"])
        losses = [k for k in book if g[k]["label"] == "length"]
        for k, j in reassign(losses).items():
            original = book[j]["genv1"]
            book[k]["shifted"] = {**original, "controls": original["controls"].copy()}
        print(
            now(),
            unit,
            "cases",
            len(book),
            "slots",
            sum(len(v["at"]) for pair in book.values() for v in pair.values()),
            flush=True,
        )
        for ks in (list(book)[i : i + 12] for i in range(0, len(book), 12)):
            batch = {k: book[k] for k in ks}
            math_score(batch, workers=workers, batch_size=32)
            for pair in batch.values():
                for v in pair.values():
                    need("controls" not in v and v["at"].keys() == v["replay"].keys())
                    need(all(x in (None, 0, 1) for x in v["replay"].values()))
            all_rows.update(batch)
            print(now(), "signals checked", len(all_rows), flush=True)
    need(
        set(all_rows) == set(ref)
        and sum("shifted" in r for r in all_rows.values()) == 104
    )
    save(CACHE / "probes" / "signaled.json", all_rows)


def office_score(d):
    from benchmarks import adapter
    from core.prepare import SOURCES
    from evidence import lookup

    module, lock, _ = adapter("office")
    parser = module.load(SOURCES, lock)
    for k, pair in d.items():
        ref = verified_reference(lookup()[k])
        for x in pair.values():
            score = {
                name: module.office(
                    parser,
                    ref["truth"],
                    "<FINAL_ANSWER>" + candidate + "</FINAL_ANSWER>",
                    False,
                )["score"]
                for name, candidate in x.pop("controls").items()
            }
            x["replay"] = score


def audit(unit):
    from evidence import CACHE, HOST_ROOT, by_lane, now, save
    from remote import process

    d = by_lane(("genv1", "kd"))
    units = ("apex", "arxivmath") if unit == "math" else (unit,)
    items = {
        k: {l: g[k] for l, g in d.items()}
        for k, r in d["genv1"].items()
        if r["unit"] in units
    }
    book = process(
        "closure", json.dumps([HOST_ROOT, unit, items]).encode(), tokenize=False
    )
    need(set(book) == set(items))
    if unit == "math":
        math_score(book)
    else:
        office_score(book)
    need(
        all(
            "replay" in x and "controls" not in x
            for pair in book.values()
            for x in pair.values()
        )
    )
    save(CACHE / "probes" / ("closure_" + unit + ".json"), book)
    print(now(), unit, len(book), flush=True)


def content(wrapped):
    """A strict content comparison, intentionally preserving letter case and mathematical form."""
    v = re.sub(r"\s+|\\(?:left|right)\b", "", wrapped.split("{", 1)[1][:-1])
    return "" if not v.strip(".…") else v


def seven(t):
    choices = {**readouts(t)[0], **formula_readouts(t)}
    return {content(v) for v in choices.values()} - {""}


def literal_pair_check(root, group):
    """Keep all student expression strings inside the read-only worker."""
    from collections import Counter

    reference = {}
    observed = {}
    n = len(group)
    for key, trial in group.items():
        expressions = {}
        for l, r in trial.items():
            a = load(root, r)[2]
            need(len(a) == 1)
            choices = seven(thoughts(a[-1]))
            submitted = [content(v) for _, v in boxed(visible(a[-1])) if content(v)]
            ref = submitted[-1] if submitted else None
            if l == "kd":
                need(ref and r["score"] == 1)
                reference[key] = ref
            if r["score"] == 1:
                need(ref)
            expressions[l] = (ref, choices, r["score"])
        observed[key] = expressions
    counts = Counter(reference.values())
    out = {}
    for lane in ("genv1", "kd", "genbio"):
        selected = {k: r[lane] for k, r in observed.items()}
        hits = sum(reference[k] in x[1] for k, x in selected.items())
        out[lane] = {
            "n": n,
            "vs_kd": hits,
            "correct": sum(x[2] for x in selected.values()),
            "vs_self": sum(x[2] == 1 and x[0] in x[1] for x in selected.values()),
            "mismatch": sum(sum(counts[v] for v in x[1]) for x in selected.values())
            - hits,
            "comparisons": n * (n - 1),
        }
    return out


def student_candidates():
    from evidence import CACHE, HOST_ROOT, by_lane, now, save
    from remote import process

    lanes = by_lane(("genv1", "kd", "genbio"))
    results = {}
    for unit in ("apex", "arxivmath"):
        for name in ("loss", "pass"):
            group = {
                k: {l: m[k] for l, m in lanes.items()}
                for k, r in lanes["genv1"].items()
                if r["unit"] == unit
                and lanes["kd"][k]["score"] == 1
                and (r["label"] == "length" if name == "loss" else r["score"] == 1)
            }
            if not group:
                continue
            results[unit + "_" + name] = process(
                "closure",
                json.dumps([HOST_ROOT, "literal", group]).encode(),
                tokenize=False,
            )
            print(now(), unit, name, len(group), flush=True)
    need(sum(r["kd"]["n"] for r in results.values()) == 116)
    save(CACHE / "probes/student_candidates.json", results)


def teacher_candidates():
    """Positive control on the actual submitted final, without a prompt, key or external judge."""
    from collections import Counter

    import pyarrow.parquet as pq
    from delivery import inspected
    from evidence import CACHE, DELIVERY, REPO, read, save, sha

    # Never export a formula or hash an individual short answer.
    expected = {
        m["projection"]: m
        for m in read(CACHE / "probes/phases_prescreen.json")
        if m["item"] == "deepmath" and m["stage"] == "retained"
    }
    files = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )["files"]
    need(len(expected) == 944 and DELIVERY.stat().st_mode & 0o777 == 0o700)
    records = []
    for item in files:
        f = DELIVERY / item["name"]
        need(
            f.stat().st_mode & 0o777 == 0o600 and sha(f.read_bytes()) == item["sha256"]
        )
        with pq.ParquetFile(f, page_checksum_verification=True) as src:
            for batch in src.iter_batches(
                batch_size=8, columns=["id", "messages", "tools"], use_threads=False
            ):
                for row in batch.to_pylist():
                    if row["id"] not in expected:
                        continue
                    need(not inspected(row, calls_only=True))
                    ans = json.loads(row["messages"])[-1]
                    t = ans["reasoning_content"]
                    valid = [(i, content(v)) for i, v in boxed(t) if content(v)]
                    finals = [
                        content(v) for _, v in boxed(ans["content"]) if content(v)
                    ]
                    need(finals and bool(valid) == expected[row["id"]]["box"])
                    observed = seven(t)
                    final = finals[-1]
                    equal = [pos for pos, v in valid if v == final]
                    numerals = [
                        (i, v) for i, v in valid if re.fullmatch(r"-?\d{1,24}", v)
                    ]
                    different = (
                        [i for i, v in numerals if v != final]
                        if re.fullmatch(r"-?\d{1,24}", final)
                        else []
                    )
                    repeated = len({v for _, v in valid}) > 1
                    aligned = [
                        (pos, (v == final), bool(re.fullmatch(r"-?\d{1,24}", v)))
                        for pos, v in valid
                    ]
                    measures = {
                        "full_same": final in observed,
                        "has_box": bool(valid),
                        "any_same": bool(equal),
                        "last_same": bool(valid and valid[-1][1] == final),
                        "multiple_finals": len(finals) > 1,
                        "several_forms": repeated,
                        "integer_switched": bool(
                            different and equal and different[0] < equal[-1]
                        ),
                        "other_after_same": bool(
                            equal and any(v != final and i > equal[0] for i, v in valid)
                        ),
                        "last_tenth": bool(equal and equal[-1] >= 0.9 * len(t)),
                        "just_integer": bool(re.fullmatch(r"-?\d{1,24}", final)),
                    }
                    records.append(
                        (
                            final,
                            observed,
                            measures,
                            {
                                "projection": row["id"],
                                "shard": f.name,
                                "n": expected[row["id"]]["thought"],
                                "chars": len(t),
                                "lengths": [len(v) for _, v in valid],
                                "box_order": [
                                    [round(pos / max(len(t), 1), 5), same, integer]
                                    for pos, same, integer in aligned
                                ],
                                "first_same": round(equal[0] / len(t), 5)
                                if equal
                                else None,
                                "after_first": len(t) - equal[0] if equal else None,
                                "wait_after": sum(
                                    1
                                    for _ in re.finditer(
                                        r"(?i)\b(wait|hold on)\b", t[equal[0] :]
                                    )
                                )
                                if equal
                                else None,
                            },
                        )
                    )
    need(len(records) == 944 and len({r[3]["projection"] for r in records}) == 944)

    def counts(seq):
        from statistics import median

        answers = Counter(r[0] for r in seq)
        n = len(seq)
        same = [r[3] for r in seq if r[2]["any_same"]]
        return dict(
            n=n,
            **{k: sum(r[2][k] for r in seq) for k in records[0][2]},
            first_same_median=median(r["first_same"] for r in same) if same else None,
            same_before_half=sum(r["first_same"] < 0.5 for r in same),
            at_least_10000_later=sum(r["after_first"] >= 10000 for r in same),
            same_and_last=sum(
                r[2]["last_same"] for r in seq if r[2]["other_after_same"]
            ),
            after_first_median=median(r["after_first"] for r in same) if same else None,
            mismatch_count=sum(
                sum(answers[v] for v in r[1]) - int(r[0] in r[1]) for r in seq
            ),
            mismatch_pairs=n * (n - 1),
        )

    eligible = [r for r in records if r[3]["n"] >= 8192]
    examples = []
    for predicate in (
        lambda r: r[2]["last_same"] and r[2]["other_after_same"],
        lambda r: r[2]["last_same"] and not r[2]["several_forms"],
    ):
        sample = [r for r in eligible if predicate(r)]
        if sample:
            pick = max(sample, key=lambda r: r[3]["n"])
            examples.append({**pick[3], **pick[2]})
    result = {
        "all": counts(records),
        "long": counts(eligible),
        "no_box": counts([r for r in records if not r[2]["has_box"]]),
        "integer": counts([r for r in records if r[2]["just_integer"]]),
        "examples": examples,
    }
    save(CACHE / "probes/teacher_candidates.json", result)


if __name__ == "__main__":
    import os
    import sys
    import traceback

    os.umask(0o077)
    try:
        for u in sys.argv[1:] or ("office", "math"):
            if u == "prefix":
                prefix_audit()
            elif u == "anchors":
                anchors()
            elif u == "signaled":
                signaled_audit()
            elif u == "teacher":
                teacher_candidates()
            elif u == "student":
                student_candidates()
            else:
                audit(u)
    except Exception as exc:  # noqa: BLE001  # Redact raw input and report only failure metadata.
        print(
            type(exc).__name__,
            [(x.name, x.lineno) for x in traceback.extract_tb(exc.__traceback__)[-5:]],
            str(exc)[:120] if type(exc) == RuntimeError else "",
        )
        sys.exit(1)
