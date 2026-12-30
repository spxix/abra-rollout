"""Post-collection evidence only. Run the text analysis beside the verified journals."""

from collections import Counter
import inspect
from pathlib import Path
import json
import shlex
from itertools import batched
from backends import analysis_host
from backends.abra import require
from core import decisions, ledger, prepare
from core.files import encoded, freeze, read, sha
from sources import HERE
from training import bundle


def evidence(rows, item):
    """Only return flags and call positions. No text or tool arguments leave the host."""
    import json
    import re
    from itertools import combinations

    def visible(msg):
        parts = msg.get("content") or []
        if isinstance(parts, str):
            return parts
        return " ".join(p.get("text", "") or p.get("thinking", "") for p in parts)

    def terms(text):
        return set(re.findall(r"\b(?:[A-Z][\w-]{4,}|[A-Z]{2,}[0-9]+)\b", text))

    def numbers(text):
        values = re.findall(
            r"(?<![\w.])\d+(?:\.\d+)?(?!\w)", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
        )
        return {
            x
            for x in values
            if (len(x) >= 3 or "." in x) and not re.fullmatch(r"(?:19|20)\d\d", x)
        }

    def leaves(x):
        if isinstance(x, dict):
            return set().union(*(leaves(v) for v in x.values()))
        if isinstance(x, list):
            return set().union(*(leaves(v) for v in x))
        if not isinstance(x, (str, int, float)) or isinstance(x, bool):
            return set()
        value = str(x).strip()
        return {value} if len(value) >= 4 else set()

    replies = {}
    turns = []
    prior = set()
    for row in rows:
        m = row.get("message") or {}
        if row.get("customType") == "abra.context" and not turns:
            prior |= terms(json.dumps(row["data"]["messages"], ensure_ascii=False))
        if m.get("role") == "toolResult":
            if not m.get("isError"):
                replies[m["toolCallId"]] = visible(m)
        if m.get("role") == "assistant":
            turns.append(m)
    pages, clues, values = set(), {}, {}
    multi = linked = chain = numeric = False
    pos = -1
    pairs = []
    for i, m in enumerate(turns):
        used = numbers(visible(m))
        cited = [p for p, ns in values.items() if ns & used]
        numeric |= any(
            (values[p] - values[q]) & used and (values[q] - values[p]) & used
            for p, q in combinations(cited, 2)
        )
        actions = []
        for c in m.get("content") or []:
            if not isinstance(c, dict) or c.get("type") != "toolCall":
                continue
            pos += 1
            text = replies.get(c["id"], "").strip()
            if not text:
                continue
            args, name = c["arguments"], c["name"]
            if item == "envfactory_rl":
                try:
                    result = json.loads(text)
                except ValueError:
                    continue
                if isinstance(result, dict) and (
                    result.get("error") or result.get("success") is False
                ):
                    continue
                key = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
                actions.append((key, leaves(result), pos))
                continue
            if name in ("search", "browser_search"):
                query = terms(args.get("query", ""))
                for p, info in clues.items():
                    if info[0] < i and (info[1] & query) - prior:
                        info[2] = i
                prior |= query
            elif name in ("webterminal", "browser_open"):
                first = (
                    args.get("command", "")
                    if name == "webterminal"
                    else text.splitlines()[0]
                )
                urls = re.findall(r"https?://[^\s\"'<>|)]+", first)
                if len(urls) != 1 or "Invalid terminal pipeline" in text:
                    continue
                url = urls[0].split("#")[0]
                if any(
                    p != url and info[2] is not None and info[2] < i
                    for p, info in clues.items()
                ):
                    chain = True
                pages.add(url)
                info = clues.setdefault(url, [i, set(), None])
                info[1].update(terms(text))
                values.setdefault(url, set()).update(numbers(text))
        if len(actions) > 1:
            later = "\n".join(visible(a) for a in turns[i + 1 :])
            for (x, xvalues, a), (y, yvalues, b) in combinations(actions, 2):
                if x == y:
                    continue
                multi = True
                if any(
                    v in later and v not in x + y for v in xvalues - yvalues
                ) and any(v in later and v not in x + y for v in yvalues - xvalues):
                    linked = True
                    pairs.append([a, b])
    return dict(
        pairs=pairs,
        pages_2=len(pages) >= 2,
        page_query_page=chain,
        cross_numbers=numeric,
        same_turn=multi,
        returned_values_used=linked,
    )


def commute(config, events, pairs, run):
    """Exchange two distinct calls in the same assistant turn, never model outputs."""
    good = [e for e in events if not e["error"]]
    state, original = run(config, good)
    for left, right in pairs:
        a, b = events[left], events[right]
        require(a["turn"] == b["turn"] and not a["error"] and not b["error"])
        if a["name"] == b["name"] and a["args"] == b["args"]:
            continue
        first = sum(not e["error"] for e in events[:left])
        last = sum(not e["error"] for e in events[:right])
        if not original[first]["ok"] or not original[last]["ok"]:
            continue
        ordered = good.copy()
        ordered[first], ordered[last] = ordered[last], ordered[first]
        try:
            after, replayed = run(config, ordered)
        except ValueError as err:
            if str(err) == "replay drift":
                continue
            raise
        replayed[first], replayed[last] = replayed[last], replayed[first]
        if state == after and original == replayed:
            return True
    return False


def independent(batch, s, pairs):
    import os, subprocess
    from core import archive
    from benchmarks import envfactory_rl as env

    if not pairs:
        return False
    proof = read(batch / s.path / "answer.json")["artifacts"]
    path = (
        archive.packet(batch, s, "answer") / proof["identity"]["run"] / "archive.json"
    )
    require(sha(path.read_bytes()) == proof["archive_sha256"])
    a = read(path)
    require(len(a["calls"]) == len(a["tool_audit"]))
    ref = read(archive.material(batch, s) / "reference.json")
    code = (
        inspect.getsource(commute)
        + """
import json,sys
from replay import run
def require(x):
    if not x:raise ValueError()
print(int(commute(*json.load(sys.stdin),run)))
"""
    )
    p = subprocess.run(
        [env.LOCAL / "dr-env/bin/python", "-B", "-c", code],
        cwd=Path(env.__file__).parent,
        env=dict(os.environ, PYTHONHASHSEED="0", PYTHONPATH=""),
        input=encoded([ref["scenario"], a["tool_audit"], pairs]),
        timeout=90,
        capture_output=True,
    )
    require(p.returncode == 0 and p.stdout.strip() in (b"0", b"1"))
    return p.stdout.strip() == b"1"


def version_id():
    return sha(
        (
            inspect.getsource(evidence)
            + inspect.getsource(commute)
            + inspect.getsource(independent)
        ).encode()
    )


def scan(group):
    code = (
        inspect.getsource(evidence)
        + """
import base64,io,json,sys,tempfile,zipfile
with tempfile.TemporaryDirectory() as folder:
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sys.stdin.buffer.readline()))) as z:
        z.extractall(folder)
    sys.path.insert(0,folder)
    import reader
    print(json.dumps([evidence(reader.source_rows(src)[0], item) for src,item in json.load(sys.stdin)]))
"""
    )
    return json.loads(
        analysis_host.ssh(
            "umask 077; python3 -B -c " + shlex.quote(code),
            bundle(screen=True).encode() + b"\n" + encoded(group),
            timeout=180,
        )
    )


def audit(name):
    root = HERE / name
    batch = root / (name + "-carbon")
    require(name in ("t39-01-dr", "t39-06-envfactory", "t39-07-researcher"))
    rows = ledger.manifest(batch, prepare.BASE, historical=True, archived=True)
    final = decisions.effective(batch, rows)
    require(final and (batch / "evaluation.json").exists())
    analysis_host.configure(read(batch / "config.json"))
    version = version_id()
    samples = {v["sample_sha256"]: s for s, v in final.items()}
    work = []
    for s, row in final.items():
        path = batch / s.path / "answer.json"
        if not path.exists():
            continue
        proof = read(path)["artifacts"]
        src = proof.get("source")
        if src and src["verified"] and proof["stop"] != "error":
            work.append((row["sample_sha256"], src, row["item"]))
    from sources import OUT

    entries = {}
    for group in batched(work, 16):
        inputs = [(s, item) for _, s, item in group]
        cache = OUT / "behavior" / (sha(encoded([version, inputs])) + ".json")
        if not cache.exists():
            freeze(cache, scan(inputs))
        for (key, _, item), data in zip(group, read(cache), strict=True):
            pairs = data.pop("pairs")
            if item == "envfactory_rl":
                data["commuting_results_used"] = independent(batch, samples[key], pairs)
            require(all(type(v) is bool for v in data.values()))
            entries[key] = data
    require(len(entries) == len(work))
    path = OUT / "behavior" / version / (name + ".json")
    freeze(
        path,
        dict(source=version, seal=read(batch / "decisions.sha256"), entries=entries),
    )
    print(
        name,
        len(entries),
        Counter(k for d in entries.values() for k, v in d.items() if v),
    )


if __name__ == "__main__":
    import sys

    audit(sys.argv[1])
