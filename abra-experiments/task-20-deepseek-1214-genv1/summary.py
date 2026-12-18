"""Render four comparable services from the certified Task-20 aggregates, offline."""

import json
import sys
from itertools import chain
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks" / HERE.name
sys.path.insert(0, str(HERE.parent / "task-19-deepseek-1214-kd"))
import publish as layout
from publish import ABILITIES, NAMES, aa_counts, avg, percent, row_header, tok

LABELS = {
    "genv1": "1214 GenV1",
    "genbio": "1214 GenBio KDv1",
    "kd": "1214 KD（原版）",
    "suwen": "1214 Suwen",
}
CSS = (
    layout.CSS
    + """
main{max-width:1510px}th:first-child{width:20%}.ability{width:9%}.count{width:6%}
#lengths th:first-child{width:19%}#lengths .count{width:10%}
td:nth-child(7) em{background:#76629b}
@media screen and (min-width:901px) and (max-width:1180px){
main{padding:24px 12px}.stats b,.stats span{font-size:11px}
th:nth-child(n+4),td[data-label]{padding-inline:5px}
.aa-counts{font-size:11px;gap:2px 5px}.fraction{margin:0 0 0 5px}
}
@media screen and (max-width:900px){
tbody th:first-child,#lengths tbody th:first-child,.ability,.count,#lengths .count{width:auto}
.count,#lengths .count{max-width:134px}
}
@media screen and (max-width:380px){
main{padding-inline:9px}td[data-label]::before{max-width:100px}
td[data-label]{padding-inline:7px}.aa-counts{font-size:11px;gap:3px 9px}
#lengths td[data-label]{grid-template-columns:minmax(75px,1fr) minmax(152px,56%)}
}
@media print{
th:nth-child(n+4),td[data-label],#lengths th,#lengths td{padding-inline:6px}
.stats b,.stats span{font-size:11px}.aa-counts{gap:2px 6px}.fraction{font-size:11px;margin-left:5px}
}
"""
)


def table(title, rows, lengths=False):
    sub = (
        '<small class="stats"><span>均值</span><span>中位数</span><span>P95</span></small>'
        if lengths
        else ""
    )
    heads = "".join(f'<th scope="col">{label}{sub}</th>' for label in LABELS.values())
    return (
        f'<table aria-label="{title}"><thead><tr><th scope="col">基准</th>'
        f'<th scope="col" class="ability">能力分类</th><th scope="col" class="count">{"统计题数" if lengths else "题数"}</th>'
        f"{heads}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def render(data, date):
    results = data["results"]
    assert set(results) == set(ABILITIES)
    scores, lengths, notes = [], [], []
    groups = {}
    for u in results:
        groups.setdefault(ABILITIES[u], []).append(u)
    for u in chain.from_iterable(groups.values()):
        n = results[u]["genv1"]["n"]
        cells = []
        for lane, label in LABELS.items():
            g = results[u][lane]
            assert n == g["n"] == g["scored"] + g["pending"]
            if g["pending"]:
                notes.append(f"{label} 的 {NAMES[u]} 有 {g['pending']} 题未判分")
            x = g["score"]
            val = (f"{x:+d}" if u == "aa" else str(x)).replace("-", "−")
            score = (
                f'<b>{percent(x, n, u == "aa")}</b><span class="fraction">{val} / {n:,}</span>'
                if g["scored"]
                else "—"
            )
            detail = aa_counts(g) if u == "aa" else ""
            cells.append(
                f'<td data-label="{label}"><div>{score}</div><small>平均 {tok(avg(g["lengths"]))}</small>{detail}</td>'
            )
        scores.append(f"<tr>{row_header(u, format(n, ','))}{''.join(cells)}</tr>")
    stats = {
        u: {lane: r[lane]["lengths"] for lane in LABELS} for u, r in results.items()
    }
    for lane in LABELS:
        assert sum(r[lane]["n"] for r in results.values()) == 2679
        for key in ("n", "total"):
            assert sum(g[lane][key] for g in stats.values()) == data["total"][lane][key]
    order = sorted(stats, key=lambda u: avg(stats[u]["genv1"]) or 0, reverse=True)
    stats["all"] = data["total"]
    scale = max(
        10000,
        ceil(max(avg(v) or 0 for g in stats.values() for v in g.values()) / 10000)
        * 10000,
    )
    for u in order + ["all"]:
        counts = [f"{stats[u][lane]['n']:,}" for lane in LABELS]
        count = counts[0] if len(set(counts)) == 1 else " / ".join(counts)
        cells = []
        for lane, label in LABELS.items():
            v = stats[u][lane]
            width = 100 * (avg(v) or 0) / scale
            cells.append(
                f'<td data-label="{label}"><div class="stats"><b data-name="均值">{tok(avg(v))}</b><span data-name="中位数">{tok(v["p50"])}</span><span data-name="P95">{tok(v["p95"])}</span></div><i aria-hidden="true"><em style="width:{width:.4f}%"></em></i></td>'
            )
        lengths.append(f"<tr>{row_header(u, count)}{''.join(cells)}</tr>")
    pending = (
        "。".join(notes) + "。未判分题保留在分母中，不计为答错。"
        if notes
        else "四路均已判分。"
    )
    title = "DeepSeek V4.1 Flash 1214 · GenV1 与三路对照"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · {date} · 每路 11 项 2,679 题</title><link rel="icon" href="data:,"><style>{CSS}</style></head>
<body><main><header><h1>{title}</h1><p>{date}　·　每路 11 项公开基准，共 2,679 题</p></header>
<section id="scores"><h2>评测成绩</h2>{table("评测成绩", scores)}
<p>BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一使用原版 1214 KD 裁判。{pending}</p>
<p>AA-OmniScience 净分为答对数减答错数，部分正确、未尝试和作答截断计零。净分率按固定题数计算。平均输出与下表口径一致，1 K 为 1,000 token。</p></section>
<section id="lengths"><h2>轨迹输出长度</h2>{table("轨迹输出长度", lengths, True)}
<p>仅统计有计量的已判分作答。逐题累计各轮输出，含思考与工具调用，排除输入、工具返回和裁判输出。条形表示均值，统一刻度为 0 至 {scale // 1000}K。</p>
<p>统计题数按 GenV1、GenBio KDv1、原版 KD、Suwen 顺序列出。P95 为第 95 百分位数，全部基准按逐题数据合并计算。</p></section></main></body></html>"""


if __name__ == "__main__":
    data = json.loads((HERE / "comparison.json").read_bytes())
    operations = json.loads(
        (HERE / "t20-deepseek-1214-genv1/checks/operations.json").read_bytes()
    )
    (DOCS / "summary.html").write_text(render(data, operations["last"][:10]))
