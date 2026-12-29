"""Deep comparative audit of V3 (Carbon) vs V1.1 vs Native V1 (1214 self-rollout) training trajectories.

Computes anonymized behavioral/structural metrics directly from the sealed OCC JSONL files:
  - V3: /SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_2026_12_23_v3/general_2026_12_23_v3.jsonl (13,165)
  - Native V1: /SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_ds_flash_1214_native_2026_12_27_v1_0/general_ds_flash_1214_native_2026_12_27_v1_0.jsonl (12,301)

Outputs anonymized per-source and per-domain pattern diagnostics to dataset_analysis.json.
"""

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "dataset_analysis.json"

V3_JSONL = Path(
    "/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_2026_12_23_v3/general_2026_12_23_v3.jsonl"
)
V3_STATS = ROOT / "data-recipes/general_2026_12_23_v3/statistics.json"
NV1_JSONL = Path(
    "/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_ds_flash_1214_native_2026_12_27_v1_0/general_ds_flash_1214_native_2026_12_27_v1_0.jsonl"
)
NV1_STATS = ROOT / "data-recipes/general_ds_flash_1214_native_2026_12_27_v1_0/statistics.json"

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


def content_text_len(content):
    if content is None:
        return 0
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    total += len(part.get("text") or "")
            elif isinstance(part, str):
                total += len(part)
        return total
    return 0


def content_image_count(content):
    if isinstance(content, list):
        return sum(1 for p in content if isinstance(p, dict) and p.get("type") == "image_url")
    return 0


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


def analyze_jsonl(path: Path, name: str):
    print(f"Scanning {name}: {path}...", flush=True)
    rows_by_item = defaultdict(list)
    unknown_items = set()

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            meta = rec.get("metadata") or {}
            item = meta.get("item") or "unknown"
            if item not in DOMAIN_MAP:
                unknown_items.add(item)

            msgs = rec.get("messages") or []
            tools_declared = rec.get("tools") or []
            has_tools_declared = len(tools_declared) > 0

            sys_user_chars = 0
            initial_user_chars = 0
            seen_assistant = False
            n_user_turns = 0
            n_images = 0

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

            # SWE / edit phase metrics
            first_edit_turn = None
            reasoning_before_edit = 0
            reasoning_after_edit = 0
            calls_before_edit = 0
            calls_after_edit = 0
            has_git_commit = False

            # Doubt marker density
            doubt_hits = 0

            for m in msgs:
                role = m.get("role")
                c = m.get("content")
                n_images += content_image_count(c)
                clen = content_text_len(c)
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
                    rc = m.get("reasoning_content") or ""
                    rlen = len(rc)
                    total_reasoning_chars += rlen
                    total_content_chars += clen
                    if rc:
                        doubt_hits += len(SELF_DOUBT_RE.findall(rc))

                    tcs = m.get("tool_calls") or []
                    if tcs:
                        n_tool_turns += 1
                        k = len(tcs)
                        n_total_calls += k
                        if k == 1:
                            n_single_call_turns += 1
                        else:
                            n_multi_call_turns += 1
                        tool_turn_reasoning_chars.append(rlen)
                        turn_has_edit = False
                        for tc in tcs:
                            fn = (tc.get("function") or {})
                            tname = fn.get("name") or ""
                            tool_name_counts[tname] += 1
                            if tname in ("edit", "write"):
                                turn_has_edit = True
                            if tname == "bash":
                                args = fn.get("arguments") or ""
                                if "git commit" in args:
                                    has_git_commit = True
                        if first_edit_turn is None and turn_has_edit:
                            first_edit_turn = n_asst
                        if first_edit_turn is None:
                            reasoning_before_edit += rlen
                            calls_before_edit += k
                        else:
                            reasoning_after_edit += rlen
                            calls_after_edit += k
                    else:
                        final_content_chars = clen
                        final_reasoning_chars = rlen
                        if first_edit_turn is None:
                            reasoning_before_edit += rlen
                        else:
                            reasoning_after_edit += rlen

            rows_by_item[item].append(
                dict(
                    has_tools_declared=has_tools_declared,
                    sys_user_chars=sys_user_chars,
                    initial_user_chars=initial_user_chars,
                    n_user_turns=n_user_turns,
                    n_images=n_images,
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
                    calls_before_edit=calls_before_edit,
                    calls_after_edit=calls_after_edit,
                    has_git_commit=has_git_commit,
                    doubt_per_10k_chars=round(10000.0 * doubt_hits / max(1, total_reasoning_chars), 2)
                    if total_reasoning_chars >= 500
                    else None,
                    doubt_hits=doubt_hits,
                    segment=meta.get("segment", 0),
                )
            )

    if unknown_items:
        print(f"  Note: unmapped items in {name}: {sorted(unknown_items)}")

    def agg(lst):
        n = len(lst)
        tot_tool_turns = sum(x["n_tool_turns"] for x in lst)
        tot_single = sum(x["n_single_call_turns"] for x in lst)
        tot_calls = sum(x["n_total_calls"] for x in lst)
        tool_counts = Counter()
        for x in lst:
            tool_counts.update(x["tool_name_counts"])
        declared = [x for x in lst if x["has_tools_declared"]]
        zero_call_when_declared = sum(1 for x in declared if x["n_total_calls"] == 0)
        edited = [x for x in lst if x["first_edit_turn"] is not None]
        tot_r = sum(x["total_reasoning_chars"] for x in lst)
        tot_doubt = sum(x["doubt_hits"] for x in lst)
        return dict(
            n=n,
            images=sum(x["n_images"] for x in lst),
            tools_declared_n=len(declared),
            zero_call_when_declared_n=zero_call_when_declared,
            zero_call_when_declared_pct=round(100.0 * zero_call_when_declared / max(1, len(declared)), 2)
            if declared
            else None,
            initial_user_chars=dist([x["initial_user_chars"] for x in lst]),
            sys_user_chars=dist([x["sys_user_chars"] for x in lst]),
            initial_user_gt_10k=sum(1 for x in lst if x["initial_user_chars"] > 10000),
            initial_user_gt_20k=sum(1 for x in lst if x["initial_user_chars"] > 20000),
            sys_user_gt_20k=sum(1 for x in lst if x["sys_user_chars"] > 20000),
            single_turn_user_gt_20k=sum(
                1 for x in lst if x["n_user_turns"] == 1 and x["sys_user_chars"] > 20000
            ),
            asst_turns=dist([x["n_asst"] for x in lst]),
            calls=dist([x["n_total_calls"] for x in lst]),
            tot_tool_turns=tot_tool_turns,
            calls_per_tool_turn=round(tot_calls / tot_tool_turns, 3) if tot_tool_turns else None,
            single_call_turn_pct=round(100.0 * tot_single / tot_tool_turns, 2) if tot_tool_turns else None,
            total_reasoning_chars=dist([x["total_reasoning_chars"] for x in lst]),
            final_reasoning_chars=dist([x["final_reasoning_chars"] for x in lst]),
            final_content_chars=dist([x["final_content_chars"] for x in lst]),
            mean_tool_turn_reasoning=dist([x["mean_tool_turn_reasoning"] for x in lst]),
            final_empty_n=sum(1 for x in lst if x["final_content_chars"] == 0),
            final_lt_20_n=sum(1 for x in lst if x["final_content_chars"] < 20),
            final_lt_20_pct=round(100.0 * sum(1 for x in lst if x["final_content_chars"] < 20) / n, 2),
            reasoning_gt_30k_chars=sum(1 for x in lst if x["total_reasoning_chars"] > 30000),
            reasoning_gt_60k_chars=sum(1 for x in lst if x["total_reasoning_chars"] > 60000),
            reasoning_gt_100k_chars=sum(1 for x in lst if x["total_reasoning_chars"] > 100000),
            doubt_per_10k_global=round(10000.0 * tot_doubt / max(1, tot_r), 2),
            doubt_per_10k_p50=dist([x["doubt_per_10k_chars"] for x in lst])["p50"],
            # SWE specifics
            edited_n=len(edited),
            git_commit_n=sum(1 for x in lst if x["has_git_commit"]),
            read_share_pct=round(100.0 * tool_counts.get("read", 0) / max(1, tot_calls), 2) if tot_calls else None,
            bash_share_pct=round(100.0 * tool_counts.get("bash", 0) / max(1, tot_calls), 2) if tot_calls else None,
            edit_write_share_pct=round(
                100.0 * (tool_counts.get("edit", 0) + tool_counts.get("write", 0)) / max(1, tot_calls), 2
            )
            if tot_calls
            else None,
            reasoning_before_edit_share_pct=round(
                100.0
                * sum(x["reasoning_before_edit"] for x in edited)
                / max(1, sum(x["reasoning_before_edit"] + x["reasoning_after_edit"] for x in edited)),
                2,
            )
            if edited
            else None,
            calls_before_edit_p50=dist([x["calls_before_edit"] for x in edited])["p50"] if edited else None,
            calls_after_edit_p50=dist([x["calls_after_edit"] for x in edited])["p50"] if edited else None,
            top_tools=dict(tool_counts.most_common(6)),
        )

    by_source = {}
    by_domain = defaultdict(list)
    by_origin = defaultdict(list)
    all_rows = []
    for item, lst in sorted(rows_by_item.items()):
        dom, origin = DOMAIN_MAP.get(item, ("其他", "unknown"))
        by_source[item] = dict(domain=dom, origin=origin, **agg(lst))
        by_domain[dom].extend(lst)
        by_origin[origin].extend(lst)
        all_rows.extend(lst)

    return dict(
        total=agg(all_rows),
        by_origin={k: agg(v) for k, v in sorted(by_origin.items())},
        by_domain={k: agg(v) for k, v in sorted(by_domain.items())},
        by_source=by_source,
    )


def main():
    v3_res = analyze_jsonl(V3_JSONL, "V3")
    nv1_res = analyze_jsonl(NV1_JSONL, "NativeV1")

    # Attach exact token counts from statistics.json for easy reference
    v3_st = json.loads(V3_STATS.read_text())
    nv1_st = json.loads(NV1_STATS.read_text())

    out = dict(
        v3=v3_res,
        native_v1=nv1_res,
        v3_recipe_totals=v3_st.get("totals"),
        nv1_recipe_totals=nv1_st.get("totals"),
    )
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"Wrote {OUT} successfully!")


if __name__ == "__main__":
    main()
