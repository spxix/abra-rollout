"""Single-file offline reader for the 543-sample budget comparison and the 2,679-row simulation."""

import json
from itertools import chain
from math import ceil

from summary import (
    ABILITIES,
    CSS,
    DOCS,
    HERE,
    LABELS,
    NAMES,
    aa_counts,
    avg,
    percent,
    row_header,
    tok,
)

COLUMNS = {"simulated": "GenV1 256K 模拟", **LABELS}
STYLES = (
    CSS
    + """
main{max-width:1600px;padding:36px 28px 56px}
h1{font-size:clamp(22px,2.8vw,32px);color:#172d51}
header p{line-height:1.65;margin-top:6px}
nav{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:14px}
a{color:#28499e;text-decoration-color:#94a4ce;text-underline-offset:4px;font-size:13px}
section{scroll-margin-top:14px}
#budget{margin-top:24px}
#budget tbody tr:last-child>*{border-top:1px solid #a6b5ca;font-weight:640}
#budget thead th{white-space:normal;word-break:normal}
#budget td[data-label]{font-variant-numeric:tabular-nums}
#budget td:nth-child(5){color:#8c460e}
#budget td:nth-child(6){color:#09685d}
#budget b{color:inherit}
#budget strong{color:#28499e}
#budget h2{margin-bottom:9px}
#budget .finding{color:#243752;font-size:15px;margin:0 0 14px}
#budget .finding b{color:#28499e}
#scores td:nth-child(4) small,#scores td:nth-child(4) .fraction{color:#3c5080}
td:nth-child(8) em{background:#657080}
#lengths .count{font-size:12px;overflow-wrap:anywhere}
@media screen and (min-width:901px){
th:first-child,#lengths th:first-child{width:17%}
.ability{width:8%}.count{width:6%}#lengths .count{width:10%}
th,td{padding:10px 9px}
.aa-counts{font-size:11px;gap:3px 8px}
}
@media screen and (min-width:901px) and (max-width:1250px){
main{padding:22px 10px}.fraction{display:block;font-size:12px;margin:0}
th:first-child,#lengths th:first-child{width:17%}
th,td,td[data-label],th:nth-child(n+4),#lengths th,#lengths td{padding-inline:4px;font-size:12px}
#lengths td .stats>*{font-size:10px}
.ability span{padding-inline:2px;font-size:11px}
.aa-counts{grid-template-columns:auto;gap:1px}.condition{white-space:normal}
#budget b{font-size:13px}#budget thead th{font-size:12px}
}
@media screen and (min-width:1251px) and (max-width:1470px){
#lengths td .stats>*{font-size:11px}#lengths td[data-label]{padding-inline:6px}
}
@media screen and (min-width:901px) and (max-width:1030px){
#lengths thead .stats{display:none}
#lengths td .stats{grid-template-columns:1fr;gap:0}
#lengths td .stats>*{font-size:12px;display:flex;justify-content:space-between}
#lengths td .stats>*::before{content:attr(data-name);color:#536378;font-weight:400;font-size:11px}
}
@media screen and (max-width:900px){
td[data-label]::before{word-break:keep-all;max-width:142px}
#lengths tr:last-child th:first-child{grid-row:1/3;align-content:center}

main{padding:22px 14px}
#budget .finding{font-size:14px}
#budget td[data-label]::before{max-width:130px}
#budget tr:last-child .ability{display:none}
#budget tr:last-child th{padding-bottom:9px}
#lengths .count{max-width:140px;font-size:12px}
#budget td b,#budget td small{grid-column:2}
#budget td small{margin-top:0}
#scores .count,#budget .count{max-width:90px}
#scores .aa-counts{font-size:12px}
}
@media screen and (max-width:375px){
main{padding-inline:8px}#scores .aa-counts{font-size:11px;gap:3px 6px}
td[data-label]{padding-inline:7px}td[data-label]::before{max-width:109px}
#lengths td[data-label]{grid-template-columns:minmax(75px,1fr) minmax(154px,56%)}
}
@media print{
nav{display:none}main{padding:0}h1{font-size:19px}h2{font-size:16px}
#scores,#lengths{break-before:page;margin-top:0}
#budget{margin-top:20px}#budget .finding{font-size:13px}
#budget td,#budget th{padding-block:8px}
th:first-child,#lengths th:first-child{width:18%}.ability{width:8%}#lengths .count{width:10%;font-size:11px}
th,td,th:nth-child(n+4),td[data-label],#lengths th,#lengths td{padding-inline:4px}
#scores td,#scores th{padding-block:6px}
#lengths td .stats>*{font-size:10px}
thead th:nth-child(n+4){font-size:11px}
.fraction{margin-left:4px;font-size:11px}
.aa-counts{font-size:10px;gap:2px 5px}.ability span{font-size:10px;padding-inline:4px}
}
"""
)


def signed(value):
    return f"{value:+,}".replace("-", "−") if value else "0"


def order(results):
    by_ability = {}
    for key in results:
        by_ability.setdefault(ABILITIES[key], []).append(key)
    return list(chain.from_iterable(by_ability.values()))


def table(title, rows, labels, lengths=False):
    metrics = (
        '<small class="stats"><span>均值</span><span>中位数</span><span>P95</span></small>'
        if lengths
        else ""
    )
    head = "".join(f'<th scope="col">{label}{metrics}</th>' for label in labels)
    count = "统计题数" if lengths else "题数"
    return f'<table aria-label="{title}"><thead><tr><th scope="col">基准</th><th class="ability" scope="col">能力分类</th><th class="count" scope="col">{count}</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def budget(data):
    labels = ("答对率", "再截断率", "正常交付率", "挽回分数", "新增输出 tokens")
    subset = data["recovery"]
    total = data["all_selected"]
    rows = []
    for u in [*order(subset), "all"]:
        a = total if u == "all" else subset[u]
        n = a["n"]
        head = (
            row_header(u, format(n, ","))
            .replace("全部基准", "选中题合计")
            .replace("（净分率）", "")
        )
        cells = []
        for label, key in zip(labels[:3], ("correct", "length", "normal"), strict=True):
            x = a[key]
            cells.append(
                f'<td data-label="{label}"><b>{percent(x, n)}</b><small>{x:,} / {n:,}</small></td>'
            )
        delta = "—" if u == "all" else signed(a["net"])
        cells.append(f'<td data-label="{labels[3]}"><b>{delta}</b></td>')
        cells.append(
            f'<td data-label="{labels[4]}"><b>{signed(a["delta"])}</b><small>新输出 {a["output"]:,}</small></td>'
        )
        rows.append(f"<tr>{head}{''.join(cells)}</tr>")
    selected = table("单轮截断题的重采结果", rows, labels)
    affected = [data["results"][k] for k in subset if k != "aa"]
    lost = sum(v["kd"]["score"] - v["genv1"]["score"] for v in affected)
    gained = sum(v["simulated"]["score"] - v["genv1"]["score"] for v in affected)
    matched = sum(v["kd_recovered"] for k, v in subset.items() if k != "aa")
    available = sum(v["kd_correct"] for k, v in subset.items() if k != "aa")
    m = sum(subset[u]["correct"] for u in ("apex", "arxivmath"))
    h = subset["hle_diamond"]["correct"]
    text = f"提高上限后，<b>{total['normal']} 题正常交付，{total['correct']} 题答对</b>。其中数学答对 {m} 题，HLE-Diamond 答对 {h} 题。{total['length']} 题再次截断，{total['empty']} 题正常停止但空答。"
    return f"""<section id="budget"><h2>原先截断的 543 题</h2>
<p class="finding">{text}</p>{selected}
<p class="finding">在涉及重采的五项按题计分的基准中，GenV1 比原版 KD 少答对或通过的题数从 <b>{lost} 降至 {lost - gained}</b>，差距缩小 {percent(gained, lost)}。选中题里有 {available} 题原版 KD 得分，其中 {matched} 题被 GenV1 追回。AA-OmniScience 单独看净分。</p>
<p>每题独立重采一次。正常交付指正常停止且有非空回答，包含答错的题。答对率按满分题数计算。AA-OmniScience 的挽回分数按答对减答错计算，其余为新增答对题数。不同指标不合并计分。</p>
<p>原作答每题均输出 131,072 tokens，合计 {total["old_output"]:,}。新增输出为重采输出减同题原输出。答对题中有 {total["correct_above_128k"]} 题超过旧上限，{total["correct_within_128k"]} 题在旧上限内完成。本次重采包含采样波动。</p></section>"""


def render(data):
    results = data["results"]
    assert set(results) == set(NAMES)
    scores = []
    lengths = []
    notes = []
    for u in order(results):
        n = results[u]["genv1"]["n"]
        cells = []
        for lane, label in COLUMNS.items():
            g = results[u][lane]
            assert n == g["n"] == g["scored"] + g["pending"]
            if g["pending"]:
                notes.append(f"{label} 的 {NAMES[u]} 有 {g['pending']} 题未判分")
            x = g["score"]
            val = (f"{x:+d}" if u == "aa" else str(x)).replace("-", "−")
            detail = aa_counts(g) if u == "aa" else ""
            cells.append(
                f'<td data-label="{label}"><div><b>{percent(x, n, u == "aa")}</b><span class="fraction">{val} / {n:,}</span></div><small>平均 {tok(avg(g["lengths"]))}</small>{detail}</td>'
            )
        scores.append(f"<tr>{row_header(u, format(n, ','))}{''.join(cells)}</tr>")
    stats = {u: {l: r[l]["lengths"] for l in COLUMNS} for u, r in results.items()}
    sorted_units = sorted(stats, key=lambda u: -avg(stats[u]["simulated"]))
    stats["all"] = data["total"]
    scale = (
        ceil(max(avg(v) for g in stats.values() for v in g.values()) / 10000) * 10000
    )
    for u in sorted_units + ["all"]:
        counts = [f"{stats[u][l]['n']:,}" for l in COLUMNS]
        n = counts[0] if len(set(counts)) == 1 else " / ".join(counts)
        cells = []
        for lane, label in COLUMNS.items():
            v = stats[u][lane]
            width = 100 * avg(v) / scale
            cells.append(
                f'<td data-label="{label}"><div class="stats"><b data-name="均值">{tok(avg(v))}</b><span data-name="中位数">{tok(v["p50"])}</span><span data-name="P95">{tok(v["p95"])}</span></div><i aria-hidden="true"><em style="width:{width:.4f}%"></em></i></td>'
            )
        lengths.append(f"<tr>{row_header(u, n)}{''.join(cells)}</tr>")
    title = "DeepSeek V4.1 Flash 1214 · GenV1 输出预算对照"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {data["date"]}</title><link rel="icon" href="data:,"><style>{STYLES}</style></head>
<body><main><header><h1>{title}</h1>
<p>{data["date"]}　·　单次上限从 131,072 提至 262,144 tokens　·　单轮重采 543 题　·　完整对照每列 11 项、2,679 题</p>
<nav aria-label="页内导航"><a href="#budget">截断题恢复</a><a href="#scores">完整成绩</a><a href="#lengths">轨迹长度</a></nav></header>
{budget(data)}
<section id="scores"><h2>完整成绩 · 全部替换 543 题后的模拟</h2>
{table("完整评测成绩", scores, COLUMNS.values())}
<p>模拟列无条件采用 543 份新作答，其余 2,136 题沿用原版 GenV1，含 19 道多轮截断题。其余四列保留原评测。{"。".join(notes)}。未判分题保留在分母中，未计为答错。</p>
<p>四个裁判项统一由原版 1214 KD 判分。AA-OmniScience 净分为答对减答错，部分正确、未尝试和截断均计零。平均输出与长度表口径一致，1 K 为 1,000 tokens。</p></section>
<section id="lengths"><h2>轨迹输出长度 · 按模拟列均值降序</h2>
{table("轨迹输出长度", lengths, COLUMNS.values(), True)}
<p>仅统计有计量的已判分作答。逐题累计各轮输出，含思考与工具调用，排除输入、工具返回和裁判。条形表示均值，统一刻度为 0 至 {scale // 1000}K。</p>
<p>统计题数按表头顺序列出。Suwen 的 HLE-Diamond 有 2 题未判分，AutomationBench 有 1 题缺计量。P95 为第 95 百分位数，全部基准按逐题数据合并计算。</p></section>
</main></body></html>"""


if __name__ == "__main__":
    data = json.loads((HERE / "budget-256k/comparison.json").read_bytes())
    (DOCS / "budget-256k.html").write_text(render(data))
