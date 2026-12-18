"""Produce two offline tables using only the aggregate comparison."""

import json
from itertools import chain
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks" / HERE.name
CHECKS = HERE / "t19-deepseek-1214-kd" / "checks"
LABELS = {
    "genbio": "1214 GenBio KDv1（微调）",
    "kd": "1214 KD（原版）",
    "suwen": "1214 Suwen",
}
NAMES = dict(
    deepswe="DeepSWE v1.1",
    office="OfficeQA Pro v1（1% 容差）",
    browsecomp="BrowseComp-Plus（子集）",
    automation="AutomationBench v1.0.6（子集，严格）",
    apex="Apex 2025",
    arxivmath="ArXivMath",
    hle_diamond="HLE-Diamond",
    mmmu_pro="MMMU-Pro Vision-only（子集）",
    ifbench="IFBench（宽松）",
    aa_lcr="AA-LCR v1.1",
    aa="AA-OmniScience Public v1.1（净分率）",
)
ABILITIES = {
    "deepswe": "软件工程",
    "office": "检索问答",
    "browsecomp": "检索问答",
    "automation": "通用智能体",
    "apex": "数学推理",
    "arxivmath": "数学推理",
    "hle_diamond": "知识与推理",
    "mmmu_pro": "多模态理解",
    "ifbench": "指令遵循",
    "aa_lcr": "长上下文",
    "aa": "知识与推理",
}
CSS = """
*{box-sizing:border-box}html{color:#172238;background:#f5f7fa;font-family:Inter,"PingFang SC","Noto Sans CJK SC","Microsoft YaHei",Arial,sans-serif;font-variant-numeric:tabular-nums}
body{margin:0}main{max-width:1240px;padding:48px 36px;margin:auto}h1,h2,p{margin:0}
h1{font-size:clamp(21px,3vw,31px);line-height:1.4;letter-spacing:-.025em}
header p{font-size:14px;margin-top:9px;color:#526177}
section{margin-top:36px}h2{font-size:20px;margin-bottom:14px}
table{width:100%;border-collapse:separate;border-spacing:0;table-layout:fixed;border:1px solid #d7dfe8;border-radius:12px;background:white;font-size:14px}
th,td{text-align:right;padding:11px 16px;border-bottom:1px solid #e6ebf1;line-height:1.46;vertical-align:middle}
th:first-child{text-align:left;width:24%}
.ability{width:10%;text-align:left;padding-inline:6px}
.ability span{display:inline-block;padding:2px 8px;border-radius:5px;background:#eaf2f4;color:#265969;font-size:12px;font-weight:550;white-space:nowrap}
.count{width:7%;color:#526177;padding-inline:6px}
thead th{background:#ebf0f6;color:#33445b;font-size:14px;font-weight:600}
thead th:first-child{border-radius:11px 0 0 0}thead th:last-child{border-radius:0 11px 0 0}
tbody th{font-weight:550}tbody tr:last-child>*{border:0}tbody tr:hover{background:#f5f8fc}
.condition{display:inline-block;white-space:nowrap}
th:nth-child(n+4),td[data-label]{padding-inline:10px}
thead th:nth-child(n+4){vertical-align:bottom;word-break:keep-all;font-size:clamp(12px,1.1vw,13.5px)}
td:nth-child(4){background:#f3f6ff}thead th:nth-child(4){background:#e5ebfd;color:#2f4ba0}
b{font-weight:660;font-size:16px}td:nth-child(4) b{color:#28499e}small{display:block;font-size:12px;color:#536378;margin-top:2px}
.aa-counts{display:grid;grid-template-columns:auto auto;justify-content:end;gap:2px 12px;font-size:12px;color:#33445b;margin-top:5px}
.aa-counts span{white-space:nowrap}
@media screen and (max-width:900px){.aa-counts{grid-column:1/-1;grid-template-columns:repeat(3,auto);gap:3px 14px}}
@media print{.aa-counts{font-size:11px;margin-top:3px}}
.fraction{display:inline-block;color:#465773;font-size:13px;margin-left:9px}
section p{color:#536378;font-size:13px;line-height:1.7;margin:10px 2px 0}
#lengths th:first-child{width:20%}#lengths .count{width:11%;font-size:13px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);align-items:baseline;gap:3px}
.stats span{font-size:13px}.stats b{font-size:14px}
i{display:block;height:5px;background:#e3e9f1;margin-top:6px;border-radius:3px}
i em{display:block;height:100%;border-radius:3px;background:#3b529f}
td:nth-child(5) em{background:#107f7c}td:nth-child(6) em{background:#ae6a29}
#lengths tbody tr:last-child>*{border-top:1px solid #c3d0df;font-weight:650}
@media screen and (max-width:1140px){main{padding:30px 18px}th,td{padding:9px 8px}th:first-child{width:23%}thead th,td,th{font-size:13px}.fraction{font-size:12px;margin-left:5px}b{font-size:15px}.stats span,.stats b{font-size:12px}
.ability span{padding-inline:5px}th:nth-child(n+4),td[data-label]{padding-inline:7px}.ability,.count{padding-inline:4px}thead th:nth-child(n+4){font-size:clamp(11px,1.16vw,12px)}}
@media screen and (max-width:900px){
main{padding:24px 14px}section{margin-top:26px}h2{font-size:18px;margin-bottom:10px}
table,tbody{display:block}table{border:0;background:transparent}
thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
tr{display:grid;grid-template-columns:minmax(0,1fr) auto;border-radius:9px;background:white;border:1px solid #d7dfe8;margin-bottom:12px;overflow:hidden}
tr th:first-child,#lengths th:first-child{width:auto;text-align:left}
tr>*{padding:9px 10px;align-self:stretch;border:0}
tbody th,.ability,.count{background:#eaf0f6}
tbody th{overflow-wrap:anywhere;padding-bottom:2px}
.ability{grid-column:1;grid-row:2;width:auto;padding:0 10px 8px}
.ability span{padding:0;background:transparent}
.count,#lengths .count{grid-column:2;grid-row:1/3;width:auto;max-width:126px;padding:9px 10px;align-content:center}
.count::after{content:" 题"}
#lengths tbody tr:last-child .ability{display:none}
#lengths tbody tr:last-child th{padding-bottom:9px}
td[data-label]{padding-inline:10px;grid-column:1/-1;text-align:right;display:grid;grid-template-columns:1fr auto;align-items:center;border-top:1px solid #edf1f5}
td[data-label]::before{content:attr(data-label);grid-row:1/3;text-align:left;font-size:12px;font-weight:600;max-width:120px;padding-right:6px}
td small{grid-column:2}#lengths td[data-label]{grid-template-columns:minmax(85px,1fr) minmax(160px,55%)}
#lengths .stats,#lengths i{grid-column:2}#lengths .stats>*:before{content:attr(data-name);display:block;font-size:10px;color:#56677e;font-weight:400}
#lengths tbody tr:last-child>*{border:0}
}
@page{size:A4 landscape;margin:9mm 10mm}
@media print{*{print-color-adjust:exact;-webkit-print-color-adjust:exact}html,body{background:white}main{padding:0}h1{font-size:19px}header p{margin-top:3px;font-size:11px}section{margin-top:12px}
h2{font-size:15px;margin:0 0 7px}#lengths{break-before:page;margin-top:0}table{font-size:12px}th,td{padding:5px 11px;line-height:1.3}
thead th,b{font-size:13px}thead th:nth-child(n+4){font-size:12px}small,.fraction{font-size:11px}section p{font-size:11px;line-height:1.5;margin-top:6px}
#lengths th,#lengths td{padding:8px 8px}.ability span{font-size:11px;padding:2px 5px}.stats b,.stats span{font-size:12px}tr{break-inside:avoid}}
"""


def require(valid):
    if not valid:
        raise ValueError("Inconsistent Task-19 comparison")


def avg(d):
    return d["total"] / d["n"] if d["n"] else None


def tok(v):
    return f"{v / 1000:.1f}K" if v is not None else "—"


def percent(x, n, signed=False):
    return (f"{100 * x / n:+.2f}%" if signed else f"{100 * x / n:.2f}%").replace(
        "-", "−"
    )


def row_header(unit, count):
    title = "全部基准" if unit == "all" else NAMES[unit]
    name, sep, condition = title.partition("（")
    suffix = f'<span class="condition">{sep}{condition}</span>' if sep else ""
    ability = "—" if unit == "all" else f"<span>{ABILITIES[unit]}</span>"
    return (
        f'<th scope="row">{name}{suffix}</th>'
        f'<td class="ability">{ability}</td><td class="count">{count}</td>'
    )


def table(title, body, flag=False):
    sub = (
        '<small class="stats"><span>均值</span><span>中位数</span><span>P95</span></small>'
        if flag
        else ""
    )
    names = "".join(f'<th scope="col">{label}{sub}</th>' for label in LABELS.values())
    return (
        f'<table aria-label="{title}"><thead><tr><th scope="col">基准</th>'
        f'<th scope="col" class="ability">能力分类</th>'
        f'<th scope="col" class="count">{"统计题数" if flag else "题数"}</th>{names}</tr></thead><tbody>'
        + "".join(body)
        + "</tbody></table>"
    )


def aa_counts(group):
    counts = group["failures"]
    require(set(counts) <= {"B", "C", "D", "length"})
    correct = group["scored"] - sum(counts.values())
    wrong = counts.get("B", 0)
    require(correct >= 0 and correct - wrong == group["score"])
    parts = [
        ("答对", correct),
        ("答错", wrong),
        ("部分正确", counts.get("C", 0)),
        ("未尝试", counts.get("D", 0)),
        ("截断", counts.get("length", 0)),
    ]
    labels = "".join(f"<span>{label} {n}</span>" for label, n in parts)
    return f'<div class="aa-counts">{labels}</div>'


DECLINE_CSS = """
header a{margin-left:1em;color:#28499e;text-underline-offset:3px;white-space:nowrap}
#declines{scroll-margin-top:18px}#declines h2{margin-bottom:4px}
#declines>p{margin-top:0}.patterns{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:14px}
.patterns article{padding:16px 19px;background:white;border:1px solid #d7dfe8;border-radius:10px;break-inside:avoid}
.patterns h3{font-size:15px;line-height:1.55;margin:0;color:#203b76}
.patterns p{font-size:14px;line-height:1.7;margin:6px 0 0;color:#34455d}.patterns strong{color:#223e80}
@media screen and (max-width:900px){.patterns{grid-template-columns:1fr}.patterns article{padding:14px}}
@media screen and (max-width:560px){header a{display:block;margin:8px 0 0}}
@media print{header a{display:none}#lengths th,#lengths td{padding-block:3px}#lengths i{margin-top:3px;height:4px}
#declines{break-inside:avoid}.patterns{gap:6px;margin-top:6px}.patterns article{padding:6px 10px}
.patterns h3{font-size:12px}.patterns p{font-size:11px;line-height:1.45;margin-top:2px}}
"""


def decline_patterns(results, totals):
    """Use the original KD as the paired baseline for Task-19."""
    swe, web, hle = (
        results[k]["kd"]["paired"] for k in ("deepswe", "browsecomp", "hle_diamond")
    )
    output_change = avg(totals["genbio"]) / avg(totals["kd"]) - 1
    declines = sum(g["genbio"]["score"] < g["kd"]["score"] for g in results.values())
    tests = swe["loss_labels"]["tests_failed"] - swe["win_labels"]["tests_failed"]
    missed = swe["loss_labels"]["timeout"] + swe["loss_labels"]["length"]
    wrong = hle["loss_labels"]["no"] - hle["win_labels"]["no"]
    cut = hle["loss_labels"]["length"] - hle["win_labels"]["length"]
    search = results["browsecomp"]
    ratio = avg(search["genbio"]["lengths"]) / avg(search["kd"]["lengths"])
    base, fine = (search[lane]["failures"] for lane in ("kd", "genbio"))
    extra = sum(fine[k] - base.get(k, 0) for k in ("length", "timeout", "empty"))
    aa = results["aa"]
    old, new = (aa[lane]["failures"] for lane in ("kd", "genbio"))
    more_wrong = new["B"] - old["B"]
    lost = aa["kd"]["score"] - aa["genbio"]["score"]
    blank = hle["loss_labels"]["empty"]
    require(tests + missed == -swe["delta"] and wrong + cut + blank == -hle["delta"])
    require(
        fine["incorrect"]
        - base["incorrect"]
        + extra
        + fine["step_limit"]
        - base["step_limit"]
        == -web["delta"]
    )
    return f"""
<section id="declines"><h2>能力下降的主要模式</h2>
<p>与原版 KD 相比，GenBio KDv1 平均每题输出增加 {output_change:.1%}，{len(results)} 项中有 {declines} 项得分下降。降幅最大的是 DeepSWE（−{-100 * swe["delta"] / swe["n"]:.2f} 个百分点）和 BrowseComp-Plus（−{-100 * web["delta"] / web["n"]:.2f} 个百分点）。</p>
<div class="patterns">
<article><h3>代码修复更容易超时或未通过测试</h3>
<p>DeepSWE 少通过 <strong>{-swe["delta"]} 题</strong>。其中 {missed} 题原版通过，微调版作答超时 {swe["loss_labels"]["timeout"]} 题、截断 {swe["loss_labels"]["length"]} 题。另有 {swe["loss_labels"]["tests_failed"]} 题从通过变为测试失败，{swe["win_labels"]["tests_failed"]} 题从失败变为通过，净少通过 {tests} 题。</p></article>
<article><h3>检索输出变长，错答和空答增多</h3>
<p>BrowseComp-Plus 平均输出增至原版的 <strong>{ratio:.2f} 倍</strong>。达到步数上限的题从 {base["step_limit"]} 道减至 {fine["step_limit"]} 道，但错答从 {base["incorrect"]} 道增至 {fine["incorrect"]} 道，截断、空答和超时合计多 {extra} 道，最终少答对 {-web["delta"]} 道。</p></article>
<article><h3>高难知识题中，答错造成的分差大于截断</h3>
<p>HLE-Diamond 少答对 <strong>{-hle["delta"]} 题</strong>。扣除微调版答对、原版失分的题后，判错净损失 {wrong} 题，截断 {cut} 题，空答 {blank} 题。微调版截断的 {results["hle_diamond"]["genbio"]["failures"]["length"]} 题中，原版只答对了 {hle["loss_labels"]["length"]} 题。</p></article>
<article><h3>事实问答中，未尝试减少，答错增多</h3>
<p>AA-OmniScience 未尝试从 {old["D"]} 题降至 {new["D"]} 题，答对反而少了 {lost - more_wrong} 题，答错多了 {more_wrong} 题。每次答错扣 1 分，多出的错答占净分降幅的 <strong>{more_wrong / lost:.0%}</strong>（{more_wrong} / {lost} 分）。</p></article>
</div></section>"""


def render(data, date):
    results = data["results"]
    require(set(results) == set(ABILITIES))
    notes = []
    rows = []
    stats = {k: {l: r[l]["lengths"] for l in LABELS} for k, r in results.items()}
    full = data["total"]
    for lane in LABELS:
        require(
            sum(r[lane]["n"] for r in results.values()) == 2679
            and sum(x[lane]["n"] for x in stats.values()) == full[lane]["n"]
        )
    by_ability = {}
    for unit in results:
        by_ability.setdefault(ABILITIES[unit], []).append(unit)
    for unit in chain.from_iterable(by_ability.values()):
        group = results[unit]
        n = group["kd"]["n"]
        cells = []
        for l, label in LABELS.items():
            g = group[l]
            require(g["n"] == n == g["scored"] + g["pending"])
            x = g["score"]
            if g["pending"]:
                notes.append(f"{label} 的 {NAMES[unit]} 有 {g['pending']} 题未判分")
            val = (f"{x:+d}" if unit == "aa" else str(x)).replace("-", "−")
            score = (
                f'<b>{percent(x, n, unit == "aa")}</b><span class="fraction">{val} / {n:,}</span>'
                if g["scored"]
                else "—"
            )
            detail = aa_counts(g) if unit == "aa" else ""
            cells.append(
                f'<td data-label="{label}"><div>{score}</div><small>平均 {tok(avg(g["lengths"]))}</small>{detail}</td>'
            )
        rows.append(f"<tr>{row_header(unit, format(n, ','))}{''.join(cells)}</tr>")
    pending = (
        "。".join(notes) + "。未判分题保留在分母中，不计为答错。"
        if notes
        else "三路均已完成判分。"
    )
    first = table("评测成绩", rows)
    scale = max(
        10000,
        ceil(max(avg(v) or 0 for g in stats.values() for v in g.values()) / 10000)
        * 10000,
    )
    lengths = []
    order = sorted(results, key=lambda k: avg(stats[k]["genbio"]) or 0, reverse=True)
    stats["all"] = full
    for unit in order + ["all"]:
        group = stats[unit]
        totals = [f"{group[l]['n']:,}" for l in LABELS]
        n = totals[0] if len(set(totals)) == 1 else " / ".join(totals)
        cells = []
        for l, label in LABELS.items():
            v = group[l]
            width = 100 * (avg(v) or 0) / scale
            cells.append(
                f'<td data-label="{label}"><div class="stats"><b data-name="均值">{tok(avg(v))}</b><span data-name="中位数">{tok(v["p50"])}</span><span data-name="P95">{tok(v["p95"])}</span></div><i aria-hidden="true"><em style="width:{width:.4f}%"></em></i></td>'
            )
        lengths.append(f"<tr>{row_header(unit, n)}{''.join(cells)}</tr>")
    second = table("轨迹输出长度", lengths, True)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek V4.1 Flash 1214 三路评测 · {date} · 每路 11 项 2,679 题</title><link rel="icon" href="data:,"><style>{CSS}{DECLINE_CSS}</style></head>
<body><main><header><h1>DeepSeek V4.1 Flash 1214 三路评测</h1><p>{date}　·　每路 11 项公开基准，共 2,679 题<a href="#declines">查看主要下降模式 ↓</a></p></header>
<section id="scores"><h2>评测成绩</h2>{first}
<p>BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一使用原版 1214 KD 裁判。{pending}</p>
<p>AA-OmniScience 净分为答对数减答错数，部分正确、未尝试和作答截断计零。净分率按净分除以题数计算。平均输出与下表口径一致，1 K 为 1,000 token。</p></section>
<section id="lengths"><h2>轨迹输出长度</h2>{second}
<p>仅统计有计量的已判分作答。逐题累计各轮输出，含思考与工具调用，排除输入、工具返回和裁判输出。条形表示均值，统一刻度为 0 至 {scale // 1000}K。</p>
<p>统计题数不同时，按微调版、原版 KD、Suwen 顺序列出。P95 为第 95 百分位数，全部基准按逐题数据合并计算。</p></section>
{decline_patterns(results, full)}</main></body></html>"""


if __name__ == "__main__":
    (DOCS / "summary.html").write_text(
        render(
            json.loads((HERE / "comparison.json").read_bytes()),
            json.loads((CHECKS / "operations.json").read_bytes())["last"][:10],
        )
    )
