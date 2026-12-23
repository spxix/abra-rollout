"""Text-free risk review. Signal hits and confirmed exclusions are different records."""

import ast
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from training.reader import digest

from . import PIN, check, compact, read, save, sha, upstream


def examine(root):
    _, spot, _, _ = upstream()
    audit = read(root / "audit.json")
    flags = read(root / "events.json")
    # Enumerate check labels from the pinned implementation, including zero-hit checks.
    tree = ast.parse(Path(spot.__file__).read_text())
    checks = {
        n.args[1].value: {"tag": n.args[0].value, "hits": 0, "tracks": 0}
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "_sig"
        and isinstance(n.args[1], ast.Constant)
    }
    cases = {}
    totals = Counter()
    by_version = defaultdict(Counter)
    for e in read(root / "inputs/manifest.json")["parts"]:
        source = root / "stage" / e["file"]
        version = read(root / "inputs" / e["file"])["version"]
        with source.with_suffix(".jsonl").open("rb") as fp:
            for x in read(source)["tracks"]:
                if x["errors"]:
                    by_version[version].update(x["errors"].keys())
                    by_version[version]["any"] += 1
                if "audit" not in x:
                    continue
                a = audit[x["id"]]
                check(a == x["audit"])
                if not a["signals"]:
                    continue
                signals = set()
                for s in a["signals"]:
                    k = s["check"]
                    check(checks[k]["tag"] == s["tag"])
                    checks[k]["hits"] += 1
                    signals.add(k)
                for k in signals:
                    checks[k]["tracks"] += 1
                fp.seek(x["start"])
                payload = fp.read(x["size"])
                check(digest(payload) == x["digest"])
                turns = []
                for l in payload.split(b"\n")[:-1]:
                    row = json.loads(l)
                    ms = row["messages"]
                    if turns:
                        pos = next(
                            i
                            for i, m in enumerate(ms)
                            if m["role"] == "assistant" and not m.get("mask")
                        )
                        ms = ms[pos:]
                    turns.extend(ms)
                check(len(turns) == a["turns"])
                evidence = Counter()
                event = flags.get(a["id"])
                errors = iter(event[0]) if event else None
                failed = False
                for turn in turns:
                    if turn["role"] == "tool":
                        text = turn["content"]
                        if isinstance(text, list):
                            text = "".join(b.get("text", "") for b in text)
                        # Use the upstream regexes only to place its failures in time.
                        bad = (
                            (errors is not None and next(errors))
                            or spot._EXPLICIT_ERR_RE.search(text)
                            or spot._SOFT_ERR_RE.search(text)
                        )
                        if bad:
                            failed = True
                        elif failed:
                            evidence["tool_success_after_error"] = 1
                    if "residual_secret_token" in signals:
                        for match in spot._SECRET_RE.finditer(compact(turn)):
                            tail = match.string[match.end() :]
                            evidence[
                                "email_local_part"
                                if re.match(r"@[\w.-]+\.\w+", tail)
                                else "credential_review"
                            ] += 1
                    if turn["role"] != "assistant":
                        continue
                    rc = turn["reasoning_content"]
                    if spot._FAKE_SUMMARY_RE.search(rc) and re.search(
                        r"\b(i|we|my|our|let.s)\b", rc, re.IGNORECASE
                    ):
                        evidence["first_person_with_style_hit"] += 1
                    for field in ["content", "reasoning_content"]:
                        if spot._RAW_WIRE_PROTO_RE.search(turn[field]):
                            evidence["protocol_in_" + field] += 1
                        if spot._PSEUDO_SHELL_RE.search(turn[field]):
                            evidence["pseudo_in_" + field] += 1
                if "high_tool_error_rate_gt15pct" in signals:
                    totals["high_error_then_success"] += evidence[
                        "tool_success_after_error"
                    ]
                if "consecutive_tool_failure_streak_ge4" in signals:
                    totals["streak_and_recovery_in_track"] += evidence[
                        "tool_success_after_error"
                    ]
                if (
                    a["end"] == "assistant"
                    and a["answer_chars"]
                    and a["stop"] in ("stop", "end_turn")
                ):
                    evidence["complete_answer"] = 1
                cases[a["id"]] = {"checks": sorted(signals), "context": evidence}
                totals.update(evidence)
    result = {
        "upstream": PIN,
        "audit": sha(root / "audit.json"),
        "unique": len(audit),
        "flagged": len(cases),
        "evidence": totals,
        "checks": checks,
        "format_tracks": by_version,
    }
    save(root / "review.json", cases)
    result["review"] = sha(root / "review.json")
    save(root / "findings.json", result)
    print("review", len(cases), dict(totals), flush=True)
    return result
