"""Aggregate verified Task-17 decisions. Run with --pilot to check the two controls offline."""

import argparse
import json
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "general-rollout"))
import capacity
from core import archive, campaign, decisions, ledger, timing
from core.diagnostics import distribution
from core.files import freeze, read, sha

LANES = ("kd", "suwen")
MODEL = "deepseek-v4.1-flash-1214"
JUDGE = "deepseek-v4.1-flash-1017"


def check(ok):
    if not ok:
        raise ValueError("Task-17 evidence mismatch")


def tokens(count, prompt, output, hit):
    if (
        not all(type(n) is int and n >= 0 for n in (prompt, output))
        or not prompt + output
    ):
        count["missing_usage"] += 1
        return
    count.update(calls_with_tokens=1, input=prompt, output=output)
    if type(hit) is int and 0 <= hit <= prompt:
        count.update(cached=hit, priced_input=prompt, priced_output=output)
    else:
        count["missing_cache"] += 1


def metering(batch, sample, row):
    raw = (
        archive.packet(batch, sample, "answer")
        / row["identity"]["run"]
        / "archive.json"
    ).read_bytes()
    check(sha(raw) == row["archive_sha256"])
    data = json.loads(raw)
    a, j = Counter(), Counter()
    replies = [v for k, v in data["wire"] if k == "abra.response"]
    a["delivered"] = int("answer" in row["delivery"])
    a["platform_failed"] = int("run.failed" in row["delivery"])
    a["step_limit"] = int(bool(data["receipt"].get("step_limit_reached")))
    a["timed_out"] = int(bool(data["receipt"].get("budget_exhausted")))
    a["usage_missing_trace"] = row["trace"]["missing_usage"]
    for k in ("started_ms", "answer_finished_ms"):
        row[k] = data["receipt"].get(k)
    for i, m in enumerate(data["assistants"]):
        check(m["model"] == MODEL and m["thinkingLevel"] == "max")
        u = m.get("usage") or {}
        prompt = [u.get(k) for k in ("input", "cacheRead", "cacheWrite")]
        observed = (
            sum(prompt) if all(type(v) is int and v >= 0 for v in prompt) else None
        )
        wire = replies[i] if i < len(replies) else {}
        if i >= len(replies):
            check(m["stopReason"] == "error" and (a["step_limit"] or a["timed_out"]))
            a["local_terminal_records"] += 1
            continue
        if m["stopReason"] == "error":
            a["error_turns"] += 1
            a["error_cases"] = 1
        ip, op = wire.get("prompt_tokens"), wire.get("completion_tokens")
        if ip is None or op is None:
            a["wire_usage_absent"] += 1
        if (ip is not None and ip != observed) or (
            op is not None and op != u.get("output")
        ):
            a["usage_conflict"] += 1
        tokens(
            a,
            ip if ip is not None else observed,
            op if op is not None else u.get("output"),
            u.get("cacheRead") if ip is None or ip == observed else None,
        )
    for file in (archive.material(batch, sample) / sample.path.name / "judge").glob(
        "[0-9]*.json"
    ):
        v = read(file)
        check(sha(file.read_bytes()) == row["evidence"][file.name])
        if "model" in v:
            check(v["model"] == JUDGE)
        u = v.get("usage") or {}
        hit = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
        if hit is None:
            hit = u.get("prompt_cache_hit_tokens", u.get("cached_tokens"))
        tokens(j, u.get("prompt_tokens"), u.get("completion_tokens"), hit)
    for key, count in (("answer", a), ("judge", j)):
        requests = row["http"][key]
        count["http_attempts"] += len(requests)
        count["http_success"] += sum(r.get("status") == 200 for r in requests)
        count["missing_status"] += sum(r.get("status") is None for r in requests)
        count["http_429"] += sum(r.get("status") == 429 for r in requests)
    for k, field in (("input", "inputTokens"), ("output", "outputTokens")):
        value = (row["usage"] or {}).get(field)
        if type(value) is int:
            a["platform_" + k] += value
            a[k + "_delta"] += value - a[k]
            a[k + "_mismatch_cases"] += value != a[k]
        else:
            a["missing_" + field] += 1
    return a, j


def summarize(rows):
    valid = [r for r in rows if r["score"] is not None]
    answer, judge = Counter(), Counter()
    for r in rows:
        answer.update(r["answer_meter"])
        judge.update(r["judge_meter"])
    estimated = (
        (answer["priced_input"] - answer["cached"]) * 0.30
        + answer["cached"] * 0.006
        + answer["priced_output"] * 1.20
    ) / 1e6
    return {
        "planned": len(rows),
        "scored": len(valid),
        "unresolved": len(rows) - len(valid),
        "complete": sum(r["complete"] for r in rows),
        "total": sum(r["score"] for r in valid),
        "full": sum(r["score"] == 1 for r in valid),
        "labels": Counter(r["result"]["label"] for r in valid),
        "secondary": {
            k: sum(r["result"][k] for r in valid if k in r["result"])
            for k in ("strict", "exact")
            if any(k in r["result"] for r in valid)
        },
        "stop": Counter(r["termination"] for r in rows),
        "issues": Counter(r["review"].get("issue") for r in rows if r["score"] is None),
        "run_seconds": distribution(
            [
                r["timing"]["runMs"] / 1000
                for r in rows
                if type(r["timing"].get("runMs")) is int
            ]
        ),
        "model_seconds": distribution(
            [
                r["usage"]["durationMs"] / 1000
                for r in rows
                if type((r["usage"] or {}).get("durationMs")) is int
            ]
        ),
        "answer": answer,
        "judge": judge,
        "estimated_usd": round(estimated, 8)
        if answer["priced_input"] or answer["priced_output"]
        else None,
    }


def overlap(rows, changed_ms):
    events = []
    for r in rows:
        start, end = r["started_ms"], r["answer_finished_ms"]
        if type(start) is int and type(end) is int and end > start > 0:
            events.extend([(start, 1), (end, -1)])
    busy = peak = before = after = 0
    peak_at = None
    for at, delta in sorted(events):
        if at >= changed_ms:
            after = max(after, busy)
        busy += delta
        if at < changed_ms:
            before = max(before, busy)
        else:
            after = max(after, busy)
        if busy > peak:
            peak = busy
            peak_at = datetime.fromtimestamp(at / 1000, UTC).isoformat()
    check(busy == 0)
    return {
        "timed": len(events) // 2,
        "missing": len(rows) - len(events) // 2,
        "peak": peak,
        "peak_at": peak_at,
        "before": before,
        "after": after,
        "first": datetime.fromtimestamp(min(events)[0] / 1000, UTC).isoformat()
        if events
        else None,
        "last": datetime.fromtimestamp(max(events)[0] / 1000, UTC).isoformat()
        if events
        else None,
        "span_seconds": (max(events)[0] - min(events)[0]) / 1000 if events else None,
    }


def collect(lane, pilot):
    root = ROOT / ("t17-" + lane)
    config = campaign.experiment(root)["config"]
    check(config["training"] == [] and config["judge"]["model"] == JUDGE)
    rows, material, periods = {}, {}, {}
    for suffix in ["pilot"] if pilot else ["pilot", "main"]:
        d = root / (root.name + "-" + suffix)
        samples = ledger.manifest(d, campaign.BASE, archived=True)
        final = decisions.effective(d, samples)
        check(final is not None)
        snapshots = d / "events.jsonl"
        with snapshots.open("rb") as f:
            ticks = timing.snapshots(f, snapshots.stat().st_size)
            first = last = next(ticks)
            reserved = first["reserved"].get("answer", 0)
            visible = (first.get("trace") or {}).get("visible")
            for last in ticks:
                reserved = max(reserved, last["reserved"].get("answer", 0))
                active = (last.get("trace") or {}).get("visible")
                if active is not None:
                    visible = max(active, visible or 0)
        periods[suffix] = {
            "elapsed_s": timing.seconds(last["at"]) - timing.seconds(first["at"]),
            "first": first["at"],
            "last": last["at"],
            "peak_reserved": reserved,
            "peak_visible": visible,
            "timeline": timing.timeline(d),
        }
        container_answers, verifications, answers = [], [], []
        for sample, row in final.items():
            check(sample not in rows and sample.index == 1 and row["archive_verified"])
            check(
                row["teacher"] == {"service": "ds_flash_1214_" + lane, "model": MODEL}
            )
            check(row["item"] == sample.dataset)
            material[sample] = samples[sample]
            row["answer_meter"], row["judge_meter"] = metering(d, sample, row)
            rows[sample] = row
            answers.append(
                {
                    "started_ms": min(
                        (a["started_ms"] for a in row["http"]["answer"]), default=None
                    ),
                    "answer_finished_ms": row["answer_finished_ms"],
                }
            )
            if samples[sample]["backend"] == "dind":
                container_answers.append(row)
            vf = d / sample.path / "verification.json"
            if vf.exists():
                check(
                    sample.dataset == "deepswe"
                    and row["evidence"][vf.name] == sha(vf.read_bytes())
                )
                verifications.append(read(vf)["observation"]["receipt"])
        change = timing.seconds(read(root / "capacity-change.json")["at"]) * 1000
        periods[suffix]["answer_intervals"] = overlap(answers, change)
        periods[suffix]["dind"] = {
            "answers": overlap(container_answers, change),
            "verify": overlap(verifications, change),
            "combined": overlap(container_answers + verifications, change),
        }
    summary = summarize(list(rows.values()))
    minutes = sum(p["elapsed_s"] for p in periods.values()) / 60
    summary["sampling_minutes"] = minutes
    summary["tpm"] = {k: summary["answer"][k] / minutes for k in ("input", "output")}
    if not any(p["answer_intervals"]["missing"] for p in periods.values()):
        solving_minutes = (
            sum(p["answer_intervals"]["span_seconds"] for p in periods.values()) / 60
        )
        summary["solving_minutes"] = solving_minutes
        summary["solving_tpm"] = {
            k: summary["answer"][k] / solving_minutes for k in ("input", "output")
        }
    summary["periods"] = periods
    return rows, material, summary


def audit_row(r):
    return {
        "identity": r["identity"],
        "metrics": {
            k: r["result"][k]
            for k in ("score", "strict", "exact")
            if k in (r["result"] or {})
        },
        "termination": r["termination"],
        "label": (r["result"] or {}).get("label"),
        "review": r["review"].get("issue"),
        "archive_sha256": r["archive_sha256"],
        "replay_verified": r["replay_verified"],
    }


def pair(pilot):
    return pair_collected(collect("kd", pilot), collect("suwen", pilot), pilot=pilot)


def pair_collected(kd_data, suwen_data, *, pilot=False):
    left, lm, kd = kd_data
    right, rm, suwen = suwen_data
    check(lm == rm and list(lm) == list(rm))
    check(len(lm) == (1 if pilot else 2679))
    for k in ("session", "task"):
        unique = {r["identity"][k] for group in (left, right) for r in group.values()}
        check(None not in unique and len(unique) == 2 * len(lm))
    check(
        not {r["identity"]["run"] for r in left.values()}
        & {r["identity"]["run"] for r in right.values()}
    )
    for s in lm:
        check(left[s]["case_sha256"] == right[s]["case_sha256"] == sha(s.case.encode()))
        for r in (left[s], right[s]):
            check(
                (r["replay_verified"] and r["score"] is not None)
                or (r["score"] is None and r["review"].get("issue"))
            )
    result = {
        "spot_checks": [],
        "kd": kd,
        "suwen": suwen,
        "items": {},
        "disagreements": [],
    }
    for name, meta in read(ROOT / "coverage.json")["items"].items():
        cases = [s for s in left if s.dataset == name]
        if not cases and pilot:
            continue
        if not pilot:
            ordered = json.dumps(
                [s.case for s in cases], separators=(",", ":"), ensure_ascii=False
            )
            check(
                len(cases) == meta["count"]
                and sha(ordered.encode()) == meta["order_sha256"]
            )
        paired = [
            s
            for s in cases
            if left[s]["score"] is not None and right[s]["score"] is not None
        ]
        both = [(left[s]["score"], right[s]["score"]) for s in paired]
        clean = [
            s
            for s in paired
            if all(
                x[s]["complete"] and not x[s]["answer_meter"]["error_cases"]
                for x in (left, right)
            )
        ]
        result["items"][name] = {
            "kd": summarize([left[s] for s in cases]),
            "suwen": summarize([right[s] for s in cases]),
            "paired": len(both),
            "higher_kd": sum(a > b for a, b in both),
            "higher_suwen": sum(a < b for a, b in both),
            "equal": sum(a == b for a, b in both),
            "signed_difference": sum(a - b for a, b in both),
            "paired_kd": sum(a for a, _ in both),
            "paired_suwen": sum(b for _, b in both),
            "clean_pairs": len(clean),
            "clean_kd": sum(left[s]["score"] for s in clean),
            "clean_suwen": sum(right[s]["score"] for s in clean),
        }
        if name in ("ifbench", "office"):
            key = "strict" if name == "ifbench" else "exact"
            values = [(left[s]["result"][key], right[s]["result"][key]) for s in paired]
            result["items"][name][key] = {
                "higher_kd": sum(a > b for a, b in values),
                "higher_suwen": sum(a < b for a, b in values),
                "equal": sum(a == b for a, b in values),
            }
        chosen = next((s for s in clean if left[s]["score"] != right[s]["score"]), None)
        chosen = chosen or (clean or paired or cases)[0]
        result["spot_checks"].append(
            {
                "dataset": name,
                "case_sha256": left[chosen]["case_sha256"],
                "sample": chosen.index,
                "kd": audit_row(left[chosen]),
                "suwen": audit_row(right[chosen]),
            }
        )
        for s in cases:
            a, b = left[s], right[s]

            def signature(r):
                return (
                    {
                        k: r["result"].get(k)
                        for k in ("score", "strict", "exact")
                        if k in r["result"]
                    }
                    if r["result"]
                    else None
                )

            if (
                signature(a) != signature(b)
                or a["score"] is None
                or (name == "aa" and a["result"]["label"] != b["result"]["label"])
            ):
                result["disagreements"].append(
                    dict(
                        dataset=name,
                        case_sha256=a["case_sha256"],
                        sample=s.index,
                        **{
                            lane: {
                                "identity": r["identity"],
                                "metrics": signature(r),
                                "label": (r["result"] or {}).get("label"),
                            }
                            for lane, r in zip(LANES, (a, b))
                        },
                    )
                )
    return result


if __name__ == "__main__":
    capacity.install()
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    data = pair(args.pilot)
    if not args.pilot:
        freeze(ROOT / "comparison.json", data)
    print(
        json.dumps(
            {
                name: {
                    k: row[k]
                    for k in (
                        "planned",
                        "scored",
                        "unresolved",
                        "complete",
                        "estimated_usd",
                    )
                }
                for name, row in data.items()
                if name in LANES
            }
        )
    )
