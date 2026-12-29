"""Reconstruct only independently searchable records. Never evaluate the source tool code."""

from pool import *
import ast, unicodedata
from benchmarks.v4_agent.lookup import norm, select, render
from isolate import unsafe
from collections import defaultdict

READ = re.compile(
    r"^(get|find|read|fetch|retrieve|lookup|look_up|query|check|view|show|list|search)[a-zA-Z0-9_]*$",
    re.I,
)
RISK = re.compile(
    r"password|token|login|credentials?|bank|medical|health|treatment|patient|credit.?card|phone|e.?mail|address|prompt injection|navigate|security|exploit|virus|crime|malware|vulnerab|(?:https?|ftp)://|@|schema.?example|assistant\s*:|<\|",
    re.I,
)


def fields(o, p=()):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from fields(v, (*p, k))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from fields(v, (*p, i))
    elif norm(o):
        yield p, norm(o)


def make(question, definitions, calls, results, final):
    if not 2 <= len(calls) == len(results) <= 6:
        return "length"
    if not all(READ.fullmatch(c["name"]) for c in calls):
        return "read_only"
    if not all(
        isinstance(o, dict)
        and o
        and not o.get("error")
        and o.get("success") is not False
        for o in results
    ):
        return "structured"
    if not 20 <= len(question) <= 1500 or not final or len(final) > 6000:
        return "scope"
    user = norm(question)
    grouped = defaultdict(list)
    for c, res in zip(calls, results, strict=True):
        args = c["arguments"]
        if not isinstance(args, dict) or not args or len(args) > 4:
            return "arguments"
        if not all(
            norm(v)
            and len(norm(v)) >= 2
            and re.search(r"(?<!\w)" + re.escape(norm(v)) + r"(?!\w)", user)
            for v in args.values()
        ):
            return "not_explicit"
        grouped[c["name"]].append((args, res))
    tables = {}
    tools = []
    seen = set()
    for name, rows in sorted(grouped.items()):
        keysets = [set(args) for args, _ in rows]
        if not all(k == keysets[0] for k in keysets):
            return "keyset"
        defs = [d for d in definitions if d.get("name") == name]
        if len(defs) != 1:
            return "definition"
        d = defs[0]
        params = d.get("parameters", {})
        if not isinstance(params, dict) or not d.get("description"):
            return "definition"
        props = params.get("properties") or {}
        if not set(params.get("required") or []) <= keysets[0] <= set(props):
            return "required"
        keys = {}
        for k in sorted(keysets[0]):
            if not isinstance(props[k], dict) or props[k].get("type") not in (
                "string",
                "integer",
                "number",
            ):
                return "schema"
            paths = [
                {p for p, v in fields(obj) if norm(args[k]) == v} for args, obj in rows
            ]
            common = set.intersection(*paths)
            if not common:
                return "not_indexed"
            keys[k] = min(common, key=lambda p: (len(p), str(p)))
        for args, obj in rows:
            if not any(
                v not in {norm(x) for x in args.values()} and len(v) >= 2
                for path, v in fields(obj)
            ):
                return "empty_result"
        tables[name] = dict(
            fields=keys,
            rows=sorted([r for _, r in rows], key=lambda v: digest(render(v))),
        )
        tools.append(
            dict(
                type="function",
                name=name,
                description=d["description"],
                parameters=dict(
                    type="object",
                    properties={k: props[k] for k in keys},
                    required=list(keys),
                    additionalProperties=False,
                ),
            )
        )
    public = render([tables, tools])
    if (
        len(public) > 26000
        or RISK.search(public + question + final)
        or unsafe(public + question + final)
    ):
        return "scope"
    targets = []
    for c, obj in zip(calls, results, strict=True):
        name = c["name"]
        args = c["arguments"]
        record = select(tables, name, args)
        if record != obj or len(render(record)) > 6000:
            return "lookup"
        h = digest(render(record))
        if h in seen:
            return "duplicates"
        seen.add(h)
        if any(
            select(tables, name, dict(args, **{k: "__missing__"})) == obj for k in args
        ):
            return "constant"
        targets.append(
            dict(name=name, args={k: norm(v) for k, v in args.items()}, result=h)
        )
    return dict(
        id="v4-" + key(question),
        prompt=question,
        tools=tools,
        pages=tables,
        reference=dict(
            question=question, targets=targets, records=results, source_answer=final
        ),
    )


def parse(row, src):
    if src == "agent":
        ms = row["messages"]
        if any(m["role"] not in ("user", "assistant", "system", "tool") for m in ms):
            return "roles"
        if (
            len([1 for m in ms if m["role"] == "user"]) != 1
            or ms[-1]["role"] != "assistant"
        ):
            return "dialogue"
        question = next(m["content"] for m in ms if m["role"] == "user")
        defs = [t["function"] for t in row["tools"]]
        calls = [
            c["function"]
            for m in ms
            if m["role"] == "assistant"
            for c in m.get("tool_calls") or []
        ]
        results = [m["content"] for m in ms if m["role"] == "tool"]
        return make(question, defs, calls, results, ms[-1]["content"])
    ms = row["conversations"]
    if (
        sum(m["from"] == "user" for m in ms) != 1
        or ms[0]["from"] != "user"
        or ms[-1]["from"] != "assistant"
    ):
        return "dialogue"
    if sum(m["from"] == "tool" for m in ms) < 2:
        return "no_two_results"
    sys = row["system"]
    m = re.search(r'\[\s*\{\s*"name"', sys)
    if not m:
        return "definition"
    defs = json.JSONDecoder().raw_decode(sys[m.start() :])[0]
    calls = []
    results = []
    for prev, cur in zip(ms, ms[1:]):
        if cur["from"] != "tool":
            continue
        if prev["from"] != "assistant":
            return "sequence"
        expr = ast.parse(prev["value"].strip(), mode="eval").body
        replies = json.loads(cur["value"])
        if not isinstance(expr, ast.List) or len(expr.elts) != len(replies):
            return "sequence"
        for call, reply in zip(expr.elts, replies, strict=True):
            if (
                not isinstance(call, ast.Call)
                or not isinstance(call.func, (ast.Name, ast.Attribute))
                or call.args
            ):
                return "sequence"
            name = ast.unparse(call.func)
            if (
                not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", name)
                or name != reply["name"]
            ):
                return "sequence"
            calls.append(
                dict(
                    name=name.split(".")[-1],
                    arguments={x.arg: ast.literal_eval(x.value) for x in call.keywords},
                )
            )
            results.append(reply["results"])
    defs = [dict(t, name=t["name"].split(".")[-1]) for t in defs]
    return make(ms[0]["value"], defs, calls, results, ms[-1]["value"])


def collect(src):
    root = RAW / src
    t = read(root / "tree.json")
    path = root / ("data/tool_calling.jsonl" if src == "agent" else "data.json")
    h = sha(path)
    check(any(r.get("lfs", {}).get("sha256") == h for r in t["files"]))
    stats = Counter()
    idx = []
    with (OUT / (src + ".candidates")).open("wb") as dst, path.open("rb") as f:
        stream = map(json.loads, f) if src == "agent" else read(path)
        for i, row in enumerate(stream):
            stats["rows"] += 1
            try:
                item = parse(row, src)
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                IndexError,
                SyntaxError,
                RecursionError,
            ):
                item = "unsupported"
            if isinstance(item, str):
                stats[item] += 1
                continue
            item["source_row"] = i
            raw = line(item)
            idx.append([item["id"], dst.tell(), len(raw)])
            dst.write(raw)
    stats["recoverable"] = len(idx)
    save(
        OUT / (src + "-inventory.json"),
        dict(
            source=dict(
                revision=t["revision"], repo=t["repo"], license=t["license"], sha256=h
            ),
            counters=stats,
            index=sorted(idx),
        ),
    )
    print(src, stats, flush=True)


def draw():
    from benchmarks.v4_agent import observations, verdict_with_reference

    gate = Gate()
    selected = []
    for src in ["toolace", "agent"]:
        inv = read(OUT / (src + "-inventory.json"))
        stats = Counter(inv["counters"])
        if not inv["index"]:
            save(
                HERE / (src + ".json"),
                dict(source=inv["source"], counters=dict(stats), selection=0),
            )
            continue
        with (OUT / (src + ".candidates")).open("rb") as f:
            for k, offset, n in inv["index"]:
                f.seek(offset)
                row = json.loads(f.read(n))
                check(row["id"] == k)
                ref = row["reference"]
                if any(len(t["name"]) > 64 for t in row["tools"]):
                    stats["name"] += 1
                    continue
                if any(
                    q.get("enum")
                    and not all(
                        any(norm(v) == a["args"][field] for v in q["enum"])
                        for a in ref["targets"]
                        if a["name"] == t["name"]
                    )
                    for t in row["tools"]
                    for field, q in t["parameters"]["properties"].items()
                ):
                    stats["enum"] += 1
                    continue
                families = gate.check(
                    row["prompt"],
                    [render(row["tools"]), render(row["pages"]), ref["source_answer"]],
                )
                if isinstance(families, str):
                    stats[families] += 1
                    continue
                row["families"] = families
                events = [dict(turn=0, error=False, **a) for a in ref["targets"]]
                for ev, score, parallel in (
                    (events, 1, 1),
                    ([dict(e, turn=i) for i, e in enumerate(reversed(events))], 1, 0),
                    ([events[0]] * 2, 0, 0),
                    ([dict(events[0], result="wrong")], 0, 0),
                ):
                    evidence = observations(ref, dict(tool_audit=ev))
                    result = verdict_with_reference(evidence, '{"correct":true}')
                    check(result["score"] == score and result["same_turn"] == parallel)
                    check(
                        not verdict_with_reference(evidence, '{"correct":false}')[
                            "score"
                        ]
                    )
                selected.append(row)
                gate.seen.update(families)
                stats[
                    "same_function" if len(row["tools"]) == 1 else "different_functions"
                ] += 1
                if len(selected) == 500:
                    break
        print(stats, len(selected))
        seal(
            src,
            selected,
            stats,
            inv["source"],
            dict(image=read(BASE / "benchmarks/finqa/source.json")["image"]),
        )


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        if arg == "draw":
            draw()
        else:
            collect(arg)
