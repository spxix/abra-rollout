"""Offline behavior evidence. Only counters, positions and hashes leave the reader."""

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from training.occ import ROOT, check, digest, line, mix, private, read, sha, verdict
from training.occ.release import F, S, unique

HERE = Path(__file__).resolve().parent
TASK_ROOT = ROOT / ".data/processed" / HERE.name
PARENT = ROOT / ".data/processed/task-29-general-rollout/occ"
BASE = ROOT / "data-recipes/general_2026_12_23_v3"
ID = "general_2026_12_29_v3_1"
VERSION = "2026-12-29-v3.1"
WORK = TASK_ROOT / VERSION
DEST = ROOT / "data-recipes" / ID
NAME = "2026-12-23-v3"
OLD = "2026-12-16-v1.1"
DROP = {"finqa", "tatqa", "hotpot", "orbit"}
DR = {"dr_tulu2_web", "dr_tulu2_finance"}
ENG = ("SWE", "终端操作")
sys.path[:0] = [
    str(HERE.parent / s)
    for s in ("task-37-general-data-v3-review", "task-21-genv1-regression")
]
import analyze_datasets as prior
from behavior import callspec, visible
from phases import failed_test_window, steps_profile

del sys.path[:2]


def supply():
    """Reproduce ordered V3, validate source bytes/metrics and form disjoint pools."""
    import yaml

    spec = mix.resolve(yaml.safe_load((BASE / "recipe.yaml").read_bytes()))
    pools, parents = mix.version_inputs(PARENT, spec)
    old, stats = mix.plan(spec, pools)
    sealed = read(BASE / "statistics.json")
    check(sha(BASE / "recipe.yaml") == sealed["recipe_sha256"])
    check({k: p["receipt"] for k, p in parents.items()} == sealed["parents"])
    check(
        stats["totals"] == sealed["totals"]
        and stats["categories"] == sealed["categories"]
    )
    path = PARENT / "mixtures" / NAME / "sample.jsonl"
    check(sha(path) == sealed["sample_sha256"] == read(prior.V3_LENGTHS)["index"])
    with path.open("rb") as f:
        for t, b in zip(old, f, strict=True):
            r = json.loads(b)
            for key, v in t.items():
                check(
                    r[("parent_" if key in ("file", "offset", "sha256") else "") + key]
                    == v
                )
            check(r["sha256"] == t["sha256"])
    ids = {t["id"] for t in old}
    rows = old[:]
    for item, n, s in [("swe_rebench", 187, 7222841), ("tmax", 355, 5017397)]:
        extra = [t for t in pools[OLD, item] if t["id"] not in ids]
        check(len(extra) == n and sum(mix.cost(t, S) for t in extra) == s)
        rows += extra
    unique(rows)
    check(len({t["question"] for t in rows}) == len(rows) == 13707)
    check(all(not t["excluded"] and len(t["parts"]) == 1 for t in rows))
    check(
        {(t["id"], t["sha256"]) for t in old if t["item"] in DR}
        == {(t["id"], t["sha256"]) for item in DR for t in pools[OLD, item]}
    )
    return rows, ids, parents


TRACE = prior.TRACEBACK_RE
BAD = re.compile(
    r"(?im)^Traceback \(most recent call last\):|^AssertionError\b|^panic:|^FAIL(?:ED)?\b|\b[1-9]\d* (?:failed|errors?|failures?)\b|\b(?:failures?|errors?)\s*[:=]\s*[1-9]\d*\b|command exited with code [1-9]|command not found|no such file or directory|^error:|^fatal:|^npm ERR!|^error\[E\d+\]"
)
GREEN = re.compile(
    r"(?im)\b[1-9]\d* (?:tests? )?passed\b|^PASS\b|^ok\s+\S+\s+[\d.]+s|^test result: ok\. [1-9]|^Ran [1-9]\d* tests?.*\n\s*OK\b|^Tests run: [1-9]\d*, Failures: 0, Errors: 0"
)
TEST = re.compile(
    r"(?im)(?:^|[;&|]\s*|\n)\s*(?:[\w.]+=\S+\s+)*(?:(?:uv run|poetry run|python[\d.]* -m|npx|env|timeout \d+)\s+)*(?:[\w./-]*/)?(?:pytest|py\.test|unittest|jest|vitest|ctest|rspec|phpunit|go test|cargo test|make (?:check|test)|npm (?:run )?test|yarn test|pnpm test|mvn test|tox|gradle[w]? test|rake test|dotnet test|bundle exec rspec|flutter test|python[\d.]* [\w./-]*test[\w./-]*\.py)\b"
)
WRITE = re.compile(
    r"""(?i)(?:^|[\s;|&])(?:mkdir|touch|mv|cp|chmod|install|ln|tar -x|sed -i|tee|patch|rm|git (?:apply|checkout|restore))\s|(?<![2&])>{1,2}\s*(?!\s|/dev/|&|\d)(?:[./"'$\w])|\.write(?:_text|_bytes)?\(|\bopen\([^\n]{1,140},\s*["'][wa]|\.to_csv\(|\.save\("""
)
ASSERT = re.compile(
    r"(?m)^\s*assert\s+|(?:^|[;&]\s*)\s*(?:diff|cmp|test -[a-z]|git diff --check|sha256sum -c|grep -q)\s"
)
OBS = re.compile(
    r"(?i)(?:^|[\s;&|])(?:cat|head|tail|wc|grep|stat|file|xxd|od|jq|strings|sha256sum|md5sum|diff|cmp|xxd|curl|sed|awk|unzip -[lt]|python[\d.]*|node|bash|go run|java|\.\/[\w.-]+)\b|\bprint\("
)
FILES = re.compile(r"""(?:/[\w.-]+)+|(?<![\w-])[\w-]+\.[a-zA-Z][\w-]{0,9}\b""")
IGNORE = {
    "null",
    "tmp",
    "app",
    "workspace",
    "bin",
    "usr",
    "dev",
    "bash",
    "sh",
    "python",
    "python3",
    "output",
    "home",
    "root",
    "src",
    "work",
    "env",
    "1",
    "2",
    "..",
    ".",
}
MASKED = re.compile(r"\|\|\s*(?:true|:|echo)|;\s*exit\s+0")
CLAIM = re.compile(
    r"(?i)\b(?:python|tool|interpreter|script|code|simulation|program)\s+(?:has |had )?(?:returned|gave|gives|confirms?|shows?|outputs?|produced|yields?|verified)\b|(?:according to|as (?:shown|verified|confirmed) by) (?:the )?(?:python|tool|interpreter|script|code|simulation)|\b(?:ran|executed) (?:the )?(?:code|script|python) (?:and|to confirm)|(?:运行|计算)结果显示"
)


def resources(name, args, cmd):
    if name in ("write", "edit", "read"):
        return {Path(str(args.get("path", ""))).name} - {""}
    return {
        Path(f).name
        for f in FILES.findall(cmd)
        if "/" in f
        or f.rsplit(".", 1)[-1].lower()
        in {
            "py",
            "go",
            "rb",
            "rs",
            "sh",
            "js",
            "c",
            "cpp",
            "java",
            "ts",
            "json",
            "xml",
            "csv",
            "md",
            "txt",
            "tsv",
            "sql",
            "log",
            "yml",
            "yaml",
            "png",
            "jpg",
            "zip",
            "pdf",
            "tar",
            "html",
            "bin",
            "out",
            "dat",
            "npy",
            "db",
            "gz",
            "toml",
            "xlsx",
            "jsonl",
            "conf",
            "ini",
        }
    } - IGNORE


def repetitions(text):
    # Max run of identical non-blank lines / adjacent multi-line blocks.
    ls = [s.strip() for s in text.splitlines() if s.strip()]
    best = (0, 0, 0)
    for size in range(1, min(len(ls) // 3, 12) + 1):
        run = 0
        for i in range(size, len(ls)):
            run = run + 1 if ls[i] == ls[i - size] else 0
            if run >= size * 2 and run % size == 0:
                block = " ".join(ls[i - size + 1 : i + 1])
                n = 1 + run // size
                best = max(
                    best,
                    (
                        (n - 1) * len(block),
                        n,
                        len(re.findall(r"[a-zA-Z]{3,}|[\u4e00-\u9fff]", block)),
                    ),
                )
    return best


def parse(ms, flags):
    idx = 0
    turns = []
    ops = {}
    steps = []
    for m in ms:
        if m["role"] == "assistant":
            turns.append(m.get("reasoning_content") or "")
            for c in m.get("tool_calls", []):
                f = c["function"]
                ops[c["id"]] = (len(turns), f["name"], json.loads(f["arguments"]))
        if m["role"] == "tool":
            t, n, a = ops.pop(m["tool_call_id"])
            steps.append((t, n, a, visible(m), bool(flags[idx]) if flags else False))
            idx += 1
    check(not ops and (not flags or idx == len(flags)))
    return turns, steps


def behavior(steps, turns, swe):
    marks = steps_profile(steps) if swe else {}
    w = set(marks.get("marks", {}).get("write", []))
    changed = {
        t for t, n, a, _, _ in steps if set(callspec(n, a)) & {"edit", "rewrite"}
    }
    first = last = err = fix = 0
    retest = cycle = False
    badturns = set()
    events = []
    seen = set()
    for j, (t, n, a, reply, error) in enumerate(steps):
        tags = set(callspec(n, a))
        cmd = str(a.get("command", ""))
        write = bool(tags & {"edit", "rewrite"})
        if write and not error:
            last = t
            first = first or t
            if err and err < t:
                fix = t
        if t not in changed and "test" in tags and 0 < last < t:
            retest = True
            cycle |= 0 < err < fix < t
            if prior.TEST_FAIL_RE.search(reply):
                err = t
        status = None
        if n == "shell" and reply.startswith("{"):
            try:
                payload = json.loads(reply)
            except ValueError:
                payload = {}
            if type(payload.get("status")) is int and isinstance(
                payload.get("output"), str
            ):
                status = payload["status"]
                reply = payload["output"]
        bad = error or bool(TRACE.search(reply)) or status not in (None, 0)
        if n in ("bash", "shell", "terminal", "execute"):
            bad |= bool(BAD.search(reply))
        # A write target is stronger evidence than an arbitrary filename in a shell script.
        test = bool(TEST.search(cmd))
        red_count = bool(
            prior.TEST_FAIL_RE.search(reply)
            or re.search(r"(?i)\b[1-9]\d* errors?\b", reply)
        )
        if (
            test
            and GREEN.search(reply)
            and not (
                red_count
                or error
                or status not in (None, 0)
                or re.search(r"(?im)^FAIL(?:ED)?\b|^panic:|^Traceback", reply)
            )
        ):
            # A clean test tally and exit take precedence over incidental log strings.
            bad = False
        green = bool(test and GREEN.search(reply) and not red_count and not bad)
        files = resources(n, a, cmd)
        mutation = write or bool(WRITE.search(cmd))
        observe = bool(n == "read" or OBS.search(cmd))
        assertion = bool(ASSERT.search(cmd) and not MASKED.search(cmd))
        sig = (n, digest(line(a)), digest(reply.encode()))
        if mutation and n in ("bash", "shell"):
            targets = re.findall(
                r"""(?:>{1,2}\s*|(?:open|Path)\(\s*['"])([\w./-]+)""", cmd
            )
            if targets:
                files &= {Path(f).name for f in targets}
        if bad:
            badturns.add(t)
        events.append(
            {
                "t": t,
                "status": status,
                "red_count": red_count,
                "n": n,
                "sig": sig,
                "bad": bad,
                "files": files,
                "write": mutation,
                "obs": observe,
                "test": test,
                "green": green,
                "assertion": assertion,
                "output": bool(reply.strip()),
                "impl": swe and "impl" in marks["events"][j][1],
                "repeat": sig in seen,
            }
        )
        seen.add(sig)
    if swe:
        check(changed == w)
        marks["thought"] = list(map(len, turns))
        strict = failed_test_window(marks) or {}
        strict_impl = failed_test_window(marks, anchor="impl") or {}
    else:
        strict = strict_impl = {}
    writes = {e["t"] for e in events if e["write"]}
    work = [e for e in events if e["write"] and not e["bad"]]
    impl = [e for e in work if e["impl"]]

    def independent(e):
        return e["t"] not in writes | badturns

    greens = [e for e in events if e["green"] and e["t"] not in changed | badturns]
    good = [e for e in greens if any(i["t"] < e["t"] for i in impl)]
    final_change = max((e["t"] for e in (impl if swe else work)), default=0)
    final_green = any(e["t"] > final_change for e in good)
    repaired = any(
        a["test"]
        and a["bad"]
        and a["red_count"]
        and a["t"] < i["t"] < g["t"]
        and a["sig"][:2] == g["sig"][:2]
        for a in events
        for i in impl
        for g in good
    )
    # Independent checks after work. Readback requires observed output on a shared target.
    verifies = []
    for e in events:
        t = e["t"]
        if not independent(e):
            continue
        earlier = [i for i in work if i["t"] < t]
        if not earlier:
            continue
        linked = any(e["files"] & i["files"] for i in earlier)
        if e["green"] or (e["assertion"] and linked):
            verifies.append((t, 2))
        elif linked and e["obs"] and e["output"]:
            verifies.append((t, 1))
    verified = max((level for t, level in verifies if t > final_change), default=0)
    last_check = max((t for t, _ in verifies), default=0)
    last_test = max((e["t"] for e in events if e["test"] and e["bad"]), default=0)
    late_test_error = bool(
        last_test and last_test >= max((e["t"] for e in good), default=0)
    )
    final_green = final_green and not late_test_error
    failed = [e for e in events if e["bad"]]
    recovered = []
    # Keep simple retry evidence for direct delivery separate from three-turn recovery.
    retry_checks = []
    checked_last = bool(verified and last_check > max(badturns, default=0))
    for a in failed:
        best = 0
        for b in events:
            if b["t"] <= a["t"] or b["bad"]:
                continue
            exact = a["sig"][:2] == b["sig"][:2]
            related = a["files"] & b["files"] and (
                a["write"]
                and b["write"]
                or a["test"]
                and b["green"]
                or not a["write"]
                and a["n"] == b["n"]
                and a["obs"]
                and b["obs"]
                and b["output"]
            )
            if not (exact or related):
                continue
            kind = 2 if exact else 1
            best = max(best, kind)
            if checked_last and b["t"] < last_check:
                retry_checks.append((a["t"], b["t"], last_check, kind))
        recovered.append(best)
    tail = max(
        [e["t"] for e in good] if swe and good else [t for t, _ in verifies] or [0]
    )
    return {
        "last_bad": bool(events and events[-1]["bad"]),
        "late_test_error": late_test_error,
        "passed_after_change": any(
            e["green"] and e["t"] > final_change for e in events
        ),
        "test_failed_count": [e["t"] for e in events if e["test"] and e["red_count"]],
        "test_passed_count": [e["t"] for e in events if e["green"]],
        "productive": len(
            {e["t"] for e in work if not e["repeat"]}
            | {e["t"] for e in greens}
            | {t for t, _ in verifies}
        ),
        "recovered_write": any(
            a["write"] and a["bad"] and k for a, k in zip(failed, recovered)
        ),
        "failed_writes": sum(e["write"] for e in failed),
        "last_status": events[-1]["status"] if events else None,
        "status_errors": sum(e["status"] not in (None, 0) for e in events),
        "last_error": max(badturns, default=0),
        "last_change": final_change,
        "checked_last": checked_last,
        "retry_checks": retry_checks,
        "last_test_error": last_test,
        "repeats_failed": max(Counter(e["sig"] for e in failed).values(), default=0),
        "edited": bool(first),
        "pre": sum(map(len, turns[: first - 1])) if first else 0,
        "retest": retest,
        "cycle": cycle,
        "strict": bool(strict.get("tested")),
        "impl_cycle": bool(strict_impl.get("tested")),
        "impl": bool(impl),
        "tested_green": bool(good),
        "final_green": final_green,
        "same_green": repaired,
        "green_turns": [e["t"] for e in good],
        "work": bool(work),
        "verified": verified,
        "checks": verifies,
        "mutations": sorted(writes),
        "failures": [e["t"] for e in failed],
        "recovery": recovered,
        "after": bool(failed and tail > max(badturns)),
        "tail": len(turns) - tail if tail else None,
        "repeat": sum(e["repeat"] for e in events),
        "stalled": sum(e["repeat"] and (e["bad"] or e["n"] == "read") for e in events),
    }


def assess(row, t, flags):
    ms = row["messages"]
    turns, steps = parse(ms, flags)
    check(len(turns) == t["parts"][0]["turns"] and ms[-1]["role"] == "assistant")
    ans = visible(ms[-1]).strip()
    check(ans)
    tb = [i for i, s in enumerate(steps, 1) if TRACE.search(s[3])]
    final_tb = bool(tb and tb[-1] == len(steps))
    fallback = {}
    if final_tb:
        fallback = {
            "prior_results": sum(
                bool(s[3].strip()) and not TRACE.search(s[3]) for s in steps[:-1]
            ),
            "partial": bool(steps[-1][3].split("Traceback")[0].strip()),
            "reason": len(turns[-1]),
            "equations": (turns[-1] + ans).count("="),
            "answer_eq": ans.count("="),
            "explicit": bool(
                re.search(r"(?i)by hand|manually|without|analytic|directly", turns[-1])
            ),
            "claim": bool(CLAIM.search(ans)),
            "thought_claim": bool(CLAIM.search(turns[-1])),
        }
    rep = max(map(repetitions, turns))
    # Only consecutive identical calls with identical observations in different turns.
    obs = [(n, digest(line(a)), digest(reply.encode())) for _, n, a, reply, _ in steps]
    streak = best = 0
    for i, s in enumerate(obs):
        streak = (
            streak + 1 if i and steps[i - 1][0] < steps[i][0] and s == obs[i - 1] else 1
        )
        best = max(best, streak)
    lines = Counter(
        s.strip() for t in turns for s in t.splitlines() if len(s.strip()) >= 80
    )
    prose = [
        (count, len(s))
        for s, count in lines.items()
        if count >= 3 and len(re.findall(r"[a-zA-Z]{3,}|[\u4e00-\u9fff]", s)) >= 10
    ]
    user = [m["content"] for m in ms if m["role"] == "user"]
    return dict(
        prompt=digest(line(user)),
        first_observation=obs[0][-1] if obs else None,
        first_action=obs[0][1] if obs else None,
        repeated_prose=max(prose, default=(0, 0)),
        repeated_chars=sum((n - 1) * k for n, k in prose),
        claims_success=bool(
            re.search(
                r"(?i)(?:all |the )?(?:tests?|checks?|assertions?|test suite|test cases?) (?:have |are |all )*(?:pass(?:ed|ing)?|successful|green)\b|\b[1-9]\d* passed\b|(?:测试|验证)(?:均|全部)?通过",
                ans,
            )
        ),
        caveat=bool(
            re.search(
                r"(?i)\b(?:error|failed|failures?|failing|could not|unable|cannot|unavailable|issue|not (?:run|tested)|unrelated|blocked|missing|baseline|pre-existing|preexisting|limitation|environment)\b|失败|报错|未通过|无法",
                ans,
            )
        ),
        completion=bool(
            re.search(
                r"(?i)\b(?:done|created|written|saved|completed|successfully|implemented|generated|verified|confirmed|passed|checked|fixed|produced|updated|modified|solved|finished|delivered|applied|resolved|installed|located|stored|ready|contains|now|available|added|wrote)\b|完成|已|生成|验证|修复",
                ans,
            )
        ),
        body=digest(line([ms, row.get("tools", [])])),
        n_images=sum(len(prior.content_image_urls(v)) for v in user),
        rc=sum(map(len, turns)),
        answer=len(ans),
        calls=len(steps),
        tool_turns=len({s[0] for s in steps}),
        errors=sum(flags),
        tb=tb,
        final_tb=final_tb,
        fallback=fallback,
        repetition=rep,
        streak=best,
        **behavior(steps, turns, t["category"] == "SWE"),
    )


def scan():
    os.umask(0o077)
    private(WORK)
    rows, ids, parents = supply()
    cfg = read(PARENT / "release.json")
    check(
        cfg["model"]["model"] == "google/gemini-4-carbon"
        and all(cfg[k] == v for k, v in verdict.binding(PARENT).items())
    )
    findings = read(PARENT / "findings.json")
    for key in ("audit", "review"):
        check(findings[key] == sha(PARENT / (key + ".json")))
    a = read(PARENT / "audit.json")
    hist = read(prior.V3_REVIEW)
    events = read(prior.V3_EVENTS)
    judge = read(PARENT / "judge/final.json")
    with prior.T24_REVIEW_CSV.open() as f:
        flagged = {
            r["id"]: [
                k
                for k in (
                    "review_bins1",
                    "failed_editor_calls1",
                    "traceback_turns1",
                    "same_input",
                )
                if r[k] and r[k] != "0"
            ]
            for r in csv.DictReader(f)
        }
    # Only use hashed membership from the native length index, never its trajectories.
    check(sha(prior.NV1_SAMPLE) == read(prior.NV1_LENGTHS)["index"])
    with prior.NV1_SAMPLE.open("rb") as f:
        common = {(t["item"], t["question"]) for t in map(json.loads, f)}
    out = []
    groups = defaultdict(list)
    for t in rows:
        groups[Path(parents[t["version"]]["root"]) / t["asset"] / t["file"]].append(t)
    for path, group in sorted(groups.items()):
        with path.open("rb") as f:
            for t in sorted(group, key=lambda t: t["offset"]):
                h = t["id"]
                f.seek(t["offset"])
                data = f.read(t["bytes"])
                check(digest(data) == t["sha256"])
                x = json.loads(data)
                check(
                    x["trajectory_id"] == h
                    and x["question_id"] == t["question"]
                    and a[h]["compact"] in ([], [len(x["messages"])])
                )
                check(
                    a[h]["stop"] == "stop"
                    and a[h]["item"] == t["item"]
                    and judge.get(h, {"action": "KEEP"})["action"] == "KEEP"
                )
                flags = events.get(h, [[]])[0]
                check(a[h]["errors"] == sum(flags))
                ctx = hist.get(h, {})
                high = "high_tool_error_rate_gt15pct" in ctx.get("checks", []) and bool(
                    ctx["context"].get("tool_success_after_error")
                )
                z = t["parts"][0]
                out.append(
                    dict(
                        id=h,
                        item=t["item"],
                        domain=t["category"],
                        base=h in ids,
                        common=(t["item"], t["question"]) in common,
                        full=z[F],
                        sup=z[S],
                        thought=z["thought"],
                        turns=z["turns"],
                        q=digest(t["question"].encode()),
                        terminal_cut=bool(a[h]["compact"]),
                        old_review=judge.get(h, {}).get("source"),
                        flags=ctx.get("checks", []),
                        watch=h in flagged or high,
                        t24=flagged.get(h),
                        high=high,
                        **assess(x, t, flags),
                    )
                )
    check(len({r["body"] for r in out}) == len(rows))
    out.sort(key=lambda r: r["id"])
    for b, n in [(True, 295), (False, 83)]:
        check(sum(r["watch"] and r["base"] == b for r in out) == n)
    check(sum(r["cycle"] and r["base"] and r["domain"] == "SWE" for r in out) == 83)
    check(sum(r["final_tb"] and r["item"] == "science_python" for r in out) == 14)
    path = WORK / "signals.jsonl"
    with path.with_suffix(".tmp").open("wb") as f:
        f.writelines(map(line, out))
    path.with_suffix(".tmp").replace(path)
    print(len(out), sha(path))


if __name__ == "__main__":
    scan()
