"""Generate desensitized OCC summary artifacts, V3 comparison, and standalone summary.html for Task-33."""

import json
import math
import re
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from html import escape
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
WORK = BASE / ".data/processed/task-33-deepseek-1214-v3-native-rollout/occ-v1"
DOC = BASE / "abra-tasks" / HERE.name
RECIPE_DIR = BASE / "data-recipes/general_ds_flash_1214_native_2026_12_27_v1_0"
BASE_VERSION = "2026-12-27-v1"
MIX_VERSION = "2026-12-27-v1.0"
OCC_CHECKS = HERE / "checks/occ-v1"
V3_STATS_PATH = BASE / "data-recipes/general_2026_12_23_v3/statistics.json"
ASSETS_PATH = Path("/SPXvePFS/users/wndai/general-rollout-traj/reports/assets.json")

sys.path.insert(0, str(BASE / "general-rollout"))
from training.occ.naming import SOURCES, asset_name

S, F = "supervision_tokens", "full_tokens"
CATEGORIES = [
    "数学",
    "科学",
    "检索",
    "算法编程",
    "指令与对话",
    "SWE",
    "终端操作",
    "办公",
]
LIMITS = tuple(1024 * 2**i for i in range(1, 9))

# Import exact CSS & JS from Task-29 summary.py to keep layout 100% consistent
sys.path.insert(0, str(BASE / "abra-experiments/task-29-general-rollout"))
import summary as t29_summary


def read_json(path):
    return json.loads(Path(path).read_text())


def num(x):
    return f"{x:,}"


def pct(x, total):
    return f"{x / total:.2%}" if total else "—"


def avg(x, n):
    return f"{x / n:,.0f}" if n else "—"


def compute_lengths(sample_jsonl, totals):
    lengths = {"full": [], "supervised": [], "segment": []}
    bins = [{"segments": 0, S: 0} for _ in range(len(LIMITS) + 1)]
    for raw in Path(sample_jsonl).read_bytes().splitlines():
        if not raw.strip():
            continue
        t = json.loads(raw)
        parts = t["parts"]
        lengths["full"].append(sum(p[F] for p in parts))
        lengths["supervised"].append(sum(p[S] for p in parts))
        for p in parts:
            lengths["segment"].append(p[F])
            b = bins[bisect_left(LIMITS, p[F])]
            b["segments"] += 1
            b[S] += p[S]
    stats = {}
    for key, arr in lengths.items():
        arr.sort()
        n = len(arr)
        expected_n = totals["segments"] if key == "segment" else totals["tracks"]
        assert n == expected_n, f"{key}: {n} != {expected_n}"
        expected_sum = totals[S] if key == "supervised" else totals[F]
        assert sum(arr) == expected_sum, f"{key}: {sum(arr)} != {expected_sum}"
        stats[key] = {
            "mean": sum(arr) / n,
            "median": median(arr),
            "p95": arr[math.ceil(0.95 * n) - 1],
            "p99": arr[math.ceil(0.99 * n) - 1],
            "max": arr[-1],
        }
    assert sum(b["segments"] for b in bins) == totals["segments"]
    assert sum(b[S] for b in bins) == totals[S]
    return stats, bins


def render_html(mix_stats, length_stats, bins, cards, item_by_data_id):
    totals = mix_stats["totals"]
    cats = mix_stats["categories"]
    sources_by_item = {}
    domain_by_item = {}
    for row in mix_stats["sampling"]:
        if not row["selected"]["tracks"]:
            continue
        item = item_by_data_id[row["data_id"]]
        sources_by_item[item] = row["selected"]
    # Map item -> category from occ_config.yaml
    import yaml
    cfg = yaml.safe_load((HERE / "occ_config.yaml").read_bytes())
    for item, meta in cfg["items"].items():
        domain_by_item[item] = meta["category"]

    assert sum(x[S] for x in sources_by_item.values()) == totals[S]
    assert sum(cats[k][S] for k in CATEGORIES) == totals[S]
    total = totals[S]
    scale = math.ceil(max(c[S] for c in cats.values()) * 20 / total) * 5

    def row_html(name, value):
        x = value[S]
        ratio = pct(x, total) if x * 10000 >= total or not x else "&lt;0.01%"
        return (
            f'<tr><th scope="row">{name}</th>'
            f'<td data-label="原轨数">{num(value["tracks"])}</td>'
            f'<td data-label="整轨均长">{avg(value[F], value["tracks"])}</td>'
            f'<td data-label="条均监督">{avg(x, value["tracks"])}</td>'
            f"<td>{num(x)}</td>"
            f'<td aria-hidden="true"><span class="bar"><i style="--width:{x / total * 10000 / scale:.6f}%"></i></span></td>'
            f"<td>{ratio}</td></tr>"
        )

    def heading(title, label, frame):
        lookup = ""
        if frame == "datasets":
            lookup = (
                '<div class="lookup" hidden><input type="search" aria-label="搜索数据集或 Data Card" '
                'placeholder="搜索数据集或 Data Card" autocomplete="off">'
                '<output aria-live="polite"></output></div>'
            )
        return (
            f'<section id="{frame}"><div class="label"><h2>{title}</h2><small class="axis">条形刻度　0 至 {scale}%</small></div>'
            f"{lookup}"
            f'<table class="share" aria-label="{title}"><thead><tr><th scope="col">{label}</th>'
            '<th scope="col">原轨数</th><th scope="col">整轨均长</th><th scope="col">条均监督</th>'
            '<th scope="col">监督 tokens</th><th scope="col" aria-label="占比图"></th>'
            '<th scope="col">全库占比</th></tr></thead>'
        )

    title = "通用合版数据"
    mix_id = mix_stats["data_id"]
    output = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{title}</title><style>{t29_summary.CSS}</style></head><body><main>",
        f'<header id="top"><div class="identity"><h1>{title}</h1>{t29_summary.copy_id(mix_id)}</div>',
        f"<p>全库覆盖 {len(CATEGORIES)} 个分类、{len(sources_by_item)} 个数据集。各分类与数据集占比均以全库有效监督量为分母，长度单位为 tokens。</p>",
        '<div class="totals">'
        + "".join(
            f"<span>{label}<b>{num(totals[k])}</b></span>"
            for label, k in [
                ("原轨数", "tracks"),
                ("分段数", "segments"),
                ("整轨 tokens", F),
                ("有效监督 tokens", S),
            ]
        )
        + "</div>",
        '<nav aria-label="页内导航"><a href="#categories">分类占比</a><a href="#datasets">数据集占比</a><a href="#lengths">长度分布</a></nav>',
        "</header>",
        heading("分类占比", "分类", "categories"),
        "<tbody>",
    ]
    detail = []
    for i, cat in enumerate(CATEGORIES):
        label = escape(cat)
        output.append(row_html(f'<a href="#category-{i}">{label}</a>', cats[cat]))
        keys = sorted(
            (k for k in sources_by_item if domain_by_item[k] == cat),
            key=lambda k: -sources_by_item[k][S],
        )
        assert sum(sources_by_item[k][S] for k in keys) == cats[cat][S]
        detail.append(
            f'<tbody id="category-{i}"><tr class="group"><th scope="rowgroup" colspan="7">'
            f'<a href="#top">{label}　·　<span class="group-size" data-total="{len(keys)}">{len(keys)}</span> 个数据集</a></th></tr>'
        )
        for k in keys:
            dataset, data_id = cards[k]
            name = (
                f'<span class="source-name">{escape(dataset)}</span>'
                f'<span class="card-title">{t29_summary.copy_id(data_id, card=True)}</span>'
            )
            detail.append(row_html(name, sources_by_item[k]))
        detail.append("</tbody>")

    # Length panel
    len_scale = math.ceil(max(x[F] / x["tracks"] for x in cats.values()) / 10000) * 10000
    stat_rows = []
    for label, key in (("整轨长度", "full"), ("有效监督", "supervised"), ("分段长度", "segment")):
        x = length_stats[key]
        vals = "".join(
            f'<td data-label="{lt}">{x[k]:,.0f}</td>'
            for k, lt in (("mean", "平均"), ("median", "中位数"), ("p95", "P95"), ("p99", "P99"), ("max", "最长"))
        )
        stat_rows.append(f'<tr><th scope="row">{label}</th>{vals}</tr>')
    bars = []
    for cat in CATEGORIES:
        x = cats[cat]
        n = x["tracks"]
        bars.append(f'<div class="plot-row"><b>{escape(cat)}</b><div>')
        for key in (F, S):
            bars.append(f'<span style="width:{100 * x[key] / n / len_scale:.6f}%"></span>')
        bars.append(f"</div><em>{avg(x[F], n)} / {avg(x[S], n)}</em></div>")

    length_html = (
        '<section id="lengths"><h2>轨迹与分段长度</h2>'
        '<p class="note">全页使用 <code>deepseek-v4.1-flash-1214</code> 的分词器统计 tokens。整轨长度合计同一原轨的全部分段，含输入、工具反馈和重放历史。有效监督只计参与损失计算的助手输出。</p>'
        '<table class="stats" aria-label="长度分布"><thead><tr><th>指标</th><th>平均</th><th>中位数</th><th>P95</th><th>P99</th><th>最长</th></tr></thead>'
        f"<tbody>{''.join(stat_rows)}</tbody></table>"
        f"{t29_summary.segment_bins(bins, totals)}"
        "<h3>各分类每条原轨的平均长度</h3>"
        f'<div class="legend"><span>整轨均长</span><span>平均有效监督量</span><small>0 至 {num(len_scale)} tokens</small></div>'
        f'<div class="plot">{"".join(bars)}</div></section>'
    )

    output.extend(
        [
            "</tbody></table></section>",
            heading("数据集占比", "数据集与 Data Card", "datasets"),
            *detail,
            "</table></section>",
            length_html,
            "<footer>每个助手轮只计一次监督。合计按未取整的 token 数计算，分项百分比四舍五入后相加可能略有差异。</footer></main>",
            t29_summary.CARD_SCRIPT,
            "</body></html>",
        ]
    )
    return "\n".join(output) + "\n"


def collect_spot_checks():
    """Collect representative desensitized case/sample/Session/Task/Run IDs across all scoring columns."""
    out = {}
    def add(col, rec):
        out.setdefault(col, [])
        if len(out[col]) < 2:
            out[col].append(rec)

    for i in range(1, 8):
        b = f"t33-b0{i}"
        for rn in range(1, 5):
            rname = f"{b}-r0{rn}"
            rdir = HERE / b / rname
            dec = read_json(rdir / f"{rname}-main/decisions.json")
            pr_path = rdir / "post-rollout/whole-v1.1/decisions.json"
            pr_map = {d["sample_sha256"]: d for d in read_json(pr_path)} if pr_path.exists() else {}
            for row in dec:
                ident = row.get("identity") or {}
                base = {
                    "round": rname,
                    "item": row["item"],
                    "case_sha256": row["case_sha256"][:12],
                    "sample_sha256": row["sample_sha256"][:12],
                    "run": ident.get("run"),
                    "task": ident.get("task"),
                    "session": ident.get("session"),
                }
                if row.get("state") == "audited_pending" and rn == 4:
                    add("audited_pending_r4", dict(base, issue=(row.get("review") or {}).get("issue")))
                elif row.get("score") != 1:
                    if rn == 1 and row.get("termination") == "stop":
                        add("model_loss_stop", dict(base, score=row.get("score"), termination=row.get("termination")))
                    elif row.get("termination") == "length":
                        add("model_loss_length", dict(base, score=row.get("score"), termination=row.get("termination")))
                elif row.get("selected"):
                    prd = pr_map.get(row["sample_sha256"])
                    if prd and prd["action"] != "KEEP":
                        rs = prd.get("reasons") or []
                        if "GAME" in rs:
                            add("post_rollout_game", dict(base, reasons=rs))
                        elif "BLIND" in rs:
                            add("post_rollout_blind", dict(base, reasons=rs))
                        elif "REVIEW_UNRESOLVED" in rs:
                            add("post_rollout_unresolved", dict(base, reasons=rs))
                    else:
                        if rn == 1 and row["item"] in ("swe_rebench", "deepmath", "tmax"):
                            add("kept_r1", dict(base, sup_tok=row["k3"]["supervision_tokens"]))
                        elif rn >= 2 and row["item"] in ("swe_gym", "dr_tulu2_web", "scienceworld"):
                            add("kept_retry_r2_r4", dict(base, sup_tok=row["k3"]["supervision_tokens"]))
    return out


def main():
    occ_checks = OCC_CHECKS
    occ_checks.mkdir(parents=True, exist_ok=True)

    cat_sum = read_json(WORK / f"catalog/{BASE_VERSION}/summary.json")
    cat_val = read_json(WORK / f"catalog/{BASE_VERSION}/validation.json")
    mix_stats = read_json(WORK / f"mixtures/{MIX_VERSION}/statistics.json")
    mix_val = read_json(WORK / f"mixtures/{MIX_VERSION}/validation.json")
    findings = read_json(WORK / "findings.json")
    release = read_json(WORK / "release.json")
    review = read_json(WORK / "review.json")
    audit = read_json(WORK / "audit.json")
    assets = read_json(ASSETS_PATH)["assets"]
    v3_stats = read_json(V3_STATS_PATH)

    # Map data_id -> item
    item_by_data_id = {asset_name(BASE_VERSION, k): k for k in SOURCES}
    cards = {}
    for row in mix_stats["sampling"]:
        if not row["selected"]["tracks"]:
            continue
        did = row["data_id"]
        item = item_by_data_id[did]
        assert assets[did]["type"] == "dataset" and assets[did]["totals"] == row["available"]
        cards[item] = (SOURCES[item]["name"], did)
    assert assets[mix_stats["data_id"]]["type"] == "mixture"
    assert assets[mix_stats["data_id"]]["totals"] == mix_stats["totals"]

    # Compute exact length stats & bins
    length_stats, bins = compute_lengths(WORK / f"mixtures/{MIX_VERSION}/sample.jsonl", mix_stats["totals"])

    # Compare vs V3 (general_2026_12_23_v3)
    v3_by_item = {}
    for did, val in v3_stats["sources"].items():
        # resolve via version prefix
        for ver in ("2026-12-23-v2", "2026-12-16-v1.1"):
            m = {asset_name(ver, k): k for k in SOURCES}
            if did in m:
                v3_by_item[m[did]] = val
                break
    assert len(v3_by_item) == 37

    nat_by_item = {item_by_data_id[did]: val for did, val in mix_stats["sources"].items()}
    v3_cat_cmp = {}
    for cat in CATEGORIES:
        v3c = v3_stats["categories"][cat]
        nc = mix_stats["categories"][cat]
        v3_cat_cmp[cat] = {
            "v3_tracks": v3c["tracks"],
            "native_tracks": nc["tracks"],
            "retention_tracks": nc["tracks"] / v3c["tracks"],
            "v3_sup": v3c[S],
            "native_sup": nc[S],
            "v3_sup_share": v3c[S] / v3_stats["totals"][S],
            "native_sup_share": nc[S] / mix_stats["totals"][S],
            "v3_avg_full": v3c[F] / v3c["tracks"],
            "native_avg_full": nc[F] / nc["tracks"],
            "v3_avg_sup": v3c[S] / v3c["tracks"],
            "native_avg_sup": nc[S] / nc["tracks"],
        }

    # Upstream audit breakdown (confirmed exclusions + unresolved + source_errors)
    ce_by_reason = Counter(release["confirmed_exclusions"].values())
    ce_by_item = Counter(audit[h]["item"] for h in release["confirmed_exclusions"])
    un_by_item = Counter(audit[h]["item"] for h in release["unresolved"])
    se_map = release["source_errors"].get(BASE_VERSION, {})
    se_by_err = Counter()
    se_by_item = Counter()
    for h, errs in se_map.items():
        se_by_item[audit[h]["item"]] += 1
        for k in errs:
            se_by_err[k] += 1

    # Track global round-of-origin (R1-R8) for all 12,301 sealed OCC tracks
    round_origin = Counter()
    for raw in (WORK / f"mixtures/{MIX_VERSION}/sample.jsonl").read_bytes().splitlines():
        if not raw.strip(): continue
        t = json.loads(raw)
        b = t["batch"]
        rn = int(b.split("-r")[-1])
        if b.startswith("t33-ext-"):
            rn += 4
        round_origin[f"R{rn}"] += 1

    upstream_audit = {
        "captured_originals": len(audit),
        "capture_excluded_r14_undeclared_tool": 3,
        "capture_excluded_r6_sse_error_turn": 23,
        "upstream_flagged": len(review),
        "judge_keep": sum(1 for v in review.values() if v.get("action") == "KEEP"),
        "confirmed_exclusions": len(release["confirmed_exclusions"]),
        "confirmed_exclusions_by_reason": dict(ce_by_reason),
        "confirmed_exclusions_by_item": dict(ce_by_item),
        "unresolved": len(release["unresolved"]),
        "unresolved_by_item": dict(un_by_item),
        "source_errors_tracks": len(se_map),
        "source_errors_by_type": dict(se_by_err),
        "source_errors_by_item": dict(se_by_item),
        "union_excluded_at_occ": len(set(se_map) | set(release["confirmed_exclusions"]) | set(release["unresolved"])),
        "released_tracks": mix_stats["totals"]["tracks"],
        "released_by_global_round": dict(sorted(round_origin.items())),
        "checks_hit": findings.get("checks", {}),
    }

    (occ_checks / "summary.json").write_text(json.dumps({
        "catalog": cat_sum,
        "mixture": mix_stats,
        "catalog_validation": {k: v for k, v in cat_val.items() if k != "datasets"},
        "catalog_datasets_verified": len(cat_val.get("datasets", {})),
        "mixture_validation": mix_val,
    }, indent=2, ensure_ascii=False) + "\n")
    (occ_checks / "lengths.json").write_text(json.dumps({
        "index": mix_stats["sample_sha256"],
        "totals": mix_stats["totals"],
        "lengths": length_stats,
        "upper_inclusive": list(LIMITS),
        "bins": bins,
    }, indent=2, ensure_ascii=False) + "\n")
    (occ_checks / "comparison_v3.json").write_text(json.dumps({
        "v3_totals": v3_stats["totals"],
        "native_totals": mix_stats["totals"],
        "categories": v3_cat_cmp,
        "by_item": {
            k: {
                "v3_tracks": v3_by_item[k]["tracks"],
                "native_tracks": nat_by_item.get(k, {}).get("tracks", 0),
                "v3_sup": v3_by_item[k][S],
                "native_sup": nat_by_item.get(k, {}).get(S, 0),
                "v3_full": v3_by_item[k][F],
                "native_full": nat_by_item.get(k, {}).get(F, 0),
            }
            for k in sorted(v3_by_item)
        },
    }, indent=2, ensure_ascii=False) + "\n")
    (occ_checks / "upstream_audit.json").write_text(json.dumps(upstream_audit, indent=2, ensure_ascii=False) + "\n")
    (occ_checks / "spot_checks.json").write_text(json.dumps(collect_spot_checks(), indent=2, ensure_ascii=False) + "\n")

    # Write standalone summary.html
    html_out = render_html(mix_stats, length_stats, bins, cards, item_by_data_id)
    (DOC / "summary.html").write_text(html_out)

    print("WROTE:", occ_checks, "and", DOC / "summary.html")
    print("UPSTREAM AUDIT:", json.dumps(upstream_audit, indent=2, ensure_ascii=False))
    print("LENGTH STATS:", json.dumps(length_stats, indent=2, ensure_ascii=False))
    print("BINS:", json.dumps(bins, ensure_ascii=False))
    print("\nV3 VS NATIVE CATEGORY COMPARISON:")
    for cat in CATEGORIES:
        c = v3_cat_cmp[cat]
        print(f"  {cat:8s}: tracks {c['native_tracks']:4d}/{c['v3_tracks']:4d} ({c['retention_tracks']*100:5.1f}%) | sup {c['native_sup']:10,d} vs {c['v3_sup']:10,d} | share {c['native_sup_share']*100:5.2f}% vs {c['v3_sup_share']*100:5.2f}% | avg_full {c['native_avg_full']:7.0f} vs {c['v3_avg_full']:7.0f} | avg_sup {c['native_avg_sup']:6.0f} vs {c['v3_avg_sup']:6.0f}")


if __name__ == "__main__":
    main()
