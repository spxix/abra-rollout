"""Shared, text-free measurements of assistant turns in the delivery and Pi journals."""

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

BASE = Path(__file__).resolve().parent


def digest(b):
    return hashlib.sha256(b).hexdigest()


def need(condition):
    if not condition:
        raise ValueError("evidence invariant")


@lru_cache(None)
def tokenizer():
    import tokenizers

    return SimpleNamespace(
        backend_tokenizer=tokenizers.Tokenizer.from_file(str(BASE / "tokenizer.json"))
    )


@lru_cache(None)
def literal():
    tok = tokenizer().backend_tokenizer
    data = json.loads(tok.to_str())
    data.update(added_tokens=[], padding=None, truncation=None)
    return type(tok).from_str(json.dumps(data, ensure_ascii=False))


def tokenize(text):
    return literal().encode(text, add_special_tokens=False).ids


def run(data):
    import tokenizers

    return {
        "length": len(tokenize("a test")),
        "version": tokenizers.__version__,
        "eos": tokenizer().backend_tokenizer.token_to_id("<｜end▁of▁sentence｜>"),
    }


CUES = {
    "wait": r"\bwait\b|\bhold on\b",
    "revision": r"\b(?:actually|however|instead|alternatively|on second thought|rethink|reconsider|re-evaluate|start over)\b",
    "check": r"\b(?:verify|verification|double[- ]check|recheck|sanity check|check again|validate)\b",
    "final": r"\b(?:final answer|final response|final solution|ready to|time to (?:answer|finish)|can now (?:answer|finish|conclude))\b",
    "budget": r"\b(?:time (?:budget|remaining|limit)|token[s]? (?:budget|left|remaining|limit)|(?:remaining|available) (?:token|time)|context (?:limit|window)|out of (?:time|tokens))\b",
    "choice": r"\b(?:guess|best bet|not sure|unsure|uncertain|not confident|cannot determine|cannot answer|don.t know|no idea)\b",
    "mathbox": r"\\boxed\s*\{",
    "exclamation": r"!",
    "question": r"\?",
    "latex": r"\$|\\\(|\\\[",
    "heading": r"(?m)^\s*(?:#{1,5} |\*\*)",
    "bold": r"\*\*",
    "cjk": r"[\u4e00-\u9fff]",
    "code": r"```",
    "control": r"<\|(?:im_start|im_end|assistant|tool_calls_section_begin|tool_call_begin|endoftext)\|>|<\/?(?:think|analysis|tool_call|tool_response|thought)>|<\/?｜(?:DSML｜|end▁of▁sentence｜|Assistant｜|User｜)|<\|(?:channel|message|start|end)\|>",
    "commit": r"\b(?:commit(?:ted|ting|s)?|git add)\b",
}
PATTERNS = {k: re.compile(v, re.IGNORECASE) for k, v in CUES.items()}


def surface(text):
    return {k: len(p.findall(text)) for k, p in PATTERNS.items()}


def repeat(ids, n=24):
    if len(ids) < n:
        return [0, 0, 0]
    # Exact matches to a previous n-token window (hash collision probability checked on examples).
    seen = set()
    run = longest = 0
    for i in range(len(ids) - n + 1):
        h = hash(tuple(ids[i : i + n]))
        if h in seen:
            run += 1
            longest = max(longest, run)
        else:
            run = 0
            seen.add(h)
    return [len(ids) - n + 1 - len(seen), len(ids) - n + 1, longest]


def lexical(text, ids):
    tok = literal()
    n = min(4096, len(ids))
    prefix = tok.decode(ids[:n], skip_special_tokens=False)
    tail = tok.decode(ids[-n:], skip_special_tokens=False)
    dollars = text.count("$")
    without_dollars = len(tokenize(text.replace("$", ""))) if dollars else len(ids)
    return {
        "chars": len(text),
        "tokens": len(ids),
        "whole": surface(text),
        "dollars": dollars,
        "dollar_delta": (len(ids) - without_dollars if dollars else 0),
        "early_spaces": prefix.count(" "),
        "early_dollars": prefix.count("$"),
        "early_chars": len(prefix),
        "early_words": len(re.findall(r"[a-zA-Z]+", prefix)),
        "early_digits": len(re.findall(r"\d+", prefix)),
        "early_repeat": repeat(ids[:n]),
        "late_repeat": repeat(ids[-n:]),
        "early": surface(prefix),
        "late": surface(tail),
        "repeat": repeat(ids),
        "first_box": text.find(r"\boxed"),
        "lines": text.count("\n"),
    }


def visible(m):
    blocks = m.get("content") or []
    return (
        blocks
        if type(blocks) == str
        else "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    )


def callspec(name, args):
    cmd = (
        str(args.get("command", ""))
        if name in ("bash", "shell", "terminal", "execute")
        else ""
    )
    # These are mentions in submitted commands. Successful commits are determined by the patch receipt.
    tags = []
    if name in ("edit", "write", "apply_patch"):
        tags.append("edit")
    if name == "read":
        tags.append("read")
    if cmd:
        checks = {
            "commit": r"\bgit\s+(?:-\S+\s+\S+\s+)*commit(?:\s|$)",
            "add": r"\bgit\s+(?:-\S+\s+\S+\s+)*add(?:\s|$)",
            "status": r"\bgit\s+(?:status|diff|log|show)\b",
            "revert": r"\bgit\s+(?:reset|restore|revert|checkout|clean|stash)\b",
            "test": r"\b(?:pytest|unittest|jest|vitest|ctest|rspec|phpunit|go test|cargo test|make (?:check|test)|npm test|yarn test|pnpm test|mvn test|tox|gradle[w]? test|rake test|dotnet test|bundle exec rspec|flutter test)\b|(?:^|\s)\./[^ \n]*test\b",
            "rewrite": r"\b(?:sed -i|patch -|apply_patch|write_text\(|write_bytes\(|cat\s*>|tee |open\([^\n]{1,120},\s*[\"'](?:w|a))",
            "python": r"\bpython[0-9.]*\b",
            "locate": r"\b(?:find|rg|grep|ls|cat|head|tail|sed|awk)\b",
            "build": r"\b(?:make|cmake|build|compile|tsc|install|pip|mvn)\b",
        }
        tags.extend(k for k, p in checks.items() if re.search(p, cmd, re.IGNORECASE))
    if name == "api_fetch":
        tags.append(
            "api_write"
            if str(args.get("method", "")).upper() in ("POST", "PUT", "PATCH", "DELETE")
            else "api_read"
        )
    if name == "api_search":
        tags.append("api_search")
    if name == "search":
        tags.append("search")
    return tags or ["other"]


def action_features(steps):
    seen = set()
    errors = set()
    tags = Counter()
    positions = {}
    result_seen = set()
    arg_seen = set()
    stats = Counter()
    prev_err = False
    err_run = 0
    action_seq = []
    for i, (turn, name, args, res, err) in enumerate(steps, 1):
        flags = callspec(name, args)
        key = (
            name,
            digest(
                json.dumps(
                    args, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
            ),
        )
        repeat_call = key in seen
        same_result = bool(res and digest(res.encode()) in result_seen)
        repeated_error = bool(err and key in errors)
        stats["repeated_calls"] += int(repeat_call)
        stats["repeated_results"] += int(same_result)
        stats["repeated_errors"] += int(repeated_error)
        stats["errors"] += bool(err)
        stats["unmatched"] += int(err is None)
        stats["error_after_error"] += int(prev_err and bool(err))
        if res:
            result_seen.add(digest(res.encode()))
        if err:
            errors.add(key)
        if name == "search":
            q = " ".join(str(args.get("query", "")).lower().split())
            stats["queries_seen"] += int(q in arg_seen)
            arg_seen.add(q)
        seen.add(key)
        prev_err = bool(err)
        err_run = err_run + 1 if err else 0
        stats["longest_errors"] = max(err_run, stats["longest_errors"])
        flags = list(flags)
        if err:
            flags.append("error")
        if repeated_error:
            flags.append("same_error_call")
        if repeat_call:
            flags.append("repeat")
        if "test" in flags or "build" in flags:
            if re.search(
                r"(?i)\b[1-9]\d* (?:failed|errors?)\b|\bFAIL(?:URE|ED)?\b|\bpanic:|\bAssertionError\b",
                res,
            ):
                flags.append("failure_signal")
            if re.search(
                r"(?i)\b\d+ passed\b|\btests? passed\b|\bPASS\b|\btest result: ok\b|\b0 failures\b",
                res,
            ):
                flags.append("pass_signal")
        if "commit" in flags and re.search(
            r"(?m)^\[[^\n]{1,100} [0-9a-f]{6,40}\] ", res
        ):
            flags.append("commit_ok")
        if name == "api_fetch" and re.search(
            r"(?i)\b(?:error|invalid|bad request|not found|failed|exception|already exists|missing required|forbidden)\b",
            res[:220],
        ):
            flags.append("api_negative")
        if (
            "edit" in flags
            and err
            and re.search(
                r"(?i)could not find|not found|does not match|must match|found \d+ occurrences|not unique",
                res,
            )
        ):
            flags.append("edit_mismatch")
        if re.search(
            r"(?i)timed out|timeout after|timeout exceeded|command timed out",
            res[-350:],
        ):
            flags.append("timed_out")
        if re.search(
            r"(?i)no such file|command not found|permission denied|is not installed|module not found|modulenotfounderror|cannot find module",
            res[-500:],
        ):
            flags.append("missing")
        if re.search(
            r"(?i)\btruncated\b|more lines in file|showing lines|output limit|use offset",
            res[-400:],
        ):
            flags.append("clipped")
        tags.update(flags)
        for fl in flags:
            if fl not in positions:
                positions[fl] = [i, i]
            positions[fl][1] = i
        action_seq.append([turn, flags])
    return {
        "n": len(steps),
        "tags": tags,
        "idx": positions,
        "stats": stats,
        "unique": len(seen),
    }, action_seq
