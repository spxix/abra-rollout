"""Compare only facts available before each cut. Never export raw history."""

import json, re, sys, gzip
from collections import Counter
from pathlib import PurePosixPath

CUE = re.compile(r"(?i)\b(?:commit(?:ted|ting|s)?|git add)\b")
REQUIRE = re.compile(r"(?i)\bcommit\s+when\s+done\b")
GIT = re.compile(r"(?i)\bgit\s+(?:(?:-[A-Za-z]\s+\S+|--\S+)\s+)*commit\b")
DONE = re.compile(
    r"(?i)\b(?:changes? (?:have been |were |are )?committed|already committed|committed (?:the|all|changes)|commit(?:ted)? (?:as |hash[: ]+)?[0-9a-f]{7,40}\b|git commit (?:done|completed|succeeded))"
)
TEST = re.compile(
    r"(?i)\b(?:pytest|unittest|jest|vitest|rspec|mocha|go test|cargo test|npm test|mvn test|gradlew? test|ctest|make test|rake test|test[s]?(?:/|\.py))\b"
)
COUNT = re.compile(r"(?i)\b(\d{1,6})\s+(passed|failed|skipped|errors?)\b")
ERROR = re.compile(r"\b[A-Za-z0-9_]+(?:Error|Exception)\b")
NEXT = re.compile(
    r"(?i)\b(?:next|remaining|to do|todo|need[s]? to|still (?:need|to)|in progress|pending|continue|outstanding)\b"
)
SPLIT = "\n\n---\n\n**Turn Context (split turn):**\n\n"


def body(e):
    text = e["summary"]
    suffix = "".join(
        "\n\n<" + tag + ">\n" + "\n".join(e["details"][key]) + "\n</" + tag + ">"
        for key, tag in [
            ("readFiles", "read-files"),
            ("modifiedFiles", "modified-files"),
        ]
        if e["details"][key]
    )
    assert text.endswith(suffix) and not e.get("fromHook")
    raw = text.removesuffix(suffix)
    if SPLIT in raw:
        prefix, raw = raw.split(SPLIT, 1)
        assert prefix == "No prior history."
    return raw.strip()


def counts(text):
    return {(int(n), kind.lower()) for n, kind in COUNT.findall(text)}


def facts(raw, prior, steps):
    edits = []
    tests = []
    commits = []
    failures = []
    for t, name, args, reply, err in steps:
        path = args.get("path")
        if name in ("write", "edit") and path and err is False:
            edits.append(path)
        if name != "bash":
            continue
        cmd = str(args.get("command", ""))
        if GIT.search(cmd):
            commits.append(t)
        if not TEST.search(cmd):
            continue
        # Pi truncates each tool result at 2000 UTF-16 code units.
        excerpt = reply.encode("utf-16-le")[:4000].decode("utf-16-le", "ignore")
        tests.append((counts(excerpt), counts(reply)))
        failures.append(set(ERROR.findall(excerpt)))
    unique = set(edits)
    mentioned = {p for p in unique if PurePosixPath(p).name in raw}
    last = set().union(*(x for x, y in tests[-1:]))
    visible = set().union(*(x for x, y in tests))
    all_counts = set().union(*(y for x, y in tests))
    errs = set().union(*failures)
    claims = counts(raw)
    return dict(
        edits=len(unique),
        named=len(mentioned),
        latest_named=None if not edits else edits[-1] in mentioned,
        test_calls=len(tests),
        test_signal=bool(TEST.search(raw) or re.search(r"(?i)\btests?\b", raw)),
        counts=len(visible),
        last_count=len(last),
        last_kept=len(last & claims),
        count_kept=len(visible & claims),
        count_clipped=len(all_counts - visible),
        errors=len(errs),
        error_kept=len({z for z in errs if z in raw}),
        command=len(commits),
        done_claim=bool(DONE.search(raw)),
        next_step=bool(NEXT.search(raw)),
        cue=bool(CUE.search(raw)),
        literal=bool(REQUIRE.search(raw)),
        prev_literal=bool(REQUIRE.search(prior)),
        prev_cue=bool(CUE.search(prior)),
    )


def inspect(root, row):
    events, ms, ans = load(root, row)
    steps = paired(ms)
    assert len(steps) == row["calls"]
    index = {e["id"]: i for i, e in enumerate(events) if "id" in e}
    turns = [0]
    for e in events:
        turns.append(turns[-1] + int(e.get("message", {}).get("role") == "assistant"))
    cuts = []
    prior = ""
    start = 0
    for i, e in enumerate(events):
        if e["type"] != "compaction":
            continue
        k = index[e["firstKeptEntryId"]]
        assert start < k < i
        raw = body(e)
        current = [s for s in steps if turns[start] < s[0] <= turns[k]]
        origin = [
            x["message"]
            for x in events[start:k]
            if x.get("message", {}).get("role") == "user"
        ]
        source = prior + "\n" + "\n".join(visible(m) for m in origin)
        f = facts(raw, prior, current)
        f.update(
            seq=len(cuts) + 1,
            chars=len(raw),
            hash=digest(raw.encode()),
            before=e["tokensBefore"],
            first=turns[k] + 1,
            at=turns[i],
            input_cue=bool(CUE.search(source)),
            input_literal=bool(REQUIRE.search(source)),
            output=e["usage"]["output"],
            new_user=len(origin),
            input=e["usage"]["input"]
            + e["usage"]["cacheRead"]
            + e["usage"]["cacheWrite"],
        )
        # Check numeric statements against all actual prior test observations, separately
        # from the visible tool prefixes and the immediately previous summary.
        all_text = "\n".join(x[3] for x in steps if x[0] <= turns[k])
        f["unmatched_count"] = len(counts(raw) - counts(all_text) - counts(prior))
        f["done_no_cmd"] = f["done_claim"] and not any(
            x[1] == "bash" and GIT.search(str(x[2].get("command", "")))
            for x in steps
            if x[0] <= turns[k]
        )
        cuts.append(f)
        start = k
        prior = raw
    assert len(cuts) == row["compact"]
    return cuts


def collect():
    from history import HERE, ARMS, T21, cases, remote
    from core.files import read, freeze
    from concurrent.futures import ThreadPoolExecutor

    src = (
        __import__("pathlib").Path(__file__).read_text().split("def collect():")[0]
        + """
root,rows=json.load(sys.stdin)
out=[inspect(root,r) for r in rows]
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    )

    def lane(name):
        old = read(T21 / "derived/probes" / ("compact_" + name + ".json"))
        rows = cases(name)
        for offset in range(0, 113, 12):
            path = HERE / "audit" / name / f"{offset:03}.json"
            if path.exists():
                continue
            chunk = rows[offset : offset + 12]
            actual = remote(src, chunk)
            result = []
            for r, details in zip(chunk, actual, strict=True):
                ref = old[r["key"]]
                assert ref["archive"] == r["archive"]
                for a, b in zip(details, ref["cuts"], strict=True):
                    assert (a["chars"], a["at"], a["first"], a["before"], a["cue"]) == (
                        b["body"],
                        b["at"],
                        b["first"],
                        b["before_tokens"],
                        b["body_cue"],
                    )
                    a.update(
                        {
                            k: b[k]
                            for k in (
                                "next",
                                "in_context",
                                "complete_context",
                                "already",
                                "post_commit",
                                "post_mention",
                                "first5_exact",
                                "next_reads",
                                "phase_turns",
                                "repeats",
                                "headers",
                                "http200",
                                "split",
                                "assistant",
                                "arguments",
                                "tools",
                            )
                            if k in b
                        }
                    )
                result.append(
                    dict(
                        **{
                            k: r[k]
                            for k in (
                                "case",
                                "sample",
                                "key",
                                "identity",
                                "archive",
                                "score",
                                "label",
                                "term",
                                "patch",
                            )
                        },
                        cuts=details,
                        early=ref["early"],
                        reads=ref["reads"],
                        marks=ref["marks"],
                    )
                )
            freeze(path, result)
            print(name, offset, len(result), flush=True)

    with ThreadPoolExecutor(2) as workers:
        list(workers.map(lane, ARMS))


if __name__ == "__main__":
    collect()
