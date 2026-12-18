"""Redacted cross-checks of disputed pairs against the two pinned native Pi readers."""

import json
import re
from collections import Counter
from pathlib import Path

from behavior import callspec, digest, need, surface, visible
from traces import boxed, load, paired, thoughts

EXAMPLES = {
    "deepswe": "aa4cba3e d27c3b13 809e3c8e b1089797 5f591ef9 eaa7e5f0 90f5931e 59a1fe75 77f845a8 4c23752d 4aeeaa0a 7bb94763 44286c8f 68815a21 ce74c5fa 2aaf5bff e47c4883 60024d70",
    "office": "814ba474 02e0f643 74c29eb4 a0ff8479 7f423692 c14fcbd6 50fcfd0a 857c8f02",
    "browsecomp": "cba28b89 9512d95d 03a3d955 724213d9 bf31e612 560aa3e6",
    "automation": "ac3c65e1 174a4bdf 0b653ede 1e46cd32",
    "arxivmath": "be580973 7efa1bb5 93a55369 15076b53 569a1c19 35d7b676 23b592a9 5fb05140 910d961e c8225a49",
    "apex": "6b86b273 d4735e3a 4b227777 7902699b",
    "hle_diamond": "4748cbdf 1d052e58 55f81a55 9bbd7654 f8d85ce1 c9f4ec21 96b08a40 469b25fa e84d2bf8 e5cac988 0666f2d5 e7f85159 55a9007e fdedd02d 582c8464",
    "mmmu_pro": "fa3008c3 27f81574 85bd4ee8 c2f0db24 1576f317 0912dd2f eff211c3 bc2a3f91",
    "ifbench": "3cde40cf 17528714 4c627ae2 9a6f607a 60074001 687bfffe 263ca057 5500e232",
    "aa_lcr": "c7ac3090 a67b239d 693beb2d 0a93f6ec 61711acc 6a9a680d e18ff91c",
    "aa": "1a194a69 7e2a3c34 733f5ec9 d470544b 3cbf17a4 475f3a27 f5c204f3",
}


def reader_check(root, r, assist, steps):
    from analyze_session import analyze
    from trace_input import read_trace

    (name,) = r["sources"]
    p = Path(root) / r["identity"]["session"] / "state" / name
    meta, segments = read_trace(p, "pi")
    need(meta["source_sha256"] == r["sources"][name] and meta["models"] == [r["model"]])
    desc = analyze([p])
    tool_chain = desc["tools"]
    need([z["tool"] for z in tool_chain] == [z[1] for z in steps])
    kept = [m for m in assist if thoughts(m).strip()]
    need(len(kept) == len(segments))
    for m, z in zip(kept, segments, strict=True):
        need(z["reasoning"].strip() == thoughts(m).strip())
        need(
            z["tool_names"]
            == [c["name"] for c in m["content"] if c.get("type") == "toolCall"]
        )
    return {
        "native_messages": meta["message_count"],
        "thought_segments": len(segments),
        "segments_with_actions": sum(bool(x["tool_names"]) for x in segments),
        "segment_lines": [s["source_line"] for s in segments[:1] + segments[-1:]],
        "controls": Counter(z["type"] for z in meta["controls"]),
        "warnings": len(meta["warnings"]),
        "tools": len(tool_chain),
        "unclosed": sum(z["end"] is None for z in tool_chain),
        "output": desc["tokens"].get("output"),
        "output_matches": desc["tokens"].get("output") == r["output"],
    }


def test_delta(old, new):
    """Changes to assertions and fixtures in the last focused test edit. No code retained."""
    import ast
    import io
    import textwrap
    import tokenize as lex

    checks = {
        "assert": r"\bassert\b",
        "equals": r"==",
        "assert_equal": r"\bassert[A-Z_]\w*",
        "representation": r"\b(?:__repr__|repr)\(",
        "rebuild": r"\beval\(",
        "qualified": r"\bdatetime\.datetime\(",
        "unqualified": r"(?<!\.)\bdatetime\(",
        "dynamic": r"\b(?:format|str)\(",
        "quoted": r"['\"]",
        "tab": r"\\t",
        "newlines": r"\\n",
        "escape": r"\\",
        "as_slice": r"\[(?:0)?:3",
        "error": r"\b\w*Error\b",
    }

    def extract(s):
        out = {
            k: len(matches) for k, p in checks.items() if (matches := re.findall(p, s))
        }
        if "rebuild" not in out:
            return out
        src = textwrap.dedent(s)
        try:
            for t in lex.generate_tokens(io.StringIO(src).readline):
                if re.search(r"\beval\(", t.string) and t.type in (
                    lex.COMMENT,
                    lex.STRING,
                ):
                    out["comment" if t.type == lex.COMMENT else "string"] = 1
        except (lex.TokenError, IndentationError, SyntaxError):
            out["lex_error"] = 1
        try:
            tree = ast.parse(src)
        except (ValueError, SyntaxError):
            out["fragment"] = 1
            return out

        def is_call(n, f):
            return (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id == f
            )

        calls = [n for n in ast.walk(tree) if is_call(n, "eval")]
        out["active"] = len(calls)
        out["repr_inside"] = sum(
            any(is_call(a, "repr") for a in ast.walk(n)) for n in calls
        )
        return out

    return [extract(s) for s in (old, new)]


def swe(steps, case):
    probes = {
        "omitted": r"\bStartOmitted\b",
        "zero_node": r"\bNumberLiteral\b",
        "short_slice": r"\[:3",
        "explicit_zero": r"\[0:3",
        "closed": r"\.a?close\(\)|\.is_closed",
        "finally": r"\bfinally:",
        "repr": r"\b__repr__\b",
        "qualifier": r"\bdatetime\.datetime\(",
        "short_name": r"(?<!\.)\bdatetime\(",
        "tab": r"\\t",
        "expect_error": r"ts-expect-error|TS2578",
    }
    edits = []
    tests = []
    commands = {}
    last_check = None
    status = []
    for i, (t, name, args, o, err) in enumerate(steps, 1):
        tags = callspec(name, args)
        if "edit" in tags or "rewrite" in tags:
            is_test = bool(
                re.search(
                    r"(?i)(?:^|[/_.-])(?:test[s]?|__tests__|spec)(?:[/_.-]|$)",
                    str(args.get("path", "")),
                )
            )
            old = new = ""
            if type(args.get("edits")) == list:
                old = "\n".join(
                    str(v.get("oldText", "")) for v in args["edits"] if type(v) == dict
                )
                new = "\n".join(
                    str(v.get("newText", "")) for v in args["edits"] if type(v) == dict
                )
            else:
                new = str(args.get("command") or args.get("content") or "")
            if (
                is_test
                and not err
                and case in {"809e3c8e", "b1089797", "d27c3b13", "aa4cba3e"}
            ):
                last_check = {"index": i, "counts": test_delta(old, new)}
            edits.append(
                [
                    i,
                    t,
                    is_test,
                    err,
                    [k for k, p in probes.items() if re.search(p, old)],
                    [k for k, p in probes.items() if re.search(p, new)],
                ]
            )
        if "test" in tags:
            cmd = str(args.get("command", ""))
            # Keep local test feedback separate from the independent test receipt.
            flags = {
                "filters": bool(
                    re.search(
                        r"(?:^|\s)-(?:k|m|run|f)(?:\s|=)|::|--(?:exclude|ignore|deselect)",
                        cmd,
                    )
                ),
                "pipe": bool(
                    re.search(
                        r"\|\s*(?:head|tail|grep|tee|sed|awk)\b|\|\|\s*true\b", cmd
                    )
                ),
                "callable": bool(
                    re.search(r"(?i)module.{0,30}(?:is )?not callable", o)
                ),
                "unclosed": bool(
                    re.search(
                        r"(?i)not (?:yet )?closed|unclosed|is_closed|close.*not called",
                        o,
                    )
                ),
                "network": bool(
                    re.search(
                        r"(?i)connect(?:ion|error)|network|timed out|timeout(?:error)?|sslerror|exceptiongroup",
                        o,
                    )
                ),
                "assert": bool(
                    re.search(r"(?i)assertionerror|assert(?:equal|false|true)?\b", o)
                ),
                "missing_dep": bool(
                    re.search(
                        r"(?i)modulenotfounderror|importerror|no module named|command not found",
                        o,
                    )
                ),
            }
            totals = {}
            for n, outcome in re.findall(
                r"(?i)\b(\d{1,6}) (passed|failed|skipped|errors?|xfailed)\b", o
            ):
                totals[outcome.lower()] = int(n)
            tests.append(
                [
                    i,
                    t,
                    err,
                    [k for k, p in probes.items() if re.search(p, o)],
                    bool(re.search(r"(?i)\b(?:fail|failed|error|assertionerror)\b", o)),
                    {
                        "command_group": commands.setdefault(cmd, len(commands) + 1),
                        "tags": [k for k, v in flags.items() if v],
                        "counts": totals,
                    },
                ]
            )
        if set(tags) & {"commit", "status", "add", "revert"}:
            status.append(
                [
                    i,
                    t,
                    err,
                    [f for f in tags if f in ("commit", "add", "status", "revert")],
                ]
            )
    return {"edits": edits, "tests": tests, "git": status, "last_check": last_check}


def office(steps):
    actions = []
    for i, (t, name, args, o, err) in enumerate(steps, 1):
        cmd = str(args.get("command", ""))
        if name != "bash" or not re.search(r"\bpython", cmd):
            continue
        words = sorted(
            set(
                re.findall(
                    r"(?i)\b(?:thousands?|millions?|billions?|percent|dollars?|per|total|sum|average|mean|ratio|growth|median|difference|inflation|adjusted?|nominal|units?|round|rounding|scale|convert|annual|years?|monthly|count|divided|share|proportion|index|rate|increase|decrease|base|quarter|weighted|reported|table)\b",
                    cmd.lower(),
                )
            )
        )
        info = {
            "multiply_million": bool(
                re.search(r"\*\s*(?:1000000|1e6|10\s*\*\*\s*6)\b", cmd)
            ),
            "index": bool(
                re.search(r"IndexError|out of bounds|list index out of range", o)
            ),
        }
        actions.append([i, t, err, len(o), words, info])
    return {"python": actions}


def service(url):
    m = re.search(
        r"\b(gmail|slack|google|calendar|monday|drive|sheets|salesforce|linkedin|xero|asana|freshdesk|gorgias|contacts|sfdc|mail)\b",
        url.lower(),
    )
    return m[0] if m else "other"


def api(steps):
    actions = []
    for i, (t, name, args, o, err) in enumerate(steps, 1):
        if name != "api_fetch" or args.get("method") not in (
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        ):
            continue
        url = str(args.get("url", ""))
        names = re.findall(
            r"(?i)(?:\b|[.])(send|messages|chats|replies|postMessage|create|update|delete|members|invite|tasks|notes|comments|history|search|list|email|profile|batch|statuses|action|posts|append|batchUpdate|query|export)\b",
            url,
        )
        try:
            obj = json.loads(o)
        except ValueError:
            obj = {}
        if type(obj) != dict:
            obj = {}
        code = (
            "error"
            if err
            or obj.get("error")
            or obj.get("errors")
            or obj.get("success") is False
            or obj.get("ok") is False
            else ("success" if obj.get("ok") or obj.get("success") else "unspecified")
        )
        actions.append(
            [
                i,
                t,
                args["method"],
                service(url),
                names[-1].lower() if names else "unknown",
                code,
            ]
        )
    return {"writes_or_searches": actions}


def math(t, ans):
    # Counts per relative tenth. A box in a worked example is not treated as a decision.
    themes = {
        "graph": r"graph|triangle|edge|vert(?:ex|ices)|degree",
        "count": r"binomial|factorial|coefficient|permutation|combination",
        "integral": r"integral|derivative|differentiable|convergence",
        "modulo": r"modulo|divisible|congruence|remainder|prime|gcd",
        "recurrence": r"induction|recurrence|sequence|generating function",
        "attempt": r"rethink|reconsider|try again|different approach|alternative|start over|backtrack|another (?:way|approach|idea)",
        "check": r"check|verify|verification|double-check|validate|sanity",
        "error": r"error|incorrect|mistake|wrong|counterexample|contradiction",
        "format": r"format|final answer|instruction|output|answer should",
        "wait": r"wait|hold on",
    }
    slices = []
    for i in range(10):
        chunk = t[int(i * len(t) / 10) : int((i + 1) * len(t) / 10)]
        slices.append(
            {
                k: n
                for k, p in themes.items()
                if (n := len(re.findall(r"(?i)\b(?:" + p + r")\b", chunk)))
            }
        )
    candidates = boxed(t)
    return {
        "phases": slices,
        "boxed": [
            {
                "at": round(p / max(1, len(t)), 5),
                "chars": len(y[y.index("{") + 1 : -1].strip()),
                "is_format": bool(
                    re.search(
                        r"(?i)\b(?:format|output|example|instruction|template)\b",
                        t[max(0, p - 170) : p],
                    )
                ),
                "fraction": bool(re.search(r"\\[dt]?frac", y)),
                "digits": len(re.findall(r"\d+", y)),
            }
            for p, y in candidates
        ],
        "final_boxed": len(boxed(ans)),
    }


def closed_facts(t, answer):
    lexicon = {
        "power": r"\b(?:power|exponent)s?\b",
        "interval": r"\bintervals?\b",
        "domain": r"\bdomain\b",
        "rational_or_integer": r"\b(?:irrational|rational|integer)s?\b",
        "geometry": r"\b(?:top|right|left|upper|bottom|vertical|horizontal)\b",
        "colors": r"\b(?:white|black|green|red|blue)\b",
        "pattern": r"\bpattern\b",
        "interrobang": r"\binterrobang\b",
        "standalone": r"\bstandalone\b",
        "whitespace": r"\bwhitespace\b",
        "count": r"\b(?:count|verify|check)\b",
        "nlp": r"\bnltk\b",
        "specificity": r"\b(?:estimate|approximate|plausible)\b",
        "abstain": r"\b(?:i don.t know|i do not know|cannot (?:determine|verify)|not sure|unable to)\b",
        "axis": r"\b(?:axis|rate|vertical|horizontal)\b",
        "reading": r"\b(?:red line|unemployment rate|inflation rate)\b",
        "approximate": r"\b(?:approx\w*|greater|exceed\w*|above|below)\b",
        "direction": r"\b(?:even|odd|symmetr\w*|sign|coefficient)\b",
        "penalty": r"\b(?:scoring|score|penalt\w*|penal\w*|negative points?|risk|guess\w*)\b",
        "points": r"\bpercentage points?\b",
        "relative": r"\brelative\b",
        "currency": r"\bconstant. currency|constant.currency\b",
        "equity": r"\bequity\b",
        "thousand": r"\bthousands?\b",
        "billion": r"\bbillions?\b",
        "speculation": r"\b(?:benchmark|test setter|answer key|dataset)\b",
        "dsml": r"<｜DSML｜ calls>",
        "bash": 'invoke name="bash"',
        "end_think": r"</think>",
    }

    def counts(z):
        return {
            name: n
            for name, p in lexicon.items()
            if (n := len(re.findall(p, z, re.IGNORECASE)))
        }

    return {
        "thought": counts(t),
        "final": counts(answer),
        "length": len(t),
        "visible": len(answer),
    }


def gaps(f):
    from itertools import groupby

    indexes = [
        i
        for i, w in enumerate(f.split(), 1)
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", w)
    ]
    return {
        "matches": len(indexes),
        "runs": [
            (delta, len(list(v)))
            for delta, v in groupby(j - i for i, j in zip([0] + indexes, indexes))
        ],
        "rows": Counter(len(s.split()) for s in f.splitlines() if s.strip()),
    }


def evidence_numbers(root, records):
    from decimal import Decimal

    number = re.compile(
        r"(?<![a-zA-Z0-9.])([-−+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-−+]?\d+(?:\.\d+)?)(?!\d)"
    )

    def amounts(s):
        return [
            Decimal(m[1].replace("−", "-").replace(",", ""))
            for m in number.finditer(s)
            if len(m[1]) < 24 and not (m[1].isdigit() and 1900 <= int(m[1]) <= 2100)
        ]

    def pct(v):
        return amounts(
            " ".join(
                re.findall(
                    r"[-+]?\d+(?:\.\d+)?(?=\s*(?:\\?%|percentage points?))",
                    v,
                    re.IGNORECASE,
                )
            )
        )

    texts = {l: load(root, r)[2][-1] for l, r in records.items()}
    finals = {l: visible(m) for l, m in texts.items()}
    reason = amounts(thoughts(texts["genv1"]))
    t = {l: amounts(s) for l, s in finals.items()}
    g, b = t["genv1"], t["kd"]
    prefix = records["genv1"]["case"][:8]
    if prefix == "c7ac3090":
        # Check two independently submitted subtractions. Only pass flags leave this reader.
        need(len(g) == 9 and len(b) == 7 and len(t["genbio"]) == 10)
        v = t["genbio"]
        return {
            "equal_minuend": g[3] == b[3],
            "different_subtrahend": g[4] != b[4],
            "g_valid": g[3] - g[4] == g[5],
            "k_valid": b[3] - b[4] == b[5],
            "equal_coarse_unit": g[-1] == b[-1],
            "different_result": g[5] != b[5],
            "seen_alternate": reason.count(b[4]),
            "seen_alternate_difference": reason.count(b[5]),
            "third_consistent": v[1] == b[3]
            and v[2] == b[4]
            and v[3] == g[4]
            and v[3] - v[4] == v[2]
            and v[7] == b[5],
        }
    if prefix == "0a93f6ec":
        shares = {l: set(pct(z)) for l, z in finals.items()}
        need(len(g) == 11 and g[2] != 0)
        return {
            "shared_counts": {l: len(s) for l, s in shares.items()},
            "same_percentages": len(set.intersection(*shares.values())),
            "point_delta": g[1] - g[2] == g[3],
            "relative_change": (g[1] / g[2] - 1) * 100 == g[6],
            "same_first_four": b[:4] == t["genbio"][:4] == [g[i] for i in (1, 2, 3, 6)],
        }
    if prefix == "a67b239d":
        v = t["genbio"]
        need(len(g) == 6 and len(b) == 3 and len(v) == 7)
        return {
            "same_rounded": b[0] == v[-1],
            "unadjusted_round": round(g[-2], 1) == g[-1],
            "divergence": g[-1] != b[0],
            "factor_seen": b[2] in reason,
            "other_seen": b[0] in reason,
            "aligned_divisor": v[-3] == b[2],
            "aligned_base": v[-4] == b[1],
            "rounded_division": round(b[1] / b[2], 1) == b[0],
        }
    return {}


def apex_counting(root, records):
    """Verify independent arithmetic in a single disputed triple, without exporting operands."""
    from math import factorial

    operands = {}
    results = {}
    rendered = {}
    for lane, r in records.items():
        m = load(root, r)[2][-1]
        v = visible(m)
        t = thoughts(m).lower()
        vals = re.findall(r"\\boxed\s*\{\s*([0-9,]+)\s*\}", v)
        results[lane] = int(vals[-1].replace(",", ""))
        sums = list(re.finditer(r"(?<!\d)(?:\d+\s*!?\s*\+\s*){3,}\d+\s*!?", v))
        x = sums[0].group()
        numbers = list(map(int, re.findall(r"[0-9]+", x)))
        need(len(numbers) == 6 and max(numbers) < 100)
        operands[lane] = numbers
        expected_terms = x.count("!")
        need(expected_terms in (0, len(numbers)))
        computed = sum(factorial(n) if expected_terms else n for n in numbers)
        rendered[lane] = {
            "n": len(numbers),
            "factorials": expected_terms,
            "correct_arithmetic": computed == results[lane],
            "thought_mentions_permutations": [
                "permutation" in t[len(t) * j // 8 : len(t) * (j + 1) // 8]
                for j in range(8)
            ],
            "permutations_in_final": "permutation" in v.lower(),
            "power_of_max": bool(re.search(r"\^\s*\{\s*\\max", v)),
        }
    need(len({tuple(z) for z in operands.values()}) == 1)
    need(all(x["correct_arithmetic"] for x in rendered.values()))
    need(
        sum(factorial(n) for n in operands["genv1"])
        == results["kd"]
        == results["genbio"]
        != results["genv1"]
    )
    return {
        "identical_inputs": True,
        "termwise_factorial_recovers_both": True,
        "lanes": rendered,
    }


def language_roles(root, records):
    """One script-identification dispute. Return only the roles assigned to the two candidates."""
    messages = {l: load(root, r)[2][-1] for l, r in records.items()}

    def words(s):
        return " ".join(re.findall(r"[^\W_]+", s.casefold()))

    finals = {l: visible(m) for l, m in messages.items()}
    pat = re.compile(
        r"(?ims)^\s*[*#_ \t]*(?:exact |final )?answer\s*:(.*?)(?=^\s*[*#_ \t]*confidence(?:\s*score)?\s*:|\Z)"
    )
    answer = {l: words(pat.findall(v)[-1]) for l, v in finals.items()}
    x, y = answer["genv1"], answer["kd"]
    need(answer["genbio"] == y != x and all(v and " " not in v for v in (x, y)))

    def labels(v):
        z = " " + words(v) + " "

        def roles(c):
            return {
                "present": " " + c + " " in z,
                "script": " " + c + " script " in z,
                "language": " " + c + " language " in z,
                "origin": " adapted from " + c + " " in z,
                "alphabet": " " + c + " alphabet " in z,
            }

        return {"genv1_candidate": roles(x), "kd_candidate": roles(y)}

    return {l: labels(v) for l, v in finals.items()}


def engineering_result(root, records):
    from decimal import Decimal

    pat = re.compile(
        r"(?ims)^\s*[*#_ \t]*(?:exact |final )?answer\s*:(.*?)(?=^\s*[*#_ \t]*confidence(?:\s*score)?\s*:|\Z)"
    )

    def numbers(v):
        answer = pat.findall(v)[-1]
        return [Decimal(x) for x in re.findall(r"[-+]?\d+(?:\.\d+)?", answer)]

    result = {l: numbers(visible(load(root, r)[2][-1])) for l, r in records.items()}
    g, k, b = [result[l] for l in ("genv1", "kd", "genbio")]
    need(
        len(g) == 3 and len(k) == 6 and len(b) == 1 and g[0] > k[0] == k[1] == b[0] > 0
    )
    return {
        "two_passed_values_same": True,
        "genv1_higher": True,
        "relative_distance_1_to_10_percent": Decimal(".01")
        < g[0] / b[0] - 1
        < Decimal(".10"),
    }


def one(root, r):
    _events, ms, a = load(root, r)
    steps = paired(ms)
    check = reader_check(root, r, a, steps)
    u = r["unit"]
    if u == "deepswe":
        facts = swe(steps, r["case"][:8])
    elif u == "automation":
        facts = api(steps)
    elif u == "office":
        facts = office(steps)
    elif u in ("arxivmath", "apex"):
        facts = math(thoughts(a[-1]), visible(a[-1]))
    else:
        facts = closed_facts(thoughts(a[-1]), visible(a[-1]))
        if r["case"][:8] in ("4c627ae2", "5500e232"):
            facts["gaps"] = gaps(visible(a[-1]))
        if r["case"][:8] == "0666f2d5":
            fields = (
                "pressure",
                "temperature",
                "reference",
                "conversion",
                "inlet",
                "fraction",
                "ideal gas",
                "ratio",
                "molar",
            )
            facts["variables"] = {
                k: {
                    j: len(re.findall(r"\b" + j + r"\b", text, re.IGNORECASE))
                    for j in fields
                }
                for k, text in (
                    ("thought", thoughts(a[-1])),
                    (
                        "last_5_percent",
                        thoughts(a[-1])[int(0.95 * len(thoughts(a[-1]))) :],
                    ),
                    ("final", visible(a[-1])),
                )
            }
    if u in ("apex", "arxivmath", "hle_diamond") and r["term"] == "length":
        reply = visible(a[-1])
        if reply.strip():
            wire = next(
                v["data"]
                for v in reversed(_events)
                if v.get("customType") == "abra.response"
            )
            need(wire.get("finish_reason") == r["finish"] and len(a) == 1)
            facts["length_channels"] = {
                "channel_match": (wire.get("reasoning") or {}).get("reasoning_content")
                == digest(thoughts(a[-1]).encode()),
                "wire_out": wire.get("completion_tokens"),
                "visible_wait": surface(reply)["wait"],
                "visible_box": len(boxed(reply)),
                "thought_box": len(boxed(thoughts(a[-1]))),
            }
    return {"reader": check, "facts": facts, "archive": r["archive"]}


def unboxed_cases(root, records, tag):
    """Cross-check three budget failures without seeing the task text or a target answer."""
    from math import comb

    texts = {}
    answers = {}
    for lane, record in records.items():
        reply = load(root, record)[2][-1]
        texts[lane] = thoughts(reply)
        answers[lane] = visible(reply)
    require_failure = records["genv1"]["label"] == "length" and not boxed(
        texts["genv1"]
    )
    need(require_failure and all(records[l]["score"] == 1 for l in ("kd", "genbio")))
    results = {}
    for lane in ("kd", "genbio"):
        box = boxed(answers[lane])[-1][1]
        results[lane] = box[box.index("{") + 1 : -1].strip()

    if tag == "6b86b273":
        need(
            results["kd"] == results["genbio"] and re.fullmatch(r"\d{4}", results["kd"])
        )
        p = re.compile(r"(?<!\d)" + results["kd"] + r"(?!\d)")
        out = {}
        for l, text in texts.items():
            z = list(p.finditer(text))
            around = [
                text[max(0, m.start() - 120) : m.start()]
                + text[m.end() : m.end() + 120]
                for m in z
            ]
            out[l] = {
                "n": len(z),
                "near_answer": sum(
                    bool(re.search(r"(?i)\b(?:answer|final)\b", s)) for s in around
                ),
                "first_at": round(z[0].start() / len(text), 6) if z else None,
                "numbers_near_first": len(re.findall(r"\b\d+\b", around[0]))
                if z
                else None,
            }
        return {"same_accepted_integer": True, "appearances": out}

    if tag == "23b592a9":
        name = results["genbio"]
        need(
            len(name) == 1
            and name.isalpha()
            and results["kd"].split("=")[-1].strip() == name
        )
        pattern = re.compile(
            r"\\binom\s*(?:\{\s*(\d{1,3})\s*\}|(\d))\s*(?:\{\s*(\d{1,3})\s*\}|(\d))\s*=\s*(\d{1,30})(?=\s*(?:\$|\\\)|\\\]))"
        )

        def algebra(t):
            isolated = []
            for m in pattern.finditer(t):
                if re.search(
                    r"(\$|\\\(|\\\[)\s*$", t[max(0, m.start() - 40) : m.start()]
                ):
                    n, k = int(m[1] or m[2]), int(m[3] or m[4])
                    isolated.append((n, k, int(m[5])))
            calls = Counter((n, k) for n, k, _ in isolated)
            return {
                "binomial_marks": t.count(r"\binom"),
                "simple_equations": len(isolated),
                "unique": len(calls),
                "most_repeated": max(calls.values(), default=0),
                "arithmetically_correct": sum(
                    comb(n, k) == val for n, k, val in isolated
                ),
                "bare_rhs": len(
                    re.findall(
                        r"=\s*" + re.escape(name) + r"(?=\s*(?:\$|, |[.;]\s|;|\\\)))", t
                    )
                ),
                "last_quarter_binomial": t[-len(t) // 4 :].count(r"\binom"),
            }

        return {
            "same_single_letter_on_right": True,
            "algebra": {l: algebra(t) for l, t in texts.items()},
        }

    need(tag == "5fb05140")

    def features(t):
        return {
            "matrix": len(re.findall(r"(?i)\b(?:matrix|matrices)\b", t)),
            "conditional": len(re.findall(r"(?i)\b(?:conditional|conditioning)\b", t)),
            "gaussian": len(re.findall(r"(?i)\bgaussian\b", t)),
            "density": len(re.findall(r"(?i)\bdensity\b", t)),
            "determinant": len(re.findall(r"(?i)\bdeterminant\b|\\det\b", t)),
            "beta_gamma_factorial": len(
                re.findall(r"(?i)\b(?:gamma|beta|factorial)\b", t)
            ),
            "frac": t.count(r"\frac"),
        }

    return {
        l: {
            "all": features(t),
            "last_quarter": features(t[-len(t) // 4 :]),
            "answer": features(answers[l]),
        }
        for l, t in texts.items()
    }


def run(payload):
    root, group = json.loads(payload)
    out = {k: {l: one(root, r) for l, r in pair.items()} for k, pair in group.items()}
    for k, pair in group.items():
        tag = pair["genv1"]["case"][:8]
        if pair["genv1"]["unit"] in ("apex", "arxivmath") and tag in (
            "6b86b273",
            "23b592a9",
            "5fb05140",
        ):
            out[k]["genv1"]["facts"]["no_box"] = unboxed_cases(root, pair, tag)
        if pair["genv1"]["unit"] == "aa_lcr":
            out[k]["genv1"]["facts"]["arithmetic"] = evidence_numbers(root, pair)
        if pair["genv1"]["unit"] == "apex" and pair["genv1"]["case"][:8] == "4b227777":
            out[k]["genv1"]["facts"]["arithmetic"] = apex_counting(root, pair)
        if pair["genv1"]["case"][:8] == "e5cac988":
            out[k]["genv1"]["facts"]["roles"] = language_roles(root, pair)
        if pair["genv1"]["case"][:8] == "0666f2d5":
            out[k]["genv1"]["facts"]["arithmetic"] = engineering_result(root, pair)
    return out


def driver(units):
    from evidence import CACHE, HOST_ROOT, by_lane, now, read, save
    from remote import process

    d = by_lane(["genv1", "kd", "genbio"])
    g = d["genv1"]
    dest = CACHE / "probes/trail.json"
    prev = read(dest) if dest.exists() else {}
    for u in units:
        keys = [k for k, r in g.items() if r["unit"] == u]
        if not keys:
            continue
        chosen = []
        for p in EXAMPLES.get(u, "").split():
            (k,) = [k for k in keys if g[k]["case"].startswith(p)]
            chosen.append(k)
        if not chosen:
            chosen = [
                next((k for k in keys if d["kd"][k]["score"] > g[k]["score"]), keys[0])
            ]
        group = {
            k: {
                l: x[k]
                for l, x in d.items()
                if l != "genbio"
                or g[k]["case"][:8] in ("23b592a9", "5fb05140", "c8225a49")
                or u in ("aa_lcr", "mmmu_pro", "aa", "apex", "hle_diamond")
            }
            for k in chosen
        }
        res = process("trail", json.dumps([HOST_ROOT, group]).encode(), tokenize=False)
        need(set(res) == set(group))
        print(
            now(),
            u,
            len(res),
            sum(
                not p["reader"]["output_matches"]
                for t in res.values()
                for p in t.values()
            ),
            flush=True,
        )
        prev.update(res)
        save(dest, prev)


if __name__ == "__main__":
    import os
    import sys

    from evidence import ORDER

    os.umask(0o077)
    driver(sys.argv[1:] or ORDER)
