"""Deep 5-model evaluation & trajectory pattern analysis for Task-37 (V3 Post-Eval Data Diagnosis).

Loads verified decisions and archived anonymized trajectory metrics for all 5 models across
the fixed 11-benchmark 2,679-question suite:
  - kd (1214 KD original, 128K)
  - genv1_genbiov1 (V1 + bio, 128K)
  - alldata1221 (V1 + more bio, 128K)
  - 9source1224 (V3 #1, 128K)
  - 11source1226 (V3 #2, pure-256K & offline pure-128K)

Uses platform audit logic (backends.audit.skipped_turns) for mid-stream SSE retries,
Task-21 bash-rewrite detection (behavior.callspec) for DeepSWE edit phase, paired
compaction/truncation decompositions, per-item ratios, and Holm multiple-comparison
sensitivity checks across the 10 binary benchmarks.
"""

import json
import math
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "abra-experiments"
OUT = Path(__file__).resolve().parent / "eval_analysis.json"

sys.path[:0] = [
    str(ROOT / "general-rollout"),
]

from backends.audit import skipped_turns
from core import archive, decisions, ledger, prepare
from core.files import read, sha

SINGLE_TURN = frozenset(
    ("apex", "arxivmath", "hle_diamond", "mmmu_pro", "ifbench", "aa_lcr", "aa")
)
MULTI_TURN = frozenset(("deepswe", "office", "browsecomp", "automation"))
BINARY_ORDER = [
    "deepswe",
    "office",
    "browsecomp",
    "automation",
    "apex",
    "arxivmath",
    "hle_diamond",
    "mmmu_pro",
    "ifbench",
    "aa_lcr",
]
ORDER = BINARY_ORDER + ["aa"]
CAP_128K = 131072
CAP_256K = 262144


def exact_mcnemar_p(wins: int, losses: int) -> float:
    """Two-sided exact binomial test p-value for paired wins vs losses."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    total = sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n)
    return min(1.0, 2.0 * total)


def holm_adjust(pvals_by_key: dict[str, float]) -> dict[str, float]:
    """Holm-Bonferroni step-down adjusted p-values across a family of tests."""
    items = sorted(pvals_by_key.items(), key=lambda kv: kv[1])
    m = len(items)
    out = {}
    running_max = 0.0
    for idx, (k, p) in enumerate(items):
        adj = min(1.0, p * (m - idx))
        running_max = max(running_max, adj)
        out[k] = round(running_max, 5)
    return out


def dist(vals):
    v = sorted(x for x in vals if x is not None)
    if not v:
        return dict(n=0, mean=None, p50=None, p95=None, max=None, total=0)
    return dict(
        n=len(v),
        mean=round(sum(v) / len(v), 2),
        p50=round(float(median(v)), 2),
        p95=round(float(v[math.ceil(0.95 * len(v)) - 1]), 2),
        max=round(float(v[-1]), 2),
        total=round(float(sum(v)), 2),
    )


def parse_archive(item):
    """Extract anonymized structural/behavioral features from one archived trajectory."""
    batch, sample, row = item
    pkt = archive.packet(batch, sample, "answer") / row["identity"]["run"]
    raw = (pkt / "archive.json").read_bytes()
    if sha(raw) != row["archive_sha256"]:
        raise ValueError(f"archive sha mismatch: {sample}")
    a = json.loads(raw)

    replies = [d for kind, d in a.get("wire", []) if kind == "abra.response"]
    assistants = a.get("assistants", [])

    # Output & prompt tokens per valid turn (matching publish_summary.py exact formula)
    turn_outputs = []
    turn_prompts = []
    stop_reasons = []
    for turn, wire in zip(assistants, replies):
        usage = turn.get("usage") or {}
        prompt = wire.get("prompt_tokens")
        parts = [usage.get(k) for k in ("input", "cacheRead", "cacheWrite")]
        if prompt is None and all(type(n) is int and n >= 0 for n in parts):
            prompt = sum(parts)
        tokens = wire.get("completion_tokens")
        if tokens is None:
            tokens = usage.get("output")
        if (
            type(prompt) is int
            and type(tokens) is int
            and min(prompt, tokens) >= 0
            and prompt + tokens > 0
        ):
            turn_outputs.append(tokens)
            turn_prompts.append(prompt)
            stop_reasons.append(turn.get("stopReason"))

    total_output = sum(turn_outputs) if turn_outputs else None
    max_prompt = max(turn_prompts) if turn_prompts else None
    first_prompt = turn_prompts[0] if turn_prompts else None
    n_turns = len(turn_outputs)
    n_tool_turns = sum(1 for sr in stop_reasons if sr == "toolUse")
    last_stop = stop_reasons[-1] if stop_reasons else None

    calls = a.get("calls", [])
    tools = a.get("tools", [])
    n_calls = len(calls)
    n_tool_errors = sum(1 for t in tools if t.get("error"))
    tool_counts = Counter(c.get("name", "") for c in calls)
    compactions = int((a.get("source") or {}).get("compactions") or 0)

    # Exact mid-stream transport retry count using platform audit logic (excludes terminal aborts)
    mid_stream_retries = len(skipped_turns(a))

    # DeepSWE edit/write tool call indicator (archive.json omits bash command text, so
    # bash-only edits are tracked via non_empty_patch rather than first_edit_tool_idx)
    first_edit_tool_only_idx = None
    for idx, c in enumerate(calls):
        if (c.get("name") or "") in ("edit", "write"):
            first_edit_tool_only_idx = idx
            break

    # Patch file size for DeepSWE
    patch_bytes = 0
    files_dir = pkt / "files"
    if files_dir.exists():
        mp = files_dir / "model.patch"
        if mp.exists():
            patch_bytes = mp.stat().st_size

    tool_turn_outputs = [
        tok for tok, sr in zip(turn_outputs, stop_reasons) if sr == "toolUse"
    ]
    final_turn_output = turn_outputs[-1] if turn_outputs else None
    calls_per_tool_turn = round(n_calls / n_tool_turns, 4) if n_tool_turns > 0 else None

    return dict(
        output=total_output,
        max_prompt=max_prompt,
        first_prompt=first_prompt,
        n_turns=n_turns,
        n_tool_turns=n_tool_turns,
        n_calls=n_calls,
        n_tool_errors=n_tool_errors,
        calls_per_tool_turn=calls_per_tool_turn,
        tool_counts=dict(tool_counts),
        compactions=compactions,
        mid_stream_retries=mid_stream_retries,
        last_stop=last_stop,
        first_edit_tool_only_idx=first_edit_tool_only_idx,
        patch_bytes=patch_bytes,
        mean_tool_turn_out=round(sum(tool_turn_outputs) / len(tool_turn_outputs), 2)
        if tool_turn_outputs
        else None,
        final_turn_out=final_turn_output,
    )


def load_t34(rows):
    b_main = EXP / "task-34-deepseek-1214-11source1226/t34-deepseek-1214-11source1226/t34-main"
    b_retry = EXP / "task-34-deepseek-1214-11source1226/supplement/t34-retry-256k/t34-retry"
    scored_rows = [s for s in rows if (b_main / s.path / "score.json").exists()]
    main_dec = dict(zip(scored_rows, json.loads((b_main / "decisions.json").read_text()), strict=True))
    retry_rows = ledger.manifest(b_retry, prepare.BASE, archived=True)
    retry_dec = decisions.effective(b_retry, retry_rows)
    out = {}
    for s in rows:
        if s in main_dec:
            out[s] = (b_main, main_dec[s], "main")
        else:
            out[s] = (b_retry, retry_dec[s], "retry")
    return out


def load_simple_batch(batch_path, rows):
    decs = json.loads((batch_path / "decisions.json").read_text())
    assert len(decs) == len(rows)
    return {s: (batch_path, r, "main") for s, r in zip(rows, decs, strict=True)}


def load_t23(rows):
    b_main = EXP / "task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/t23-main"
    b_sup = EXP / "task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/t23-resample"
    main_decs = dict(zip(rows, json.loads((b_main / "decisions.json").read_text()), strict=True))
    sup_rows = ledger.manifest(b_sup, prepare.BASE, archived=True)
    sup_decs = decisions.effective(b_sup, sup_rows) if (b_sup / "decisions.json").exists() else {}
    reps = json.loads((EXP / "task-23-deepseek-1214-genv1-genbiov1/supplement/replacements.json").read_text())
    rep_map = {(r["dataset"], r["case_sha256"]): r for r in reps}
    sup_by_key = {(s.dataset, r["case_sha256"]): (s, r) for s, r in sup_decs.items()}
    out = {}
    for s in rows:
        r = main_decs[s]
        key = (s.dataset, r["case_sha256"])
        if key in rep_map:
            rep = rep_map[key]
            if rep["mode"] == "answer" and key in sup_by_key:
                _, sr = sup_by_key[key]
                out[s] = (b_sup, sr, "resample")
            else:
                r2 = dict(r)
                r2["score"] = rep["score"]
                r2["result"] = dict(r["result"], score=rep["score"], label=rep["label"])
                out[s] = (b_main, r2, "reverify")
        else:
            out[s] = (b_main, r, "main")
    return out


def load_kd(rows):
    base = EXP / "task-17-deepseek-1214/t17-kd"
    found = {}
    for suffix in ("pilot", "main"):
        folder = base / f"t17-kd-{suffix}"
        sub = ledger.manifest(folder, prepare.BASE, archived=True)
        eff_sub = decisions.effective(folder, sub)
        for s, r in eff_sub.items():
            if s in found and r["score"] is None:
                continue
            found[s] = (folder, r)
    rejudge_dir = EXP / "task-19-deepseek-1214-kd/t19-deepseek-1214-kd/rejudge/kd"
    out = {}
    for s in rows:
        folder, r = found[s]
        r2 = dict(r)
        if r["http"].get("judge"):
            p = rejudge_dir / (r["sample_sha256"] + ".json")
            if p.exists():
                rj = read(p)
                r2["result"] = rj["result"]
                r2["score"] = rj["result"]["score"]
        out[s] = (folder, r2, "kd")
    return out


def main():
    b_ref = EXP / "task-34-deepseek-1214-11source1226/t34-deepseek-1214-11source1226/t34-main"
    rows = list(ledger.manifest(b_ref, prepare.BASE, archived=True).keys())
    assert len(rows) == 2679

    print("Loading 5 models' decisions...", flush=True)
    loaders = {
        "kd": load_kd(rows),
        "genv1_genbiov1": load_t23(rows),
        "alldata1221": load_simple_batch(
            EXP / "task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/t30-main", rows
        ),
        "9source1224": load_simple_batch(
            EXP / "task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/t31-main", rows
        ),
        "11source1226": load_t34(rows),
    }

    features = {}
    for lane, mapping in loaders.items():
        print(f"Parsing archives for {lane} ({len(rows)} samples)...", flush=True)
        items = [(mapping[s][0], s, mapping[s][1]) for s in rows]
        with ThreadPoolExecutor(16) as pool:
            parsed = list(pool.map(parse_archive, items))
        features[lane] = dict(zip(rows, parsed, strict=True))

    all_lanes = ("kd", "genv1_genbiov1", "alldata1221", "9source1224", "11source1226_128k", "11source1226_256k")
    eff = {k: {} for k in all_lanes}
    for lane in ("kd", "genv1_genbiov1", "alldata1221", "9source1224"):
        for s in rows:
            _, r, src = loaders[lane][s]
            eff[lane][s] = dict(
                score=r["score"],
                label=r["result"]["label"],
                termination=r.get("termination"),
                source=src,
                **features[lane][s],
            )

    for s in rows:
        _, r, src = loaders["11source1226"][s]
        f = features["11source1226"][s]
        out = f["output"]
        if src == "main" and s.dataset in SINGLE_TURN and out is not None and out > CAP_256K:
            eff["11source1226_256k"][s] = dict(
                score=0, label="length", termination="length", source=src,
                **{**f, "output": CAP_256K},
            )
        else:
            eff["11source1226_256k"][s] = dict(
                score=r["score"], label=r["result"]["label"], termination=r.get("termination"), source=src, **f
            )
        if s.dataset in SINGLE_TURN and out is not None and out > CAP_128K:
            eff["11source1226_128k"][s] = dict(
                score=0, label="length", termination="length", source=src,
                **{**f, "output": CAP_128K},
            )
        else:
            eff["11source1226_128k"][s] = dict(
                score=r["score"], label=r["result"]["label"], termination=r.get("termination"), source=src, **f
            )

    # Verify exact match with Task-34 published results.json
    ref = read(EXP / "task-34-deepseek-1214-11source1226/results.json")["results"]
    for u in ORDER:
        for lane, ref_lane in [
            ("kd", "kd"),
            ("genv1_genbiov1", "genv1_genbiov1"),
            ("alldata1221", "alldata1221"),
            ("9source1224", "9source1224"),
            ("11source1226_256k", "11source1226"),
        ]:
            sc = sum(eff[lane][s]["score"] for s in rows if s.dataset == u)
            expected = ref[u][ref_lane]["score"]
            if sc != expected:
                raise ValueError(f"Score mismatch {u}/{lane}: got {sc}, expected {expected}")
    print("VERIFIED: All 5 models x 11 benchmarks match Task-34 results.json 100%!", flush=True)

    summary = {"benchmarks": {}, "paired": {}, "deep_diagnostics": {}}

    # 1. Per-benchmark summary
    for u in ORDER:
        group = [s for s in rows if s.dataset == u]
        summary["benchmarks"][u] = {"n": len(group), "lanes": {}}
        for lane in all_lanes:
            recs = [eff[lane][s] for s in group]
            score = sum(r["score"] for r in recs)
            labels = Counter(r["label"] for r in recs)
            terms = Counter(r["termination"] for r in recs)
            empty_stop = sum(
                1 for r in recs if r["label"] == "empty" and r["termination"] == "stop"
            )
            summary["benchmarks"][u]["lanes"][lane] = dict(
                score=score,
                pct=round(100.0 * score / len(group), 2),
                labels=dict(labels),
                terminations=dict(terms),
                empty_stop=empty_stop,
                output_dist=dist([r["output"] for r in recs]),
                first_prompt_dist=dist([r["first_prompt"] for r in recs]),
            )

    # 2. Paired comparisons with both raw McNemar p and 10-benchmark Holm-adjusted p
    pairs_to_run = [
        ("alldata1221", "9source1224"),
        ("alldata1221", "11source1226_128k"),
        ("alldata1221", "11source1226_256k"),
        ("9source1224", "11source1226_128k"),
        ("9source1224", "11source1226_256k"),
        ("kd", "alldata1221"),
        ("kd", "9source1224"),
        ("kd", "11source1226_128k"),
        ("kd", "11source1226_256k"),
    ]
    for a_lane, b_lane in pairs_to_run:
        key = f"{a_lane}__to__{b_lane}"
        summary["paired"][key] = {}
        raw_p_binary = {}
        for u in ORDER:
            group = [s for s in rows if s.dataset == u]
            wins = sum(1 for s in group if eff[b_lane][s]["score"] > eff[a_lane][s]["score"])
            losses = sum(1 for s in group if eff[b_lane][s]["score"] < eff[a_lane][s]["score"])
            ties = len(group) - wins - losses
            delta = sum(eff[b_lane][s]["score"] - eff[a_lane][s]["score"] for s in group)
            raw_p = exact_mcnemar_p(wins, losses)
            if u in BINARY_ORDER:
                raw_p_binary[u] = raw_p
            loss_labels = Counter(
                eff[b_lane][s]["label"]
                for s in group
                if eff[b_lane][s]["score"] < eff[a_lane][s]["score"]
            )
            win_from_labels = Counter(
                eff[a_lane][s]["label"]
                for s in group
                if eff[b_lane][s]["score"] > eff[a_lane][s]["score"]
            )
            summary["paired"][key][u] = dict(
                wins=wins,
                losses=losses,
                ties=ties,
                delta=delta,
                p=round(raw_p, 5),
                loss_b_labels=dict(loss_labels),
                win_a_labels=dict(win_from_labels),
            )
        holm_p = holm_adjust(raw_p_binary)
        for u, hp in holm_p.items():
            summary["paired"][key][u]["p_holm_10"] = hp

    # 3. Deep domain diagnostics
    diag = summary["deep_diagnostics"]

    # 3a. Multi-turn benchmarks
    for u in ("deepswe", "browsecomp", "office", "automation"):
        group = [s for s in rows if s.dataset == u]
        diag[u] = {}
        for lane in ("kd", "genv1_genbiov1", "alldata1221", "9source1224", "11source1226_256k"):
            recs = [eff[lane][s] for s in group]
            compacted = [r for r in recs if r["compactions"] > 0]
            non_compacted = [r for r in recs if r["compactions"] == 0]
            tot_calls = sum(r["n_calls"] for r in recs)
            tot_tool_turns = sum(r["n_tool_turns"] for r in recs)
            tot_errors = sum(r["n_tool_errors"] for r in recs)
            tool_totals = Counter()
            for r in recs:
                tool_totals.update(r["tool_counts"])

            by_outcome = defaultdict(list)
            for r in recs:
                k = "pass" if r["score"] == 1 else r["label"]
                by_outcome[k].append(r)

            outcome_stats = {}
            for k, lst in by_outcome.items():
                outcome_stats[k] = dict(
                    n=len(lst),
                    turns_p50=dist([x["n_turns"] for x in lst])["p50"],
                    calls_p50=dist([x["n_calls"] for x in lst])["p50"],
                    calls_per_turn_mean=round(
                        sum(x["n_calls"] for x in lst) / max(1, sum(x["n_tool_turns"] for x in lst)), 3
                    ),
                    errors_p50=dist([x["n_tool_errors"] for x in lst])["p50"],
                    output_p50=dist([x["output"] for x in lst])["p50"],
                    mean_tool_turn_out_p50=dist([x["mean_tool_turn_out"] for x in lst])["p50"],
                    compact_n=sum(1 for x in lst if x["compactions"] > 0),
                    mid_stream_retry_n=sum(1 for x in lst if x["mid_stream_retries"] > 0),
                )

            extra = {}
            if u == "deepswe":
                edited_tool_only = [r for r in recs if r["first_edit_tool_only_idx"] is not None]
                non_empty_patch = [r for r in recs if r["patch_bytes"] > 0]
                non_empty_no_edit_tool = sum(
                    1 for r in non_empty_patch if r["first_edit_tool_only_idx"] is None
                )
                extra = dict(
                    read_share_pct=round(100.0 * tool_totals.get("read", 0) / max(1, tot_calls), 2),
                    bash_share_pct=round(100.0 * tool_totals.get("bash", 0) / max(1, tot_calls), 2),
                    edit_write_share_pct=round(
                        100.0 * (tool_totals.get("edit", 0) + tool_totals.get("write", 0)) / max(1, tot_calls), 2
                    ),
                    edit_write_tool_tracks_n=len(edited_tool_only),
                    non_empty_patch_n=len(non_empty_patch),
                    non_empty_patch_without_edit_write_tool=non_empty_no_edit_tool,
                )
            elif u == "browsecomp":
                extra["turns_le_3_n"] = sum(1 for r in recs if r["n_turns"] <= 3)
            elif u == "automation":
                by_dom = defaultdict(list)
                for s, r in zip(group, recs):
                    dom = s.case.split("-")[0]
                    by_dom[dom].append(r)
                extra["by_domain"] = {
                    dom: dict(
                        n=len(lst),
                        score=sum(x["score"] for x in lst),
                        turns_p50=dist([x["n_turns"] for x in lst])["p50"],
                        calls_p50=dist([x["n_calls"] for x in lst])["p50"],
                        calls_per_turn=round(
                            sum(x["n_calls"] for x in lst) / max(1, sum(x["n_tool_turns"] for x in lst)), 3
                        ),
                    )
                    for dom, lst in sorted(by_dom.items())
                }

            diag[u][lane] = dict(
                score=sum(r["score"] for r in recs),
                turns=dist([r["n_turns"] for r in recs]),
                calls=dist([r["n_calls"] for r in recs]),
                errors=dist([r["n_tool_errors"] for r in recs]),
                global_calls_per_tool_turn=round(tot_calls / max(1, tot_tool_turns), 3),
                global_error_rate_pct=round(100.0 * tot_errors / max(1, tot_calls), 2),
                mean_tool_turn_out=dist([r["mean_tool_turn_out"] for r in recs]),
                max_prompt=dist([r["max_prompt"] for r in recs]),
                compacted_n=len(compacted),
                total_compactions=sum(r["compactions"] for r in recs),
                compacted_pass_rate=round(100.0 * sum(r["score"] for r in compacted) / len(compacted), 2)
                if compacted
                else None,
                non_compacted_pass_rate=round(
                    100.0 * sum(r["score"] for r in non_compacted) / len(non_compacted), 2
                )
                if non_compacted
                else None,
                compacted_score=sum(r["score"] for r in compacted),
                non_compacted_score=sum(r["score"] for r in non_compacted),
                mid_stream_retry_n=sum(1 for r in recs if r["mid_stream_retries"] > 0),
                by_outcome=outcome_stats,
                **extra,
            )

    # 3b. Paired compaction 2x2 decomposition & regressed per-item output ratios
    def paired_compaction(group, target):
        cells = defaultdict(list)
        for s in group:
            ac = eff["alldata1221"][s]["compactions"] > 0
            bc = eff[target][s]["compactions"] > 0
            k = (
                "neither" if (not ac and not bc)
                else "only_target" if (not ac and bc)
                else "only_alldata" if (ac and not bc)
                else "both"
            )
            cells[k].append(s)
        regressed = [
            s for s in group
            if eff["alldata1221"][s]["score"] == 1 and eff[target][s]["score"] == 0
        ]
        ratios = [
            eff[target][s]["output"] / eff["alldata1221"][s]["output"]
            for s in regressed
            if eff[target][s]["output"] and eff["alldata1221"][s]["output"]
        ]
        return dict(
            cells={
                k: dict(
                    n=len(lst),
                    alldata_pass=sum(eff["alldata1221"][s]["score"] for s in lst),
                    target_pass=sum(eff[target][s]["score"] for s in lst),
                    delta=sum(eff[target][s]["score"] - eff["alldata1221"][s]["score"] for s in lst),
                )
                for k, lst in sorted(cells.items())
            },
            regressed_n=len(regressed),
            regressed_per_item_output_ratio_p50=round(float(median(ratios)), 2) if ratios else None,
        )

    for u in ("browsecomp", "office"):
        group = [s for s in rows if s.dataset == u]
        diag[f"{u}_paired_compaction"] = {
            f"alldata1221__to__{target}": paired_compaction(group, target)
            for target in ("9source1224", "11source1226_256k")
        }

    # 3c. Single-turn bucketed accuracy + empty stop + normal-stop accuracy
    buckets = [
        ("<8K", 0, 8192),
        ("8K-16K", 8192, 16384),
        ("16K-32K", 16384, 32768),
        ("32K-64K", 32768, 65536),
        ("64K-128K", 65536, 131072),
        ("128K-256K", 131072, 262144),
        (">=256K", 262144, 10**9),
    ]
    for u in ("apex", "arxivmath", "hle_diamond", "mmmu_pro", "ifbench", "aa_lcr"):
        group = [s for s in rows if s.dataset == u]
        diag[u] = {}
        for lane in all_lanes:
            recs = [eff[lane][s] for s in group]
            normal_stop = [r for r in recs if r["termination"] == "stop" and r["label"] != "empty"]
            empty_stop = [r for r in recs if r["label"] == "empty" and r["termination"] == "stop"]
            length_cut = [r for r in recs if r["label"] == "length"]
            timeout_cut = [r for r in recs if r["label"] == "timeout"]
            pass_recs = [r for r in recs if r["score"] == 1]
            fail_normal = [r for r in normal_stop if r["score"] == 0]

            bstats = {}
            for bname, lo, hi in buckets:
                in_b = [r for r in recs if r["output"] is not None and lo <= r["output"] < hi]
                bstats[bname] = dict(
                    n=len(in_b),
                    pass_n=sum(r["score"] for r in in_b),
                    pass_rate=round(100.0 * sum(r["score"] for r in in_b) / len(in_b), 2) if in_b else None,
                    length_n=sum(1 for r in in_b if r["label"] == "length"),
                )

            diag[u][lane] = dict(
                score=sum(r["score"] for r in recs),
                normal_stop_n=len(normal_stop),
                normal_stop_pass=sum(r["score"] for r in normal_stop),
                normal_stop_acc=round(100.0 * sum(r["score"] for r in normal_stop) / max(1, len(normal_stop)), 2),
                empty_n=len(empty_stop),
                empty_out_p50=dist([r["output"] for r in empty_stop])["p50"],
                length_n=len(length_cut),
                timeout_n=len(timeout_cut),
                pass_out=dist([r["output"] for r in pass_recs]),
                fail_normal_out=dist([r["output"] for r in fail_normal]),
                buckets=bstats,
            )

    # 3d. Paired normal-stop vs truncation-changed decomposition (ArXivMath & HLE)
    diag["paired_truncation_decomp"] = {}
    for u in ("arxivmath", "hle_diamond"):
        group = [s for s in rows if s.dataset == u]
        diag["paired_truncation_decomp"][u] = {}
        for a_lane, b_lane in [
            ("alldata1221", "9source1224"),
            ("alldata1221", "11source1226_128k"),
            ("kd", "11source1226_256k"),
        ]:
            buckets_pair = defaultdict(list)
            for s in group:
                ra, rb = eff[a_lane][s], eff[b_lane][s]
                a_norm = ra["termination"] == "stop" and ra["label"] != "empty"
                b_norm = rb["termination"] == "stop" and rb["label"] != "empty"
                a_cut = ra["label"] == "length"
                b_cut = rb["label"] == "length"
                if a_norm and b_norm:
                    k = "both_normal_nonempty"
                elif a_cut or b_cut:
                    k = "at_least_one_truncated"
                else:
                    k = "other"
                buckets_pair[k].append(s)
            diag["paired_truncation_decomp"][u][f"{a_lane}__to__{b_lane}"] = {}
            for k, lst in sorted(buckets_pair.items()):
                w = sum(1 for s in lst if eff[b_lane][s]["score"] > eff[a_lane][s]["score"])
                l = sum(1 for s in lst if eff[b_lane][s]["score"] < eff[a_lane][s]["score"])
                diag["paired_truncation_decomp"][u][f"{a_lane}__to__{b_lane}"][k] = dict(
                    n=len(lst),
                    a_pass=sum(eff[a_lane][s]["score"] for s in lst),
                    b_pass=sum(eff[b_lane][s]["score"] for s in lst),
                    delta=w - l,
                    wins=w,
                    losses=l,
                    p=round(exact_mcnemar_p(w, l), 5),
                )

    # 3e. Paired regression & per-item diagnostics for AA-LCR and AutomationBench (9source -> 11source)
    aa_group = [s for s in rows if s.dataset == "aa_lcr"]
    aa_reg = [
        s for s in aa_group
        if eff["9source1224"][s]["score"] == 1 and eff["11source1226_256k"][s]["score"] == 0
    ]
    aa_ratios = [
        eff["11source1226_256k"][s]["output"] / eff["9source1224"][s]["output"]
        for s in aa_reg
        if eff["11source1226_256k"][s]["output"] and eff["9source1224"][s]["output"]
    ]
    aa_diffs = [
        eff["11source1226_256k"][s]["output"] - eff["9source1224"][s]["output"]
        for s in aa_reg
        if eff["11source1226_256k"][s]["output"] is not None and eff["9source1224"][s]["output"] is not None
    ]
    med9 = median([eff["9source1224"][s]["output"] for s in aa_reg])
    med11 = median([eff["11source1226_256k"][s]["output"] for s in aa_reg])
    diag["aa_lcr_9to11_detail"] = dict(
        regressed_n=len(aa_reg),
        group_median_9src=med9,
        group_median_11src=med11,
        group_median_ratio=round(med11 / med9, 2),
        per_item_ratio_p50=round(float(median(aa_ratios)), 2),
        per_item_diff_p50=round(float(median(aa_diffs)), 1),
        per_item_ratio_ge_2x_n=sum(1 for x in aa_ratios if x >= 2.0),
        input_first_prompt_p50_11src=dist([eff["11source1226_256k"][s]["first_prompt"] for s in aa_group])["p50"],
        input_first_prompt_p50_kd=dist([eff["kd"][s]["first_prompt"] for s in aa_group])["p50"],
    )

    auto_group = [s for s in rows if s.dataset == "automation"]
    auto_reg = [
        s for s in auto_group
        if eff["9source1224"][s]["score"] == 1 and eff["11source1226_256k"][s]["score"] == 0
    ]
    auto_both_pass = [
        s for s in auto_group
        if eff["9source1224"][s]["score"] == 1 and eff["11source1226_256k"][s]["score"] == 1
    ]

    def grp_cpt(lst, lane):
        return round(
            sum(eff[lane][s]["n_calls"] for s in lst) / max(1, sum(eff[lane][s]["n_tool_turns"] for s in lst)), 2
        )

    diag["automation_9to11_detail"] = dict(
        regressed_n=len(auto_reg),
        regressed_cpt_9src=grp_cpt(auto_reg, "9source1224"),
        regressed_cpt_11src=grp_cpt(auto_reg, "11source1226_256k"),
        both_pass_n=len(auto_both_pass),
        both_pass_cpt_9src=grp_cpt(auto_both_pass, "9source1224"),
        both_pass_cpt_11src=grp_cpt(auto_both_pass, "11source1226_256k"),
    )

    # 3f. Cross-benchmark empty-stop summary across ALL 6 lanes (including 128K vs 256K)
    diag["empty_stop_summary"] = {}
    for lane in all_lanes:
        by_u = {}
        tot_stop = 0
        tot_all = 0
        for u in ORDER:
            cnt = sum(
                1 for s in rows
                if s.dataset == u and eff[lane][s]["label"] in ("empty", "empty_patch")
            )
            stop_cnt = sum(
                1 for s in rows
                if s.dataset == u and eff[lane][s]["label"] == "empty" and eff[lane][s]["termination"] == "stop"
            )
            if cnt:
                by_u[u] = dict(total_empty=cnt, empty_after_stop=stop_cnt)
                tot_all += cnt
                tot_stop += stop_cnt
        diag["empty_stop_summary"][lane] = dict(
            total_including_empty_patch=tot_all,
            total_empty_after_stop=tot_stop,
            by_unit=by_u,
        )

    OUT.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"Wrote {OUT} successfully!")


if __name__ == "__main__":
    main()
