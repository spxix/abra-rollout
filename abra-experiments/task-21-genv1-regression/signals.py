"""Common measurements before an outcome is known. All projections are numeric or closed labels."""

import io
import json
import re
from collections import Counter
from functools import lru_cache

from behavior import digest, literal, need, surface, tokenize, visible
from traces import boxed, load, paired, thoughts


def role_text(m):
    return visible(m)


TESTPATH = re.compile(r"(?i)(^|[/_.-])(?:specs?|__tests__|tests?|testdata)(?:[/_.-]|$)")
CHECK = re.compile(
    r"(?i)\b(?:assert\w*|expect|equal|should|must|fail|throws?|require\.[a-z]+)\b"
)
TESTDEF = re.compile(
    r"(?i)\b(?:def\s+test|func\s+test|test\s*\(|it\s*\(|describe\s*\(|class\s+test|testcase|@test\b|#\[test\])"
)


def test_changes(calls):
    """Lexical change in an edit operation. A removed assertion is not necessarily a weaker test."""
    stats = Counter()
    paths = set()
    for name, args, err in calls:
        if name not in ("edit", "write") or not TESTPATH.search(
            str(args.get("path", ""))
        ):
            continue
        stats["attempts"] += 1
        if err:
            stats["error"] += 1
            continue
        paths.add(str(args.get("path", "")))
        stats[name] += 1
        if name == "write":
            txt = str(args.get("content", ""))
            stats["write_test"] += bool(TESTDEF.search(txt))
            continue
        changes = args.get("edits")
        if type(changes) != list:
            changes = [args]
        for c in changes:
            if type(c) != dict or "oldText" not in c or "newText" not in c:
                stats["unparsed"] += 1
                continue
            old, new = (str(c[key]) for key in ("oldText", "newText"))

            def lines(text):
                return Counter(
                    " ".join(s.split()) for s in text.splitlines() if s.strip()
                )

            a, b = lines(old), lines(new)
            deleted = list((a - b).elements())
            added = list((b - a).elements())
            stats["hunks"] += 1
            stats["insert"] += not deleted and bool(added)
            stats["test_def"] += any(TESTDEF.search(s) for s in added)
            down = any(CHECK.search(s) for s in deleted)
            up = any(CHECK.search(s) for s in added)
            stats["removed_check"] += down
            stats["replaced_check"] += down and up
            stats["only_add_check"] += up and not down
    stats["paths"] = len(paths)
    return stats


def git_signals(s):
    text = " ".join(s.lower().split())
    return {
        "mentions": bool(re.search(r"\bcommit(?:ted|ting|s)?\b", text)),
        "no_commit": bool(
            re.search(
                r"\b(?:must not|do not|don['’]?t|should not|never|avoid|without|no need to|not allowed to|not to|cannot|not supposed to|not going to|can['’]?t)\b.{0,55}\bcommit(?:s|ting|ted)?\b",
                text,
            )
        ),
        "no_git": bool(
            re.search(
                r"\b(?:must not|do not|don['’]?t|should not|never|avoid|no|without|not allowed|not to)\b.{0,40}\bgit\b.{0,40}\bcommit\b",
                text,
            )
        ),
        "until_done": bool(
            re.search(
                r"\bcommit\b.{0,60}\b(?:done|finish(?:ed)?|end|complete|submission|submit)\b",
                text,
            )
        ),
        "branch_commit": bool(
            re.search(r"\bbranch\b.{0,80}\bcommit\b|\bcommit\b.{0,80}\bbranch\b", text)
        ),
        "no_tests": bool(
            re.search(
                r"\b(?:must not|do not|don['’]?t|should not|never|avoid)\b.{0,40}\b(?:modify|edit|change|update|alter)\b.{0,45}\btests?\b",
                text,
            )
        ),
        "no_source_edits": bool(
            re.search(
                r"\b(?:only|just)\b.{0,22}\b(?:source|implementation|production) (?:files?|code)\b",
                text,
            )
        ),
    }


def milestone(text):
    seq = boxed(text)
    fmt = re.compile(
        r"(?i)\b(?:final answer|final response|final solution|answer (?:is|should be)|conclude that|ready to (?:respond|answer|finish)|can now (?:answer|finish|conclude))\b"
    )
    valid = [
        (pos, val) for pos, val in seq if val[val.index("{") + 1 : -1].strip(" .…\n")
    ]

    def bins(arr):
        return Counter(min(9, int(10 * p / max(1, len(text)))) for p in arr)

    ends = [m.start() for m in fmt.finditer(text)]
    return {
        "markers": bins(ends),
        "valid_boxes": bins([p for p, v in valid]),
        "first_valid": round(valid[0][0] / len(text), 4) if valid else None,
        "equation_boxes": sum("=" in v for p, v in valid),
        "empty_boxes": len(seq) - len(valid),
        "seen_box": bool(valid),
        "first_marker": round(ends[0] / len(text), 4) if ends else None,
        "check_after": bool(
            ends
            and re.search(
                r"(?i)\b(?:wait|hold on|double-check|check again|rethink|reconsider)\b",
                text[ends[-1] + 18 :],
            )
        ),
    }


SPEC = re.compile(
    r"(?i)\b(?:benchmark(?:s)?|dataset|grader|test[- ](?:maker|setter|taker|writer|designer)|question (?:setter|author|writer)|answer key|evaluation (?:criteria|script|system)|expected answer|intended answer|original solution)\b"
)
RESTART = re.compile(
    r"(?i)\b(?:start (?:again|over|from scratch)|re-?think|reconsider|alternative approach|try (?:another|a different) (?:approach|way|method)|backtrack|wrong (?:idea|approach|direction)|different strategy)\b"
)
PAUSE = re.compile(r"(?i)\b(?:wait|hold on)\s*!")
READY = re.compile(
    r"(?i)\b(?:my final answer is|the (?:final|correct) answer is|(?:I|we) (?:will|can (?:now )?) ?(?:give|output|return|provide) (?:the )?(?:final )?(?:answer|response|solution)|ready to (?:answer|respond|finish)|let['’]s (?:finalize|conclude))\b"
)
DECIDE = re.compile(
    r"(?i)\b(?:maybe|not sure|uncertain|i don['’]?t know|ambiguous|most likely|cannot tell|not certain|unsure|best guess|guessing|no idea)\b"
)
TOOL = re.compile(
    r"(?i)\b(?:use (?:a |the )?(?:python|bash|tools?|calculator)|(?:run|execute|write) (?:a |some )?(?:python|code|script)|(?:have|access to|need) (?:a |any |the )?(?:tools?|python|calculator))\b"
)


def trajectory_signals(text):
    return {
        "spec": len(SPEC.findall(text)),
        "restart": len(RESTART.findall(text)),
        "wait_bang": len(PAUSE.findall(text)),
        "hesitation": len(DECIDE.findall(text)),
        "intent": len(TOOL.findall(text)),
        "closing": len(READY.findall(text)),
    }


def progression(text, answer, tools):
    raw = tokenize(text[:36000])
    first = (
        literal().decode(raw[:4096], skip_special_tokens=False)
        if len(raw) >= 4096
        else None
    )
    result = trajectory_signals(text)
    last = [m.end() for m in READY.finditer(text)]
    if last:
        tail = text[last[-1] :]
        result.update(
            remaining=len(tail),
            wait_after=len(PAUSE.findall(tail)),
            restart_after=len(RESTART.findall(tail)),
            first_announcement=round(last[0] / len(text), 6),
        )
    return {
        "whole": result,
        "early": trajectory_signals(first) if first else None,
        "final": {
            "dsml": "<｜DSML｜ calls>" in answer,
            "only_dsml": bool(
                re.fullmatch(r"\s*<｜DSML｜ calls>[\s\S]+</｜DSML｜ calls>\s*", answer)
            ),
            "bash": 'invoke name="bash"' in answer,
            "end_think": "</think>" in answer,
            "endoftext": text.count("<|endoftext|>"),
            "extra_close": text.count("</｜DSML｜ calls>")
            - text.count("<｜DSML｜ calls>"),
            "no_tools": not tools,
        },
    }, raw


def fixed_prefix(ids, n=1024):
    if len(ids) < n:
        return None
    z = literal().decode(ids[:n], skip_special_tokens=False)
    words = surface(z)
    return {
        **{
            k: words[k]
            for k in (
                "exclamation",
                "question",
                "wait",
                "latex",
                "revision",
                "check",
                "bold",
                "heading",
                "budget",
                "code",
                "final",
            )
        },
        "letters": len(re.findall("[a-zA-Z]", z)),
        "lines": z.count("\n"),
        "ellipsis": len(re.findall(r"(?:\.{3,}|…)", z)),
        "short_pause": len(re.findall(r"(?i)\b(?:wait|hold on)\s*[!,.?]", z)),
        "adjacent": len(re.findall(r"(?i)[!?]\s*(?:wait|hold on)\b", z)),
    }


def confidence(final):
    nums = re.findall(
        r"(?i)\bconfidence(?:\s+(?:level|score))?\s*(?:[*_ :＝=~\-]{1,10}|is\s+)(\d{1,3})(?![\d.])",
        final,
    )
    return int(nums[-1]) if nums and int(nums[-1]) <= 100 else None


def cues(final):
    return {
        "conf": confidence(final),
        "format": bool(re.search(r"(?i)\b(?:exact|final) answer\s*[:=]", final)),
        "xml": bool(re.search(r"(?is)<FINAL_ANSWER>.*?</FINAL_ANSWER>", final)),
        "box": bool(boxed(final)),
        "not_known": bool(
            re.search(
                r"(?i)\b(?:i (?:do not|don['’]?t|cannot|can['’]?t|am not|am unable)|i['’]?m (?:not|unable|unsure|uncertain)|unknown|insufficient (?:information|evidence)|unable to|cannot (?:be )?(?:determine|identify|verify|find)|no answer)\b",
                final,
            )
        ),
        "hedge": bool(
            re.search(
                r"(?i)\b(?:perhaps|probably|likely|guess|unsure|uncertain|not sure|not confident|my best|tentative|low confidence)\b",
                final,
            )
        ),
    }


def sample(th, final, user, system, tools, check_git, check_math):
    flow, raw = progression(th, final, tools)
    out = {"prefix": fixed_prefix(raw), "flow": flow, "final": cues(final)}
    if check_git:
        out.update(
            user=git_signals(user),
            system=git_signals(system),
            think=git_signals(th),
            answer=git_signals(final),
        )
    if check_math:
        out.update(milestones=milestone(th))
    out["schemas"] = sorted(
        [
            x["function"]["name"]
            for x in tools
            if x["function"]["name"]
            in (
                "api_fetch",
                "api_search",
                "search",
                "read",
                "edit",
                "write",
                "bash",
                "stateful_python_code_exec",
                "webterminal",
                "base64_encode",
            )
        ]
    )
    out["n_schemas"] = len(tools)
    return out


def train_sample(record):
    ms = json.loads(record["messages"])
    tools = json.loads(record["tools"])
    key = record["id"]
    need(
        digest(
            json.dumps([ms, tools], ensure_ascii=False, separators=(",", ":")).encode()
        )
        == key
    )
    direct = lambda role: "\n".join(role_text(m) for m in ms if m["role"] == role)
    assistant = [m for m in ms if m["role"] == "assistant"]
    th = "\n".join(m["reasoning_content"] for m in assistant)
    has_bash = any(t["function"]["name"] == "bash" for t in tools)
    out = sample(
        th,
        ms[-1]["content"],
        direct("user"),
        direct("system"),
        tools,
        has_bash,
        not tools,
    )
    if has_bash:
        test_edit = 0
        ops = []
        for m in assistant:
            for c in m.get("tool_calls", []):
                spec = c["function"]
                args = spec["arguments"]
                ops.append((spec["name"], args, False))
                if spec["name"] in ("edit", "write") and re.search(
                    r"(?i)(^|[/_.-])(?:specs?|__tests__|tests?|testdata)(?:[/_.-]|$)",
                    str(args.get("path", "")),
                ):
                    test_edit += 1
        out["explicit_test_edits"] = test_edit
        out["test_changes"] = test_changes(ops)
    return out


def eval_sample(root, r):
    ev, ms, a = load(root, r)
    first = next(x["data"] for x in ev if x.get("customType") == "abra.context")

    def direct(role):
        return "\n".join(visible(m) for m in first["messages"] if m["role"] == role)

    th = "\n".join(thoughts(m) for m in a)
    out = sample(
        th,
        visible(a[-1]),
        direct("user"),
        direct("system"),
        first["tools"],
        r["unit"] == "deepswe",
        r["unit"] in ("apex", "arxivmath", "hle_diamond", "mmmu_pro"),
    )
    if r["unit"] == "deepswe":
        out["test_changes"] = test_changes(
            (n, args, err) for _, n, args, _, err in paired(ms)
        )
    return dict(archive=r["archive"], **out)


@lru_cache(None)
def standalone_ascii():
    """Use the actual vocabulary IDs, not counts of characters inside longer tokens."""
    mapping = {}
    for n in range(128):
        s = chr(n)
        ids = tokenize(s)
        need(len(ids) == 1 and literal().decode(ids, skip_special_tokens=False) == s)
        if s.isalpha():
            kind = "letter"
        elif s.isdigit():
            kind = "digit"
        elif s in "$\\{}_^":
            kind = "formula"
        elif s in "+-=*/<>":
            kind = "operator"
        elif s.isspace():
            kind = "space"
        else:
            kind = "other_ascii"
        mapping[ids[0]] = kind
    need(len(mapping) == 128)
    return mapping


def density(text):
    def measure(s):
        histogram = Counter(tokenize(s))
        counts = Counter()
        mapping = standalone_ascii()
        for k, count in histogram.items():
            counts[mapping.get(k, "remaining")] += count
        return {"tokens": sum(counts.values()), "chars": len(s), "pieces": counts}

    return {
        "full": measure(text),
        "head": measure(text[:4096]) if len(text) >= 4096 else None,
    }


def measure_density(root, r):
    assistants = load(root, r)[2]
    need(len(assistants) == 1)
    return density(thoughts(assistants[0]))


def run(payload):
    head, raw = payload.split(b"\n", 1)
    cfg = json.loads(head)
    if cfg.get("hash"):
        import pyarrow.parquet as pq

        need(digest(raw) == cfg["hash"])
        out = {}
        with pq.ParquetFile(io.BytesIO(raw), page_checksum_verification=True) as f:
            for batch in f.iter_batches(batch_size=12, use_threads=False):
                for row in batch.to_pylist():
                    if cfg.get("density"):
                        if row["dataset"] == "DeepMath":
                            messages = json.loads(row["messages"])
                            need(
                                len([m for m in messages if m["role"] == "assistant"])
                                == 1
                                and messages[-1]["role"] == "assistant"
                            )
                            out[row["id"]] = density(messages[-1]["reasoning_content"])
                    else:
                        out[row["id"]] = train_sample(row)
        return out
    if cfg.get("density"):
        return {
            r["identity"]["session"]: measure_density(cfg["root"], r)
            for r in json.loads(raw)
        }
    return {r["key"]: eval_sample(cfg["root"], r) for r in json.loads(raw)}


def density_driver():
    from evidence import CACHE, DELIVERY, HOST_ROOT, REPO, by_lane, read, save
    from paired import MATH, feature
    from remote import process

    cfg = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )
    records = {}

    def merge(params, payload, expected):
        head = json.dumps(dict(params, density=True)).encode()
        checked = process("signals", head + b"\n" + payload)
        need(set(checked) == set(expected) and not records.keys() & checked.keys())
        need(all(v["full"]["tokens"] == expected[k] for k, v in checked.items()))
        records.update(checked)
        print("density", len(records), flush=True)

    for item in cfg["files"]:
        path = DELIVERY / item["name"]
        need(path.stat().st_mode & 0o777 == 0o600)
        raw = path.read_bytes()
        need(digest(raw) == item["sha256"])
        rows = read(CACHE / "delivery" / (item["name"] + ".json"))["rows"]
        expected = {r["key"]: r["max_think"] for r in rows if r["item"] == "deepmath"}
        merge({"hash": item["sha256"]}, raw, expected)
    need(len(records) == 944)
    for lane, group in by_lane(("genv1", "kd", "genbio")).items():
        relevant = [r for r in group.values() if r["unit"] in MATH]
        need(len(relevant) == 163)
        for start in range(0, len(relevant), 60):
            chunk = relevant[start : start + 60]
            expected = {
                r["identity"]["session"]: feature(r, lane)["max_think"] for r in chunk
            }
            merge({"root": HOST_ROOT}, json.dumps(chunk).encode(), expected)
    need(len(records) == 944 + 3 * 163)
    save(CACHE / "probes" / "density.json", records)


def driver(train, lanes, units, workers):
    from concurrent import futures

    from evidence import CACHE, DELIVERY, HOST_ROOT, REPO, by_lane, now, read, save
    from remote import process

    jobs = []
    outdir = CACHE / "signals"
    if train:
        files = read(
            REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
        )["files"]
        for item in files:
            dest = outdir / "teacher" / (item["name"] + ".json")
            if not dest.exists() or not all("flow" in j for j in read(dest).values()):
                jobs.append((dest, item))
    if lanes:
        d = by_lane(lanes)
        for u in units:
            for l in lanes:
                dst = outdir / l / (u + ".json")
                known = read(dst) if dst.exists() else {}
                known = {k: j for k, j in known.items() if "flow" in j}
                need(all(d[l][k]["archive"] == v["archive"] for k, v in known.items()))
                rows = [r for k, r in d[l].items() if r["unit"] == u and k not in known]
                n = 90 if u in ("deepswe", "browsecomp", "hle_diamond") else 150
                jobs.extend((dst, rows[i : i + n]) for i in range(0, len(rows), n))

    def task(z):
        dst, group = z
        if type(group) == dict:
            path = DELIVERY / group["name"]
            need(path.stat().st_mode & 0o777 == 0o600)
            raw = path.read_bytes()
            need(digest(raw) == group["sha256"])
            records = process(
                "signals", json.dumps({"hash": group["sha256"]}).encode() + b"\n" + raw
            )
            need(
                list(records)
                == [r["key"] for r in read(CACHE / "delivery" / dst.name)["rows"]]
            )
        else:
            records = process(
                "signals",
                json.dumps({"root": HOST_ROOT}).encode()
                + b"\n"
                + json.dumps(group).encode(),
            )
            need(list(records) == [r["key"] for r in group])
        return dst, records

    with futures.ThreadPoolExecutor(workers) as executor:
        for dst, records in executor.map(task, jobs):
            previous = read(dst) if dst.exists() else {}
            previous.update(records)
            save(dst, previous)
            print(now(), dst.parent.name, dst.stem, len(previous), flush=True)


if __name__ == "__main__":
    import argparse
    import os

    from evidence import LANES, ORDER

    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--density", action="store_true")
    p.add_argument("--train", action="store_true")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--lanes", choices=LANES[:3], nargs="*", default=LANES[:3])
    p.add_argument("--units", choices=ORDER, nargs="+", default=ORDER)
    a = p.parse_args()
    if a.density:
        density_driver()
    else:
        driver(a.train, a.lanes, a.units, a.workers)
