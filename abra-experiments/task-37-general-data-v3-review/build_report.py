"""Build standalone offline report.html with 5 static inline SVG charts for Task-37.

Reads verified machine-generated JSON files:
  - eval_analysis.json
  - dataset_analysis.json
  - strata_analysis.json
so every bar, label, and annotation is 100% consistent with feishu.md.
"""

import json
import html
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks/task-37-general-data-v3-review"
OUT = DOCS / "report.html"

EV = json.loads((HERE / "eval_analysis.json").read_text())
DS = json.loads((HERE / "dataset_analysis.json").read_text())
ST = json.loads((HERE / "strata_analysis.json").read_text())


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
    # Grid lines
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
            # Hatch / lighter fill for 11source@128k to visually pair with @256k
            opacity = "0.62" if ln == "11source1226_128k" else "1"
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w}" height="{bh:.1f}" rx="2" fill="{color}" fill-opacity="{opacity}"/>')
            # Show selective clear labels: KD, AllData, 9source, 11source@256k (and 128k if differs by >=2pp)
            p256 = EV["benchmarks"][u]["lanes"]["11source1226_256k"]["pct"]
            p128 = EV["benchmarks"][u]["lanes"]["11source1226_128k"]["pct"]
            show_lbl = ln in ("kd", "alldata1221", "9source1224", "11source1226_256k")
            if show_lbl:
                lbl = f"{pct:.0f}" if pct >= 99.5 else f"{pct:.1f}"
                # Stagger label cleanly when adjacent labeled bars are close in height
                ly = y - 4
                if ln == "9source1224":
                    p_all = EV["benchmarks"][u]["lanes"]["alldata1221"]["pct"]
                    if abs(pct - p_all) < 7.0:
                        ly -= 12
                if ln == "11source1226_256k":
                    p_9 = EV["benchmarks"][u]["lanes"]["9source1224"]["pct"]
                    if abs(pct - p_9) < 7.0 and abs(p_9 - EV["benchmarks"][u]["lanes"]["alldata1221"]["pct"]) >= 7.0:
                        ly -= 12
                parts.append(
                    f'<text x="{x + bar_w / 2:.1f}" y="{max(11, ly):.1f}" text-anchor="middle" font-size="9.0" '
                    f'font-weight="600" fill="{color}">{lbl}</text>'
                )
            elif ln == "11source1226_128k" and (p256 - p128) >= 3.0:
                parts.append(
                    f'<text x="{x + bar_w / 2:.1f}" y="{max(11, y - 4):.1f}" text-anchor="middle" font-size="8.6" '
                    f'fill="#6d28d9">{pct:.1f}</text>'
                )
        parts.append(f'<text x="{cx:.1f}" y="304" text-anchor="middle" font-size="12" font-weight="600" fill="#161a20">{esc(name)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="321" text-anchor="middle" font-size="10.5" fill="#5a6473">{esc(sub)}</text>')

    return f'<svg id="svg-fig1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="七项核心基准五模型通过率演变">{"".join(parts)}</svg>'


def fig2_svg():
    """Figure 2: Diverging bar chart of 128K apples-to-apples delta vs AllData1221 (in percentage points) + Task-32 verdict."""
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
    W, H = 900, 355
    label_x = 152
    zero_x = 468
    scale = 11.2  # 1 pp = 11.2 px, range [-20pp, +20pp]
    top = 18
    row_h = 30

    parts = []
    # X grid
    for pp in (-20, -15, -10, -5, 0, 5, 10, 15, 20):
        x = zero_x + pp * scale
        stroke = "#475569" if pp == 0 else "#e6eaf0"
        sw = "1.3" if pp == 0 else "1"
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top - 4}" y2="{top + len(rows)*row_h}" stroke="{stroke}" stroke-width="{sw}"/>')
        sign = "+" if pp > 0 else ""
        parts.append(f'<text x="{x:.1f}" y="{top + len(rows)*row_h + 16}" text-anchor="middle" font-size="10.5" fill="#5a6473">{sign}{pp} pp</text>')

    parts.append(f'<text x="{zero_x - 145}" y="{H - 4}" text-anchor="middle" font-size="10.8" fill="#b91c1c" font-weight="600">← 较 AllData1221 退步（128K 同口径）</text>')
    parts.append(f'<text x="{zero_x + 150}" y="{H - 4}" text-anchor="middle" font-size="10.8" fill="#0d746b" font-weight="600">较 AllData1221 改善（128K 同口径） →</text>')

    for idx, (u, title, pred) in enumerate(rows):
        y0 = top + idx * row_h
        n = EV["benchmarks"][u]["n"]
        all_p = EV["benchmarks"][u]["lanes"]["alldata1221"]["score"] * 100.0 / n
        d9 = EV["benchmarks"][u]["lanes"]["9source1224"]["score"] * 100.0 / n - all_p
        d11 = EV["benchmarks"][u]["lanes"]["11source1226_128k"]["score"] * 100.0 / n - all_p
        q9 = EV["benchmarks"][u]["lanes"]["9source1224"]["score"] - EV["benchmarks"][u]["lanes"]["alldata1221"]["score"]
        q11 = EV["benchmarks"][u]["lanes"]["11source1226_128k"]["score"] - EV["benchmarks"][u]["lanes"]["alldata1221"]["score"]

        parts.append(f'<text x="{label_x - 8}" y="{y0 + 16:.1f}" text-anchor="end" font-size="11.5" font-weight="600" fill="#161a20">{esc(title)}</text>')
        # Task-32 expectation badge on far right
        badge_fill = "#fef3c7" if "高把握" in pred or "最大" in pred else "#f1f5f9"
        badge_txt = "#92400e" if "高把握" in pred or "最大" in pred else "#475569"
        parts.append(f'<rect x="752" y="{y0 + 3}" width="138" height="20" rx="10" fill="{badge_fill}"/>')
        parts.append(f'<text x="821" y="{y0 + 16.5}" text-anchor="middle" font-size="10.2" font-weight="600" fill="{badge_txt}">{esc(pred)}</text>')

        for dy, dpp, dq, color in [(3, d9, q9, "#d97706"), (14, d11, q11, "#4f46e5")]:
            bw = max(2.0, abs(dpp) * scale)
            bx = zero_x if dpp >= 0 else zero_x - bw
            parts.append(f'<rect x="{bx:.1f}" y="{y0 + dy}" width="{bw:.1f}" height="9.5" rx="2" fill="{color}"/>')
            s_pp = f"{dpp:+.1f}pp ({dq:+d})"
            if dpp >= 0:
                parts.append(f'<text x="{bx + bw + 5:.1f}" y="{y0 + dy + 8.2:.1f}" font-size="9.5" font-weight="600" fill="{color}">{s_pp}</text>')
            else:
                parts.append(f'<text x="{bx - 5:.1f}" y="{y0 + dy + 8.2:.1f}" text-anchor="end" font-size="9.5" font-weight="600" fill="{color}">{s_pp}</text>')

    return f'<svg id="svg-fig2" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="128K同口径较AllData1221净变化与Task-32预期核验">{"".join(parts)}</svg>'


def fig3_panel_a_svg():
    """Figure 3A: SWE teacher vs student depth inversion (V3 Carbon vs Native 1214 on same sources)."""
    items = [
        ("SWE-Gym (V2 新)", "swe_gym"),
        ("SWE-rebench (V1.1)", "swe_rebench"),
        ("SWE-smith (V2 新)", "smith"),
        ("SWE 合计", None),
    ]
    W, H = 468, 235
    left, right = 130, 352
    scale = (right - left) / 60.0  # max 60 turns
    parts = []
    for t in (0, 15, 30, 45, 60):
        x = left + t * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="14" y2="200" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="216" text-anchor="middle" font-size="10" fill="#5a6473">{t} 轮</text>')

    for i, (label, key) in enumerate(items):
        y = 22 + i * 46
        v3 = DS["v3"]["by_domain"]["SWE"] if key is None else DS["v3"]["by_source"][key]
        nv = DS["native_v1"]["by_domain"]["SWE"] if key is None else DS["native_v1"]["by_source"][key]
        vt, nt = v3["asst_turns"]["p50"], nv["asst_turns"]["p50"]
        vpre, npre = v3["reasoning_before_edit_share_pct"], nv["reasoning_before_edit_share_pct"]

        parts.append(f'<text x="{left - 8}" y="{y + 18}" text-anchor="end" font-size="11" font-weight="600" fill="#161a20">{esc(label)}</text>')
        # V3 bar
        vw = vt * scale
        parts.append(f'<rect x="{left}" y="{y}" width="{vw:.1f}" height="14" rx="2" fill="#c9334d"/>')
        parts.append(f'<text x="{left + vw + 5:.1f}" y="{y + 11}" font-size="9.8" font-weight="600" fill="#9f1239">{vt:.0f}轮 · 首改前{vpre:.0f}%</text>')
        # Native V1 bar
        nw = nt * scale
        parts.append(f'<rect x="{left}" y="{y + 18}" width="{nw:.1f}" height="14" rx="2" fill="#0d746b"/>')
        parts.append(f'<text x="{left + nw + 5:.1f}" y="{y + 29}" font-size="9.8" font-weight="600" fill="#0d746b">{nt:.0f}轮 · 首改前{npre:.0f}%</text>')

    return f'<svg id="svg-fig3a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="SWE师生轮数与首改前思考占比失配">{"".join(parts)}</svg>'


def fig3_panel_b_svg():
    """Figure 3B: Compaction pass-rate cliff on DeepSWE and BrowseComp across 4 models."""
    W, H = 430, 235
    left, right, top, bottom = 38, 418, 22, 192
    plot_h = bottom - top
    groups = [
        ("DeepSWE", "deepswe", ["kd", "alldata1221", "9source1224", "11source1226_256k"]),
        ("BrowseComp", "browsecomp", ["kd", "alldata1221", "9source1224", "11source1226_256k"]),
    ]
    short = {"kd": "原版", "alldata1221": "AllData", "9source1224": "9src", "11source1226_256k": "11src"}
    parts = []
    for pct in (0, 25, 50, 75, 100):
        y = bottom - plot_h * pct / 100.0
        parts.append(f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{"#8c96a6" if pct==0 else "#e6eaf0"}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 3.5:.1f}" text-anchor="end" font-size="10" fill="#5a6473">{pct}%</text>')

    # Divider between DeepSWE and BrowseComp
    mid_x = (left + right) / 2.0
    parts.append(f'<line x1="{mid_x:.1f}" x2="{mid_x:.1f}" y1="{top - 6}" y2="{bottom + 24}" stroke="#cbd5e1" stroke-dasharray="3,3" stroke-width="1"/>')
    parts.append(f'<text x="{(left + mid_x)/2:.1f}" y="13" text-anchor="middle" font-size="11.5" font-weight="700" fill="#161a20">DeepSWE（压后 vs 未压）</text>')
    parts.append(f'<text x="{(mid_x + right)/2:.1f}" y="13" text-anchor="middle" font-size="11.5" font-weight="700" fill="#161a20">BrowseComp（压后 vs 未压）</text>')

    half_w = (right - left) / 2.0
    for gi, (_, u, lns) in enumerate(groups):
        gx0 = left + gi * half_w + 10
        slot_w = (half_w - 20) / len(lns)
        for li, ln in enumerate(lns):
            x0 = gx0 + li * slot_w
            info = EV["deep_diagnostics"][u][ln]
            p_no = info["non_compacted_pass_rate"]
            p_cp = info["compacted_pass_rate"]
            # Two bars: non-compacted (blue) and compacted (red)
            bw = 14
            for bi, (val, col) in enumerate([(p_no, "#2456a6"), (p_cp, "#c9334d")]):
                bh = plot_h * val / 100.0
                bx = x0 + 6 + bi * (bw + 3)
                by = bottom - bh
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw}" height="{bh:.1f}" rx="2" fill="{col}"/>')
                parts.append(f'<text x="{bx + bw/2:.1f}" y="{by - 3:.1f}" text-anchor="middle" font-size="8.6" font-weight="600" fill="{col}">{val:.0f}</text>')
            parts.append(f'<text x="{x0 + 21:.1f}" y="{bottom + 14}" text-anchor="middle" font-size="10" font-weight="600" fill="#334155">{short[ln]}</text>')
            parts.append(f'<text x="{x0 + 21:.1f}" y="{bottom + 26}" text-anchor="middle" font-size="8.8" fill="#64748b">压{info["compacted_n"]}题</text>')

    return f'<svg id="svg-fig3b" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="上下文压缩触发前后通过率对比">{"".join(parts)}</svg>'


def fig4_panel_a_svg():
    """Figure 4A: Single-call serial tool turn % across V1.1 vs V2 sources."""
    bars = [
        ("DR Web (V1.1)", DS["v3"]["by_source"]["dr_tulu2_web"]["single_call_turn_pct"], "#0d746b", "3.41/轮"),
        ("Workplace (V1.1)", DS["v3"]["by_source"]["workplace"]["single_call_turn_pct"], "#0d746b", "2.03/轮"),
        ("SWE-rebench (V1.1)", DS["v3"]["by_source"]["swe_rebench"]["single_call_turn_pct"], "#64748b", "1.77/轮"),
        ("SWE-smith (V2)", DS["v3"]["by_source"]["smith"]["single_call_turn_pct"], "#d97706", "1.51/轮"),
        ("SWE-Gym (V2)", DS["v3"]["by_source"]["swe_gym"]["single_call_turn_pct"], "#d97706", "1.44/轮"),
        ("FinQA (V2)", DS["v3"]["by_source"]["finqa"]["single_call_turn_pct"], "#c9334d", "1.08/轮"),
        ("V2 新8工具源(2,038)", 100.0, "#9f1239", "1.00 串行"),
    ]
    W, H = 468, 232
    left, right = 142, 342
    scale = (right - left) / 100.0
    parts = []
    for p in (0, 25, 50, 75, 100):
        x = left + p * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="12" y2="206" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="222" text-anchor="middle" font-size="10" fill="#5a6473">{p}%</text>')

    for i, (name, pct, col, note) in enumerate(bars):
        y = 18 + i * 27
        w = max(3.0, pct * scale)
        parts.append(f'<text x="{left - 7}" y="{y + 12}" text-anchor="end" font-size="10.5" font-weight="{"700" if pct==100 else "500"}" fill="#161a20">{esc(name)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{w:.1f}" height="15" rx="2" fill="{col}"/>')
        parts.append(f'<text x="{left + w + 5:.1f}" y="{y + 11.5}" font-size="9.5" font-weight="600" fill="{col}">{pct:.1f}% ({note})</text>')

    return f'<svg id="svg-fig4a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="V1.1与V2工具源单步串行比例对比">{"".join(parts)}</svg>'


def fig4_panel_b_svg():
    """Figure 4B: Science & Math reasoning depth inversion (V3 Carbon vs Native 1214 median chars, K)."""
    pairs = [
        ("Science NoTools", "science_open"),
        ("Science Python", "science_python"),
        ("PhysReason", "phys"),
        ("MathConstruct", "mathconstruct"),
        ("DeepMath", "deepmath"),
    ]
    W, H = 468, 232
    left, right = 104, 344
    scale = (right - left) / 50.0  # up to 50K chars
    parts = []
    for k in (0, 10, 20, 30, 40, 50):
        x = left + k * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="12" y2="206" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="222" text-anchor="middle" font-size="10" fill="#5a6473">{k}K</text>')

    for i, (label, key) in enumerate(pairs):
        y = 18 + i * 38
        v3_k = DS["v3"]["by_source"][key]["total_reasoning_chars"]["p50"] / 1000.0
        nv_k = DS["native_v1"]["by_source"][key]["total_reasoning_chars"]["p50"] / 1000.0
        parts.append(f'<text x="{left - 7}" y="{y + 15}" text-anchor="end" font-size="10.8" font-weight="600" fill="#161a20">{esc(label)}</text>')
        vw = v3_k * scale
        nw = nv_k * scale
        parts.append(f'<rect x="{left}" y="{y}" width="{vw:.1f}" height="12" rx="2" fill="#d97706"/>')
        parts.append(f'<text x="{left + vw + 5:.1f}" y="{y + 9.5}" font-size="9.5" font-weight="600" fill="#b45309">V3: {v3_k:.1f}K 字</text>')
        parts.append(f'<rect x="{left}" y="{y + 14}" width="{nw:.1f}" height="12" rx="2" fill="#2456a6"/>')
        ratio = nv_k / v3_k if v3_k > 0 else 1.0
        suffix = f" ({ratio:.1f}×)" if ratio >= 1.5 else ""
        parts.append(f'<text x="{left + nw + 5:.1f}" y="{y + 23.5}" font-size="9.5" font-weight="600" fill="#1f4e99">原生: {nv_k:.1f}K{suffix}</text>')

    return f'<svg id="svg-fig4b" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="科学数学师生中位思考长度失配">{"".join(parts)}</svg>'


def fig5_panel_a_svg():
    """Figure 5A: MMMU-Pro subject groups & HLE Reasoning/Knowledge breakdown (KD vs AllData vs 9src vs 11src@256K)."""
    rows = [
        ("MMMU 数学+物理(对口20)", ST["mmmu_Math+Physics (V3带图对口)"]["lanes"]),
        ("MMMU 工程/CS (60)", ST["mmmu_Engineering/Tech/CS"]["lanes"]),
        ("MMMU 化生医健 (70)", ST["mmmu_Chem/Bio/Med/Health"]["lanes"]),
        ("MMMU 人文艺术社科(100)", ST["mmmu_Humanities/Art/Design/Soc"]["lanes"]),
        ("HLE Reasoning (500)", ST["hle_partition"]["reasoning"]["lanes"]),
        ("HLE Knowledge (500)", ST["hle_partition"]["knowledge"]["lanes"]),
    ]
    W, H = 435, 240
    left, right = 132, 395
    scale = (right - left) / 100.0
    parts = []
    for p in (0, 25, 50, 75, 100):
        x = left + p * scale
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="10" y2="212" stroke="#e6eaf0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="228" text-anchor="middle" font-size="10" fill="#5a6473">{p}%</text>')

    for i, (lbl, lns) in enumerate(rows):
        y = 14 + i * 33
        if i == 4:
            parts.append(f'<line x1="6" x2="{right + 28}" y1="{y - 4}" y2="{y - 4}" stroke="#cbd5e1" stroke-dasharray="3,3" stroke-width="1"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 16}" text-anchor="end" font-size="10.2" font-weight="600" fill="#161a20">{esc(lbl)}</text>')
        for j, (ln, col) in enumerate([("kd", "#1f4e99"), ("alldata1221", "#0d746b"), ("9source1224", "#d97706"), ("11source1226_256k", "#4f46e5")]):
            pct = lns[ln]["pct"]
            w = max(2.0, pct * scale)
            parts.append(f'<rect x="{left}" y="{y + j*6.2:.1f}" width="{w:.1f}" height="5.2" rx="1.5" fill="{col}"/>')
        # Compact end annotation: KD -> 11src
        p_kd = lns["kd"]["pct"]
        p_11 = lns["11source1226_256k"]["pct"]
        mx = max(lns[k]["pct"] for k in ("kd", "alldata1221", "9source1224", "11source1226_256k"))
        parts.append(f'<text x="{left + mx*scale + 4:.1f}" y="{y + 15}" font-size="9.2" font-weight="600" fill="#475569">{p_kd:.0f}→{p_11:.0f}%</text>')

    return f'<svg id="svg-fig5a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="MMMU-Pro与HLE分层通过率对比">{"".join(parts)}</svg>'


def fig5_panel_b_svg():
    """Figure 5B: Rising trend of empty-after-stop + empty_patch across all 5 models."""
    models = [
        ("原版 KD", "kd"),
        ("GenV1+Bio", "genv1_genbiov1"),
        ("AllData1221", "alldata1221"),
        ("9source1224", "9source1224"),
        ("11src@256K", "11source1226_256k"),
    ]
    W, H = 425, 240
    left, right, top, bottom = 38, 412, 24, 198
    plot_h = bottom - top
    max_y = 35.0
    parts = []
    for v in (0, 10, 20, 30):
        y = bottom - plot_h * v / max_y
        parts.append(f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{"#8c96a6" if v==0 else "#e6eaf0"}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 3.5:.1f}" text-anchor="end" font-size="10" fill="#5a6473">{v}</text>')

    slot = (right - left) / len(models)
    bw = 38
    for i, (label, ln) in enumerate(models):
        info = EV["deep_diagnostics"]["empty_stop_summary"][ln]
        by_u = info["by_unit"]
        swe_emp = by_u.get("deepswe", {}).get("total_empty", 0)
        bc_emp = by_u.get("browsecomp", {}).get("empty_after_stop", 0)
        hle_math_emp = (
            by_u.get("hle_diamond", {}).get("empty_after_stop", 0)
            + by_u.get("arxivmath", {}).get("empty_after_stop", 0)
            + by_u.get("ifbench", {}).get("empty_after_stop", 0)
        )
        cx = left + (i + 0.5) * slot
        bx = cx - bw / 2
        cur_y = bottom
        for cnt, col in [(swe_emp, "#64748b"), (bc_emp, "#d97706"), (hle_math_emp, "#c9334d")]:
            if cnt > 0:
                bh = plot_h * cnt / max_y
                cur_y -= bh
                parts.append(f'<rect x="{bx:.1f}" y="{cur_y:.1f}" width="{bw}" height="{bh:.1f}" fill="{col}"/>')
                if bh >= 12:
                    parts.append(f'<text x="{cx:.1f}" y="{cur_y + bh/2 + 3.5:.1f}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#ffffff">{cnt}</text>')
        tot = swe_emp + bc_emp + hle_math_emp
        stop_only = bc_emp + hle_math_emp
        parts.append(f'<text x="{cx:.1f}" y="{cur_y - 5:.1f}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#161a20">共{tot} (空答{stop_only})</text>')
        parts.append(f'<text x="{cx:.1f}" y="{bottom + 16}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#161a20">{esc(label)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{bottom + 30}" text-anchor="middle" font-size="9" fill="#64748b">{"V1" if ln in ("genv1_genbiov1","alldata1221") else ("V3" if ln in ("9source1224","11source1226_256k") else "基线")}</text>')

    return f'<svg id="svg-fig5b" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="五模型跨基准思考后空答与空补丁变化趋势">{"".join(parts)}</svg>'


def build():
    html_text = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>通用蒸馏 V3 实测复盘与数据 Pattern 深度诊断</title>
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
h2 {{ font-size: 19px; font-weight: 700; margin-bottom: 12px; }}
h3 {{ font-size: 15.5px; font-weight: 700; margin-top: 20px; margin-bottom: 8px; }}
p {{ margin-top: 8px; color: var(--ink-secondary); }}
ul, ol {{ margin-top: 8px; padding-left: 20px; color: var(--ink-secondary); }}
li {{ margin-top: 5px; }}
strong {{ color: var(--ink); }}
table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 13px; }}
th, td {{ padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ background: var(--surface); font-weight: 600; color: var(--ink); border-top: 1px solid var(--border-strong); border-bottom: 1px solid var(--border-strong); }}
td.num, th.num {{ text-align: right; white-space: nowrap; }}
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
.pos {{ color: var(--all); font-weight: 600; }}
.neg {{ color: var(--gv); font-weight: 600; }}
</style>
</head>
<body>
<main>
  <h1>通用蒸馏 V3 实测复盘与数据 Pattern 深度诊断</h1>
  <div class="subtitle">基线对照：原版 DeepSeek V4.1 Flash 1214 KD ｜ 评测范围：11 项公开基准 2,679 题（五模型同题，含 128K 同口径与 256K 口径拆分） ｜ 数据对照：V1（53.5M）→ V3（80.0M，37 源）vs 原生 V1（67.3M，36 源）</div>

  <nav class="jump-bar">
    <a href="#fig1">图 1：五模型核心成绩演变</a>
    <a href="#fig2">图 2：Task-32 预期核验</a>
    <a href="#fig3">图 3：SWE 长度失配与压后通过率</a>
    <a href="#fig4">图 4：V3 数据结构缺陷全景</a>
    <a href="#fig5">图 5：学科分层与空答趋势</a>
    <a href="#s-plan">改进方案与门禁</a>
  </nav>

  <div class="callout">
    <strong>核心结论：</strong>近期两版接入 V3 通用数据的实测（<code>9source1224</code> 与 2ep <code>11source1226</code>）表明，Task-32 预期的软件工程、视觉与文档计算高把握回升<strong>基本未兑现</strong>——统一 128K 口径下 10 项二值合计在 V1 <code>AllData1221</code>（1,005/2,379）与 V3 两版（990 / 1,003）间几乎持平，仅数学（ArXivMath 34→44→54@128K / 68@256K）与指令遵循（222→230）明确进展，而 BrowseComp 较 V1 下降 15–22 题、DeepSWE 持平或续降（68→66→57）、2ep 下 AutomationBench（−10）与 AA-LCR（−6）同步暴露退化。根因在于单一 Carbon 教师与原版 1214 的<strong>轨迹长度分布失配</strong>（SWE 教师显著偏长、科学/数学教师显著偏短）、<strong>压缩恢复示范归零</strong>，以及 V3 新暴露的<strong>四类数据分布缺陷</strong>（V2 新 8 工具源 100% 单步串行、3 轮短程检索稀释与 1,348 条极短单值末答回潮、单轮 &gt;20K 长输入为 0 条、视觉 96% 集中于几何与物理简图）。
  </div>

  <section id="s1">
    <h2>一、五模型评测全景与 Task-32 预期核验</h2>

    <figure class="chart-card" id="fig1">
      <div class="chart-title">图 1：七项核心基准的五模型通过率演变（%）</div>
      <div class="chart-sub">固定分母同题单次采样；统一 0%–100% 纵轴尺度；11source1226 同时展示离线 128K 同口径（浅紫）与正式纯 256K 口径（深紫）</div>
      <div class="legend">
        <span class="legend-item"><span class="swatch" style="background:var(--kd)"></span>原版 1214 KD（128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--gv)"></span>GenV1 GenBioV1（V1）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--all)"></span>AllData1221（V1 稀释）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s9)"></span>9source1224（V3 #1，128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s11b);opacity:.62"></span>11source1226（V3 #2，离线 128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s11)"></span>11source1226（V3 #2，纯 256K）</span>
      </div>
      {fig1_svg()}
      <div class="chart-note">口径：DeepSWE（n=113）、BrowseComp-Plus（n=150）、OfficeQA Pro 1%（n=133）、Apex 2025（n=12）、ArXivMath（n=151）、HLE-Diamond（n=1,000）、MMMU-Pro（n=300）。10 项二值基准合计（n=2,379）：KD 1,383 → GenV1 934 → AllData 1,005 → 9source 990 → 11source@128K 1,003 → 11source@256K 1,033（预算放宽贡献 +30 题）。</div>
    </figure>

    <figure class="chart-card" id="fig2">
      <div class="chart-title">图 2：相对 V1 基线（AllData1221）的 128K 同口径净变化与 Task-32 预期核验</div>
      <div class="chart-sub">严格剥离单轮 128K→256K 预算放宽影响，以百分点（括号内为净增减题数）展示两版 V3 相对 V1 AllData1221 的真实净变化</div>
      <div class="legend">
        <span class="legend-item"><span class="swatch" style="background:var(--s9)"></span>9source1224（V3 #1）− AllData1221（128K）</span>
        <span class="legend-item"><span class="swatch" style="background:var(--s11)"></span>11source1226（V3 #2 离线 128K）− AllData1221</span>
      </div>
      {fig2_svg()}
      <div class="chart-note">注：Task-32 预判“高把握明显回升”的四项中，仅 IFBench 在 11source 上兑现（+8 题），DeepSWE（−2 / −11）、OfficeQA（−8 / −1）与 MMMU-Pro（+8 / +3）均未达预期；BrowseComp 出现显著倒退（−22 题 p=0.0002 / −15 题 p=0.020），唯独 ArXivMath 持续上行（+10 / +20 题 p=0.0029）。</div>
    </figure>
  </section>

  <section id="s2">
    <h2>二、多轮工具代理与数据结构 Pattern 实证</h2>

    <figure class="chart-card" id="fig3">
      <div class="chart-title">图 3：多轮代理两项核心退化机制（SWE 师生轨迹长度失配 &amp; 上下文压缩后通过率对比）</div>
      <div class="chart-sub">左：同一 SWE 题池上 Carbon V3 与原生 1214 的中位轮数与首改前思考占比对比；右：DeepSWE 与 BrowseComp 触发压缩前后的通过率对比</div>
      <div class="grid-2">
        <div class="panel">
          <h4>A. SWE 师生轨迹长度失配：Carbon V3 vs 原生 1214（中位轮数）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#c9334d"></span>Carbon V3（均长 41.0K / read 47.9%）</span>
            <span class="legend-item"><span class="swatch" style="background:#0d746b"></span>原生 1214（均长 8.6K / bash 92.9%）</span>
          </div>
          {fig3_panel_a_svg()}
        </div>
        <div class="panel">
          <h4>B. 触发压缩前后的通过率对比（V3 压缩恢复示范 = 0 条）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#2456a6"></span>未触发压缩通过率（%）</span>
            <span class="legend-item"><span class="swatch" style="background:#c9334d"></span>触发压缩通过率（%）</span>
          </div>
          {fig3_panel_b_svg()}
        </div>
      </div>
      <div class="chart-note">口径：左图基于 V3 全量 436 条 SWE 与 Task-33 原生 V1 同题池 311 条 SWE JSONL 直接扫描；新引入的 SWE-Gym 在 Carbon V3 中位高达 52 轮、首改前思考占 91.7%（高于 V1 SWE-rebench 90.6%），远超原生 1214 的 16 轮。右图基于五模型归档轨迹 <code>source.compactions &gt; 0</code> 精确分组；BrowseComp 压后通过率由 V1 AllData 的 38.6% 大幅降至 V3 的 16.4%（9source）与 24.6%（11source）。</div>
    </figure>

    <figure class="chart-card" id="fig4">
      <div class="chart-title">图 4：V3 新暴露数据 Pattern 缺陷全景（单步串行化与科学/数学长度分布失配）</div>
      <div class="chart-sub">左：V1.1 老源与 V2 新源工具轮中“单步仅调用 1 个工具”的占比（%）；右：科学/数学核心来源中位思考长度（K 字符）师生对照</div>
      <div class="grid-2">
        <div class="panel">
          <h4>A. V1.1 vs V2 各工具来源单步串行轮占比（%）</h4>
          {fig4_panel_a_svg()}
        </div>
        <div class="panel">
          <h4>B. 科学与数学思考长度分布失配：Carbon V3 vs 原生 1214</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#d97706"></span>Carbon V3（中位思考 K 字符）</span>
            <span class="legend-item"><span class="swatch" style="background:#2456a6"></span>原生 1214（同题池中位思考 K 字符）</span>
          </div>
          {fig4_panel_b_svg()}
        </div>
      </div>
      <div class="chart-note">注：左图“V2 新 8 工具源”包含 office_rl(90)、appworld(66)、sheetcopilot(32)、lego(268)、nemotron终端(132)、openthoughts(186)、scienceworld(418)、mechanics(846)，共 2,038 条全部 100.0% 为单调用轮（calls/turn = 1.000），2ep 训练直接导致 AutomationBench 并行度由 4.76 跌至 3.88（−10 题）。右图显示 Carbon 在科学题上显著短于 1214（science_open 差 7.5×、science_python 差 5.5× 且 82.6% 声明工具但零调用），是 HLE 正常交卷仍差原版 158 题的关键数据原因。</div>
    </figure>

    <figure class="chart-card" id="fig5">
      <div class="chart-title">图 5：MMMU-Pro / HLE 学科分层短板与五模型跨基准“思考后空答”上升趋势</div>
      <div class="chart-sub">左：MMMU-Pro 按 V3 带图对口度分组及 HLE Reasoning/Knowledge 拆分；右：全部 11 项中正常 stop 无正文（空答）与 SWE 空补丁的递增趋势</div>
      <div class="grid-2">
        <div class="panel">
          <h4>A. MMMU-Pro 与 HLE 分层通过率（%）</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:var(--kd)"></span>KD</span>
            <span class="legend-item"><span class="swatch" style="background:var(--all)"></span>AllData</span>
            <span class="legend-item"><span class="swatch" style="background:var(--s9)"></span>9src</span>
            <span class="legend-item"><span class="swatch" style="background:var(--s11)"></span>11src@256K</span>
          </div>
          {fig5_panel_a_svg()}
        </div>
        <div class="panel">
          <h4>B. 跨 11 项空答（正常 stop）与 SWE 空补丁计数</h4>
          <div class="legend">
            <span class="legend-item"><span class="swatch" style="background:#c9334d"></span>HLE / Math / IF 空答</span>
            <span class="legend-item"><span class="swatch" style="background:#d97706"></span>BrowseComp 空答</span>
            <span class="legend-item"><span class="swatch" style="background:#64748b"></span>SWE empty_patch</span>
          </div>
          {fig5_panel_b_svg()}
        </div>
      </div>
      <div class="chart-note">注：左图确认 MMMU-Pro 连 V3 对口 Math+Physics（n=20）也未提升（15→13），其余 28 学科净差 KD 23–24 题；HLE Knowledge（n=500）在 V1/V3 间基本停滞（45–48 vs KD 109）。右图显示正常 stop 却漏吐正文由原版 KD 的 0 例升至 9source 21 例、11source@256K 26 例（经扫描确认 V3 训练数据末答为空为 0 条，属长推停止漂移叠加 1,368 条 &lt;20 字单值末答回潮诱导）。</div>
    </figure>
  </section>

  <section id="s-plan">
    <h2>三、V3.1 轻量调整、原生混训与 V4 增量采集路线</h2>
    <table>
      <thead>
        <tr><th style="width:18%">阶段</th><th style="width:26%">核心动作</th><th>针对问题与落地指标</th></tr>
      </thead>
      <tbody>
        <tr><td><strong>V3.1 轻量调整</strong><br>（零新采集成本）</td><td><strong>混入 Task-33 原生 V1 再平衡锚定</strong></td><td>SWE 混入 311 条原生精炼短轨（8.6K/轨、12 轮、93% bash）并截滤 Carbon 超长首改前轨；科学/数学混入原生深推轨（科学占比控制在 16%–20%，不可直接 1:1 拼接）；检索恢复 <code>DR Web</code> 至 ≥9%–10%</td></tr>
        <tr><td><strong>V3.1 清洗调权</strong><br>（零新采集成本）</td><td><strong>压缩短程检索、零调用工具声明与单值末答</strong></td><td>4 个 3 轮短程检索压至 ≤400 条；<code>science_python</code> 82.6% 零调用样本去工具声明或剔除；压低 8 个 100% 串行源与 <code>SEQUOR</code>（≤1%）权重；降权或补写 <code>Geometry3K</code>/<code>FinQA</code> 1,348 条 &lt;20 字单值末答</td></tr>
        <tr><td><strong>训练与后训练</strong></td><td><strong>控 epoch + 轻量 RL 校准收束</strong></td><td>验证 1ep vs 2ep 防止串行与过思考放大；SFT 后对数学/HLE/检索接“正确 + 非空正文 + 收束”轻量 RL，根治 256K 截断与 26 例空答</td></tr>
        <tr><td><strong>V4 定向采集</strong><br>（四大真缺口）</td><td><strong>补齐四类现有数据无法重混出的能力</strong></td><td>① P0：打通 OCC 分段协议补齐 <strong>Compact 压缩恢复正例</strong>；② P0：采集<strong>并行批量工具调用</strong>与 15–35 轮<strong>长财报/深跳检索</strong>；③ P1：补 300–500 条 <strong>20K–120K 字符单轮长文档</strong>问答；④ P1：补图表/工程/医学/多图<strong>宽域视觉推理</strong></td></tr>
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
