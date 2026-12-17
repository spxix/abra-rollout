"""Produce two offline tables using only the aggregate comparison."""

from math import ceil
from records import HERE, CHECKS, read, require
from compare import NAMES, LANES, LABELS, ORDER

DOCS = HERE.parents[1] / "abra-tasks" / HERE.name
CSS = """
*{box-sizing:border-box}html{color:#172238;background:#f5f7fa;font-family:Inter,"PingFang SC","Noto Sans CJK SC","Microsoft YaHei",Arial,sans-serif;font-variant-numeric:tabular-nums}
body{margin:0}main{max-width:1240px;padding:48px 36px;margin:auto}h1,h2,p{margin:0}
h1{font-size:clamp(21px,3vw,31px);line-height:1.4;letter-spacing:-.025em}
header p{font-size:14px;margin-top:9px;color:#526177}
section{margin-top:36px}h2{font-size:20px;margin-bottom:14px}
table{width:100%;border-collapse:separate;border-spacing:0;table-layout:fixed;border:1px solid #d7dfe8;border-radius:12px;background:white;font-size:14px}
th,td{text-align:right;padding:11px 16px;border-bottom:1px solid #e6ebf1;line-height:1.46;vertical-align:middle}
th:first-child{text-align:left;width:25%}th:nth-child(2),td:nth-child(2){width:8%;color:#526177}
thead th{background:#ebf0f6;color:#33445b;font-size:14px;font-weight:600}
thead th:first-child{border-radius:11px 0 0 0}thead th:last-child{border-radius:0 11px 0 0}
tbody th{font-weight:550}tbody tr:last-child>*{border:0}tbody tr:hover{background:#f5f8fc}
.condition{display:inline-block;white-space:nowrap}
td:nth-child(3){background:#f3f6ff}thead th:nth-child(3){background:#e5ebfd;color:#2f4ba0}
b{font-weight:660;font-size:16px}td:nth-child(3) b{color:#28499e}small{display:block;font-size:12px;color:#536378;margin-top:2px}
.fraction{display:inline-block;color:#465773;font-size:13px;margin-left:9px}
section p{color:#536378;font-size:13px;line-height:1.7;margin:10px 2px 0}
#lengths th:first-child{width:21%}#lengths th:nth-child(2),#lengths td:nth-child(2){width:12%;font-size:13px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);align-items:baseline;gap:3px}
.stats span{font-size:13px}.stats b{font-size:14px}
i{display:block;height:5px;background:#e3e9f1;margin-top:6px;border-radius:3px}
i em{display:block;height:100%;border-radius:3px;background:#3b529f}
td:nth-child(4) em{background:#107f7c}td:nth-child(5) em{background:#ae6a29}
#lengths tbody tr:last-child>*{border-top:1px solid #c3d0df;font-weight:650}
@media screen and (max-width:1100px){main{padding:30px 18px}th,td{padding:9px 8px}th:first-child{width:23%}thead th,td,th{font-size:13px}.fraction{font-size:12px;margin-left:5px}b{font-size:15px}.stats span,.stats b{font-size:12px}}
@media screen and (max-width:840px){
main{padding:24px 14px}section{margin-top:26px}h2{font-size:18px;margin-bottom:10px}
table,tbody{display:block}table{border:0;background:transparent}
thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
tr{display:grid;grid-template-columns:minmax(0,1fr) auto;border-radius:9px;background:white;border:1px solid #d7dfe8;margin-bottom:12px;overflow:hidden}
tr th:first-child,#lengths th:first-child{width:auto;text-align:left}
tbody td:nth-child(2),#lengths tbody td:nth-child(2){width:auto;max-width:140px}
tbody td:nth-child(2)::after{content:" 题"}
#lengths tbody td:nth-child(2){display:block;align-self:center;max-width:126px}
tr>*{padding:9px 10px;align-self:stretch;border:0}
tbody th,td:nth-child(2){background:#eaf0f6;display:flex;align-items:center}
tbody th{display:block;overflow-wrap:anywhere}
td:nth-child(n+3){grid-column:1/-1;text-align:right;display:grid;grid-template-columns:1fr auto;align-items:center;border-top:1px solid #edf1f5}
td:nth-child(n+3)::before{content:attr(data-label);grid-row:1/3;text-align:left;font-size:12px;font-weight:600;max-width:120px;padding-right:6px}
td small{grid-column:2}#lengths td:nth-child(n+3){grid-template-columns:minmax(85px,1fr) minmax(160px,55%)}
#lengths .stats,#lengths i{grid-column:2}#lengths .stats>*:before{content:attr(data-name);display:block;font-size:10px;color:#56677e;font-weight:400}
#lengths tbody tr:last-child>*{border:0}
}
@page{size:A4 landscape;margin:9mm 10mm}
@media print{*{print-color-adjust:exact;-webkit-print-color-adjust:exact}html,body{background:white}main{padding:0}h1{font-size:19px}header p{margin-top:3px;font-size:11px}section{margin-top:12px}
h2{font-size:15px;margin:0 0 7px}#lengths{break-before:page;margin-top:0}table{font-size:12px}th,td{padding:5px 11px;line-height:1.3}
thead th,b{font-size:13px}small,.fraction{font-size:11px}section p{font-size:11px;line-height:1.5;margin-top:6px}
#lengths th,#lengths td{padding:8px 10px}.stats b,.stats span{font-size:12px}tr{break-inside:avoid}}
"""


def avg(d):
    return d["total"] / d["n"] if d["n"] else None


def tok(v):
    return f"{v / 1000:.1f}K" if v is not None else "—"


def percent(x, n, signed=False):
    return (f"{100 * x / n:+.2f}%" if signed else f"{100 * x / n:.2f}%").replace(
        "-", "−"
    )


def title(unit):
    name, sep, condition = NAMES.get(unit, "全部基准").partition("（")
    return name + (f'<span class="condition">{sep}{condition}</span>' if sep else "")


def table(title, body, flag=False):
    sub = (
        '<small class="stats"><span>均值</span><span>中位数</span><span>P95</span></small>'
        if flag
        else ""
    )
    names = "".join(f'<th scope="col">{label}{sub}</th>' for label in LABELS)
    return (
        f'<table aria-label="{title}"><thead><tr><th scope="col">基准</th><th scope="col">{"统计题数" if flag else "题数"}</th>{names}</tr></thead><tbody>'
        + "".join(body)
        + "</tbody></table>"
    )


def render(data, date):
    results = data["results"]
    notes = []
    rows = []
    stats = {k: {l: r[l]["lengths"] for l in LANES} for k, r in results.items()}
    full = data["total"]
    for lane in LANES:
        require(
            sum(r[lane]["n"] for r in results.values()) == 2679
            and sum(x[lane]["n"] for x in stats.values()) == full[lane]["n"]
        )
    for unit in ORDER:
        group = results[unit]
        n = group["kd"]["n"]
        cells = []
        for l, label in zip(LANES, LABELS):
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
            cells.append(
                f'<td data-label="{label}"><div>{score}</div><small>平均 {tok(avg(g["lengths"]))}</small></td>'
            )
        rows.append(
            f'<tr><th scope="row">{title(unit)}</th><td>{n:,}</td>{"".join(cells)}</tr>'
        )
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
    order = sorted(ORDER, key=lambda k: avg(stats[k]["genbio"]) or 0, reverse=True)
    stats["all"] = full
    for unit in order + ["all"]:
        group = stats[unit]
        totals = [f"{group[l]['n']:,}" for l in LANES]
        n = totals[0] if len(set(totals)) == 1 else " / ".join(totals)
        cells = []
        for l, label in zip(LANES, LABELS):
            v = group[l]
            width = 100 * (avg(v) or 0) / scale
            cells.append(
                f'<td data-label="{label}"><div class="stats"><b data-name="均值">{tok(avg(v))}</b><span data-name="中位数">{tok(v["p50"])}</span><span data-name="P95">{tok(v["p95"])}</span></div><i aria-hidden="true"><em style="width:{width:.4f}%"></em></i></td>'
            )
        lengths.append(
            f'<tr><th scope="row">{title(unit)}</th><td>{n}</td>{"".join(cells)}</tr>'
        )
    second = table("轨迹输出长度", lengths, True)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek V4.1 Flash 1214 三路评测 · {date} · 每路 11 项 2,679 题</title><link rel="icon" href="data:,"><style>{CSS}</style></head>
<body><main><header><h1>DeepSeek V4.1 Flash 1214 三路评测</h1><p>{date}　·　每路 11 项公开基准，共 2,679 题</p></header>
<section id="scores"><h2>评测成绩</h2>{first}
<p>BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一使用原版 1214 KD 裁判。{pending}</p>
<p>AA-OmniScience 净分为答对数减答错数，部分正确、未尝试和作答截断计零。净分率按净分除以题数计算。平均输出与下表口径一致，1 K 为 1,000 token。</p></section>
<section id="lengths"><h2>轨迹输出长度</h2>{second}
<p>仅统计有计量的已判分作答。逐题累计各轮输出，含思考与工具调用，排除输入、工具返回和裁判输出。条形表示均值，统一刻度为 0 至 {scale // 1000}K。</p>
<p>统计题数不同时，按微调版、原版 KD、Suwen 顺序列出。P95 为第 95 百分位数，全部基准按逐题数据合并计算。</p></section></main></body></html>"""


if __name__ == "__main__":
    (DOCS / "summary.html").write_text(
        render(
            read(HERE / "comparison.json"),
            read(CHECKS / "operations.json")["last"][:10],
        )
    )
