"""Build standalone offline report.html with 5 static inline SVG charts for Task-37.

Reads verified machine-generated JSON files:
  - eval_analysis.json
  - dataset_analysis.json
The numbered findings are shared with the meeting brief (feishu.md).
"""

import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks/task-37-general-data-v3-review"
OUT = DOCS / "report.html"

EV = json.loads((HERE / "eval_analysis.json").read_text())
DS = json.loads((HERE / "dataset_analysis.json").read_text())


def esc(s):
    return html.escape(str(s), quote=True)


def fig1_svg():
    """Figure 1: 7 core benchmarks x 6 lanes (KD, GenV1, AllData, 9source, 11source@128K, 11source@256K)."""
    units = [
        ("deepswe", "DeepSWE", "n=113"),
        ("browsecomp", "BrowseComp", "n=150"),
        ("office", "OfficeQA", "n=133"),
        ("apex", "Apex 2025", "n=12"),
        ("arxivmath", "ArXivMath", "n=151"),
        ("hle_diamond", "HLE-Diamond", "n=1,000"),
        ("mmmu_pro", "MMMU-Pro", "n=300"),
    ]
    lanes = [
        ("kd", "#1f4e99"),
        ("genv1_genbiov1", "#c9334d"),
        ("alldata1221", "#0d746b"),
        ("9source1224", "#d97706"),
        ("11source1226_128k", "#7c3aed"),
        ("11source1226_256k", "#4f46e5"),
    ]
    W, H = 960, 338
    left, right, top, bottom = 46, 944, 28, 284
    plot_h = bottom - top
    group_w = (right - left) / len(units)
    bar_w = 16
    gap = 4
    total_bars_w = len(lanes) * bar_w + (len(lanes) - 1) * gap

    parts = []
    for pct in (0, 25, 50, 75, 100):
        y = bottom - plot_h * pct / 100.0
        stroke = "#8c96a6" if pct == 0 else "#e6eaf0"
        parts.append(f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{stroke}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#5a6473">{pct}%</text>')

    for idx, (u, name, sub) in enumerate(units):
        gx = left + idx * group_w + (group_w - total_bars_w) / 2.0
        cx = left + (idx + 0.5) * group_w
        if idx > 0:
            sx = left + idx * group_w
            parts.append(f'<line x1="{sx:.1f}" x2="{sx:.1f}" y1="{top}" y2="{bottom}" stroke="#f1f5f9" stroke-width="1"/>')
        for j, (ln, color) in enumerate(lanes):
            pct = EV["benchmarks"][u]["lanes"][ln]["pct"]
            bh = max(2.0, plot_h * pct / 100.0) if pct > 0 else 2.0
            x = gx + j * (bar_w + gap)
            y = bottom - bh
            opacity = "0.62" if ln == "11source1226_128k" else "1"
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w}" height="{bh:.1f}" rx="2" fill="{color}" fill-opacity="{opacity}"/>')
            p256 = EV["benchmarks"][u]["lanes"]["11source1226_256k"]["pct"]
            p128 = EV["benchmarks"][u]["lanes"]["11source1226_128k"]["pct"]
            show_lbl = ln in ("kd", "alldata1221", "9source1224", "11source1226_256k")
            if show_lbl:
                lbl = f"{pct:.0f}" if pct >= 99.5 else f"{pct:.1f}"
                ly = y - 4
                if ln == "9source1224":
                    p_all = EV["benchmarks"][u]["lanes"]["alldata1221"]["pct"]
                    y_all = bottom - max(2.0, plot_h * p_all / 100.0)
                    if abs(y - y_all) < 13.0:
                        ly = min(y, y_all) - 17.0
                if ln == "11source1226_256k":
                    p_9 = EV["benchmarks"][u]["lanes"]["9source1224"]["pct"]
                    y_9 = bottom - max(2.0, plot_h * p_9 / 100.0)
                    if abs(y - y_9) < 13.0:
                        ly = min(y, y_9) - 17.0
                parts.append(
                    f'<text x="{x + bar_w / 2:.1f}" y="{max(11, ly):.1f}" text-anchor="middle" font-size="9.0" '
                    f'font-weight="600" fill="{color}">{lbl}</text>'
                )
            elif ln == "11source1226_128k" and (p256 - p128) >= 3.0:
                ly128 = y - 4
                p_9 = EV["benchmarks"][u]["lanes"]["9source1224"]["pct"]
                y_9 = bottom - max(2.0, plot_h * p_9 / 100.0)
                if abs(y - y_9) < 13.0:
                    ly128 = min(y, y_9) - 17.0
                parts.append(
                    f'<text x="{x + bar_w / 2:.1f}" y="{max(11, ly128):.1f}" text-anchor="middle" font-size="8.6" '
                    f'fill="#6d28d9">{pct:.1f}</text>'
                )
        parts.append(f'<text x="{cx:.1f}" y="304" text-anchor="middle" font-size="12" font-weight="600" fill="#161a20">{esc(name)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="321" text-anchor="middle" font-size="10.5" fill="#5a6473">{esc(sub)}</text>')

    return f'<svg id="svg-fig1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="七项核心基准五模型通过率演变">{"".join(parts)}</svg>'


def fig2_svg():
    """Figure 2: Diverging bar chart of 128K apples-to-apples delta vs AllData1221 + Task-32 expectation badges."""
    rows = [
        ("apex", "Apex 2025 (12)", "预期改善（有风险）"),
        ("arxivmath", "ArXivMath (151)", "预期改善（有风险）"),
        ("ifbench", "IFBench (300)", "预期高把握回升"),
        ("aa_lcr", "AA-LCR (100)", "预期平稳"),
        ("mmmu_pro", "MMMU-Pro (300)", "预期高把握回升"),
        ("hle_diamond", "HLE-Diamond (1000)", "预期改善（有风险）"),
        ("office", "OfficeQA (133)", "预期高把握回升"),
        ("automation", "AutomationBench (120)", "预期平稳"),
        ("deepswe", "DeepSWE (113)", "预期把握最大"),
        ("browsecomp", "BrowseComp-Plus (150)", "预期重点观察"),
    ]
    W, H = 924, 355
    label_x = 176
    zero_x = 492
    scale = 11.2
    top = 18
    row_h = 30

    parts = []
    for pp in (-20, -15, -10, -5, 0, 5, 10, 15, 20):
        x = zero_x + pp * scale
        stroke = "#475569" if pp == 0 else "#e6eaf0"
        sw = "1.3" if pp == 0 else "1"
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top - 4}" y2="{top + len(rows)*row_h}" stroke="{stroke}" stroke-width="{sw}"/>')
        sign = "+" if pp > 0 else ""
        parts.append(f'<text x="{x:.1f}" y="{top + len(rows)*row_h + 16}" text-anchor="middle" font-size="10.5" fill="#5a6473">{sign}{pp} pp</text>')

    parts.append(f'<text x="{zero_x - 145}" y="{H - 4}" text-anchor="middle" font-size="10.8" fill="#b91c1c" font-weight="600">← 较 AllData1221 下降（128K 同口径）</text>')
    parts.append(f'<text x="{zero_x + 150}" y="{H - 4}" text-anchor="middle" font-size="10.8" fill="#0d746b" font-weight="600">较 AllData1221 改善（128K 同口径） →</text>')

    for idx, (u, title, pred) in enumerate(rows):
        y0 = top + idx * row_h
        n = EV["benchmarks"][u]["n"]
        all_p = EV["benchmarks"][u]["lanes"]["alldata1221"]["score"] * 100.0 / n
        d9 = EV["benchmarks"][u]["lanes"]["9source1224"]["score"] * 100.0 / n - all_p
        d11 = EV["benchmarks"][u]["lanes"]["11source1226_128k"]["score"] * 100.0 / n - all_p
        q9 = EV["benchmarks"][u]["lanes"]["9source1224"]["score"] - EV["benchmarks"][u]["lanes"]["alldata1221"]["score"]
        q11 = EV["benchmarks"][u]["lanes"]["11source1226_128k"]["score"] - EV["benchmarks"][u]["lanes"]["alldata1221"]["score"]
        h9 = EV["paired"]["alldata1221__to__9source1224"][u]["p_holm_10"] < 0.05
        h11 = EV["paired"]["alldata1221__to__11source1226_128k"][u]["p_holm_10"] < 0.05

        parts.append(f'<text x="{label_x - 8}" y="{y0 + 16:.1f}" text-anchor="end" font-size="11.5" font-weight="600" fill="#161a20">{esc(title)}</text>')
        badge_fill = "#fef3c7" if "高把握" in pred or "最大" in pred else "#f1f5f9"
        badge_txt = "#92400e" if "高把握" in pred or "最大" in pred else "#475569"
        parts.append(f'<rect x="776" y="{y0 + 3}" width="138" height="20" rx="10" fill="{badge_fill}"/>')
        parts.append(f'<text x="845" y="{y0 + 16.5}" text-anchor="middle" font-size="10.2" font-weight="600" fill="{badge_txt}">{esc(pred)}</text>')

        for dy, dpp, dq, sig, color in [(3, d9, q9, h9, "#d97706"), (14, d11, q11, h11, "#4f46e5")]:
            bw = max(2.0, abs(dpp) * scale)
            bx = zero_x if dpp >= 0 else zero_x - bw
            parts.append(f'<rect x="{bx:.1f}" y="{y0 + dy}" width="{bw:.1f}" height="9.5" rx="2" fill="{color}"/>')
            star = "*" if sig else ""
            s_pp = f"{dpp:+.1f}pp ({dq:+d}){star}"
            if dpp >= 0:
                parts.append(f'<text x="{bx + bw + 5:.1f}" y="{y0 + dy + 8.2:.1f}" font-size="9.3" font-weight="600" fill="{color}">{s_pp}</text>')
            else:
                parts.append(f'<text x="{bx - 5:.1f}" y="{y0 + dy + 8.2:.1f}" text-anchor="end" font-size="9.3" font-weight="600" fill="{color}">{s_pp}</text>')

    return f'<svg id="svg-fig2" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="128K同口径较AllData1221净变化与Task-32预期核验">{"".join(parts)}</svg>'


def fig3_panel_a_svg():
    """Figure 3A: SWE shared-question (311 pairs, bash-aware pre-edit) V3 Carbon vs Native 1214."""
    ps = DS["paired"]["by_source"]
    pd = DS["paired"]["by_domain"]["SWE"]
    items = [
        ("SWE-Gym (71同题)", ps["swe_gym"]),
        ("SWE-rebench (103)", ps["swe_rebench"]),
        ("SWE-smith (137)", ps["smith"]),
        ("SWE 同题合计 (311)", pd),
    ]
    W, H = 482, 236
    left, right = 142, 356
    scale = (right - left) / 60.0
    parts = []
    for t in (0, 15, 30, 45, 60):
        x = left + t * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="14" y2="202" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="218" text-anchor="middle" font-size="10" fill="#5a6473">{t} 轮</text>')

    for i, (label, row) in enumerate(items):
        y = 22 + i * 46
        vt, nt = row["v3_turns_p50"], row["nv1_turns_p50"]
        vpre, npre = row["v3_pre_edit_share_pct"], row["nv1_pre_edit_share_pct"]

        parts.append(f'<text x="{left - 8}" y="{y + 18}" text-anchor="end" font-size="10.8" font-weight="600" fill="#161a20">{esc(label)}</text>')
        vw = vt * scale
        parts.append(f'<rect x="{left}" y="{y}" width="{vw:.1f}" height="14" rx="2" fill="#c9334d"/>')
        parts.append(f'<text x="{left + vw + 5:.1f}" y="{y + 11}" font-size="9.5" font-weight="600" fill="#9f1239">{vt:.0f}轮 · 首改前{vpre:.2f}%</text>')
        nw = nt * scale
        parts.append(f'<rect x="{left}" y="{y + 18}" width="{nw:.1f}" height="14" rx="2" fill="#0d746b"/>')
        parts.append(f'<text x="{left + nw + 5:.1f}" y="{y + 29}" font-size="9.5" font-weight="600" fill="#0d746b">{nt:.0f}轮 · 首改前{npre:.2f}%</text>')

    return f'<svg id="svg-fig3a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="SWE同题池中位轮数与首改前思考占比对比">{"".join(parts)}</svg>'


def fig3_panel_b_svg():
    """Figure 3B: Paired BrowseComp compaction 2x2 decomposition (net delta from AllData1221)."""
    bc = EV["deep_diagnostics"]["browsecomp_paired_compaction"]
    c9 = bc["alldata1221__to__9source1224"]["cells"]
    c11 = bc["alldata1221__to__11source1226_256k"]["cells"]
    groups = [
        ("双方均未压缩", "neither"),
        ("仅 V3 模型压缩", "only_target"),
        ("仅 AllData 压缩", "only_alldata"),
        ("双方均压缩", "both"),
    ]
    W, H = 440, 236
    left, right = 114, 344
    zero_x = 344  # All deltas <= 0, draw leftward cleanly from zero_x
    scale = (zero_x - left) / 10.0  # range [-10, 0] questions
    parts = []
    for d in (-10, -8, -6, -4, -2, 0):
        x = zero_x + d * scale
        stroke = "#475569" if d == 0 else "#e6eaf0"
        sw = "1.2" if d == 0 else "1"
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="14" y2="198" stroke="{stroke}" stroke-width="{sw}"/>')
        parts.append(f'<text x="{x:.1f}" y="214" text-anchor="middle" font-size="10" fill="#5a6473">{d} 题</text>')

    parts.append(f'<text x="{(left + zero_x) / 2:.1f}" y="231" text-anchor="middle" font-size="10" fill="#5a6473">相对 AllData1221 同题净差（至少一方压缩占 19/22 与 14/15）</text>')

    for i, (label, key) in enumerate(groups):
        y = 22 + i * 44
        r9, r11 = c9[key], c11[key]
        parts.append(f'<text x="{left - 8}" y="{y + 18}" text-anchor="end" font-size="10.8" font-weight="600" fill="#161a20">{esc(label)}</text>')
        for dy, row, col in [(0, r9, "#d97706"), (17, r11, "#4f46e5")]:
            bw = max(3.0, abs(row["delta"]) * scale)
            bx = zero_x - bw
            parts.append(f'<rect x="{bx:.1f}" y="{y + dy}" width="{bw:.1f}" height="13" rx="2" fill="{col}"/>')
            txt = f'{row["delta"]:+d} ({row["alldata_pass"]}→{row["target_pass"]}/{row["n"]})'
            parts.append(f'<text x="{zero_x + 5:.1f}" y="{y + dy + 10.5}" font-size="9.2" font-weight="600" fill="{col}">{txt}</text>')

    return f'<svg id="svg-fig3b" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="BrowseComp同题压缩分组净差拆解">{"".join(parts)}</svg>'


def fig4_panel_a_svg():
    """Figure 4A: Exact 1214-tokenizer median thought tokens on shared questions (Science vs Math)."""
    ps = DS["paired"]["by_source"]
    rows = [
        ("science_open (930)", ps["science_open"]),
        ("science_python (751)", ps["science_python"]),
        ("PhysReason (324)", ps["phys"]),
        ("Mechanics (840, 反向)", ps["mechanics"]),
        ("MathConstruct (568)", ps["mathconstruct"]),
        ("DeepMath (748)", ps["deepmath"]),
    ]
    W, H = 492, 248
    left, right = 156, 368
    scale = (right - left) / 12.0  # up to 12K tokens
    parts = []
    for k in (0, 3, 6, 9, 12):
        x = left + k * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="12" y2="220" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="236" text-anchor="middle" font-size="10" fill="#5a6473">{k}K tok</text>')

    for i, (label, r) in enumerate(rows):
        y = 16 + i * 34
        if i == 4:
            parts.append(f'<line x1="8" x2="458" y1="{y - 4}" y2="{y - 4}" stroke="#cbd5e1" stroke-dasharray="3,3" stroke-width="1"/>')
        v3_k = r["v3_thought"]["p50"] / 1000.0
        nv_k = r["nv1_thought"]["p50"] / 1000.0
        parts.append(f'<text x="{left - 7}" y="{y + 14}" text-anchor="end" font-size="10.4" font-weight="600" fill="#161a20">{esc(label)}</text>')
        vw = max(2.0, v3_k * scale)
        nw = max(2.0, nv_k * scale)
        parts.append(f'<rect x="{left}" y="{y}" width="{vw:.1f}" height="10.5" rx="2" fill="#d97706"/>')
        parts.append(f'<text x="{left + vw + 5:.1f}" y="{y + 8.8}" font-size="9.2" font-weight="600" fill="#b45309">V3: {v3_k:.2f}K</text>')
        parts.append(f'<rect x="{left}" y="{y + 12.5}" width="{nw:.1f}" height="10.5" rx="2" fill="#2456a6"/>')
        ratio = nv_k / v3_k if v3_k > 0 else 1.0
        tag = f" ({ratio:.1f}×)" if ratio >= 2.0 else (" (反向)" if ratio < 0.5 else "")
        parts.append(f'<text x="{left + nw + 5:.1f}" y="{y + 21.3}" font-size="9.2" font-weight="600" fill="#1f4e99">原生: {nv_k:.2f}K{tag}</text>')

    return f'<svg id="svg-fig4a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="1214分词器科学和数学中位思考token同题对比">{"".join(parts)}</svg>'


def fig4_panel_b_svg():
    """Figure 4B: Cross-benchmark empty-after-stop + empty_patch across all 6 lanes (128K vs 256K explicit)."""
    models = [
        ("原版 KD", "kd", "128K"),
        ("GenV1", "genv1_genbiov1", "128K"),
        ("AllData", "alldata1221", "128K"),
        ("9source", "9source1224", "128K"),
        ("11src", "11source1226_128k", "折算128K"),
        ("11src", "11source1226_256k", "纯256K"),
    ]
    W, H = 440, 248
    left, right, top, bottom = 36, 428, 26, 206
    plot_h = bottom - top
    max_y = 35.0
    parts = []
    for v in (0, 10, 20, 30):
        y = bottom - plot_h * v / max_y
        parts.append(f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{"#8c96a6" if v==0 else "#e6eaf0"}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 3.5:.1f}" text-anchor="end" font-size="10" fill="#5a6473">{v}</text>')

    slot = (right - left) / len(models)
    bw = 34
    for i, (label, ln, sub) in enumerate(models):
        info = EV["deep_diagnostics"]["empty_stop_summary"][ln]
        by_u = info["by_unit"]
        swe_emp = by_u.get("deepswe", {}).get("total_empty", 0)
        bc_emp = by_u.get("browsecomp", {}).get("empty_after_stop", 0)
        other_emp = info["total_empty_after_stop"] - bc_emp
        cx = left + (i + 0.5) * slot
        bx = cx - bw / 2
        cur_y = bottom
        for cnt, col in [(swe_emp, "#64748b"), (bc_emp, "#d97706"), (other_emp, "#c9334d")]:
            if cnt > 0:
                bh = plot_h * cnt / max_y
                cur_y -= bh
                parts.append(f'<rect x="{bx:.1f}" y="{cur_y:.1f}" width="{bw}" height="{bh:.1f}" fill="{col}"/>')
                if bh >= 12:
                    parts.append(f'<text x="{cx:.1f}" y="{cur_y + bh/2 + 3.5:.1f}" text-anchor="middle" font-size="9.2" font-weight="600" fill="#ffffff">{cnt}</text>')
        stop_only = info["total_empty_after_stop"]
        parts.append(f'<text x="{cx:.1f}" y="{cur_y - 5:.1f}" text-anchor="middle" font-size="9.6" font-weight="700" fill="#161a20">空答{stop_only}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{bottom + 15}" text-anchor="middle" font-size="10.2" font-weight="600" fill="#161a20">{esc(label)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{bottom + 29}" text-anchor="middle" font-size="8.8" fill="#64748b">{esc(sub)}</text>')

    return f'<svg id="svg-fig4b" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="六口径跨基准正常stop空答与SWE空补丁统计">{"".join(parts)}</svg>'


def fig5_panel_a_svg():
    """Figure 5A: Exact supervision mixture weights (Science % vs SWE %) across mixing modes."""
    mw = DS["paired"]["mixture_weights"]
    rows = [
        ("V3 单库 (80.0M)", mw["v3_alone"]["science_pct"], mw["v3_alone"]["swe_pct"]),
        ("原生单库 (67.3M)", mw["nv1_alone"]["science_pct"], mw["nv1_alone"]["swe_pct"]),
        ("1:1 拼接 (147.3M)", mw["concat_1_to_1"]["science_pct"], mw["concat_1_to_1"]["swe_pct"]),
        ("50/50 监督 tokens", mw["half_half_tokens"]["science_pct"], mw["half_half_tokens"]["swe_pct"]),
        ("等条数随机抽取", mw["equal_count_draw"]["science_pct"], mw["equal_count_draw"]["swe_pct"]),
    ]
    W, H = 468, 224
    left, right = 128, 376
    scale = (right - left) / 45.0
    parts = []
    for p in (0, 10, 20, 30, 40):
        x = left + p * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="12" y2="196" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="212" text-anchor="middle" font-size="10" fill="#5a6473">{p}%</text>')

    for i, (label, sci, swe) in enumerate(rows):
        y = 18 + i * 36
        parts.append(f'<text x="{left - 7}" y="{y + 15}" text-anchor="end" font-size="10.4" font-weight="600" fill="#161a20">{esc(label)}</text>')
        w1, w2 = sci * scale, swe * scale
        parts.append(f'<rect x="{left}" y="{y}" width="{w1:.1f}" height="11" rx="2" fill="#2456a6"/>')
        parts.append(f'<text x="{left + w1 + 5:.1f}" y="{y + 9}" font-size="9.2" font-weight="600" fill="#1f4e99">科学 {sci:.2f}%</text>')
        parts.append(f'<rect x="{left}" y="{y + 13}" width="{w2:.1f}" height="11" rx="2" fill="#c9334d"/>')
        parts.append(f'<text x="{left + w2 + 5:.1f}" y="{y + 22}" font-size="9.2" font-weight="600" fill="#9f1239">SWE {swe:.2f}%</text>')

    return f'<svg id="svg-fig5a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="不同混合方式下科学与SWE监督占比">{"".join(parts)}</svg>'


def fig5_panel_b_svg():
    """Figure 5B: SWE fail->fix->retest debugging track share (showing risk of cutting >52 turn SWE-Gym)."""
    sg = DS["paired"]["swe_gym_turn_split"]
    pswe = DS["paired"]["by_domain"]["SWE"]
    v3_swe = DS["v3"]["by_domain"]["SWE"]
    bars = [
        ("V3 全部 SWE (436)", v3_swe["fail_fix_retest_n"], v3_swe["n"], "#475569", f'{v3_swe["fail_fix_retest_n"]}/436 (含55条>131K)'),
        ("同题 V3 SWE (311)", pswe["v3_fail_fix_retest_n"], pswe["n"], "#d97706", f'{pswe["v3_fail_fix_retest_n"]}/311 ({100*pswe["v3_fail_fix_retest_n"]/311:.1f}%)'),
        ("同题原生 SWE (311)", pswe["nv1_fail_fix_retest_n"], pswe["n"], "#0d746b", f'{pswe["nv1_fail_fix_retest_n"]}/311 ({100*pswe["nv1_fail_fix_retest_n"]/311:.1f}%)'),
        ("SWE-Gym >52轮 (51)", sg["gt52_fail_fix_retest"], sg["gt52_n"], "#c9334d", f'{sg["gt52_fail_fix_retest"]}/{sg["gt52_n"]} ({100*sg["gt52_fail_fix_retest"]/sg["gt52_n"]:.1f}%)'),
        ("SWE-Gym ≤52轮 (52)", sg["le52_fail_fix_retest"], sg["le52_n"], "#2456a6", f'{sg["le52_fail_fix_retest"]}/{sg["le52_n"]} ({100*sg["le52_fail_fix_retest"]/sg["le52_n"]:.1f}%)'),
    ]
    W, H = 440, 224
    left, right = 130, 314
    scale = (right - left) / 70.0  # up to 70%
    parts = []
    for p in (0, 20, 40, 60):
        x = left + p * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="12" y2="194" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="210" text-anchor="middle" font-size="10" fill="#5a6473">{p}%</text>')

    for i, (label, hit, tot, col, note) in enumerate(bars):
        y = 20 + i * 34
        pct = 100.0 * hit / tot
        w = max(3.0, pct * scale)
        parts.append(f'<text x="{left - 7}" y="{y + 13}" text-anchor="end" font-size="10.4" font-weight="600" fill="#161a20">{esc(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{w:.1f}" height="17" rx="2" fill="{col}"/>')
        parts.append(f'<text x="{left + w + 5:.1f}" y="{y + 12.5}" font-size="9.3" font-weight="600" fill="{col}">{esc(note)}</text>')

    return f'<svg id="svg-fig5b" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="SWE失败后修改再复测轨迹分布">{"".join(parts)}</svg>'


def findings_html():
    brief = (DOCS / "feishu.md").read_text(encoding="utf-8")
    section = brief.split("## 二、V3 数据八大问题\n", 1)[1].split("\n## 三、", 1)[0]
    items = [line.partition(". ") for line in section.splitlines() if line.strip()]
    if [number for number, _, _ in items] != list("12345678"):
        raise ValueError("Expected eight numbered findings in feishu.md")
    return "".join(f"<li>{esc(text)}</li>" for _, _, text in items)


def build():
    sources = DS["paired"]["by_source"]
    swe = DS["paired"]["by_domain"]["SWE"]
    math_v3 = DS["v3"]["by_domain"]["数学"]
    audits = DS["paired"]["quality_audits"]
    sg = DS["paired"]["swe_gym_turn_split"]
    long_debug = sg["gt52_fail_fix_retest"]
    all_debug = long_debug + sg["le52_fail_fix_retest"]
    html_text = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>通用蒸馏 V3 实测复盘与数据分布诊断</title>
<link rel="icon" href="data:,">
<style>
:root {{
  --bg: #ffffff;
  --surface: #f7f8fa;
  --border: #e1e5ec;
  --border-strong: #c5ccd8;
  --ink: #161a20;
  --ink-secondary: #37404d;
  --muted: #5a6473;
  --kd: #1f4e99;
  --gv: #c9334d;
  --all: #0d746b;
  --s9: #d97706;
  --s11: #4f46e5;
  --s11b: #7c3aed;
}}
* {{ box-sizing: border-box; }}
html {{
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", "Segoe UI", sans-serif;
  font-size: 15px;
  line-height: 1.66;
  font-variant-numeric: tabular-nums;
  -webkit-font-smoothing: antialiased;
}}
body {{ margin: 0; }}
main {{ max-width: 1000px; margin: 0 auto; padding: 32px 28px 64px; }}
h1, h2, h3, p, ul, ol, figure {{ margin: 0; }}
h1 {{ font-size: 25px; line-height: 1.3; font-weight: 700; letter-spacing: -0.015em; }}
.subtitle {{ margin-top: 6px; font-size: 13.5px; color: var(--muted); }}
.jump-bar {{
  margin-top: 14px; padding: 9px 0;
  border-top: 1px solid var(--border); border-bottom: 1px solid var(--border);
  display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 13.5px;
}}
.jump-bar a {{ color: var(--kd); text-decoration: none; font-weight: 500; }}
.jump-bar a:hover {{ text-decoration: underline; }}
.callout {{
  margin-top: 18px; padding: 14px 16px;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: 6px; font-size: 14.2px; color: var(--ink);
}}
section {{ margin-top: 34px; padding-top: 20px; border-top: 1px solid var(--border-strong); }}
.findings {{ font-size: 14px; padding-left: 1.6em; }}
.findings li + li {{ margin-top: 5px; }}
h2 {{ font-size: 19px; font-weight: 700; margin-bottom: 12px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 13px; }}
th, td {{ padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ background: var(--surface); font-weight: 600; color: var(--ink); border-top: 1px solid var(--border-strong); border-bottom: 1px solid var(--border-strong); }}
figure.chart-card {{
  margin-top: 20px; padding: 18px 20px 14px;
  background: #ffffff; border: 1px solid var(--border); border-radius: 8px;
}}
.chart-title {{ font-size: 15px; font-weight: 700; color: var(--ink); margin-bottom: 4px; }}
.chart-sub {{ font-size: 12.5px; color: var(--muted); margin-bottom: 10px; }}
.chart-note {{ margin-top: 10px; font-size: 12px; color: var(--muted); line-height: 1.5; }}
.legend {{
  display: flex; flex-wrap: wrap; gap: 6px 14px;
  font-size: 12px; color: var(--ink-secondary); margin-bottom: 10px;
}}
.legend-item {{ display: inline-flex; align-items: center; gap: 5px; }}
.swatch {{ width: 11px; height: 11px; border-radius: 2px; display: inline-block; }}
svg {{ display: block; width: 100%; height: auto; }}
.grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 10px; }}
@media (max-width: 820px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
.panel {{ border: 1px solid var(--border); border-radius: 6px; padding: 12px 14px; background: var(--surface); }}
.panel h4 {{ margin: 0 0 8px; font-size: 13.5px; color: var(--ink); }}
</style>
</head>
<body>
<main>
  <h1>通用蒸馏 V3 实测复盘与数据分布诊断</h1>
  <div class="subtitle">基线对照：原版 DeepSeek V4.1 Flash 1214 KD ｜ 评测范围：11 项公开基准 2,679 题（五模型同题） ｜ 数据对照：V3（80.0M，13,165 轨）vs 原生 V1（67.3M，12,301 轨，1214 分词器统一计量）</div>

  <nav class="jump-bar">
    <a href="#fig1">图 1：五模型核心成绩演变</a>
    <a href="#fig2">图 2：Task-32 预期核验与 Holm 校正</a>
    <a href="#s2">V3 数据八大问题</a>
    <a href="#fig3">图 3：SWE 同题失配与 BrowseComp 压缩拆解</a>
    <a href="#fig4">图 4：科学/数学思考 token 与跨基准空答</a>
    <a href="#fig5">图 5：混训权重与 SWE 排错示范保护</a>
    <a href="#s-plan">处理顺序与执行路线</a>
  </nav>

  <div class="callout">
    <strong>核心结论：</strong>统一 128K 口径下，两版 V3 模型（990 / 1,003）与 V1 稀释版（1,005）总体持平。ArXivMath 回升主要来自截断减少，BrowseComp 下降 15–22 题，DeepSWE、OfficeQA 与 MMMU-Pro 未达预期。V3.1 仅从已有 Carbon 数据中清洗、回补和重采样。原生 V1 只作对照。
  </div>

  <section id="s1">
    <h2>一、五模型评测全景与 Task-32 预期核验</h2>

    <figure class="chart-card" id="fig1">
      <div class="chart-title">图 1：七项核心基准的五模型通过率演变（%）</div>
      <div class="chart-sub">固定分母同题单次采样；统一 0%–100% 纵轴尺度；11source1226 区分离线折算 128K（浅紫）与纯 256K（深紫）</div>
      <div class="legend">
        <span class="legend-item"><span class="swatch" style="background:var(--kd)"></span>原版 1214 KD（128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--gv)"></span>GenV1 GenBioV1（V1）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--all)"></span>AllData1221（V1）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s9)"></span>9source1224（V3，128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s11b);opacity:.62"></span>11source1226（离线折算 128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s11)"></span>11source1226（纯 256K）</span>
      </div>
      {fig1_svg()}
      <div class="chart-note">口径：10 项二值基准固定分母 2,379 题，合计通过：KD 1,383 → GenV1 934 → AllData 1,005 → 9source 990 → 11source 折算 128K 1,003 → 11source 纯 256K 1,033（折算差额 +30 题不能等同原生 128K 停止行为）。AA-OmniScience 300 题净分单列：−4 / +23 / +25 / +9 / +16。</div>
    </figure>

    <figure class="chart-card" id="fig2">
      <div class="chart-title">图 2：相对 V1 基线（AllData1221）的 128K 同口径净变化与 Task-32 预期核验</div>
      <div class="chart-sub">展示相对 AllData1221 的百分点及净题数差；带 * 标记表示按每对模型 10 项二值基准 Holm 校正后 p &lt; 0.05</div>
      <div class="legend">
        <span class="legend-item"><span class="swatch" style="background:var(--s9)"></span>9source1224 − AllData1221（128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s11)"></span>11source1226（离线折算 128K）− AllData1221</span>
      </div>
      {fig2_svg()}
      <div class="chart-note">注：经 10 项二值基准 Holm 多重校正后，仅 AllData→9source 的 BrowseComp（−22，p_holm=0.0020）与 AllData→11source@128K 的 ArXivMath（+20，p_holm=0.0289）仍低于 0.05；AllData→11source BrowseComp（−15，p_holm=0.181）与 9source→11source AutomationBench（−10，p_holm=0.309）作为定向排查信号留待受控检查点验证。</div>
    </figure>
  </section>

  <section id="s2">
    <h2>二、V3 数据八大问题与原生 V1 对照</h2>
    <ol class="findings">{findings_html()}</ol>

    <figure class="chart-card" id="fig3">
      <div class="chart-title">图 3：SWE 同题池行为失配与 BrowseComp 同题压缩状态净差拆解</div>
      <div class="chart-sub">左：SWE 311 道共同留存题（309 道补计 Bash 改写后双方可定位首改轮）；右：BrowseComp 150 题按双方是否触发压缩分组</div>
      <div class="grid-2">
        <div class="panel">
          <h4>A. SWE 同题池：Carbon V3 vs 原生 1214（中位轮数与首改前思考）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#c9334d"></span>Carbon V3（同题均长 36.9K）</span>
            <span class="legend-item"><span class="swatch" style="background:#0d746b"></span>原生 1214（同题均长 8.6K，4.28×）</span>
          </div>
          {fig3_panel_a_svg()}
        </div>
        <div class="panel">
          <h4>B. BrowseComp 同题压缩分组净差（相对 AllData1221）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#d97706"></span>AllData → 9source（总 −22）</span>
            <span class="legend-item"><span class="swatch" style="background:#4f46e5"></span>AllData → 11source（总 −15）</span>
          </div>
          {fig3_panel_b_svg()}
        </div>
      </div>
      <div class="chart-note">口径：左图补计 Task-21 Bash 改写并排除报错工具返回，轮数按全部 311 道同题统计，首改前思考占比按双方均能定位首改的 309 题统计（SWE-Gym {sources["swe_gym"]["both_edited_n"]}/71、rebench {sources["swe_rebench"]["both_edited_n"]}/103、smith {sources["smith"]["both_edited_n"]}/137），合计 {swe["v3_pre_edit_share_pct"]:.2f}% vs {swe["nv1_pre_edit_share_pct"]:.2f}%。右图按同题在双方是否触发压缩重新分组，两组对照中双方均未压缩的分别为 60 题和 64 题，通过数几乎持平（−3 / −1），至少一方压缩的题贡献 19/22 与 14/15 净损失；两版各仅 1/150 题在 3 轮内结束。</div>
    </figure>

    <figure class="chart-card" id="fig4">
      <div class="chart-title">图 4：1214 分词器精确思考 token 对比（科学 vs 数学）与跨基准正常 stop 空答</div>
      <div class="chart-sub">左：基于两份正式 sample.jsonl 的 1214 分词器 thought 字段同题中位数；右：六口径跨 11 项正常 stop 空正文与 SWE 空补丁计数</div>
      <div class="grid-2">
        <div class="panel">
          <h4>A. 科学/数学同题中位思考长度（1214 分词器 tokens）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#d97706"></span>Carbon V3（thought tokens）</span>
            <span class="legend-item"><span class="swatch" style="background:#2456a6"></span>原生 1214（同题 thought tokens）</span>
          </div>
          {fig4_panel_a_svg()}
        </div>
        <div class="panel">
          <h4>B. 跨 11 项正常 stop 空答与 SWE 空补丁（区分 128K 与 256K）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#c9334d"></span>HLE/Math/IF 空答</span>
            <span class="legend-item"><span class="swatch" style="background:#d97706"></span>BrowseComp 空答</span>
            <span class="legend-item"><span class="swatch" style="background:#64748b"></span>SWE empty_patch</span>
          </div>
          {fig4_panel_b_svg()}
        </div>
      </div>
      <div class="chart-note">口径：左图明确区分科学与数学——科学同题 30K–80K 思考轨从 13 增至 63（两库数量差 50 条，合并新增覆盖 57 题；&gt;40K 合并新增 17 题），但 ClassicalMechanicsV1 方向相反（708.5 vs 239 tokens）；数学同题 30K–80K 原生仅 7 条（合并新增 6 题）。数学思考 &gt;40K tokens 的 V3 轨迹仅 {math_v3["thought_gt_40k_n"]}/{math_v3["n"]:,} 条，原生新增 {DS["paired"]["by_domain"]["数学"]["nv1_new_unique_gt40k"]} 题。右图区分同 128K 预算空答（9source 21 → 11source@128K 23）与 256K 空答（26，含 IFBench 1 题）；训练集本身空正文为 0 条。</div>
    </figure>

    <figure class="chart-card" id="fig5">
      <div class="chart-title">图 5：V3 与原生 V1 混合权重计量及 SWE 排错示范分布</div>
      <div class="chart-sub">左：区分单库占比与不同混合方式下的真实科学/SWE 监督占比；右：按 Task-29 规则复算的“测试失败 → 修改 → 复测”轨迹比例</div>
      <div class="grid-2">
        <div class="panel">
          <h4>A. 科学 vs SWE 监督 tokens 占比（单库 vs 混合）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#2456a6"></span>科学监督占比（%）</span>
            <span class="legend-item"><span class="swatch" style="background:#c9334d"></span>SWE 监督占比（%）</span>
          </div>
          {fig5_panel_a_svg()}
        </div>
        <div class="panel">
          <h4>B. SWE 失败-修改-复测（fail→fix→retest）轨迹占比</h4>
          {fig5_panel_b_svg()}
        </div>
      </div>
      <div class="chart-note">注：左图表明 40.19% / 3.99% 是原生单库占比，两库 1:1 拼接为 27.27% / 13.96%（且 12,301 同题重复两次）；SWE 同题 311 条按条数各半时原生监督仅占 18.94%。右图中，SWE-Gym 超过 52 轮的轨迹有 {long_debug}/{sg["gt52_n"]} 条（{long_debug / sg["gt52_n"]:.1%}）包含排错示范。按中位轮数截删会损失该源 {long_debug}/{all_debug} 条（{long_debug / all_debug:.1%}）排错示范。V3 有 169 条 SWE 完整序列超过 131K tokens（承载 60.36% SWE 监督）。</div>
    </figure>
  </section>

  <section id="s-plan">
    <h2>三、建议处理顺序与执行路线</h2>
    <table>
      <thead>
        <tr><th style="width:16%">顺序</th><th style="width:26%">核心动作</th><th>关键依据与落地边界</th></tr>
      </thead>
      <tbody>
        <tr><td><strong>1. 核对实训量</strong></td><td>读取训练侧分源有效监督与掩码统计</td><td>先核清超过 131K tokens 的 211 条长轨（含占 SWE 监督 60.36% 的 169 条）的实际截断/分段保留量及同题重复权重，再定混合配比</td></tr>
        <tr><td><strong>2. 清洗与保留</strong></td><td>保留合规短答、可选工具零调用和 SWE 排错示范</td><td>两份质检清单去重后共 {audits["task24_task29_union_n"]} 条，优先检查 {audits["v3_science_python_tracebacks"]["last_tool_traceback_in_task24_n"]} 条末次 Python 返回仍带异常栈的轨迹。仅对确认错误的样本做修正或剔除。</td></tr>
        <tr><td><strong>3. 重采样与补采</strong></td><td>V3.1 只用 Carbon，V4 定向补采</td><td>检索恢复 V1.1 的 DR Web 和 DR Finance，从旧版 SWE-rebench 和 TMax 中择优回补。V4 补采数学长解、压缩恢复、批量工具调用、长程检索与财报计算、单轮长文档和多图推理。</td></tr>
        <tr><td><strong>4. 受控对照与消融</strong></td><td>同配方不同 epoch 隔离轮数，源与掩码各自独立消融</td><td>固定配比与掩码仅可隔离训练轮数，新增数据源与低质轮掩码须各自设立独立消融对照；评测同步报告固定分母、同题截断转换、压缩状态转换与双方正常非空交卷及配对检验 p 值</td></tr>
      </tbody>
    </table>
  </section>
</main>
</body>
</html>"""

    OUT.write_text(html_text, encoding="utf-8")
    print(f"Wrote {OUT} ({len(html_text)} bytes) successfully!")


if __name__ == "__main__":
    build()
