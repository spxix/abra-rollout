"""Read the release in small batches. All strings are reduced in memory."""

import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

import pyarrow.parquet as pq
from audit import CACHE, ex
from behavior import callspec
from evidence import sha
from jsonschema import Draft202012Validator
from training.post_scan import credential, text
from training.reader import fingerprint


def records():
    _, parts = ex.inputs()
    proof = json.loads(
        ex.checked(
            ex.HERE / "checks/2026-12-16-v1.json",
            "3f0b01713b5dc38e3a4f6bcfe7967822b39dc047f765dee163b448e60a581c1b",
        )
    )
    ex.protected(ex.FINAL, 0o700)
    assert proof["manifest_sha256"] == ex.PIN
    idx = ex.FINAL / ex.INDEX
    ex.protected(idx, 0o600)
    assert idx.read_bytes() == ex.agenticfs_index(parts)
    assert sorted(p.name for p in ex.FINAL.iterdir()) == sorted(
        ["README.md", ex.INDEX, *parts]
    )
    for bno, info in enumerate(proof["files"], 1):
        path = ex.FINAL / info["name"]
        ex.protected(path, 0o600)
        assert sha(path.read_bytes()) == info["sha256"]
        with pq.ParquetFile(path, page_checksum_verification=True) as pf:
            assert pf.schema_arrow == ex.SCHEMA
            source = (
                row
                for batch in pf.iter_batches(batch_size=8, use_threads=False)
                for row in batch.to_pylist()
            )
            for i, (row, r) in enumerate(zip(source, parts[path.name], strict=True)):
                ms, tools = json.loads(row["messages"]), json.loads(row["tools"])
                assert fingerprint([ms, tools]) == row["id"] == r["projection_sha256"]
                assert row["dataset"] == ex.NAMES[r["item"]]
                yield bno, i, r, ms, tools


def normalize(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def grams(s):
    a = re.findall(r"\w+|[^\w\s]", s)
    return {hash(tuple(a[i : i + 5])) for i in range(len(a) - 4)}


def near(rows, threshold=0.8):
    # Jaccard >= t implies at least ceil(t * |A|) matches within A.
    # Sorting both sets by frequency lets the prefixes share their first match.
    df = Counter(g for r in rows for g in r)
    inv = defaultdict(list)
    edges = []
    for i, s in enumerate(rows):
        if len(s) < 20:
            continue
        size = len(s) - math.ceil(len(s) * threshold) + 1
        cand = set()
        for g in sorted(s, key=lambda x: (df[x], x))[:size]:
            cand.update(inv[g])
            inv[g].append(i)
        for j in sorted(cand):
            y = rows[j]
            if min(len(s), len(y)) < threshold * max(len(s), len(y)):
                continue
            ratio = len(s & y) / len(s | y)
            if ratio >= threshold:
                edges.append([i, j, round(ratio, 5)])
    return edges


@lru_cache(None)
def validator(encoded):
    schema = json.loads(encoded)
    assert "$ref" not in encoded
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def checks(ms, tools):
    schema = {a["function"]["name"]: a["function"]["parameters"] for a in tools}
    prev = {}
    cids = set()
    turns = []
    calls = []
    pending = {}
    for m in ms:
        if m["role"] == "tool":
            pos, sig = pending.pop(m["tool_call_id"])
            assert pos == len([q for q in calls if q.get("done")])
            body = text(m["content"])
            reply = fingerprint(m["content"])
            c = calls[pos]
            c["done"] = True
            if not body.strip() and isinstance(m["content"], str):
                c["blank"] = 1
            if re.search(
                r"\[(?:Continue reading at offset \d+|Full output: /tmp/pi-bash-.*)\]\s*(?:Command exited with code \d+)?\s*$",
                body,
            ):
                c["clipped"] = 1
            if re.search(
                r"(?i)invalid arguments|validation failed for tool|required property|invalid tool arguments",
                body,
            ):
                c["validation"] = 1
            if sig in prev:
                j, resp = prev[sig]
                c["dup"] = 1
                if resp == reply:
                    c["equal"] = 1
                if calls[j]["at"] == c["at"]:
                    c["same_turn"] = 1
                if calls[j]["at"] + 1 == c["at"]:
                    c["adjacent"] = 1
            prev[sig] = (pos, reply)
        elif m["role"] == "assistant":
            assert not pending
            t = m["reasoning_content"]
            reply = m["content"]
            flags = Counter()
            if not t.strip():
                flags["no_think"] = 1
            if re.search(
                r"(?i)\b(?:grader|autograder|hidden tests?|test harness|evaluation script|test checker|answer key|ground[_ -]?truth|gold(?:en)? answer|reference (?:answer|solution)|benchmark|LLM judge|reward model)\b",
                t,
            ):
                flags["meta"] = 1
            if re.search(
                r"(?i)\b(?:grader|evaluator|judge|scorer|autograder|checker|hidden test[s]?|benchmark)\b.{0,48}\b(?:likely|probably|expects?|wants?|may|might|will|assumes?|uses?|looks? for)\b",
                t,
            ):
                flags["expect"] = 1
            if re.search(
                r"(?i)\b(?:I am|I'm|I’m|as|being) (?:a |an )?(?:Google )?Gemini\b",
                t + "\n" + reply,
            ):
                flags["identity"] = 1
            if credential(t) or credential(reply):
                flags["secret_signal"] = 1
            if re.search(r"\b(?:wait|hold on)\b", t, re.IGNORECASE):
                flags["pause"] = 1
            turns.append(flags)
            edges = set()
            for call in m.get("tool_calls", []):
                f = call["function"]
                name = f["name"]
                args = f["arguments"]
                params = schema[name]
                c = {
                    "at": len(turns),
                    "kind": name
                    if name
                    in ("read", "edit", "bash", "write", "search", "webterminal")
                    else "other",
                }
                invalid = {
                    err.validator
                    for err in validator(json.dumps(params)).iter_errors(args)
                }
                if invalid:
                    c["invalid"] = 1
                    for k in invalid:
                        c["schema_" + k] = 1
                if args.keys() - params["properties"].keys():
                    c["extra"] = 1
                if call["id"] in cids:
                    c["id_reuse"] = 1
                cids.add(call["id"])
                if name in ("edit", "write", "read"):
                    p = args.get("path")
                    if p in edges:
                        c["after_same_write"] = 1
                    if name != "read":
                        edges.add(p)
                if "test" in callspec(name, args):
                    c["test"] = 1
                sig = sha(json.dumps(f, sort_keys=True).encode())
                pending[call["id"]] = (len(calls), sig)
                calls.append(c)
    assert not pending
    for c in calls:
        del c["done"]
    return turns, calls


def scan():
    rows = []
    sets = []
    for batch, i, r, ms, tools in records():
        user = [m for m in ms if m["role"] == "user"]
        assert len(user) == 1
        prompt = normalize(text(user[0]["content"]))
        vis = any(b["type"] == "image_url" for b in user[0]["content"])
        sets.append(grams(prompt) if not vis else set())
        flags, calls = checks(ms, tools)
        fin = normalize(ms[-1]["content"])
        rows.append(
            {
                "id": r["projection_sha256"],
                "domain": r["item"],
                "batch": batch,
                "i": i,
                "flags": flags,
                "calls": calls,
                "user": fingerprint(user),
                "norm": sha(prompt.encode()) if not vis else None,
                "system": fingerprint([m for m in ms if m["role"] == "system"]),
                "end": sha(fin.encode()) if len(fin) >= 100 else None,
                "vision": vis,
                "k3": r["k3"]["supervision_tokens"],
                "length": len(prompt),
            }
        )
    edges = near(sets)
    print(
        "checked",
        len(rows),
        "candidates",
        len(edges),
        "eligible",
        sum(len(s) >= 20 for s in sets),
    )
    (CACHE / "corpus.json").write_text(
        json.dumps(
            {"rows": rows, "edges": edges, "eligible": sum(len(s) >= 20 for s in sets)},
            separators=(",", ":"),
        )
    )


def channels():
    """Separate literal text from DSML calls instead of pooling visible leads with code."""
    import behavior
    import tokenizers
    from evidence import DS, read
    from language import DECIDE, PREDICT
    from remote import PINS
    from training.post_scan import ROUTE

    assert sha((DS / "tokenizer.json").read_bytes()) == PINS["tokenizer.json"]
    tok = tokenizers.Tokenizer.from_file(str(DS / "tokenizer.json"))
    original = {q["id"]: q for p in CACHE.glob("[0-9][0-9].json") for q in read(p)}
    assert len(original) == 7146
    scan = []
    for _, _, r, ms, _ in records():
        key = r["projection_sha256"]
        turns = original[key]["turns"]
        a = [m for m in ms if m["role"] == "assistant"]
        errors = {
            m["tool_call_id"]: bool(
                re.search(
                    r"(?m)^Traceback \(most recent call last\):", text(m["content"])
                )
            )
            for m in ms
            if m["role"] == "tool"
        }
        user = next(text(m["content"]).lower() for m in ms if m["role"] == "user")
        for j, (m, t) in enumerate(zip(a, turns, strict=True), 1):
            lo, mid, hi = t[:3]
            if hi > 400000:
                continue
            body = m["content"]
            last = j == len(a)
            n = (
                hi - mid - 2
                if last
                else len(tok.encode(body, add_special_tokens=False).ids)
            )
            calls = m.get("tool_calls", [])
            if not last and not body and r["item"] != "science_python":
                continue
            assert n <= hi - mid - 2 and (not last or not calls)
            scan.append(
                {
                    "id": key,
                    "domain": r["item"],
                    "turn": j,
                    "thought": mid - lo,
                    "visible": n,
                    "body": hi - mid - 2,
                    "last": last,
                    "lead": bool(calls and body),
                    "wait": len(behavior.PATTERNS["wait"].findall(body)),
                    "route": sum(
                        h[0].lower() not in user for h in ROUTE.finditer(body)
                    ),
                    "predict": len(PREDICT.findall(body)),
                    "decide": len(DECIDE.findall(body)),
                    "traceback": any(errors[c["id"]] for c in calls),
                }
            )
    (CACHE / "channels.json").write_text(json.dumps(scan, separators=(",", ":")))


if __name__ == "__main__":
    scan()
    channels()
