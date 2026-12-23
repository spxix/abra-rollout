"""Render only aggregate, read-back measurements. No sample text or remote calls."""

import math
import os
import re
from collections import Counter
from datetime import datetime
from html import escape

from batch import FIRST, HERE, read, require, sha
from forecast import CATEGORIES, DOMAIN, TARGET
from settlement import NEW, d

DOC = HERE.parents[1] / "abra-tasks" / HERE.name
OUTCOMES = {
    "pending": "判分未决",
    "loss": "未获满分",
    "base_excluded": "基础排除",
    "screen_excluded": "整轨排除",
    "retained": "入选",
    "total": "合计",
}
FLAGS = {
    "long_final": "长推后定稿",
    "deep_final": "其中超长推理",
    "modified": "成功修改",
    "retest": "改后另轮复测",
    "corrected_retest": "其中失败后改测",
    "continued": "压缩后续写",
    "terminal_cut": "末端压缩",
    "tool_use": "实际用工具",
}
S, N, F = "supervision_tokens", "retained", "full_tokens"


def num(x):
    return f"{x:,}"


def pct(x, total):
    return f"{x / total:.2%}" if total else "缺测"


def avg(x, n):
    return f"{x / n:,.0f}" if n else "—"


def hours(a, b):
    return (
        datetime.fromisoformat(b) - datetime.fromisoformat(a)
    ).total_seconds() / 3600


def validate(a):
    for path, h in a["evidence"].items():
        require(sha((HERE / path).read_bytes()) == h)
    c = Counter(a["totals"])
    for view in ("classes", "sources"):
        require(sum(map(Counter, a[view].values()), Counter()) == c)
    stages = Counter(a["stages"])
    for metric in (
        "rows",
        "output",
        "output_missing",
        "supervision",
        "supervision_missing",
    ):
        require(
            sum(stages[x + "_" + metric] for x in OUTCOMES if x != "total")
            == stages["total_" + metric]
        )
    require(
        c[S] == stages["retained_supervision"]
        and c["tracks"] == c[N] == stages["retained_rows"]
    )
    require(
        c["reserved"]
        == c["dispatched"]
        == c["pending"] + c["scored"]
        == len(a["batches"]) * 1000
    )
    require(set(a["classes"]) == set(CATEGORIES) and set(a["sources"]) == set(FIRST))


CSS = """
:root{color-scheme:light;--ink:#172c38;--muted:#536b77;--stroke:#dce4e6;--blue:#3568a0}
*{box-sizing:border-box}
body{margin:0;background:#f5f7f8;color:var(--ink);font:15px/1.55 system-ui,"PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1280px;margin:auto;padding:32px 26px 54px}
header,section{background:#fff;border:1px solid var(--stroke);border-radius:14px;padding:24px 30px}
section{margin-top:18px}
h1,h2,p{margin:0}
h1{font-size:28px;line-height:1.3;margin:6px 0 12px}
h2{font-size:19px}
small,footer{color:var(--muted);font-size:13px}
.identity,.lookup{display:flex;align-items:center;gap:8px 18px;flex-wrap:wrap;justify-content:space-between}
.identity{margin-bottom:12px}
.identity h1{margin:0}
.identity .copy{color:#155f58;background:#edf7f5;padding:5px 9px;border-radius:5px}
.identity .copy:before{content:"数据 ID";font:600 12px system-ui;white-space:nowrap}
.copy{display:inline-flex;align-items:center;gap:7px;min-width:0;max-width:100%;padding:0;border:0;text-align:left;background:none;color:var(--muted);cursor:pointer}
code{font:normal 12.5px/1.55 ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere;user-select:all}
.copy svg{flex:none;width:15px;height:15px}
.copy:hover,.copy:focus-visible{color:#15509b;text-decoration:underline;text-underline-offset:3px}
.copy:focus-visible,input:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.copy.done{color:#08745e}
.copy.done svg{display:none}
.copy.done:after{content:"已复制";font:500 12px system-ui;white-space:nowrap}
.lookup{justify-content:start;gap:10px;margin-bottom:14px}
.lookup input{font:inherit;font-size:14px;max-width:100%;width:320px;border:1px solid #b5c7d2;border-radius:7px;padding:7px 10px;background:#fbfcfd;color:var(--ink)}
.lookup output{color:var(--muted);font-size:13px}
[hidden]{display:none!important}
section[id],tbody[id]{scroll-margin-top:12px}
.label{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-bottom:10px;flex-wrap:wrap}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th,td{text-align:right;padding:9px 6px;vertical-align:middle;overflow-wrap:anywhere}
thead th{color:var(--muted);font-weight:500;font-size:13px}
tbody th{text-align:left;font-weight:550}
th:first-child{text-align:left;width:34%;padding-left:0}
th:nth-child(2){width:22%}
th:nth-child(3){width:30%}
th:last-child,td:last-child{width:14%;padding-right:0;font-weight:650}
tr{border-bottom:1px solid var(--stroke);break-inside:avoid}
tbody:last-child tr:last-child{border:0}
tbody tr:hover{background:#f7fafb}
.bar{height:9px;background:#edf2f6;border-radius:2px;overflow:hidden;display:block}
.bar i{display:block;width:var(--width);height:100%;background:var(--blue);border-radius:2px}
.group th{font-size:13px;background:#eef4f8;padding:8px 10px;color:#355975;width:auto;text-align:left;font-weight:600}
.group th a{color:inherit;text-decoration:none}
.group th a:hover{text-decoration:underline}
a{color:inherit;text-underline-offset:4px;text-decoration-color:#a7c2c9}
small{font-weight:400}
footer{padding-top:16px}
.note{font-size:14px;color:var(--muted);margin:9px 0 12px}
nav{display:flex;gap:22px;font-size:14px;margin-top:16px}
nav a{color:var(--blue)}
h3{font-size:16px;margin:22px 0 8px}
.totals{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:19px}
.totals span{color:var(--muted);font-size:13px;border-left:2px solid #c5d9e6;padding-left:12px}
.totals b{display:block;color:var(--ink);font-size:23px;font-weight:600}
.totals span:last-child{border-color:#198374}
.share th:first-child{width:25%}
.share th:nth-child(2){width:9%}
.share th:nth-child(3),.share th:nth-child(4){width:12%}
.share th:nth-child(5){width:15%}
.share th:nth-child(6){width:16%}
.share th:last-child{width:11%}
.share .group th{width:auto}
.share .group th:first-child{padding-left:10px}
.source-name{display:block;line-height:1.4;margin-bottom:3px}
.card-title{display:flex;align-items:center}
.card-title code{user-select:text}
.card-title .prefix{white-space:nowrap}
.card-title .copy{padding:3px 0}
@media(min-width:701px){
 #datasets thead th:first-child{width:47%}
 #datasets thead th:nth-child(2){width:7%}
 #datasets thead th:nth-child(3),#datasets thead th:nth-child(4){width:9%}
 #datasets thead th:nth-child(5){width:11%}
 #datasets thead th:nth-child(6){width:9%}
 #datasets thead th:last-child{width:8%}
 #datasets tbody th[scope=row]{padding:12px 14px 12px 0}
}
@media(min-width:701px) and (max-width:1070px){
 #datasets .share th:nth-child(6),#datasets .share td:nth-child(6),#datasets .axis{display:none}
 #datasets thead th:first-child{width:41%}
 #datasets thead th:nth-child(2){width:9%}
 #datasets thead th:nth-child(3),#datasets thead th:nth-child(4){width:12%}
 #datasets thead th:nth-child(5){width:15%}
 #datasets thead th:last-child{width:11%}
}
table.stats th{width:16%}
.stats th:first-child{width:20%}
.stats td:last-child,.stats th:last-child{font-weight:500}
.bins th:first-child{width:23%}
.bins th:nth-child(2),.bins th:nth-child(3),.bins th:last-child{width:17%}
.bins tfoot{background:#f2f6f7;font-weight:600}
.bins tfoot th{text-align:left}
.bins td:last-child,.bins td:nth-child(3){background:linear-gradient(to right,var(--fill) var(--pct),transparent var(--pct)) no-repeat left bottom/100% 3px;background-clip:padding-box}
.bins td:nth-child(3){--fill:var(--blue)}
.bins td:last-child{--fill:#198374}
@media(max-width:600px){
 .bins thead{display:none}
 .bins,.bins tbody,.bins tfoot{display:block}
 .bins tr{display:grid;grid-template-columns:34% 25% 41%;align-items:center;padding:7px 0}
 .bins tr th:first-child{grid-row:1/3;width:auto}
 .bins td,.bins th{font-size:13px;padding:5px 0}.bins td:nth-child(3),.bins td:last-child{background-origin:padding-box}
 .bins td:before{content:attr(data-label);display:block;color:var(--muted);font-size:11px;font-weight:400}
 .bins td:nth-child(4){grid-column:3;grid-row:1}
 .bins td:last-child{width:auto}
}
.plot-row{display:grid;grid-template-columns:110px 1fr 175px;gap:16px;align-items:center;padding:8px 0;break-inside:avoid}
.plot-row b{font-weight:500}
.plot-row em{text-align:right;font-style:normal}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center;color:var(--muted);font-size:13px}
.legend small{margin-left:auto}
.plot-row span{display:block;height:7px;background:var(--blue);border-radius:2px}
.plot-row span+span{margin-top:3px;background:#198374}
.legend span:before{content:"";display:inline-block;width:13px;height:8px;margin-right:6px;border-radius:1px;background:var(--blue)}
.legend span+span:before{background:#198374}
@media(max-width:870px){
 .share th:nth-child(6),.share td:nth-child(6),.axis{display:none}
 .totals b{font-size:18px}
 .share th:nth-child(3),.share th:nth-child(4){width:14%}
 .share th:last-child{width:13%}
 .share th:nth-child(5){width:17%}
 th,td{padding:8px 3px}
}
@media(max-width:700px){
 body{font-size:14px}
 main{padding:14px 10px 24px}
 header,section{padding:18px 14px;border-radius:10px}
 h1{font-size:23px}h2{font-size:17px}
 .totals{grid-template-columns:1fr 1fr;gap:9px}
 nav{gap:14px;font-size:13px}
 .share,.share tbody,.share .group,.share .group th{display:block}
 .share .group th:first-child{width:100%}
 .share thead{display:none}
 .share tbody tr:not(.group){display:grid;grid-template-columns:1.1fr 1fr 1fr;align-items:center;padding:11px 0 10px;gap:4px 2px}
 .share tbody tr:not(.group) th{grid-column:1/3;grid-row:1;width:auto;font-weight:600;padding:0}
 .share td{display:block;width:auto;text-align:left;padding:0}
 .share td:last-child{grid-row:1;grid-column:3;text-align:right;font-size:16px;width:auto}
 .lookup input{width:100%;font-size:16px}
 #datasets .share tbody tr:not(.group) th{grid-column:1/-1;min-width:0}
 #datasets .share td:last-child{grid-row:2;justify-self:end}
 #datasets .share td:nth-child(5){grid-column:1/3}
 #datasets .share td:nth-child(5):after{content:""}
 .identity{align-items:start;flex-direction:column}
 .identity .copy{flex-wrap:wrap}
 .card-title .copy{width:100%;justify-content:space-between;min-height:34px}
 .card-title code{font-size:12px}
 .share td:nth-child(5){grid-column:1/4;grid-row:2}
 .share td:nth-child(5):before{content:"有效监督 ";font-size:12px;color:var(--muted)}
 .share td:nth-child(5):after{content:" tokens";font-size:12px;color:var(--muted)}
 .share td:nth-child(2),.share td:nth-child(3),.share td:nth-child(4){grid-row:3;font-size:13px}
 .share td[data-label]:before{content:attr(data-label);display:block;color:var(--muted);font-size:12px}
 .stats,.stats tbody{display:block}
 .stats thead{display:none}
 .stats tr{display:grid;grid-template-columns:repeat(3,1fr);padding:10px 0;gap:8px}
 table.stats tr th:first-child{width:auto;grid-row:1;grid-column:1/-1;font-size:14px;font-weight:600;padding:0}
 table.stats td,table.stats td:last-child{width:auto;font-size:13px;text-align:left;padding:0}
 table.stats td:before{content:attr(data-label);display:block;color:var(--muted);font-size:12px}
 .legend small{margin-left:0}
 .plot-row{grid-template-columns:1fr auto;gap:5px}
 .plot-row div{grid-row:2;grid-column:1/3}
 .note{font-size:13px}
}
@media print{main{padding:0}body{background:white}header,section{border:none;padding:0}h2,.group,thead{break-after:avoid}.bar{print-color-adjust:exact}.lookup,.copy svg,.copy.done:after{display:none}}
"""


LIMITS = tuple(1024 * 2**i for i in range(1, 9))


def length_profile(mix):
    """Use the ordered segment audit to bind lengths to the published mixture."""
    import json
    from bisect import bisect_left
    from statistics import median

    from core.files import encoded, freeze

    checks = HERE / "checks"
    if "occ" in mix:
        ref = checks / "occ/lengths.json"
        saved = read(ref)
        require(saved["index"] == mix["occ"] and saved["totals"] == mix["totals"])
        return saved["lengths"], saved["bins"]
    target = checks / "json-replay" if "corrected" in mix else checks
    records = target / ("releases.json" if "corrected" in mix else "flash-1214.json")
    path = target / "flash-1214-lengths.json"
    bins_path = target / "flash-1214-segment-bins.json"
    reference = sha(records.read_bytes())
    if path.exists() and bins_path.exists():
        result = read(path)
        bins = read(bins_path)
        require(
            result["measurement"] == reference
            and result["segments"] == mix["segment_checks"]
            and bins["segments"] == result["segments"]
            and bins["measurement"] == reference
            and bins["upper_inclusive"] == list(LIMITS)
        )
        return result, bins["rows"]

    version = next(k for k, v in read(records)["versions"].items() if v == mix)
    roster = checks / (version + "-tracks.jsonl")
    require(
        sha(roster.read_bytes())
        == read(checks / (version + "-mix.json"))["track_index"]
    )
    measured = {}
    files = list((d.PRIVATE / "flash-measure").glob("*.json"))
    if "corrected" in mix:
        files.extend((d.PRIVATE / "json-replay/measured").glob("*.json"))
    for file in files:
        d.protected(file, 0o600)
        for row in read(file)["rows"]:
            require(row["original_id"] not in measured)
            measured[row["original_id"]] = row["parts"]
    lengths = {"full": [], "supervised": [], "segment": []}
    rows = [{"segments": 0, S: 0} for _ in range(len(LIMITS) + 1)]
    audit = []
    for line in roster.read_bytes().splitlines():
        item = json.loads(line)
        h = item["id"]
        seq = measured.pop(h)
        require(len(seq) == item["segments"] and len(audit) == item["segment_start"])
        lengths["full"].append(sum(x[F] for x in seq))
        lengths["supervised"].append(sum(x[S] for x in seq))
        for x in seq:
            audit.append([h, x["id"], x["digest"], x[F], x[S]])
            lengths["segment"].append(x[F])
            bucket = rows[bisect_left(LIMITS, x[F])]
            bucket["segments"] += 1
            bucket[S] += x[S]
    require(sha(encoded(audit)) == mix["segment_checks"])
    result = {"measurement": reference, "segments": mix["segment_checks"]}
    for key, x in lengths.items():
        x.sort()
        n = len(x)
        require(n == mix["totals"]["segments" if key == "segment" else "tracks"])
        require(sum(x) == mix["totals"][S if key == "supervised" else F])
        result[key] = {
            "mean": sum(x) / n,
            "median": median(x),
            "p95": x[math.ceil(0.95 * n) - 1],
            "p99": x[math.ceil(0.99 * n) - 1],
            "max": x[-1],
        }
    require(result["segment"]["max"] == mix["max_segment"])
    x = lengths["supervised"]
    result["top_decile"] = sum(x[-math.ceil(len(x) * 0.1) :])
    freeze(path, result)
    freeze(
        bins_path,
        {
            "measurement": reference,
            "segments": mix["segment_checks"],
            "upper_inclusive": list(LIMITS),
            "rows": rows,
        },
    )
    return result, rows


def segment_bins(rows, total):
    require(len(rows) == len(LIMITS) + 1)
    for field in ("segments", S):
        require(sum(x[field] for x in rows) == total[field])
    bounds = [f"{n // 1024}K" for n in LIMITS]
    labels = (
        [f"≤ {bounds[0]}"]
        + [f"{a}–{b}" for a, b in zip(bounds, bounds[1:])]
        + [f"> {bounds[-1]}"]
    )

    def line(label, x):
        n, tokens = x["segments"], x[S]
        return (
            f'<tr><th scope="row">{label}</th>'
            f'<td data-label="段数">{num(n)}</td>'
            f'<td data-label="段数占比" style="--pct:{n / total["segments"]:.5%}">{pct(n, total["segments"])}</td>'
            f'<td data-label="有效监督">{num(tokens)}</td>'
            f'<td data-label="监督占比" style="--pct:{tokens / total[S]:.5%}">{pct(tokens, total[S])}</td></tr>'
        )

    body = "".join(line(label, x) for label, x in zip(labels, rows, strict=True))
    return (
        '<div id="segment-bins"><h3>训练段长度分布</h3>'
        '<p class="note">按每段的完整输入和输出长度分组。1K 为 1,024 tokens，区间含上限、不含下限。段数占比按全库训练段数计算，监督占比按全库有效监督量计算。</p>'
        '<table class="bins" aria-label="训练段长度分布"><thead><tr><th>长度区间</th><th>段数</th><th>段数占比</th><th>有效监督 tokens</th><th>监督占比</th></tr></thead>'
        f"<tbody>{body}</tbody><tfoot>{line('合计', total)}</tfoot></table></div>"
    )


def length_panel(mix):
    stats, buckets = length_profile(mix)
    total = mix["totals"]
    cats = mix["categories"]
    scale = math.ceil(max(x[F] / x["tracks"] for x in cats.values()) / 10000) * 10000
    rows = []
    for label, key in (
        ("整轨长度", "full"),
        ("有效监督", "supervised"),
        ("分段长度", "segment"),
    ):
        x = stats[key]
        values = "".join(
            f'<td data-label="{label_text}">{x[k]:,.0f}</td>'
            for k, label_text in (
                ("mean", "平均"),
                ("median", "中位数"),
                ("p95", "P95"),
                ("p99", "P99"),
                ("max", "最长"),
            )
        )
        rows.append(f'<tr><th scope="row">{label}</th>{values}</tr>')
    bars = []
    for name in CATEGORIES:
        x = cats[name]
        n = x["tracks"]
        bars.append(f'<div class="plot-row"><b>{escape(name)}</b><div>')
        for key in (F, S):
            bars.append(f'<span style="width:{100 * x[key] / n / scale:.6f}%"></span>')
        bars.append(f"</div><em>{avg(x[F], n)} / {avg(x[S], n)}</em></div>")
    return (
        '<section id="lengths"><h2>轨迹与分段长度</h2>'
        '<p class="note">全页使用 <code>deepseek-v4.1-flash-1214</code> 的分词器统计 tokens。整轨长度合计同一原轨的全部分段，含输入、工具反馈和重放历史。有效监督只计参与损失计算的助手输出。</p>'
        '<table class="stats" aria-label="长度分布"><thead><tr><th>指标</th><th>平均</th><th>中位数</th><th>P95</th><th>P99</th><th>最长</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
        f"{segment_bins(buckets, total)}"
        "<h3>各分类每条原轨的平均长度</h3>"
        f'<div class="legend"><span>整轨均长</span><span>平均有效监督量</span><small>0 至 {num(scale)} tokens</small></div>'
        f'<div class="plot">{"".join(bars)}</div></section>'
    )


def occ_html(result):
    """Bind the displayed card names to the exact assets used in this mixture."""
    from training.occ.naming import SOURCES, asset_name

    mix = result["mixture"]
    name = result["mixture_data_id"]
    assets = read(HERE / "checks/occ/assets.json")
    stat = read(d.WORK / "data-recipes" / name / "statistics.json")
    require(
        stat["data_id"] == name
        and stat["sample_sha256"] == mix["occ"]
        and stat["totals"] == mix["totals"] == assets[name]["totals"]
        and assets[name]["type"] == "mixture"
    )
    cards = {}
    for source in stat["sampling"]:
        if not source["selected"]["tracks"]:
            continue
        key = source["data_id"]
        version = source["version"]
        matches = [k for k in mix["sources"] if asset_name(version, k) == key]
        require(len(matches) == 1)
        item = matches[0]
        require(
            item not in cards
            and assets[key]["type"] == "dataset"
            and assets[key]["version"] == version
            and assets[key]["totals"] == source["available"]
            and stat["sources"][key] == source["selected"] == mix["sources"][item]
        )
        cards[item] = (SOURCES[item]["name"], key)
    require(cards.keys() == mix["sources"].keys())
    return html(mix, mixture_id=name, cards=cards)


def copy_id(name, *, card=False):
    prefix = '<span class="prefix">[Data Card] </span>' if card else ""
    # Keep the version together on narrow screens. <wbr> adds no clipboard text.
    parts = re.split(r"(?=_\d{4}_\d{2}_\d{2}_v)", name, maxsplit=1)
    parts[0] = escape(parts[0]).replace("_", "_<wbr>")
    display = parts[0] + ("<wbr>" + escape(parts[1]) if len(parts) == 2 else "")
    return (
        '<button class="copy" type="button" title="复制数据 ID" '
        f'aria-label="复制数据 ID {escape(name)}"><code>{prefix}<span class="data-id">{display}</span></code>'
        '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">'
        '<rect x="5" y="5" width="9" height="9" rx="1.5"/><path d="M10 3V2H2v8h1"/></svg></button>'
    )


CARD_SCRIPT = """
<script>
const lookup = document.querySelector('.lookup');
const search = lookup.querySelector('input');
const groups = document.querySelectorAll('#datasets tbody');
function filterCards(){
  const query = search.value.toLowerCase().trim();
  let found = 0;
  for(const group of groups){
    let count = 0;
    for(const row of group.querySelectorAll('tr:not(.group)')){
      row.hidden = !row.querySelector('th').textContent.toLowerCase().includes(query);
      if(!row.hidden) count++;
    }
    group.hidden = !count;
    const size = group.querySelector('.group-size');
    size.textContent = query ? count + ' / ' + size.dataset.total : size.dataset.total;
    found += count;
  }
  lookup.querySelector('output').textContent = query
    ? (found ? '匹配 ' + found + ' 个数据集，占比仍按全库计算' : '未匹配到数据集')
    : '点击名称下方的 Data Card 标题可复制数据 ID';
}
lookup.hidden = false;
filterCards();
search.addEventListener('input',filterCards);
for(const link of document.querySelectorAll('#categories a')){
  link.addEventListener('click',()=>{search.value=''; filterCards()});
}
for(const button of document.querySelectorAll('.copy')){
  button.addEventListener('click',async ()=>{
    const id = button.querySelector('.data-id');
    try{
      await navigator.clipboard.writeText(id.textContent);
      button.classList.add('done');
      setTimeout(()=>button.classList.remove('done'),1400);
    }catch{
      const range=document.createRange();
      range.selectNodeContents(id);
      const selection=window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      button.title='已选中数据 ID，请手动复制';
    }
  });
}
</script>
"""


def html(mix, *, mixture_id=None, cards=None):
    """Show only the final mixture with separate segment and supervision denominators."""
    cats, sources = mix["categories"], mix["sources"]
    require(set(cats) == set(CATEGORIES) and set(sources) == set(TARGET))
    require(sum(x[S] for x in sources.values()) == mix["totals"][S])
    total = mix["totals"][S]
    groups = list(CATEGORIES)
    require(sum(cats[k][S] for k in groups) == total)
    scale = math.ceil(max(c[S] for c in cats.values()) * 20 / total) * 5

    def row(name, value):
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
        if frame == "datasets" and cards:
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
    identity = copy_id(mixture_id) if mixture_id else ""
    output = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{title}</title><style>{CSS}</style></head><body><main>",
        f'<header id="top"><div class="identity"><h1>{title}</h1>{identity}</div>',
        f"<p>全库覆盖 {len(groups)} 个分类、{len(sources)} 个数据集。各分类与数据集占比均以全库有效监督量为分母，长度单位为 tokens。</p>",
        '<div class="totals">'
        + "".join(
            f"<span>{label}<b>{num(mix['totals'][k])}</b></span>"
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
    for i, key in enumerate(groups):
        label = escape(key)
        output.append(row(f'<a href="#category-{i}">{label}</a>', cats[key]))
        keys = sorted(
            (k for k in sources if DOMAIN[k] == key), key=lambda k: -sources[k][S]
        )
        require(sum(sources[k][S] for k in keys) == cats[key][S])
        detail.append(
            f'<tbody id="category-{i}"><tr class="group"><th scope="rowgroup" colspan="7">'
            f'<a href="#top">{label}　·　<span class="group-size" data-total="{len(keys)}">{len(keys)}</span> 个数据集</a></th></tr>'
        )
        for k in keys:
            if cards:
                dataset, data_id = cards[k]
                name = (
                    f'<span class="source-name">{escape(dataset)}</span>'
                    f'<span class="card-title">{copy_id(data_id, card=True)}</span>'
                )
            else:
                name = escape(d.names[k])
            detail.append(row(name, sources[k]))
        detail.append("</tbody>")
    output.extend(
        [
            "</tbody></table></section>",
            heading("数据集占比", "数据集与 Data Card" if cards else "数据集", "datasets"),
            *detail,
            "</table></section>",
            length_panel(mix),
            "<footer>每个助手轮只计一次监督。合计按未取整的 token 数计算，分项百分比四舍五入后相加可能略有差异。</footer></main>",
            CARD_SCRIPT if cards else "",
            "</body></html>",
        ]
    )
    return "\n".join(output) + "\n"


def mixture(a):
    """Use all new data and non-SWE/terminal legacy sources, split the rest 14:13."""
    old = a["old"]
    available = {k: v[S] for k, v in old.items()} | {
        k: x.get(S, 0) for k, x in a["sources"].items()
    }
    require(set(available) == set(TARGET))
    plan = available.copy()
    for k in ("swe_rebench", "tmax"):
        plan[k] = 0
    remain = min(
        max(0, 80000000 - sum(plan.values())),
        available["swe_rebench"] + available["tmax"],
    )
    swe = a["classes"]["SWE"][S]
    terminal = a["classes"]["终端操作"][S]
    want = round((swe + terminal + remain) * 14 / 27) - swe
    plan["swe_rebench"] = min(
        remain, available["swe_rebench"], max(0, remain - available["tmax"], want)
    )
    plan["tmax"] = remain - plan["swe_rebench"]
    require(all(0 <= plan[k] <= available[k] for k in plan))
    require(
        len(plan) == 37 and sum(plan.values()) >= min(80000000, sum(available.values()))
    )
    return available, plan


def grid(cols, rows):
    lines = ["| " + " | ".join(cols) + " |", "|---|" + "---:|" * (len(cols) - 1)]
    for row in rows:
        require(len(row) == len(cols))
        lines.append("| " + " | ".join(map(str, row)) + " |")
    return "\n".join(lines)


def baseline_checks():
    folder = HERE / "checks/before-json"
    return folder if (folder / "versions.json").is_file() else HERE / "checks"


def flash_view():
    from core.files import encoded

    path = HERE / "checks/flash-1214.json"
    evidence = read(path)
    collection = HERE / "checks/flash-1214-collection.json"
    measured = read(collection)
    require(measured["measurements"] == sha(path.read_bytes()))
    require(
        evidence["model"] == "deepseek-v4.1-flash" and evidence["revision"] == "1214"
    )
    require(
        evidence["releases"] == sha((baseline_checks() / "versions.json").read_bytes())
    )
    source = HERE / "checks/effective/collection.json"
    require(evidence["baseline"] == sha(source.read_bytes()))
    a = read(source)
    baseline = released(a)
    for old, new in zip(baseline, evidence["versions"].values(), strict=True):
        require(old["readback"] == new["input"])
        for field in ("tracks", "segments", "turns", "images"):
            require(old["totals"][field] == new["totals"][field])
        for kind in ("categories", "sources"):
            require(
                sum(map(Counter, new[kind].values()), Counter())
                == Counter(new["totals"])
            )
    for key in ("stages", "sources", "classes", "totals", "old"):
        a[key] = measured[key]
    a["examples"].update(measured["long_cases"])
    a["supervision_distribution"] = measured["distribution"]
    for b, row in zip(a["batches"], measured["batches"], strict=True):
        b.update(row)
    a["flash"] = evidence["versions"]
    a["evidence"]["checks/flash-1214.json"] = sha(encoded(evidence))
    a["evidence"]["checks/flash-1214-collection.json"] = sha(encoded(measured))
    validate(a)
    return a


def released(a):
    if "flash" in a:
        items = list(a["flash"].values())
        require(len(items) == 3 and items[1]["totals"][S] == a["totals"][S])
        return items
    path = baseline_checks() / "versions.json"
    if "replacement" not in a or not path.exists():
        return []
    releases = read(path)["versions"]
    for version, item in releases.items():
        require(
            sha((path.parent / (version + ".json")).read_bytes()) == item["readback"]
        )
        require(
            sha((path.parent / (version + "-published.json")).read_bytes())
            == item["published"]
        )
        for kind in ("categories", "sources"):
            require(
                sum(map(Counter, item[kind].values()), Counter())
                == Counter(item["totals"])
            )
    versions = list(releases.values())
    require(len(versions) == 3 and a["totals"][S] == versions[1]["totals"][S])
    return versions


def composition(items, kind):
    by_group = kind == "categories"
    categories = [*CATEGORIES, "多模态理解"]
    keys = (
        categories
        if by_group
        else [
            k for c in categories for k in d.names if DOMAIN.get(k, "多模态理解") == c
        ]
    )
    require(set(keys) == set().union(*(v[kind] for v in items)))
    cols = ["类别" if by_group else "来源"]
    for v in ("V1.1", "V2", "V3"):
        cols.extend([v + " 原轨 / 占比", v + " 监督量 / 占比"])
    cols.extend(["监督参考", "V3 偏差（百分点）"])
    rows = []
    for key in keys:
        cells = [key if by_group else d.names[key]]
        for version in items:
            value = version[kind].get(key)
            for metric in ("tracks", S):
                cells.append(
                    num(value[metric])
                    + " / "
                    + pct(value[metric], version["totals"][metric])
                    if value
                    else "—"
                )
        ref = (
            CATEGORIES.get(key, 0) / 100 if by_group else TARGET.get(key, 0) / 80000000
        )
        share = items[-1][kind].get(key, {}).get(S, 0) / items[-1]["totals"][S]
        rows.append(
            cells
            + ([f"{ref:.2%}", f"{(share - ref) * 100:+.2f}"] if ref else ["—", "—"])
        )
    return grid(cols, rows)


def tables(a):
    """Internal report tables. Keep case and runtime identities outside the standalone summary."""
    validate(a)
    c = Counter(a["totals"])
    classes = {k: Counter(a["classes"][k]) for k in CATEGORIES}
    source = {k: Counter(a["sources"][k]) for k in FIRST}
    b = {f"第 {v['batch']} 批": Counter(v["totals"]) for v in a["batches"]}

    def balance(key, x):
        return (
            [key]
            + [
                num(x[k])
                for k in (
                    "dispatched",
                    "scored",
                    "pending",
                    "loss",
                    "full_score",
                    "base_excluded",
                    "screen_excluded",
                    N,
                    "segments",
                )
            ]
            + [
                pct(x[N], x["reserved"]),
                num(x[F]),
                num(x[S]),
                pct(x[S], c[S]),
                avg(x[S], x["reserved"]),
            ]
        )

    def flow(label, items):
        return grid(
            [
                label,
                "派发",
                "已判",
                "未决",
                "失分",
                "满分",
                "基础排除",
                "整轨排除",
                "入选",
                "段",
                "入选率",
                "整轨量",
                "监督量",
                "监督占比",
                "每题净产",
            ],
            [balance(k, x) for k, x in items] + [balance("合计", c)],
        )

    names = d.names

    def example(k, v):
        ids = v["identity"]
        label = (
            OUTCOMES
            | FLAGS
            | {
                "tatqa_format": "表格格式",
                "hotpot_format": "证据格式",
                "finqa_format": "数值格式",
                "judge_exhausted": "判词耗尽",
                "no_delivery": "未完整交付",
                "test_collection_error": "测试收集异常",
                "test_target_mismatch": "测试目标不符",
                "startup_audit": "启动待核",
                "simulator_unavailable": "模拟器不可用",
            }
        ).get(k, k)
        return [
            label,
            v["batch"],
            names[v["dataset"]],
            "`" + v["case_sha256"][:12] + "`",
            v["sample"],
        ] + ["`" + ids[j] + "`" for j in ("run", "session", "task")]

    prev = None
    timing = []
    for batch in a["batches"]:
        t = batch["timing"]
        start = t["first_prepared"]
        last = t["archived_1000"]
        overlap = round(max(0, hours(start, prev) * 3600)) if prev else "—"
        prev = last
        timing.append(
            [batch["batch"]]
            + [
                t[k][8:19].replace("T", " 日 ")
                for k in (
                    "first_prepared",
                    "last_first_prepared",
                    "archived_950",
                    "archived_1000",
                )
            ]
            + [
                f"{hours(start, last):.2f}",
                overlap,
                num(batch["costs"]["cumulative"]["outputs"]),
            ]
        )
    w = Counter(a["stages"])
    examples = dict(a["examples"])
    if len(a["batches"]) == 10:
        audit = read(HERE / "checks/terminal-audit.json")
        require(
            audit["collection"] == sha((HERE / "checks/collection.json").read_bytes())
        )
        if "pending" in examples:
            del examples["pending"]
        examples.update(audit["examples"])
        if "replacement" in a:
            replaced = {
                v["original"]["identity"]["session"]
                for v in read(HERE / "checks/effective/replacements.json")["changes"]
            }
            examples = {
                k: v
                for k, v in examples.items()
                if v["identity"]["session"] not in replaced
            }
            for item in read(HERE / "checks/disk-queue.json")["items"]:
                if item["session"] not in replaced:
                    examples.setdefault(
                        "startup_audit",
                        dict(
                            batch=int(item["batch"][5:7]),
                            dataset=item["dataset"],
                            case_sha256=item["case_sha256"],
                            sample=item["sample"],
                            identity={k: item[k] for k in ("run", "task", "session")},
                        ),
                    )
                    break
    versions = released(a)
    return {
        "batches": flow("批次", b.items()),
        "classes": flow("类别", classes.items()),
        "datasets": flow("来源", [(names[k], v) for k, v in source.items()]),
        "retention": grid(
            ["阶段", "题数", "作答输出", "输出缺测题数", "监督量", "监督缺测题数"],
            [
                [label]
                + [
                    num(w[k + "_" + sub])
                    if not (
                        sub in ("output", "supervision")
                        and w[k + "_rows"]
                        and w[k + "_" + sub + "_missing"] == w[k + "_rows"]
                    )
                    else "缺测"
                    for sub in (
                        "rows",
                        "output",
                        "output_missing",
                        "supervision",
                        "supervision_missing",
                    )
                ]
                for k, label in OUTCOMES.items()
            ],
        ),
        "timing": grid(
            [
                "批",
                "首派",
                "末次首派",
                "950 题归档",
                "末题归档",
                "小时",
                "与前批重叠秒",
                "累计输出",
            ],
            timing,
        ),
        "behavior": grid(
            ["示范", "条数", "监督量", "条数占比", "监督占比"],
            [
                [
                    label,
                    num(c[k]),
                    num(c[k + "_tokens"]),
                    pct(c[k], c[N]),
                    pct(c[k + "_tokens"], c[S]),
                ]
                for k, label in FLAGS.items()
            ],
        ),
        "ability": grid(
            [
                "来源",
                "入选",
                "长推定稿",
                "超长子集",
                "改后复测",
                "失败后改测",
                "压缩续写",
                "末端压缩",
                "实际用工具",
            ],
            [
                [names[k], x[N]]
                + [
                    f"{x[j]} / {x[j + '_tokens']:,}"
                    for j in (
                        "long_final",
                        "deep_final",
                        "retest",
                        "corrected_retest",
                        "continued",
                        "terminal_cut",
                        "tool_use",
                    )
                ]
                for k, x in source.items()
            ],
        ),
        "class_mix": composition(versions, "categories"),
        "source_mix": composition(versions, "sources"),
        "examples": grid(
            ["证据", "批", "来源", "Case 指纹", "Sample", "Run", "Session", "Task"],
            [example(k, v) for k, v in examples.items()],
        ),
    }


if __name__ == "__main__":
    os.umask(0o077)
    occ = HERE / "checks/occ/versions.json"
    if occ.exists():
        (DOC / "summary.html").write_text(occ_html(read(occ)))
        raise SystemExit(0)
    current = HERE / "checks/json-replay/releases.json"
    if current.is_file():
        versions = read(current)["versions"]
        mix = list(versions.values())[-1]
        require(mix == read(HERE / "checks" / (mix["version"] + ".json")))
        (DOC / "summary.html").write_text(html(mix))
        raise SystemExit(0)
    a = flash_view()
    proof = HERE / "checks" / (a.get("name", NEW + "-interim") + ".json")
    require(sha(proof.read_bytes()) == a["readback"] and len(a["batches"]) == 10)
    data = tables(a)
    report = DOC / "report.md"
    body = report.read_text()
    for k, v in data.items():
        token = "<!-- " + k + " -->"
        require(body.count(token) == 1 or v in body)
        body = body.replace(token, v)
    page = html(released(a)[-1])
    report.write_text(body)
    (DOC / "summary.html").write_text(page)
