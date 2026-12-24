"""Build the 4-model offline comparison from sealed Task-31 decisions and published controls."""

import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks" / HERE.name
ROOT = HERE / "t31-deepseek-1214-9source1224"
BATCH = ROOT / "t31-main"
T30 = HERE.parent / "task-30-deepseek-1214-alldata1221"
T23 = HERE.parent / "task-23-deepseek-1214-genv1-genbiov1"
T19 = HERE.parent / "task-19-deepseek-1214-kd"
sys.path[:0] = [
    str(HERE.parents[1] / "general-rollout"),
    str(HERE.parent / "task-20-deepseek-1214-genv1"),
]
import budget_summary as web
from core import archive, decisions, ledger, prepare
from core.diagnostics import distribution
from core.files import encoded, freeze, read, sha, write

CURRENT = "9source1224"
ALLDATA = "alldata1221"
GENV1 = "genv1_genbiov1"
KD = "kd"
LABELS = {
    CURRENT: "9source1224",
    ALLDATA: "AllData1221",
    GENV1: "GenV1 GenBioV1",
    KD: "1214 KD（原版）",
}


def check(ok):
    if not ok:
        raise ValueError("Task-31 comparison mismatch")


def output(pair):
    """Match Task-19/Task-30 token count, including the usage fallback for tool turns."""
    sample, row = pair
    path = (
        archive.packet(BATCH, sample, "answer")
        / row["identity"]["run"]
        / "archive.json"
    )
    raw = path.read_bytes()
    check(sha(raw) == row["archive_sha256"])
    data = json.loads(raw)
    replies = (d for kind, d in data["wire"] if kind == "abra.response")
    counted = []
    for turn, wire in zip(data["assistants"], replies):
        check(
            turn["model"] == row["teacher"]["model"] and turn["thinkingLevel"] == "max"
        )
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
            and prompt + tokens
        ):
            counted.append(tokens)
    return sum(counted) if counted else None


def collect():
    rows = ledger.manifest(BATCH, prepare.BASE, archived=True)
    align = read(ROOT / "checks/alignment.json")
    check(align["manifest"] == read(BATCH / "manifest.sha256"))
    check(align["order"] == sha(encoded([vars(s) for s in rows])))
    check(align["materials"] == sha(encoded(list(rows.values()))))
    for src in [
        T19 / "t19-deepseek-1214-kd",
        T23 / "t23-deepseek-1214-genv1-genbiov1",
        T30 / "t30-deepseek-1214-alldata1221",
    ]:
        prior = read(src / "checks/alignment.json")
        check(all(align[k] == prior[k] for k in ("order", "materials", "rows")))
    t30 = read(T30 / "results.json")
    t23 = read(T23 / "results.json")
    t19 = read(T19 / "comparison.json")
    check(t30["total"][KD] == t23["total"][KD] == t19["total"][KD])
    check(t30["total"][GENV1] == t23["total"][GENV1])
    check(t23["judge"]["model"] == read(BATCH / "schedule.json")["judge"]["model"])
    check(
        read(BATCH / "retirement.json")["readback"]
        and not read(ROOT / "resources.json")["live"]
    )
    effective = decisions.effective(BATCH, rows)
    check(len(effective) == align["rows"] == 2679)
    check(
        all(
            x["archive_verified"]
            and x["replay_verified"]
            and x["score"] == x["recorded_score"]
            and x["state"] == "scored"
            and x["teacher"]["model"] == "dsflash1214-9source1224"
            for x in effective.values()
        )
    )
    with ThreadPoolExecutor(6) as pool:
        outputs = dict(zip(effective, pool.map(output, effective.items()), strict=True))
    report = read(BATCH / "report.json")["groups"]
    results, checks = {}, {}
    fields = ("n", "scored", "pending", "score", "lengths", "failures")
    for unit, n in align["coverage"].items():
        group = {s: v for s, v in effective.items() if s.dataset == unit}
        check(n == len(group) == report[unit]["scored"] == report[unit]["planned"])
        labels = Counter(v["result"]["label"] for v in group.values())
        score = sum(v["score"] for v in group.values())
        check(
            score == report[unit]["totals"]["score"]
            and labels == report[unit]["labels"]
        )
        lengths = distribution([outputs[s] for s in group if outputs[s] is not None])
        failures = {k: v for k, v in labels.items() if k != "A"} if unit == "aa" else {}
        results[unit] = {
            CURRENT: dict(
                n=n,
                scored=n,
                pending=0,
                score=score,
                lengths=lengths,
                failures=failures,
            )
        }
        spots = t30["spot_checks"][unit]
        case = spots[ALLDATA]["case"]
        (sample,) = (s for s, v in group.items() if v["case_sha256"] == case)
        chosen = group[sample]
        checks[unit] = {
            CURRENT: dict(
                case=case,
                sample=sample.index,
                identity=chosen["identity"],
                score=chosen["score"],
                output=outputs[sample],
            )
        }
        for lane in (ALLDATA, GENV1, KD):
            col = t30["results"][unit][lane]
            if lane == KD:
                check(all(col[k] == t19["results"][unit][lane][k] for k in fields))
            results[unit][lane] = {k: col[k] for k in fields}
            rec = spots[lane]
            check(rec["case"] == case and rec["sample"] == sample.index)
            checks[unit][lane] = dict(
                case=case,
                sample=sample.index,
                identity=rec["identity"],
                score=rec["score"],
                output=rec["output"],
            )
    total = {
        CURRENT: distribution([n for n in outputs.values() if n is not None]),
        ALLDATA: t30["total"][ALLDATA],
        GENV1: t30["total"][GENV1],
        KD: t30["total"][KD],
    }
    return dict(
        results=results,
        total=total,
        spot_checks=checks,
        decisions=read(BATCH / "decisions.sha256"),
        history=sha((T30 / "results.json").read_bytes()),
        date=read(ROOT / "resources.json")["at"][:10],
    )


def render(data):
    results = data["results"]
    check(set(results) == set(web.NAMES))
    stats = {u: {k: g[k]["lengths"] for k in LABELS} for u, g in results.items()}
    for k in LABELS:
        for field in ("n", "total"):
            check(
                sum(group[k][field] for group in stats.values())
                == data["total"][k][field]
            )
        check(data["total"][k]["n"] == 2679)
    scores, lengths = [], []
    for unit in web.order(results):
        n = results[unit][CURRENT]["n"]
        cells = []
        for lane, label in LABELS.items():
            g = results[unit][lane]
            check(g["n"] == g["scored"] == n == g["lengths"]["n"] and not g["pending"])
            score = g["score"]
            count = f"{score:+d}".replace("-", "−") if unit == "aa" else str(score)
            detail = web.aa_counts(g) if unit == "aa" else ""
            cells.append(
                f'<td data-label="{label}"><div class="value"><b>{web.percent(score, n, unit == "aa")}</b>'
                f"<span>{count} / {n:,}</span></div><small>平均 {web.tok(web.avg(g['lengths']))}</small>{detail}</td>"
            )
        scores.append(
            f"<tr>{web.row_header(unit, format(n, ','))}{''.join(cells)}</tr>"
        )
    units = sorted(stats, key=lambda u: -web.avg(stats[u][CURRENT]))
    stats["all"] = data["total"]
    scale = 10000 * ceil(
        max(web.avg(v) for group in stats.values() for v in group.values()) / 10000
    )
    for unit in units + ["all"]:
        cells = []
        for lane, label in LABELS.items():
            g = stats[unit][lane]
            mean = web.avg(g)
            cells.append(
                f'<td data-label="{label}"><div class="stats"><b data-name="均值">{web.tok(mean)}</b>'
                f'<span data-name="中位数">{web.tok(g["p50"])}</span><span data-name="P95">{web.tok(g["p95"])}</span></div>'
                f'<i aria-hidden="true"><em style="width:{100 * mean / scale:.4f}%"></em></i></td>'
            )
        lengths.append(
            f"<tr>{web.row_header(unit, format(stats[unit][CURRENT]['n'], ','))}{''.join(cells)}</tr>"
        )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DeepSeek V4.1 Flash 1214 9source1224 四模型评测对比</title><link rel="icon" href="data:,">
<style>{CSS}</style></head><body><main>
<header><div><div class="family">DeepSeek V4.1 Flash 1214</div><h1>9source1224 四模型评测对比</h1></div>
<p><time>{data["date"]}</time><span>每个模型 11 项基准，共 2,679 题</span></p></header>
<section id="scores"><div class="heading"><h2>评测成绩</h2><a href="#lengths">查看轨迹输出长度 ↓</a></div>
{web.table("评测成绩", scores, LABELS.values())}
<p>AA-OmniScience 净分为答对数减答错数。部分正确、未尝试和截断计零。其余基准显示答对率或通过率。平均输出按每题累计，1 K 为 1,000 tokens。</p>
<p>9source1224 与 AllData1221 均使用首次有效作答。GenV1 GenBioV1 沿用已发布成绩，含 59 题作答超时补测和 1 题原补丁重验。</p>
<p>BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 使用同名 1214 裁判。9source1224 与 AllData1221 经网关判分，GenV1 GenBioV1 与原版 1214 KD 沿用原版 1214 KD 服务。</p>
</section>
<section id="lengths"><div class="heading"><h2>轨迹输出长度</h2><a href="#scores">返回评测成绩 ↑</a></div>
{web.table("轨迹输出长度", lengths, LABELS.values(), True)}
<p>按 9source1224 的平均输出降序排列。条形表示均值，统一刻度为 0 至 {scale // 1000}K。每题累计模型各轮输出，含思考和工具调用，排除输入、工具返回和裁判输出。</p>
<p>1 K 为 1,000 tokens。P95 为第 95 百分位数。全部基准的均值与分位数按每个模型的 2,679 份作答分别计算。</p>
</section></main></body></html>"""


CSS = """
:root, .light, .light-theme {
  --slate-1: #fcfcfd;
  --slate-2: #f9f9fb;
  --slate-3: #f0f0f3;
  --slate-4: #e8e8ec;
  --slate-5: #e0e1e6;
  --slate-6: #d9d9e0;
  --slate-7: #cdced6;
  --slate-8: #b9bbc6;
  --slate-9: #8b8d98;
  --slate-10: #80838d;
  --slate-11: #60646c;
  --slate-12: #1c2024;
  --indigo-2: #f7f9ff;
  --indigo-4: #e1e9ff;
  --indigo-7: #abbdf9;
  --indigo-8: #8da4ef;
  --indigo-9: #3e63dd;
  --indigo-11: #3a5bc7;
  --indigo-12: #1f2d5c;
  --teal-3: #e0f8f3;
  --teal-10: #0d9b8a;
  --teal-12: #0d3d38;
  --plum-9: #ab4aba;
  --orange-9: #f76b15;
}
:root{
 --page:var(--slate-2);--paper:var(--slate-1);--ink:var(--slate-12);--muted:var(--slate-11);
 --rule:var(--slate-6);--head:var(--slate-3);--track:var(--slate-4);
 --focus-bg:var(--indigo-2);--focus-head:var(--indigo-4);
 --title:var(--indigo-12);--accent:var(--indigo-11);--badge:var(--teal-3);--badge-text:var(--teal-12);
 --m1:var(--indigo-9);--m2:var(--teal-10);--m3:var(--plum-9);--m4:var(--orange-9);
 --fine:12px;--base:14px;--large:24px
}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:var(--base)/1.45 Inter,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",Arial,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1440px;margin:auto;padding:34px 32px 52px}
h1,h2,p{margin:0}
header,.heading,header p{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:6px 20px}
header{align-items:end;padding-bottom:18px;border-bottom:.5px solid var(--rule)}
.family{color:var(--accent);font-weight:650;letter-spacing:.02em}
h1{color:var(--title);font-size:var(--large);line-height:1.35;margin-top:4px}
header p{font-size:var(--base);color:var(--muted);margin-bottom:2px}
section{margin-top:24px;scroll-margin-top:16px}
section+section{margin-top:34px}
.heading{margin-bottom:12px}
h2{font-size:var(--base);color:var(--title)}
a{color:var(--accent);font-size:var(--fine);text-underline-offset:4px;text-decoration-color:var(--indigo-7)}
a:focus-visible{outline:2px solid var(--indigo-8);outline-offset:4px}
section p{font-size:var(--fine);color:var(--muted);line-height:1.65;margin-top:5px}
table+p{margin-top:13px}
table{width:100%;table-layout:fixed;border-spacing:0;background:var(--paper);border:.5px solid var(--rule);border-radius:10px;overflow:hidden}
th,td{text-align:right;vertical-align:middle;padding:10px 12px}
thead th{font-weight:650;background:var(--head);color:var(--title);vertical-align:bottom;padding-block:12px}
th:first-child{width:19%;text-align:left}
tbody th{font-weight:600}
.condition{display:block;font-size:var(--fine);color:var(--muted);font-weight:400}
.ability{width:8%;text-align:left;padding-inline:6px}
.ability span{display:inline-block;white-space:nowrap;font-size:var(--fine);padding:2px 6px;border-radius:4px;background:var(--badge);color:var(--badge-text)}
.count{width:6%;padding-inline:4px 10px;color:var(--muted)}
tbody tr>*{border-top:.5px solid var(--rule)}
tr>:nth-child(4){--bar:var(--m1)}
tr>:nth-child(5){--bar:var(--m2)}
tr>:nth-child(6){--bar:var(--m3)}
tr>:nth-child(7){--bar:var(--m4)}
thead th:nth-child(n+4)::before{content:"";background:var(--bar);display:inline-block;width:8px;height:8px;border-radius:2px;margin:0 6px 1px 0}
thead th:nth-child(4){background:var(--focus-head)}
td:nth-child(4){background:var(--focus-bg)}
td:nth-child(4) b{color:var(--accent)}
.value{display:flex;gap:8px;align-items:baseline;justify-content:flex-end}
.value span,small,.aa-counts{font-size:var(--fine);color:var(--muted)}
.value span{min-width:9ch}
small{display:block;margin-top:2px}
.aa-counts{display:grid;grid-template-columns:auto auto;justify-content:end;gap:2px 10px;margin-top:6px}
.aa-counts span{white-space:nowrap}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;align-items:baseline}
td .stats{font-size:var(--fine)}
i,em{display:block;border-radius:4px}
i{background:var(--track);height:5px;margin-top:7px}
em{background:var(--bar);height:100%}
#lengths tbody tr:last-child>*{font-weight:650;background:var(--head)}
#lengths tbody tr:last-child td:nth-child(4){background:var(--focus-head)}
@media screen and (max-width:1180px){
 main{padding:24px 14px 36px}th,td{padding:8px 6px}.count{padding-right:6px}
 th:first-child{width:19%}
}
@media screen and (max-width:960px){
 main{padding:20px 12px 30px}header{padding-bottom:13px}header p{font-size:var(--fine);gap:5px 14px}
 section{margin-top:18px}table,tbody{display:block;border:0;border-radius:0;background:none}thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
 tbody tr{display:grid;grid-template-columns:minmax(0,1fr) auto;background:var(--paper);border:.5px solid var(--rule);border-radius:8px;margin-bottom:12px;overflow:hidden}
 tbody tr>*{padding:8px 12px;border:0}
 tbody th:first-child,.ability,.count{background:var(--head);width:auto}
 tbody th:first-child{padding-bottom:0;overflow-wrap:anywhere}
 .ability{grid-column:1;grid-row:2;padding:0 12px 7px}
 .ability span{background:none;padding:0}
 .count{grid-column:2;grid-row:1/3;align-content:center;padding-inline:8px 12px}
 .count::after{content:" 题"}
 td[data-label]{display:grid;grid-template-columns:1fr auto;grid-column:1/-1;align-items:center;border-top:.5px solid var(--rule)}
 td[data-label]::before{content:attr(data-label);text-align:left;font-size:var(--fine);font-weight:650;grid-row:1/3;padding-right:6px}
 td small,.value,.stats,i{grid-column:2}
 .aa-counts{grid-column:1/-1;grid-template-columns:repeat(3,auto)}
 #lengths td[data-label]{grid-template-columns:1fr minmax(156px,56%)}
 .stats>*::before{content:attr(data-name);display:block;color:var(--muted);font-size:var(--fine);font-weight:400}
 #lengths tbody tr:last-child .ability{display:none}
 #lengths tbody tr:last-child th{grid-row:1/3;padding-bottom:8px}
}
@media screen and (max-width:360px){main{padding-inline:8px}.value{gap:5px}td[data-label]{padding-inline:8px}}
@page{size:A4 landscape;margin:9mm 10mm}
@media print{
 *{print-color-adjust:exact;-webkit-print-color-adjust:exact}
 body{background:white;--base:11px;--large:14px;line-height:1.22}
 main{padding:0}a{display:none}header{padding-bottom:7px}h1{margin-top:2px}h2{font-size:var(--large)}
 section{margin-top:9px}.heading{margin-bottom:6px}
 #lengths{break-before:page;margin-top:0}
 th,td,thead th{padding:4px 8px}.aa-counts{margin-top:3px}
 #lengths td,#lengths th{padding-block:8px}
 section p,table+p{margin-top:5px;line-height:1.4}tr{break-inside:avoid}
}
"""


if __name__ == "__main__":
    os.umask(0o077)
    check(len(sys.argv) == 1)
    data = collect()
    freeze(HERE / "results.json", data)
    write(DOCS / "summary.html", render(data).encode(), replace=True)
