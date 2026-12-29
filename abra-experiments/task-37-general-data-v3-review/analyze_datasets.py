"""Deep comparative audit of V3 (Carbon) vs Native V1 (1214 self-rollout) training trajectories.

Verifies SHA-256 of the sealed OCC per-sample manifests against lengths.json, joins exact
1214-tokenizer thought/supervision/full token counts, tool error flags (events.json),
and Task-24 / Task-29 quality-audit records, and computes anonymized per-source, per-domain,
and shared-question paired diagnostics in dataset_analysis.json.
"""

import csv
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "dataset_analysis.json"

sys.path.insert(0, str(ROOT / "abra-experiments/task-21-genv1-regression"))
from behavior import callspec

V3_JSONL = Path(
    "/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_2026_12_23_v3/general_2026_12_23_v3.jsonl"
)
V3_SAMPLE = ROOT / ".data/processed/task-29-general-rollout/occ/mixtures/2026-12-23-v3/sample.jsonl"
V3_LENGTHS = ROOT / "abra-experiments/task-29-general-rollout/checks/occ/lengths.json"
V3_EVENTS = ROOT / ".data/processed/task-29-general-rollout/occ/events.json"
V3_REVIEW = ROOT / ".data/processed/task-29-general-rollout/occ/review.json"
V3_STATS = ROOT / "data-recipes/general_2026_12_23_v3/statistics.json"

NV1_JSONL = Path(
    "/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_ds_flash_1214_native_2026_12_27_v1_0/general_ds_flash_1214_native_2026_12_27_v1_0.jsonl"
)
NV1_SAMPLE = ROOT / ".data/processed/task-33-deepseek-1214-v3-native-rollout/occ-v1/mixtures/2026-12-27-v1.0/sample.jsonl"
NV1_LENGTHS = ROOT / "abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/occ-v1/lengths.json"
NV1_EVENTS = ROOT / ".data/processed/task-33-deepseek-1214-v3-native-rollout/occ-v1/events.json"
NV1_STATS = ROOT / "data-recipes/general_ds_flash_1214_native_2026_12_27_v1_0/statistics.json"

T24_REVIEW_CSV = ROOT / "abra-experiments/task-24-gemini-audit/review.csv"

# Source -> (domain, origin_version) mapping matching data-recipes/general_2026_12_23_v3/statistics.json
DOMAIN_MAP = {
    "swe_gym": ("SWE", "V2"),
    "swe_rebench": ("SWE", "V1.1"),
    "swe_smith": ("SWE", "V2"),
    "smith": ("SWE", "V2"),
    "feature": ("SWE", "V2"),
    "featurebench": ("SWE", "V2"),
    "science_python": ("科学", "V1.1"),
    "science_open": ("科学", "V1.1"),
    "science_notools": ("科学", "V1.1"),
    "phys": ("科学", "V2"),
    "physreason": ("科学", "V2"),
    "scienceworld": ("科学", "V2"),
    "mechanics": ("科学", "V2"),
    "tmax": ("终端操作", "V1.1"),
    "nemotron_terminal": ("终端操作", "V2"),
    "nemotron": ("终端操作", "V2"),
    "lego": ("终端操作", "V2"),
    "openthoughts": ("终端操作", "V2"),
    "mathconstruct": ("数学", "V2"),
    "deepmath": ("数学", "V1.1"),
    "geometry": ("数学", "V2"),
    "sand_math": ("数学", "V2"),
    "sequor": ("指令与对话", "V2"),
    "nemotron_if": ("指令与对话", "V1.1"),
    "if_multi": ("指令与对话", "V1.1"),
    "ifevalg": ("指令与对话", "V1.1"),
    "collie": ("指令与对话", "V2"),
    "multi_if": ("指令与对话", "V2"),
    "arena": ("指令与对话", "V1.1"),
    "dr_tulu2_web": ("检索", "V1.1"),
    "dr_web": ("检索", "V1.1"),
    "finqa": ("检索", "V2"),
    "dr_tulu2_finance": ("检索", "V1.1"),
    "dr_finance": ("检索", "V1.1"),
    "tatqa": ("检索", "V2"),
    "hotpot": ("检索", "V2"),
    "orbit": ("检索", "V2"),
    "deepcoder": ("算法编程", "V1.1"),
    "bigcodebench": ("算法编程", "V2"),
    "bigcode": ("算法编程", "V2"),
    "kodcode": ("算法编程", "V2"),
    "contests": ("算法编程", "V2"),
    "office_rl": ("办公", "V2"),
    "workplace": ("办公", "V1.1"),
    "appworld": ("办公", "V2"),
    "sheetcopilot": ("办公", "V2"),
}

SELF_DOUBT_RE = re.compile(
    r"\b(wait|actually|hold on|let me double[- ]?check|let me re[- ]?check|let me check again|wait a second|hmm)\b",
    re.IGNORECASE,
)
TEST_FAIL_RE = re.compile(
    r"(?i)\b(?:[1-9]\d* failed|failures?\s*[:=]\s*[1-9]\d*)\b"
)
TRACEBACK_RE = re.compile(r"(?m)^Traceback \(most recent call last\):")
SHORT_RETRIEVAL_ITEMS = frozenset(("finqa", "tatqa", "hotpot", "orbit"))


def content_text(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    parts.append(part.get("text") or "")
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return ""


def content_image_urls(content):
    if isinstance(content, list):
        return [
            (part.get("image_url") or {}).get("url") or ""
            for part in content
            if isinstance(part, dict) and part.get("type") == "image_url"
        ]
    return []


def dist(vals):
    v = sorted(x for x in vals if x is not None)
    if not v:
        return dict(n=0, mean=None, p50=None, p90=None, p95=None, max=None)
    n = len(v)
    return dict(
        n=n,
        mean=round(sum(v) / n, 2),
        p50=round(float(median(v)), 2),
        p90=round(float(v[math.ceil(0.90 * n) - 1]), 2),
        p95=round(float(v[math.ceil(0.95 * n) - 1]), 2),
        max=round(float(v[-1]), 2),
    )


def parse_args(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}


def load_verified_manifest(sample_path: Path, lengths_path: Path):
    raw = sample_path.read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    expected_sha = json.loads(lengths_path.read_text())["index"]
    if actual_sha != expected_sha:
        raise ValueError(f"SHA mismatch for {sample_path}: {actual_sha} != {expected_sha}")
    by_id = {}
    for line in raw.splitlines():
        row = json.loads(line)
        parts = row["parts"]
        row["_thought_tokens"] = sum(p["thought"] for p in parts)
        row["_supervision_tokens"] = sum(p["supervision_tokens"] for p in parts)
        row["_full_tokens"] = sum(p["full_tokens"] for p in parts)
        row["_occ_turns"] = sum(p["turns"] for p in parts)
        row["_occ_images"] = sum(p["images"] for p in parts)
        by_id[row["id"]] = row
    return by_id


def analyze_corpus(jsonl_path: Path, sample_path: Path, lengths_path: Path, events_path: Path, name: str):
    print(f"Scanning {name}: {jsonl_path}...", flush=True)
    manifest = load_verified_manifest(sample_path, lengths_path)
    events = json.loads(events_path.read_text())
    rows_by_item = defaultdict(list)
    by_pair_key = {}
    all_rows = []
    unknown_items = set()

    with jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            tid = rec.get("trajectory_id") or rec.get("id")
            m = manifest[tid]
            meta = rec.get("metadata") or {}
            item = meta.get("item") or m["item"]
            if item not in DOMAIN_MAP:
                unknown_items.add(item)

            tool_err_flags = (events.get(tid) or [[], []])[0]
            msgs = rec.get("messages") or []
            tools_declared = rec.get("tools") or []
            tools_declared_count = len(tools_declared)

            sys_user_chars = 0
            initial_user_chars = 0
            seen_assistant = False
            n_user_turns = 0
            image_urls = []
            user_image_urls = []
            tool_image_urls = []

            n_asst = 0
            n_tool_turns = 0
            n_single_call_turns = 0
            n_multi_call_turns = 0
            n_total_calls = 0
            tool_name_counts = Counter()

            total_reasoning_chars = 0
            total_content_chars = 0
            tool_turn_reasoning_chars = []
            final_content_chars = 0
            final_reasoning_chars = 0
            doubt_hits = 0

            # Task-21 bash-aware first edit & Task-29 fail->fix->retest tracking
            turn_reasoning_chars = []
            actions = {}
            first_edit_turn = None
            last_write = 0
            last_error = 0
            last_edit = 0
            has_modified = False
            has_retest = False
            has_fail_fix_retest = False
            has_git_commit = False

            # Python traceback detection (Task-24 corpus.py#L265 rule)
            tool_idx = 0
            has_traceback = False
            last_tool_traceback = False

            for msg in msgs:
                role = msg.get("role")
                c = msg.get("content")
                txt = content_text(c)
                clen = len(txt)
                urls = content_image_urls(c)
                if urls:
                    image_urls.extend(urls)
                    if role == "user":
                        user_image_urls.extend(urls)
                    elif role == "tool":
                        tool_image_urls.extend(urls)

                if role == "system":
                    sys_user_chars += clen
                    if not seen_assistant:
                        initial_user_chars += clen
                elif role == "user":
                    n_user_turns += 1
                    sys_user_chars += clen
                    if not seen_assistant:
                        initial_user_chars += clen
                elif role == "assistant":
                    seen_assistant = True
                    n_asst += 1
                    rc = msg.get("reasoning_content") or ""
                    rlen = len(rc)
                    turn_reasoning_chars.append(rlen)
                    total_reasoning_chars += rlen
                    total_content_chars += clen
                    if rc:
                        doubt_hits += len(SELF_DOUBT_RE.findall(rc))

                    tcs = msg.get("tool_calls") or []
                    if tcs:
                        n_tool_turns += 1
                        k = len(tcs)
                        n_total_calls += k
                        if k == 1:
                            n_single_call_turns += 1
                        else:
                            n_multi_call_turns += 1
                        tool_turn_reasoning_chars.append(rlen)
                        ops = []
                        for tc in tcs:
                            fn = tc.get("function") or {}
                            tname = fn.get("name") or ""
                            tool_name_counts[tname] += 1
                            args = parse_args(fn.get("arguments"))
                            tags = set(callspec(tname, args))
                            if "commit" in tags:
                                has_git_commit = True
                            ops.append((tc.get("id"), tags))
                        changed = any(tags & {"edit", "rewrite"} for _, tags in ops)
                        for cid, tags in ops:
                            actions[cid] = (n_asst, changed, tags)
                    else:
                        final_content_chars = clen
                        final_reasoning_chars = rlen
                elif role == "tool":
                    is_err = bool(tool_err_flags[tool_idx]) if tool_idx < len(tool_err_flags) else False
                    tool_idx += 1
                    tb = bool(TRACEBACK_RE.search(txt))
                    if tb:
                        has_traceback = True
                    last_tool_traceback = tb
                    cid = msg.get("tool_call_id")
                    if cid in actions:
                        t, changed, tags = actions.pop(cid)
                        if tags & {"edit", "rewrite"} and not is_err:
                            last_write = t
                            has_modified = True
                            if first_edit_turn is None:
                                first_edit_turn = t
                            if last_error and last_error < t:
                                last_edit = t
                        if not changed and "test" in tags and 0 < last_write < t:
                            has_retest = True
                            if last_error and last_error < last_edit < t:
                                has_fail_fix_retest = True
                            if TEST_FAIL_RE.search(txt):
                                last_error = t

            if first_edit_turn is not None:
                reasoning_before_edit = sum(turn_reasoning_chars[: first_edit_turn - 1])
                reasoning_after_edit = sum(turn_reasoning_chars[first_edit_turn - 1 :])
            else:
                reasoning_before_edit = total_reasoning_chars
                reasoning_after_edit = 0

            row = dict(
                tid=tid,
                item=item,
                question=m["question"],
                domain=DOMAIN_MAP.get(item, ("其他", "unknown"))[0],
                origin=DOMAIN_MAP.get(item, ("其他", "unknown"))[1],
                thought_tokens=m["_thought_tokens"],
                supervision_tokens=m["_supervision_tokens"],
                full_tokens=m["_full_tokens"],
                tools_declared_count=tools_declared_count,
                has_tools_declared=tools_declared_count > 0,
                sys_user_chars=sys_user_chars,
                initial_user_chars=initial_user_chars,
                n_user_turns=n_user_turns,
                image_urls=image_urls,
                user_image_count=len(user_image_urls),
                tool_image_count=len(tool_image_urls),
                n_asst=n_asst,
                n_tool_turns=n_tool_turns,
                n_single_call_turns=n_single_call_turns,
                n_multi_call_turns=n_multi_call_turns,
                n_total_calls=n_total_calls,
                tool_name_counts=dict(tool_name_counts),
                total_reasoning_chars=total_reasoning_chars,
                total_content_chars=total_content_chars,
                final_content_chars=final_content_chars,
                final_reasoning_chars=final_reasoning_chars,
                mean_tool_turn_reasoning=round(
                    sum(tool_turn_reasoning_chars) / len(tool_turn_reasoning_chars), 2
                )
                if tool_turn_reasoning_chars
                else None,
                first_edit_turn=first_edit_turn,
                reasoning_before_edit=reasoning_before_edit,
                reasoning_after_edit=reasoning_after_edit,
                has_modified=has_modified,
                has_retest=has_retest,
                has_fail_fix_retest=has_fail_fix_retest,
                has_git_commit=has_git_commit,
                has_traceback=has_traceback,
                last_tool_traceback=last_tool_traceback,
                doubt_hits=doubt_hits,
            )
            rows_by_item[item].append(row)
            by_pair_key[(item, m["question"])] = row
            all_rows.append(row)

    assert len(all_rows) == len(manifest), f"Row count mismatch: {len(all_rows)} != {len(manifest)}"
    if unknown_items:
        print(f"  Note: unmapped items in {name}: {sorted(unknown_items)}")

    def agg(lst):
        n = len(lst)
        tot_sup = sum(x["supervision_tokens"] for x in lst)
        tot_full = sum(x["full_tokens"] for x in lst)
        tot_thought = sum(x["thought_tokens"] for x in lst)
        tot_tool_turns = sum(x["n_tool_turns"] for x in lst)
        tot_single = sum(x["n_single_call_turns"] for x in lst)
        tot_calls = sum(x["n_total_calls"] for x in lst)
        tool_counts = Counter()
        all_img_urls = []
        for x in lst:
            tool_counts.update(x["tool_name_counts"])
            all_img_urls.extend(x["image_urls"])
        declared = [x for x in lst if x["has_tools_declared"]]
        zero_call_when_declared = sum(1 for x in declared if x["n_total_calls"] == 0)
        edited = [x for x in lst if x["first_edit_turn"] is not None]
        tot_r = sum(x["total_reasoning_chars"] for x in lst)
        tot_doubt = sum(x["doubt_hits"] for x in lst)
        gt131k = [x for x in lst if x["full_tokens"] > 131072]
        short_ans = [x for x in lst if x["final_content_chars"] < 20]
        return dict(
            n=n,
            supervision_tokens=tot_sup,
            full_tokens=tot_full,
            thought_tokens=dist([x["thought_tokens"] for x in lst]),
            supervision_tokens_dist=dist([x["supervision_tokens"] for x in lst]),
            full_tokens_dist=dist([x["full_tokens"] for x in lst]),
            thought_30k_80k_n=sum(1 for x in lst if 30000 <= x["thought_tokens"] <= 80000),
            thought_gt_40k_n=sum(1 for x in lst if x["thought_tokens"] > 40000),
            thought_gt_60k_n=sum(1 for x in lst if x["thought_tokens"] > 60000),
            full_gt_131k_n=len(gt131k),
            full_gt_131k_sup_tokens=sum(x["supervision_tokens"] for x in gt131k),
            full_gt_131k_sup_pct=round(100.0 * sum(x["supervision_tokens"] for x in gt131k) / max(1, tot_sup), 2),
            image_refs=len(all_img_urls),
            unique_images=len(set(all_img_urls)),
            user_image_tracks=sum(1 for x in lst if x["user_image_count"] > 0),
            user_multi_image_tracks=sum(1 for x in lst if x["user_image_count"] > 1),
            tool_image_refs=sum(x["tool_image_count"] for x in lst),
            tools_declared_n=len(declared),
            tools_declared_max=max((x["tools_declared_count"] for x in lst), default=0),
            zero_call_when_declared_n=zero_call_when_declared,
            zero_call_when_declared_pct=round(100.0 * zero_call_when_declared / max(1, len(declared)), 2)
            if declared
            else None,
            initial_user_chars=dist([x["initial_user_chars"] for x in lst]),
            sys_user_chars=dist([x["sys_user_chars"] for x in lst]),
            initial_user_gt_10k=sum(1 for x in lst if x["initial_user_chars"] > 10000),
            initial_user_gt_20k=sum(1 for x in lst if x["initial_user_chars"] > 20000),
            sys_user_gt_20k=sum(1 for x in lst if x["sys_user_chars"] > 20000),
            asst_turns=dist([x["n_asst"] for x in lst]),
            turns_eq_3_n=sum(1 for x in lst if x["n_asst"] == 3),
            calls=dist([x["n_total_calls"] for x in lst]),
            tot_tool_turns=tot_tool_turns,
            calls_per_tool_turn=round(tot_calls / tot_tool_turns, 3) if tot_tool_turns else None,
            single_call_turn_pct=round(100.0 * tot_single / tot_tool_turns, 2) if tot_tool_turns else None,
            total_reasoning_chars=dist([x["total_reasoning_chars"] for x in lst]),
            final_content_chars=dist([x["final_content_chars"] for x in lst]),
            final_empty_n=sum(1 for x in lst if x["final_content_chars"] == 0),
            final_lt_20_n=len(short_ans),
            final_lt_20_pct=round(100.0 * len(short_ans) / n, 2),
            final_lt_20_sup_pct=round(100.0 * sum(x["supervision_tokens"] for x in short_ans) / max(1, tot_sup), 2),
            reasoning_gt_60k_chars=sum(1 for x in lst if x["total_reasoning_chars"] > 60000),
            doubt_per_10k_chars=round(10000.0 * tot_doubt / max(1, tot_r), 2),
            doubt_per_10k_thought_tokens=round(10000.0 * tot_doubt / max(1, tot_thought), 2),
            edited_n=len(edited),
            fail_fix_retest_n=sum(1 for x in lst if x["has_fail_fix_retest"]),
            fail_fix_retest_gt131k_n=sum(1 for x in lst if x["has_fail_fix_retest"] and x["full_tokens"] > 131072),
            git_commit_n=sum(1 for x in lst if x["has_git_commit"]),
            read_share_pct=round(100.0 * tool_counts.get("read", 0) / max(1, tot_calls), 2) if tot_calls else None,
            bash_share_pct=round(100.0 * tool_counts.get("bash", 0) / max(1, tot_calls), 2) if tot_calls else None,
            reasoning_before_edit_share_pct=round(
                100.0
                * sum(x["reasoning_before_edit"] for x in edited)
                / max(1, sum(x["reasoning_before_edit"] + x["reasoning_after_edit"] for x in edited)),
                2,
            )
            if edited
            else None,
            called_tracks_n=sum(1 for x in lst if x["n_total_calls"] > 0),
            traceback_tracks_n=sum(1 for x in lst if x["has_traceback"]),
            last_tool_traceback_n=sum(1 for x in lst if x["last_tool_traceback"]),
            top_tools=dict(tool_counts.most_common(6)),
        )

    by_source = {}
    by_domain = defaultdict(list)
    by_origin = defaultdict(list)
    for item, lst in sorted(rows_by_item.items()):
        dom, origin = DOMAIN_MAP.get(item, ("其他", "unknown"))
        by_source[item] = dict(domain=dom, origin=origin, **agg(lst))
        by_domain[dom].extend(lst)
        by_origin[origin].extend(lst)

    return dict(
        summary=dict(
            total=agg(all_rows),
            by_origin={k: agg(v) for k, v in sorted(by_origin.items())},
            by_domain={k: agg(v) for k, v in sorted(by_domain.items())},
            by_source=by_source,
        ),
        rows=all_rows,
        by_pair_key=by_pair_key,
    )


def compute_paired_and_audits(v3, nv1):
    v3_map = v3["by_pair_key"]
    nv1_map = nv1["by_pair_key"]
    common_keys = sorted(set(v3_map) & set(nv1_map))
    v3_only_keys = sorted(set(v3_map) - set(nv1_map))

    assert len(common_keys) == len(nv1_map), "All Native V1 questions should be inside V3"

    paired = dict(
        common_n=len(common_keys),
        v3_only_n=len(v3_only_keys),
        by_domain={},
        by_source={},
    )

    def summarize_pair(keys):
        v_rows = [v3_map[k] for k in keys]
        n_rows = [nv1_map[k] for k in keys]
        v_sup = sum(x["supervision_tokens"] for x in v_rows)
        n_sup = sum(x["supervision_tokens"] for x in n_rows)
        v_30_80 = {k for k in keys if 30000 <= v3_map[k]["thought_tokens"] <= 80000}
        n_30_80 = {k for k in keys if 30000 <= nv1_map[k]["thought_tokens"] <= 80000}
        v_gt40 = {k for k in keys if v3_map[k]["thought_tokens"] > 40000}
        n_gt40 = {k for k in keys if nv1_map[k]["thought_tokens"] > 40000}

        both_edited = [k for k in keys if v3_map[k]["first_edit_turn"] is not None and nv1_map[k]["first_edit_turn"] is not None]
        v_pre = (
            round(
                100.0
                * sum(v3_map[k]["reasoning_before_edit"] for k in both_edited)
                / max(1, sum(v3_map[k]["reasoning_before_edit"] + v3_map[k]["reasoning_after_edit"] for k in both_edited)),
                2,
            )
            if both_edited
            else None
        )
        n_pre = (
            round(
                100.0
                * sum(nv1_map[k]["reasoning_before_edit"] for k in both_edited)
                / max(1, sum(nv1_map[k]["reasoning_before_edit"] + nv1_map[k]["reasoning_after_edit"] for k in both_edited)),
                2,
            )
            if both_edited
            else None
        )

        def call_stats(rows):
            tt = sum(x["n_tool_turns"] for x in rows)
            tc = sum(x["n_total_calls"] for x in rows)
            ts = sum(x["n_single_call_turns"] for x in rows)
            return dict(
                calls_per_turn=round(tc / tt, 3) if tt else None,
                single_call_pct=round(100.0 * ts / tt, 2) if tt else None,
            )

        return dict(
            n=len(keys),
            v3_sup_tokens=v_sup,
            nv1_sup_tokens=n_sup,
            v3_sup_mean=round(v_sup / len(keys), 2) if keys else None,
            nv1_sup_mean=round(n_sup / len(keys), 2) if keys else None,
            sup_ratio_v3_over_nv1=round(v_sup / n_sup, 3) if n_sup else None,
            nv1_share_when_equal_count_pct=round(100.0 * n_sup / max(1, v_sup + n_sup), 2),
            v3_thought=dist([x["thought_tokens"] for x in v_rows]),
            nv1_thought=dist([x["thought_tokens"] for x in n_rows]),
            v3_thought_30k_80k=len(v_30_80),
            nv1_thought_30k_80k=len(n_30_80),
            nv1_new_unique_30k_80k=len(n_30_80 - v_30_80),
            v3_thought_gt60k=sum(1 for x in v_rows if x["thought_tokens"] > 60000),
            nv1_thought_gt60k=sum(1 for x in n_rows if x["thought_tokens"] > 60000),
            nv1_new_unique_gt40k=len(n_gt40 - v_gt40),
            v3_turns_p50=dist([x["n_asst"] for x in v_rows])["p50"],
            nv1_turns_p50=dist([x["n_asst"] for x in n_rows])["p50"],
            v3_calls=call_stats(v_rows),
            nv1_calls=call_stats(n_rows),
            both_edited_n=len(both_edited),
            v3_pre_edit_share_pct=v_pre,
            nv1_pre_edit_share_pct=n_pre,
            v3_fail_fix_retest_n=sum(1 for x in v_rows if x["has_fail_fix_retest"]),
            nv1_fail_fix_retest_n=sum(1 for x in n_rows if x["has_fail_fix_retest"]),
            v3_doubt_per_10k_chars=round(10000.0 * sum(x["doubt_hits"] for x in v_rows) / max(1, sum(x["total_reasoning_chars"] for x in v_rows)), 2),
            nv1_doubt_per_10k_chars=round(10000.0 * sum(x["doubt_hits"] for x in n_rows) / max(1, sum(x["total_reasoning_chars"] for x in n_rows)), 2),
            v3_doubt_per_10k_thought_tokens=round(10000.0 * sum(x["doubt_hits"] for x in v_rows) / max(1, sum(x["thought_tokens"] for x in v_rows)), 2),
            nv1_doubt_per_10k_thought_tokens=round(10000.0 * sum(x["doubt_hits"] for x in n_rows) / max(1, sum(x["thought_tokens"] for x in n_rows)), 2),
        )

    dom_keys = defaultdict(list)
    src_keys = defaultdict(list)
    for k in common_keys:
        dom_keys[v3_map[k]["domain"]].append(k)
        src_keys[k[0]].append(k)
    for d, ks in sorted(dom_keys.items()):
        paired["by_domain"][d] = summarize_pair(ks)
    for s, ks in sorted(src_keys.items()):
        paired["by_source"][s] = summarize_pair(ks)

    # V3-only SWE stats (125 tracks not retained in Native V1)
    v3_only_swe = [v3_map[k] for k in v3_only_keys if v3_map[k]["domain"] == "SWE"]
    paired["v3_only_swe"] = dict(
        n=len(v3_only_swe),
        sup_tokens=sum(x["supervision_tokens"] for x in v3_only_swe),
        sup_mean=round(sum(x["supervision_tokens"] for x in v3_only_swe) / max(1, len(v3_only_swe)), 2),
    )

    # SWE-Gym turn split (>52 vs <=52) for fail->fix->retest risk
    swe_gym_rows = [x for x in v3["rows"] if x["item"] == "swe_gym"]
    gt52 = [x for x in swe_gym_rows if x["n_asst"] > 52]
    le52 = [x for x in swe_gym_rows if x["n_asst"] <= 52]
    paired["swe_gym_turn_split"] = dict(
        gt52_n=len(gt52),
        gt52_fail_fix_retest=sum(1 for x in gt52 if x["has_fail_fix_retest"]),
        le52_n=len(le52),
        le52_fail_fix_retest=sum(1 for x in le52 if x["has_fail_fix_retest"]),
    )

    # Mixture weight table from official statistics.json
    v3_st = json.loads(V3_STATS.read_text())
    nv1_st = json.loads(NV1_STATS.read_text())
    v3_tot = v3_st["totals"]["supervision_tokens"]
    nv1_tot = nv1_st["totals"]["supervision_tokens"]
    v3_n = v3_st["totals"]["tracks"]
    nv1_n = nv1_st["totals"]["tracks"]
    v3_sci = v3_st["categories"]["科学"]["supervision_tokens"]
    v3_swe = v3_st["categories"]["SWE"]["supervision_tokens"]
    nv1_sci = nv1_st["categories"]["科学"]["supervision_tokens"]
    nv1_swe = nv1_st["categories"]["SWE"]["supervision_tokens"]
    # Equal-count random draw uses mean supervision per track in each corpus
    eq_tot_mean = (v3_tot / v3_n) + (nv1_tot / nv1_n)
    eq_sci_mean = (v3_sci / v3_n) + (nv1_sci / nv1_n)
    eq_swe_mean = (v3_swe / v3_n) + (nv1_swe / nv1_n)
    paired["mixture_weights"] = dict(
        v3_alone=dict(tokens=v3_tot, science_pct=round(100.0 * v3_sci / v3_tot, 2), swe_pct=round(100.0 * v3_swe / v3_tot, 2)),
        nv1_alone=dict(tokens=nv1_tot, science_pct=round(100.0 * nv1_sci / nv1_tot, 2), swe_pct=round(100.0 * nv1_swe / nv1_tot, 2)),
        concat_1_to_1=dict(
            tokens=v3_tot + nv1_tot,
            science_pct=round(100.0 * (v3_sci + nv1_sci) / (v3_tot + nv1_tot), 2),
            swe_pct=round(100.0 * (v3_swe + nv1_swe) / (v3_tot + nv1_tot), 2),
        ),
        half_half_tokens=dict(
            science_pct=round(50.0 * (v3_sci / v3_tot + nv1_sci / nv1_tot), 2),
            swe_pct=round(50.0 * (v3_swe / v3_tot + nv1_swe / nv1_tot), 2),
        ),
        equal_count_draw=dict(
            science_pct=round(100.0 * eq_sci_mean / eq_tot_mean, 2),
            swe_pct=round(100.0 * eq_swe_mean / eq_tot_mean, 2),
        ),
    )

    # Retrieval short-source dilution exact math
    short_ret_rows = [x for x in v3["rows"] if x["item"] in SHORT_RETRIEVAL_ITEMS]
    ret_sup = v3["summary"]["by_domain"]["检索"]["supervision_tokens"]
    dr_web_sup = v3["summary"]["by_source"]["dr_tulu2_web"]["supervision_tokens"]
    short_ret_sup = sum(x["supervision_tokens"] for x in short_ret_rows)
    paired["short_retrieval"] = dict(
        n=len(short_ret_rows),
        turns_eq_3_n=sum(1 for x in short_ret_rows if x["n_asst"] == 3),
        turns_4_to_6_n=sum(1 for x in short_ret_rows if 4 <= x["n_asst"] <= 6),
        sup_tokens=short_ret_sup,
        pct_of_retrieval_tracks=round(100.0 * len(short_ret_rows) / v3["summary"]["by_domain"]["检索"]["n"], 2),
        pct_of_retrieval_sup=round(100.0 * short_ret_sup / ret_sup, 2),
        pct_of_v3_sup=round(100.0 * short_ret_sup / v3_tot, 2),
        dr_web_pct_in_v3=round(100.0 * dr_web_sup / v3_tot, 2),
        dr_web_pct_if_all_4_dropped=round(100.0 * dr_web_sup / (v3_tot - short_ret_sup), 2),
    )

    # Task-24 review.csv overlap with final V3
    v3_by_tid = {x["tid"]: x for x in v3["rows"]}
    t24_overlap = []
    t24_cats = Counter()
    with T24_REVIEW_CSV.open("r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["id"] in v3_by_tid:
                t24_overlap.append(v3_by_tid[r["id"]])
                if (r.get("review_bins1") or "").strip():
                    t24_cats["rule_guessing_signal"] += 1
                if (r.get("traceback_turns1") or "").strip():
                    t24_cats["python_traceback"] += 1
                if (r.get("failed_editor_calls1") or "").strip():
                    t24_cats["failed_editor_calls"] += 1
                if str(r.get("same_input") or "0").strip() == "1":
                    t24_cats["same_input_duplicate"] += 1
    t24_sup = sum(x["supervision_tokens"] for x in t24_overlap)

    # Task-29 review.json high_error_then_success overlap with final V3
    v3_rev = json.loads(V3_REVIEW.read_text())
    het_domains = Counter()
    het_sources = Counter()
    het_ids = set()
    for tid, row in v3_by_tid.items():
        info = v3_rev.get(tid) or {}
        if "high_tool_error_rate_gt15pct" in (info.get("checks") or []) and (
            info.get("context") or {}
        ).get("tool_success_after_error"):
            het_ids.add(tid)
            het_domains[row["domain"]] += 1
            het_sources[row["item"]] += 1

    t24_overlap_ids = {x["tid"] for x in t24_overlap}
    sp_last_tb_ids = {
        x["tid"] for x in v3["rows"] if x["item"] == "science_python" and x["last_tool_traceback"]
    }
    paired["quality_audits"] = dict(
        task24_in_v3_n=len(t24_overlap),
        task24_in_v3_sup_tokens=t24_sup,
        task24_in_v3_sup_pct=round(100.0 * t24_sup / v3_tot, 2),
        task24_categories=dict(t24_cats),
        task29_high_error_then_success_in_v3_n=len(het_ids),
        task24_task29_overlap_n=len(t24_overlap_ids & het_ids),
        task24_task29_union_n=len(t24_overlap_ids | het_ids),
        task29_high_error_then_success_by_domain=dict(het_domains),
        task29_high_error_then_success_by_source=dict(het_sources),
        v3_science_python_tracebacks=dict(
            called_n=v3["summary"]["by_source"]["science_python"]["called_tracks_n"],
            traceback_n=v3["summary"]["by_source"]["science_python"]["traceback_tracks_n"],
            last_tool_traceback_n=v3["summary"]["by_source"]["science_python"]["last_tool_traceback_n"],
            last_tool_traceback_in_task24_n=len(sp_last_tb_ids & t24_overlap_ids),
        ),
        v3_mechanics_tracebacks=dict(
            called_n=v3["summary"]["by_source"]["mechanics"]["called_tracks_n"],
            traceback_n=v3["summary"]["by_source"]["mechanics"]["traceback_tracks_n"],
            last_tool_traceback_n=v3["summary"]["by_source"]["mechanics"]["last_tool_traceback_n"],
        ),
    )
    return paired


def main():
    v3 = analyze_corpus(V3_JSONL, V3_SAMPLE, V3_LENGTHS, V3_EVENTS, "V3")
    nv1 = analyze_corpus(NV1_JSONL, NV1_SAMPLE, NV1_LENGTHS, NV1_EVENTS, "NativeV1")
    paired = compute_paired_and_audits(v3, nv1)

    v3_st = json.loads(V3_STATS.read_text())
    nv1_st = json.loads(NV1_STATS.read_text())
    out = dict(
        v3=v3["summary"],
        native_v1=nv1["summary"],
        paired=paired,
        v3_recipe_totals=v3_st.get("totals"),
        nv1_recipe_totals=nv1_st.get("totals"),
    )
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"Wrote {OUT} successfully!")


if __name__ == "__main__":
    main()
