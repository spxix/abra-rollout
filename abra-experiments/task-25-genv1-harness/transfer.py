"""Measure what a model wrote, what Pi added, and how unrefreshed edits survive updates."""

import json, re, gzip
from pathlib import PurePosixPath
from collections import Counter


def features(text, previous, steps, seen):
    f = facts(text, previous, steps)
    changes = [
        PurePosixPath(a["path"]).name
        for _, t, a, _, err in steps
        if t in ("edit", "write") and a.get("path") and err is False
    ]
    inline = [
        s[3].encode("utf-16-le")[:4000].decode("utf-16-le", "ignore")
        for s in steps
        if s[1] == "bash" and TEST.search(str(s[2].get("command", "")))
    ]
    errors = set().union(*(set(ERROR.findall(s)) for s in inline))
    f.update(
        latest_error=bool(inline and ERROR.search(inline[-1])),
        latest_error_kept=bool(
            inline and any(k in text for k in ERROR.findall(inline[-1]))
        ),
        passed_signal=bool(
            re.search(
                r"(?i)\b(?:passed|passing|all green|successfully ran|tests? (?:all )?pass)\b",
                text,
            )
        ),
        problem_signal=bool(
            re.search(
                r"(?i)\b(?:fail(?:ed|s|ing|ure|ures)?|errors?|blocked|blocker|unable)\b",
                text,
            )
        ),
        needs_commit=bool(
            re.search(
                r"(?i)\b(?:must|should|need to|remember to|please|do not forget to|don.t forget to|then|finally|expected to|to be|still to|has to)\b[^.\n]{0,65}\bcommit\b|\b(?:git (?:add|commit)|commit (?:all |the |your |these )?(?:changes|fix|work|code|solution|when|once|after|before|at)|(?:not|never|nothing|hasn.t|haven.t) (?:yet )?(?:been )?committed)\b|\bcommit\b[^.\n]{0,60}\b(?:required|obligation|pending|not done|still needed)\b",
                text,
            )
        ),
        total_mentions=sum(name in text for name in seen),
        chars=len(text.strip()),
        unique_errors=len(errors),
        unique_changes=len(set(changes)),
    )
    return f


def annotate(root, row, options):
    events, ms, ans = load(root, row)
    steps = paired(ms)
    index = {e["id"]: i for i, e in enumerate(events) if "id" in e}
    turns = [0]
    for e in events:
        turns.append(turns[-1] + int(e.get("message", {}).get("role") == "assistant"))
    prev = ""
    first = 0
    known = set()
    old = set()
    output = []
    for i, e in enumerate(events):
        if e["type"] != "compaction":
            continue
        raw = body(e)
        k = index[e["firstKeptEntryId"]]
        current = [s for s in steps if turns[first] < s[0] <= turns[k]]
        # Exclude even incidental reminders in fresh text, including full tool returns.
        fresh = json.dumps(
            [x["message"] for x in events[first:k] if x.get("message")],
            ensure_ascii=False,
        )
        stable = {s for s in known if s and s not in fresh}
        modifications = {PurePosixPath(s).name for s in e["details"]["modifiedFiles"]}
        inherited = {s for s in stable if s in prev}
        absent = stable - inherited
        known.update(
            PurePosixPath(a["path"]).name
            for _, t, a, _, err in current
            if t in ("edit", "write") and a.get("path") and err is False
        )
        immediate = {s for s in inherited if s in old}
        item = dict(
            seq=len(output) + 1,
            known=len(known),
            filelist=len(modifications & known),
            stable=len(stable),
            carried=len(inherited),
            kept=sum(s in raw for s in inherited),
            still_hidden=sum(s not in raw for s in absent),
            freshly_lost=sum(s not in raw for s in immediate),
            just_edited=len(immediate),
            list_after_drop=sum(s in modifications and s not in raw for s in inherited),
        )
        item["observed"] = features(raw, prev, current, known)
        item["hash"] = digest(raw.encode())
        for name, text in options.get(str(len(output) + 1), {}).items():
            item[name] = features(text.strip(), prev, current, known)
        output.append(item)
        old = {
            PurePosixPath(a["path"]).name
            for _, t, a, _, err in current
            if t in ("edit", "write") and a.get("path") and err is False
        }
        prev = raw
        first = k
    need(len(output) == row["compact"])
    return output


def run(paired=False):
    from history import HERE, STORE, remote, cases, ARMS
    from core.files import read, sha, freeze
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from collections import defaultdict

    options = defaultdict(dict)
    if paired:
        for p in sorted((HERE / "pairs").glob("*.json")):
            r = read(p)
            values = {}
            for label, m in r["results"].items():
                text = read(STORE / "pairs" / f"{r['index']:02}-{label}.json")["text"]
                assert sha(text.encode()) == m["hash"]
                values[label] = text if m["stop"] == "stop" else ""
            options[r["arm"], r["key"]][str(r["cut"])] = values
        assert len(options) == 50
    code = (
        (HERE / "audit.py").read_text().split("def collect():")[0]
        + "\n"
        + Path(__file__).read_text().split("def run(paired=False):")[0]
        + """
root,rows=json.load(sys.stdin)
out=[annotate(root,r,choices) for r,choices in rows]
sys.stdout.buffer.write(gzip.compress(json.dumps(out).encode()))
"""
    )

    def unit(arm):
        ref = {
            r["key"]: r for p in (HERE / "audit" / arm).glob("*.json") for r in read(p)
        }
        out = {}
        d = HERE / "transfer" / ("paired" if paired else "observed") / (arm + ".json")
        if d.exists():
            return
        rows = [
            r
            for r in cases(arm)
            if r["compact"] and (not paired or (arm, r["key"]) in options)
        ]
        for i in range(0, len(rows), 10):
            pack = rows[i : i + 10]
            data = remote(code, [(r, options[arm, r["key"]]) for r in pack])
            for r, items in zip(pack, data, strict=True):
                key = r["key"]
                for j, old in zip(items, ref[key]["cuts"], strict=True):
                    assert j["hash"] == old["hash"]
                    assert all(
                        j["observed"][k] == old[k]
                        for k in old.keys() & j["observed"].keys()
                    )
                if paired:
                    out[key] = [j for j in items if "gen" in j]
                else:
                    out[key] = [
                        dict(
                            {k: v for k, v in j.items() if k != "observed"},
                            **{k: v for k, v in j["observed"].items() if k not in old},
                        )
                        for j in items
                    ]
        freeze(d, out)
        print(arm, len(out), sum(map(len, out.values())), flush=True)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(unit, ARMS))


if __name__ == "__main__":
    import sys, os

    os.umask(0o077)
    run("pairs" in sys.argv)
