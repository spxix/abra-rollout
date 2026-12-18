"""Corroborate tool-use and hand-in mechanisms upstream of the score, with no command execution."""

import json
import re
from collections import Counter

from behavior import callspec, digest, need, visible
from traces import load, paired, thoughts

COMMIT = re.compile(r"(?i)\b(?:commit(?:ted|ting|s)?|git add)\b")
GIT = re.compile(r"(?i)\bgit\s+(?:(?:-[A-Za-z]\s+\S+|--\S+)\s+)*commit\b")
TESTFILE = re.compile(r"(?i)(^|[/_.-])(?:specs?|__tests__|tests?|testdata)(?:[/_.-]|$)")


def commit_flag(text):
    return bool(COMMIT.search(text))


FAIL = re.compile(
    r"(?i)\b[1-9]\d* (?:failed|errors?)\b|\bFAIL(?:URE|ED)?\b|\bpanic:|\bAssertionError\b"
)
PASS = re.compile(
    r"(?i)\b\d+ passed\b|\btests? passed\b|\bPASS\b|\btest result: ok\b|\b0 failures\b"
)


def around_cut(observations, cuts):
    """Keep exactly the same earlier source material for three consecutive windows."""
    if not cuts:
        return {}
    at, keep = cuts[0]
    before = [(t, r) for t, r in observations if t <= at]
    after = [
        r for t, r in observations if t > at and (len(cuts) == 1 or t <= cuts[1][0])
    ]
    result = {}
    for n in (3, 5, 10):
        if len(before) <= 2 * n or len(after) < n:
            continue
        end = min(before[-2 * n][0], keep)
        ref = set().union(*(r for t, r in before if t < end))
        if not ref:
            continue
        readings = [r for _, r in before]
        result[str(n)] = [
            {
                "eligible": sum(bool(r) for r in group),
                "any": sum(bool(r & ref) for r in group),
                "half": sum(bool(r) and 2 * len(r & ref) >= len(r) for r in group),
                "seen": sum(len(r & ref) for r in group),
                "total": sum(len(r) for r in group),
            }
            for group in (readings[-2 * n : -n], readings[-n:], after[:n])
        ]
    return result


def read_partition(steps, cuts):
    """Compare the last identical request, not just the number of calls to read.

    Cuts contain (last finished turn, first retained turn). The response text
    is compared in memory. The request audit records history of assistant
    turns, not a digest of every tool result sent by the provider.
    """
    last = {}
    files = {}
    spans = []
    blocks = Counter()
    origin, current = {}, {}
    previous_turn = 0
    need(all(1 <= u <= t + 1 for t, u in cuts) and cuts == type(cuts)(sorted(cuts)))
    overlap = {"16": Counter(), "24": Counter(), "40": Counter()}
    mixed = {t for t, name, *_ in steps if name != "read"}
    counts = Counter()
    disposition = Counter()
    for turn, name, args, reply, _ in steps:
        need(previous_turn <= turn)
        if turn != previous_turn:
            origin.update(current)
            current = {}
            previous_turn = turn
        if not cuts or turn <= cuts[0][0]:
            counts["calls_before_first_cut"] += 1
        if name != "read":
            continue
        counts["read"] += 1
        path = args.get("path")
        if not path:
            disposition["no_path"] += 1
            spans.append((turn, set()))
            continue
        key = json.dumps(
            args, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        answer = digest(reply.encode()) if reply else None
        cut = next((i for t, i in reversed(cuts) if t < turn), 1)
        # Distinct lines within each response. Keep whitespace for comparison,
        # removing it only when applying the minimum-length filter.
        raw_lines = [
            line
            for line in reply.splitlines()
            if line.strip()
            and not re.search(
                r"^\[.*(?:more lines|use offset=|lines in file|showing lines|truncated)",
                line,
                re.IGNORECASE,
            )
        ]
        content = {
            (path, digest(line.encode())): len(line.strip())
            for line in set(raw_lines)
            if len(line.strip()) >= 16
        }
        patches = set()
        for i in range(len(raw_lines) - 4):
            span = raw_lines[i : i + 5]
            if sum(len(a.strip()) for a in span) >= 120:
                patches.add((path, "span", digest("\n".join(span).encode())))
        spans.append((turn, patches))
        current.update(dict.fromkeys(content, turn))
        current.update(dict.fromkeys(patches, turn))
        if not cuts or turn <= cuts[0][0]:
            counts["before_first_cut"] += 1
        if key not in last:
            disposition["new_arguments" if path in files else "new_path"] += 1
            if path in files:
                if patches:
                    earlier = [origin.get(k) for k in patches]
                    kept = sum(t is not None and t >= cut for t in earlier)
                    out = sum(t is not None and t < cut for t in earlier)
                    blocks.update(
                        queries=1,
                        windows=len(patches),
                        retained=kept,
                        dropped=out,
                        novel=len(patches) - kept - out,
                    )
                counts["new_args_parallel"] += int(files[path] == turn)
                counts["new_args_offset"] += int("offset" in args)
                counts["new_args_limit"] += int("limit" in args)
                for floor, stat in overlap.items():
                    evidence = [
                        origin.get(line)
                        for line, n in content.items()
                        if n >= int(floor)
                    ]
                    if not evidence:
                        continue
                    kept = sum(t is not None and t >= cut for t in evidence)
                    lost = sum(t is not None and t < cut for t in evidence)
                    previous = kept + lost
                    stat.update(
                        queries=1,
                        lines=len(evidence),
                        retained=kept,
                        dropped=lost,
                        novel=len(evidence) - previous,
                        no_shared_line=int(previous == 0),
                        all_seen=int(previous == len(evidence)),
                        all_retained=int(kept == len(evidence)),
                        mostly_seen=int(2 * previous >= len(evidence)),
                        mostly_retained=int(2 * kept >= len(evidence)),
                    )
            if set(args) - {"path", "offset", "limit"}:
                counts["other_parameters"] += 1
        else:
            prev, old = last[key]
            if old is None or answer is None:
                disposition["not_comparable"] += 1
            elif old != answer:
                disposition["different_text"] += 1
            elif prev == turn:
                disposition["same_turn"] += 1
            else:
                disposition["same_text"] += 1
                counts["retained_origin" if prev >= cut else "dropped_origin"] += 1
                if not cuts or turn <= cuts[0][0]:
                    counts["same_before_first_cut"] += 1
                if not any(prev <= w <= turn for w in mixed):
                    counts["only_read_between"] += 1
        last[key] = turn, answer
        files.setdefault(path, turn)
    need(sum(disposition.values()) == counts["read"])
    need(
        counts["retained_origin"] + counts["dropped_origin"] == disposition["same_text"]
    )
    return {
        "by_kind": disposition,
        "counts": counts,
        "new_argument_lines": overlap,
        "new_argument_blocks": blocks,
        "first_cut": around_cut(spans, cuts),
    }


def follow_through(steps, cuts=()):
    """Anchor on earlier *turns*. A concurrent edit is no evidence of a response to a test."""
    history = []
    writes = set()
    test_files, other_writes = set(), set()
    red = {}
    green = []
    numeric_red, numeric_green = {}, []
    for turn, name, args, reply, _ in steps:
        tags = callspec(name, args)
        write = "edit" in tags or "rewrite" in tags
        if write:
            writes.add(turn)
            if "edit" in tags and TESTFILE.search(str(args.get("path", ""))):
                test_files.add(turn)
            else:
                other_writes.add(turn)
        if "test" in tags:
            # Use only fields common to teacher and student. The delivered
            # training data has no reliable tool error flag.
            cmd = args.get("command", "")
            # A deliberately narrower control. Only count an explicit nonzero
            # pytest failure and then a count of passed tests with no such errors.
            if re.search(r"\bpytest\b", cmd):
                if re.search(r"(?i)\b[1-9]\d* (?:failed|errors?)\b", reply):
                    numeric_red.setdefault(cmd, set()).add(turn)
                elif re.search(r"(?i)\b[1-9]\d* passed\b", reply):
                    numeric_green.append((turn, cmd))
            if FAIL.search(reply):
                red.setdefault(cmd, set()).add(turn)
            elif PASS.search(reply) and not re.search(r"(?i)\b0 passed\b", reply):
                green.append((turn, cmd))
        history.append((turn, write, "read" in tags, "test" in tags))
    ambiguous = writes.union(*red.values())
    eligible = [
        (t, c) for t, c in green if t not in ambiguous and writes and t > min(writes)
    ]
    recovered = [
        t for t, c in eligible if c in red and any(min(red[c]) < w < t for w in writes)
    ]
    sequences = []
    seen = set()
    for t, c in numeric_green:
        if t in ambiguous or c not in numeric_red:
            continue
        last = max((u for u in numeric_red[c] if u < t), default=None)
        if last is None or (last, c) in seen:
            continue
        seen.add((last, c))
        if not any(last < w < t for w in writes):
            continue
        between = set(range(last + 1, t))
        sequences.append(
            (last, t, bool(between & test_files and not between & other_writes))
        )

    def after(turn):
        if turn is None:
            return None
        later = [a for a in history if a[0] > turn]
        return {
            "turn": turn,
            "calls": len(later),
            "turns": len({a[0] for a in later}),
            "writes": sum(a[1] for a in later),
            "without_read": sum(not a[2] for a in later),
            "tests": sum(a[3] for a in later),
            "another_failure": any(t > turn for s in red.values() for t in s),
        }

    return {
        "n": len(history),
        "reading": read_partition(steps, cuts),
        "first_change": after(min(writes, default=None)),
        "local_pass": after(min((t for t, _ in eligible), default=None)),
        "same_command_recovery": after(min(recovered, default=None)),
        "pytest_switches": len(sequences),
        "pytest_test_path_only": sum(test_only for _, _, test_only in sequences),
        "pytest_first": next(
            ([a, b] for a, b, test_only in sequences if test_only), None
        ),
    }


def actions(steps):
    edits = []
    tests = []
    failed = []
    passed = []
    commits = []
    mismatches = []
    test_edits = []
    edit_decay = []
    for i, (t, name, args, o, err) in enumerate(steps, 1):
        tags = callspec(name, args)
        path = str(args.get("path", ""))
        cmd = str(args.get("command", ""))
        if "edit" in tags:
            if err and re.search(
                r"(?i)could not find|not found|does not match|must match|found \d+ occurrences|not unique",
                o,
            ):
                mismatches.append(i)
            elif not err and TESTFILE.search(path):
                test_edits.append(i)
                changes = args.get("edits")
                if type(changes) == list:
                    for change in changes:
                        if type(change) != dict:
                            continue
                        old = change.get("oldText") or ""
                        new = change.get("newText") or ""
                        if (
                            isinstance(old, str)
                            and isinstance(new, str)
                            and re.search(
                                r"(?i)\b(?:assert\w*|expect|equal|should|must|fail)\b",
                                old,
                            )
                            and old.strip() not in new
                        ):
                            edit_decay.append(i)
        if not err and ("edit" in tags or "rewrite" in tags):
            edits.append(i)
        if GIT.search(cmd):
            commits.append(i)
        if "test" in tags:
            tests.append(i)
            if FAIL.search(o):
                failed.append(i)
            elif err is False and PASS.search(o):
                passed.append(i)
    if edits:

        def after(items):
            return any(i > edits[-1] for i in items)
    else:

        def after(items):
            return None

    def first(lst):
        return lst[0] if lst else None

    def last(lst):
        return lst[-1] if lst else None

    return {
        "test_signals": len(tests),
        "failure_signals": len(failed),
        "clean_signals": len(passed),
        "last_edit": last(edits),
        "first_edit": first(edits),
        "first_test": first(tests),
        "last_test": last(tests),
        "first_failure": first(failed),
        "last_failure": last(failed),
        "post_edit_test": after(tests),
        "post_edit_clean": after(passed),
        "commit_attempts": len(commits),
        "commit_index": first(commits),
        "calls_to_end": (len(steps) - commits[0] if commits else None),
        "edit_mismatches": len(mismatches),
        "test_edits": len(test_edits),
        "changed_check": len(set(edit_decay)),
        "test_edit_after_failure": sum(i > failed[0] for i in test_edits)
        if failed
        else 0,
        "changed_check_after_failure": len(
            {i for i in edit_decay if failed and i > failed[0]}
        ),
    }


def swe(e, a, steps):
    n = 0
    cuts = []
    users = []
    summary = []
    contexts = []
    obligations = []
    visible_from = []
    index = {}
    for v in e:
        if v.get("id"):
            index[v["id"]] = n + 1
        if v.get("message", {}).get("role") == "assistant":
            n += 1
        if v.get("customType") == "abra.context":
            data = v["data"]
            user = [visible(m) for m in data["messages"] if m["role"] == "user"]
            users.append(any(commit_flag(s) for s in user))
            contexts.append(any(commit_flag(visible(m)) for m in data["messages"]))
            obligations.append(
                any(re.search(r"(?i)\bcommit\s+when\s+done\b", s) for s in user)
            )
        if v["type"] == "compaction":
            txt = v["summary"]
            cuts.append(n)
            visible_from.append((n, index[v["firstKeptEntryId"]]))
            summary.append([len(txt), commit_flag(txt), bool(GIT.search(txt))])
    thoughts_ = [thoughts(m) for m in a]
    commit_turns = [i for i, t in enumerate(thoughts_, 1) if commit_flag(t)]
    git_turns = [i for i, t in enumerate(thoughts_, 1) if GIT.search(t)]
    retained = []
    if cuts:
        last = max(i for i, event in enumerate(e) if event["type"] == "compaction")
        idx = next(
            i for i, v in enumerate(e) if v.get("id") == e[last]["firstKeptEntryId"]
        )
        n_assist = sum(
            v.get("message", {}).get("role") == "assistant" for v in e[idx:last]
        )
        before = cuts[-1] - n_assist
        request = next(
            (v["data"] for v in e[last + 1 :] if v.get("customType") == "abra.request"),
            None,
        )
        if request:
            need(n_assist == len(request["replay"]))
            for turn, marker in enumerate(request["replay"], before + 1):
                from behavior import digest

                need(
                    marker.get("reasoning_content")
                    == digest(thoughts_[turn - 1].encode())
                )
                z = thoughts_[turn - 1] + " " + visible(a[turn - 1])
                if commit_flag(z):
                    retained.append(
                        [turn, bool(re.search(r"(?i)\bcommit\s+when\s+done\b", z))]
                    )
    return dict(
        follow=follow_through(steps, visible_from),
        user_masks=users,
        contexts=contexts,
        compactions=cuts,
        summaries=summary,
        obligations=obligations,
        retained=retained,
        absent=bool(cuts and request and not contexts[-1] and not retained),
        mentions=commit_turns,
        explicit=git_turns,
        after_cut=any(i > cuts[-1] for i in commit_turns) if cuts else None,
        pre_cut=bool(commit_turns and commit_turns[0] <= cuts[-1]) if cuts else None,
        final_claim=commit_flag(visible(a[-1])),
        **actions(steps),
    )


def automation(steps):
    errors = []
    nwrite = []
    ok = []
    read = 0
    for i, (turn, name, args, o, err) in enumerate(steps, 1):
        if name != "api_fetch":
            continue
        if args.get("method") in ("POST", "PATCH", "PUT", "DELETE"):
            nwrite.append(i)
        else:
            read += 1
        try:
            obj = json.loads(o)
        except ValueError:
            continue
        if type(obj) != dict:
            continue
        if (
            obj.get("error")
            or obj.get("errors")
            or obj.get("success") is False
            or obj.get("ok") is False
        ):
            errors.append(i)
        if obj.get("ok") is True or obj.get("success") is True:
            ok.append(i)
    return {
        "non_get": nwrite,
        "errors": errors,
        "get": read,
        "explicit_ok": ok,
        "first": (nwrite[0] / len(steps) if nwrite else None),
        "remaining_after_last": len(steps) - nwrite[-1] if nwrite else None,
    }


def entry(root, r):
    e, ms, a = load(root, r)
    steps = paired(ms)
    if r["unit"] == "deepswe":
        res = swe(e, a, steps)
    else:
        res = automation(steps)
    return dict(archive=r["archive"], **res)


def run(payload):
    root, batch = json.loads(payload)
    return {
        k: {l: entry(root, r) for l, r in pair.items()} for k, pair in batch.items()
    }


def teacher_swe():
    import pyarrow.parquet as pq
    from delivery import inspected
    from evidence import CACHE, DELIVERY, REPO, read, save, sha

    release = read(
        REPO / "abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json"
    )
    result = {}
    for info in release["files"]:
        path = DELIVERY / info["name"]
        need(
            path.stat().st_mode & 0o777 == 0o600
            and sha(path.read_bytes()) == info["sha256"]
        )
        gold = read(CACHE / "delivery" / (info["name"] + ".json"))["rows"]
        selected = {
            r["key"]: r["actions"]["n"] for r in gold if r["dataset"] == "SWE-rebench"
        }
        with pq.ParquetFile(path, page_checksum_verification=True) as src:
            for batch in src.iter_batches(
                batch_size=12, columns=["id", "messages", "tools"], use_threads=False
            ):
                for row in batch.to_pylist():
                    if row["id"] not in selected:
                        continue
                    calls = inspected(row, calls_only=True)
                    need(
                        row["id"] not in result
                        and len(calls) == selected.pop(row["id"])
                    )
                    result[row["id"]] = follow_through(calls)
        need(not selected)
    need(len(result) == 344 and sum(r["n"] for r in result.values()) == 20690)
    save(CACHE / "probes/teacher_swe.json", result)


def launch():
    from concurrent import futures

    from evidence import CACHE, HOST_ROOT, by_lane, now, save
    from remote import process

    teacher_swe()
    d = by_lane(("genv1", "kd", "genbio"))
    for u in ("deepswe", "automation"):
        pool = [k for k, r in d["genv1"].items() if r["unit"] == u]

        def one(start, pool=pool):
            batch = {
                k: {l: g[k] for l, g in d.items()} for k in pool[start : start + 35]
            }
            return process(
                "execution", json.dumps([HOST_ROOT, batch]).encode(), tokenize=False
            )

        res = {}
        with futures.ThreadPoolExecutor(2) as workers:
            for obj in workers.map(one, range(0, len(pool), 35)):
                res.update(obj)
        need(set(res) == set(pool))
        save(CACHE / "probes" / (u + "_actions.json"), res)
        print(now(), u, len(res), flush=True)


if __name__ == "__main__":
    import os

    os.umask(0o077)
    launch()
