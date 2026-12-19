"""Compare one certified Task-23 delivery against the four original Task-20 lanes."""

import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks" / HERE.name
T20 = HERE.parent / "task-20-deepseek-1214-genv1"
sys.path.insert(0, str(T20))
import results as original
import budget_summary as web
from backends.abra import require
from core import campaign, decisions, ledger
from core.files import encoded, freeze, read, sha, write

ROOT = HERE / "t23-deepseek-1214-genv1-genbiov1"
MAIN = ROOT / "t23-main"
CHECKS = ROOT / "checks"
CFG = campaign.experiment(ROOT)["config"]
NEW = CFG["control"]
LABELS = {NEW: "GenV1 GenBioV1", **web.LABELS}
prior = original.prior


def inspect(rows, folder):
    effective = decisions.effective(folder, rows)
    require(len(effective) == len(rows) == 2679)
    with ThreadPoolExecutor(6) as pool:
        pairs = dict(
            zip(
                effective,
                pool.map(original.inspect_sample, effective.items()),
                strict=True,
            )
        )
    return (
        {s: v[0] for s, v in pairs.items()},
        {s: v[1] for s, v in pairs.items()},
        effective,
    )


def history(rows):
    source = T20 / "comparison.json"
    require(
        sha(source.read_bytes()) == read(CHECKS / "alignment.json")["baseline_sha256"]
    )
    require(CFG["judge"] == original.JUDGE and CFG["order"] == original.ORDER)
    require(
        list(rows.items())
        == list(ledger.manifest(original.MAIN, campaign.BASE, archived=True).items())
    )
    data = original.history(rows)
    genv1, _, _ = inspect(rows, original.MAIN)
    data = dict(genv1=genv1, **data)
    require(original.comparison(rows, data) == read(source))
    print(
        "historical scores",
        {k: sum(v["result"] is not None for v in g.values()) for k, g in data.items()},
        flush=True,
    )
    return data


def compare(rows, data):
    require(list(data) == list(LABELS))
    require(
        len({v["identity"]["session"] for lane in data.values() for v in lane.values()})
        == len(rows) * len(data)
    )
    results, spot = {}, {}
    for unit in CFG["order"]:
        samples = [s for s in rows if s.dataset == unit]
        group = {k: [v[s] for s in samples] for k, v in data.items()}
        cols = {k: prior.summary(g, unit) for k, g in group.items()}
        for lane in original.LANES:
            pairs = [
                (x, y)
                for x, y in zip(group[NEW], group[lane], strict=True)
                if x["result"] and y["result"]
            ]
            paired = prior.paired(
                *[[prior.key(i["result"]) for i in group[k]] for k in (NEW, lane)]
            )
            for name, idx in (("loss", 0), ("win", 1)):
                labels = Counter(
                    p[idx]["result"]["label"]
                    for p in pairs
                    if p[idx]["result"]["score"] < p[1 - idx]["result"]["score"]
                )
                require(sum(labels.values()) == paired[name])
                paired[name + "_labels"] = labels
            cols[lane]["paired"] = paired
            lengths = [
                (x["output"], y["output"])
                for x, y in pairs
                if x["output"] is not None and y["output"] is not None
            ]
            cols[lane]["paired_length"] = dict(
                n=len(lengths),
                delta=sum(a - b for a, b in lengths),
                baseline=sum(b for _, b in lengths),
            )
        results[unit] = cols
        pos = next(
            i
            for i in range(len(samples))
            if all(
                g[i]["result"]
                and g[i]["output"] is not None
                and (g[i]["judge"] or unit not in prior.EXPECTED["kd"])
                for g in group.values()
            )
        )
        spot[unit] = {k: g[pos] for k, g in group.items()}
        require(len({v["case"] for v in spot[unit].values()}) == 1)
    total = {
        k: prior.distribution(r["output"] for r in g.values()) for k, g in data.items()
    }
    return dict(results=results, total=total, judge=CFG["judge"], spot_checks=spot)


def render(data, date):
    scores, lengths, notes = [], [], []
    results = data["results"]
    stats = {
        u: {k: g["lengths"] for k, g in cols.items()} for u, cols in results.items()
    }
    for k in LABELS:
        require(sum(r[k]["n"] for r in results.values()) == 2679)
        for field in ("n", "total"):
            require(sum(v[k][field] for v in stats.values()) == data["total"][k][field])
    for u in web.order(results):
        cells = []
        n = results[u][NEW]["n"]
        for k, label in LABELS.items():
            g = results[u][k]
            require(n == g["n"] == g["scored"] + g["pending"])
            for count, reason in (
                (g["pending"], "未判分"),
                (g["scored"] - g["lengths"]["n"], "缺输出计量"),
            ):
                if count:
                    notes.append(f"{label} 的 {web.NAMES[u]} 有 {count} 题{reason}。")
            x = g["score"]
            val = (f"{x:+d}" if u == "aa" else str(x)).replace("-", "−")
            detail = web.aa_counts(g) if u == "aa" else ""
            cells.append(
                f'<td data-label="{label}"><div><b>{web.percent(x, n, u == "aa")}</b><span class="fraction">{val} / {n:,}</span></div><small>平均 {web.tok(web.avg(g["lengths"]))}</small>{detail}</td>'
            )
        scores.append(f"<tr>{web.row_header(u, format(n, ','))}{''.join(cells)}</tr>")
    units = sorted(stats, key=lambda u: -web.avg(stats[u][NEW]))
    stats["all"] = data["total"]
    scale = (
        max(
            1, ceil(max(web.avg(v) for g in stats.values() for v in g.values()) / 10000)
        )
        * 10000
    )
    for u in units + ["all"]:
        ns = [f"{stats[u][k]['n']:,}" for k in LABELS]
        count = ns[0] if len(set(ns)) == 1 else " / ".join(ns)
        cells = []
        for k, label in LABELS.items():
            v = stats[u][k]
            width = 100 * web.avg(v) / scale
            cells.append(
                f'<td data-label="{label}"><div class="stats"><b data-name="均值">{web.tok(web.avg(v))}</b><span data-name="中位数">{web.tok(v["p50"])}</span><span data-name="P95">{web.tok(v["p95"])}</span></div><i aria-hidden="true"><em style="width:{width:.4f}%"></em></i></td>'
            )
        lengths.append(f"<tr>{web.row_header(u, count)}{''.join(cells)}</tr>")
    title = "DeepSeek V4.1 Flash 1214 · GenV1 GenBioV1 与四路对照"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {date}</title><link rel="icon" href="data:,"><style>{web.STYLES}</style></head>
<body><main><header><h1>{title}</h1><p>{date}　·　每路 11 项公开基准，共 2,679 题</p>
<nav aria-label="页内导航"><a href="#scores">评测成绩</a><a href="#lengths">轨迹输出长度</a></nav></header>
<section id="scores"><h2>评测成绩</h2>
{web.table("评测成绩", scores, LABELS.values())}
<p>BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 统一由原版 1214 KD 判分。AA-OmniScience 按答对减答错计算净分，部分正确、未尝试和截断计零。</p>
<p>{"".join(notes)}未判分题保留在固定分母内，缺计量的题不参与长度统计。</p></section>
<section id="lengths"><h2>轨迹输出长度</h2>
{web.table("轨迹输出长度", lengths, LABELS.values(), True)}
<p>按 GenV1 GenBioV1 的均值降序排列。题数按表头顺序列出。逐题累计已判作答的各轮输出，含思考与工具调用，排除输入、工具返回及裁判。1 K 为 1,000 tokens，条形表示均值，统一刻度为 0 至 {scale // 1000}K。</p>
<p>P95 为第 95 百分位数。全部基准的均值与分位数按逐题数据合并计算。</p></section>
</main></body></html>"""


def main():
    rows = ledger.manifest(MAIN, campaign.BASE, archived=True)
    old = history(rows)
    if sys.argv[1:] == ["--history"]:
        # Offline self-comparison exercises all five columns without persisting mock results.
        same = {
            s: dict(
                x,
                identity=dict(
                    x["identity"], session="fixture-" + x["identity"]["session"]
                ),
            )
            for s, x in old["genv1"].items()
        }
        result = compare(rows, {NEW: same, **old})
        require(
            all(
                g["genv1"]["paired"]["tie"] == g[NEW]["n"]
                for g in result["results"].values()
            )
        )
        page = render(result, "offline")
        require(page.count("<td data-label=") == 115 and page.count("<table ") == 2)
        print("checked 55 scores, 60 length cells, paired scores and 55 spot checks")
        return
    require(len(sys.argv) == 1)
    # Bind the existing single-teacher inspector only after historical replay.
    original.MAIN, original.ROOT, original.CHECKS = MAIN, ROOT, CHECKS
    original.CFG = dict(CFG, teachers={"genv1": CFG["teachers"][NEW]})
    current, stats, eff = inspect(rows, MAIN)
    ops = original.operational(rows, eff, stats)
    results = compare(rows, {NEW: current, **old})
    freeze(HERE / "comparison.json", results)
    write(DOCS / "summary.html", render(results, ops["last"][:10]).encode())


if __name__ == "__main__":
    os.umask(0o077)
    main()
