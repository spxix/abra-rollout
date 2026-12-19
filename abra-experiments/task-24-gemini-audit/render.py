"""Render the offline research report from checked-in Markdown and aggregate data."""

import json
import re
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent
TASK = ROOT.parents[1] / "abra-tasks" / ROOT.name
AUDIT = json.loads((ROOT / "audit.json").read_bytes())
PROBES = json.loads((ROOT / "contrasts.json").read_bytes())
MD = MarkdownIt("commonmark").enable("table")
CHAPTERS = [
    "摘要",
    "历史与压缩",
    "长解质量",
    "正文与反馈",
    "采集与配比",
    "退化归因",
    "改进与验收",
    "复核入口",
]
# Radix Colors, light theme.
STYLE = """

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
}
:root, .light, .light-theme {
  --teal-1: #fafefd;
  --teal-2: #f3fbf9;
  --teal-3: #e0f8f3;
  --teal-4: #ccf3ea;
  --teal-5: #b8eae0;
  --teal-6: #a1ded2;
  --teal-7: #83cdc1;
  --teal-8: #53b9ab;
  --teal-9: #12a594;
  --teal-10: #0d9b8a;
  --teal-11: #008573;
  --teal-12: #0d3d38;
}
:root, .light, .light-theme {
  --blue-1: #fbfdff;
  --blue-2: #f4faff;
  --blue-3: #e6f4fe;
  --blue-4: #d5efff;
  --blue-5: #c2e5ff;
  --blue-6: #acd8fc;
  --blue-7: #8ec8f6;
  --blue-8: #5eb1ef;
  --blue-9: #0090ff;
  --blue-10: #0588f0;
  --blue-11: #0d74ce;
  --blue-12: #113264;
}
:root, .light, .light-theme {
  --ruby-1: #fffcfd;
  --ruby-2: #fff7f8;
  --ruby-3: #feeaed;
  --ruby-4: #ffdce1;
  --ruby-5: #ffced6;
  --ruby-6: #f8bfc8;
  --ruby-7: #efacb8;
  --ruby-8: #e592a3;
  --ruby-9: #e54666;
  --ruby-10: #dc3b5d;
  --ruby-11: #ca244d;
  --ruby-12: #64172b;
}
:root {
  --line: .5px solid var(--slate-6);
  --muted: var(--slate-11);
  --ink: var(--slate-12);
  --main: var(--teal-12);
  --small: 13px;
  --title: 22px;
  --large: 36px;
  --gutter: 36px;
  --anchor: 85px;
}
* { box-sizing:border-box }
html {scroll-padding-top:var(--anchor)}
body {margin:0; color:var(--ink); font:16px/1.83 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Noto Sans CJK SC","Microsoft Yahei",sans-serif;
  font-variant-numeric:tabular-nums; text-rendering:optimizeLegibility; overflow-wrap:anywhere}
a { color:var(--blue-11); text-decoration:underline; text-decoration-thickness:.5px; text-underline-offset:4px }
a:hover {color:var(--blue-12)}
:focus-visible {outline:2px solid var(--blue-10);outline-offset:2px}
svg {display:block}
small,code,.meta,th,td,nav,header,figcaption,footer,.axis,.hint {font-size:var(--small)}
header{position:sticky;top:0;z-index:3;background:var(--slate-1);border-bottom:var(--line)}
.head,.layout{max-width:1220px;padding:0 var(--gutter);margin:auto}
.head {display:flex;align-items:center;justify-content:space-between;gap:16px;height:60px}
.head a,nav a,.jump {text-decoration:none}
.brand{color:var(--main);font-weight:700;display:flex;align-items:center;gap:12px}
.tools{display:flex;align-items:center;gap:24px}
.tools a{color:var(--muted)}
.tools .jump{color:var(--main);font-weight:700}
.tools a:hover{color:var(--teal-11)}
.layout{display:grid;grid-template-columns:176px minmax(0,1fr);gap:64px;align-items:start}
aside{position:sticky;top:88px;padding:20px 0;max-height:calc(100vh - 92px);overflow:auto}
.meta,.edition,.hint,figcaption,footer,small,.axis{color:var(--muted)}
nav {display:grid;gap:2px;margin:14px 0 26px}
nav a{display:flex;align-items:center;gap:14px;padding:9px 12px;color:var(--muted);border-radius:5px;white-space:nowrap}
nav a b{font-weight:500;font-family:ui-monospace,monospace}
nav a:hover{background:var(--slate-3);color:var(--ink)}
nav a[aria-current]{font-weight:700;color:var(--main);background:var(--teal-3)}
.edition{padding:18px 10px 0;border-top:var(--line);line-height:1.9}
main{min-width:0;padding-bottom:68px}
section {padding:46px 0 32px;border-top:var(--line)}
section:first-child{border:0;padding-top:50px}
.kicker{display:flex;gap:15px;align-items:center;color:var(--teal-11);letter-spacing:.08em;font-weight:650}
.kicker::before{content:"";background:var(--teal-9);height:3px;width:30px}
h1,h2,h3{font-weight:720;text-wrap:balance;line-height:1.43}
h1{font-size:var(--large);margin:12px 0 16px;letter-spacing:-.025em}
h2{font-size:var(--title);margin:0 0 20px;color:var(--ink)}
h2 span{font-variant-numeric:tabular-nums;color:var(--teal-11);margin-right:14px}
h3{margin:34px 0 12px;font-size:16px;color:var(--main)}
p,li{max-width:54em;margin:13px 0;text-wrap:pretty}
strong {font-weight:690;color:var(--main)}
ul,ol {padding-left:1.4em;margin:0 0 16px}
li::marker {color:var(--teal-11);font-weight:700}
code{color:var(--slate-12);font-family:ui-monospace,"SFMono-Regular",Consolas,monospace;background:var(--slate-3);padding:2px 4px}
.summary{color:var(--muted);margin-bottom:24px}
.lead{line-height:1.85}
.overview{display:grid;grid-template-columns:1fr 1fr;gap:36px;background:var(--slate-2);padding:26px 28px 22px;margin:24px 0}
figure{margin:0;min-width:0}
figure h3{margin:0 0 6px;color:var(--ink)}
figure strong{font-size:var(--large);display:block;line-height:1.32;letter-spacing:-.03em;color:var(--accent)}
figcaption{line-height:1.65;margin-top:12px}
.bar{display:grid;grid-template-columns:72px 1fr 62px;gap:8px;align-items:center;font-size:var(--small);line-height:1.35;margin:11px 0}
.bar i {display:block;height:9px;background:var(--slate-5)}
.bar em{display:block;height:100%;background:var(--fill)}
.bar b,.right{text-align:right}
.bar b{font-weight:600}
.graphhead{margin:0 0 16px}
@media(min-width:721px){.overview{grid-template-rows:auto repeat(5,auto) auto;row-gap:0}.overview figure{display:grid;grid-row:span 7;grid-template-rows:subgrid}.overview .bar{margin:6px 0}}
.overview .hint{margin-top:4px;line-height:1.55;text-wrap:pretty}
.axis{display:flex;justify-content:space-between;margin:0 70px 0 80px}
.axis span{line-height:1.3}
.action{display:flex;flex-wrap:wrap;align-items:center;gap:14px 24px;margin:20px 0 0}
.action a{font-size:var(--small);text-decoration:none;font-weight:650}
.action .jump{padding:8px 14px;border-radius:5px;background:var(--teal-12);color:var(--teal-1)}
.action .jump:hover{background:var(--teal-11)}
.scroll{overflow:auto;max-width:100%;margin:18px 0 20px}
table{border-collapse:collapse;width:100%;line-height:1.6}
th,td{border-bottom:var(--line);text-align:right;padding:11px 12px;vertical-align:top;white-space:nowrap}
th{font-weight:600;background:var(--slate-3);color:var(--ink)}
th:first-child,td:first-child{text-align:left}
td code{padding:0;background:none}
tbody tr:hover{background:var(--teal-2)}
#s1 tbody tr:nth-child(6),#s2 table:first-child tr.hi{background:var(--teal-3)}
#s3 td,#s6 td {white-space:normal;text-align:left;min-width:194px}
#s3 td:first-child,#s6 td:first-child{min-width:124px;font-weight:600}
#s3 th,#s6 th,#s7 th,#s7 td{text-align:left}
#s4 .domains td:nth-child(5),#s5 .scores td:nth-child(5){font-weight:650;color:var(--teal-12)}
#s4 .domains td:nth-child(4){position:relative}
.cellbar{position:absolute;bottom:0;height:3px;right:12px;background:var(--teal-9)}
.negative{color:var(--ruby-11)}
.positive{color:var(--teal-11)}
.lab{background:var(--slate-2);padding:22px 24px;margin:24px 0}
.lab h3{margin:0}
.labtop {display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
select {appearance:auto;max-width:100%;border:var(--line);background:var(--slate-1);color:var(--ink);border-radius:5px;padding:7px 9px;font:inherit;line-height:1.4}
.lab p{font-size:var(--small);margin-bottom:0}
.lab .bar{grid-template-columns:92px 1fr 76px;line-height:1.65}
.lab .axis{margin:20px 84px 4px 100px}
.parts{display:flex;height:24px;margin:16px 0 12px}
.parts span{background:var(--tone)}
.caption{display:flex;align-items:center;flex-wrap:wrap;gap:5px 22px;font-size:var(--small)}
.caption b{display:inline-block;width:11px;height:11px;margin-right:6px;background:var(--tone)}
.labrow {display:grid;grid-template-columns:130px 1fr 106px 106px;align-items:center;gap:8px;font-size:var(--small);padding:8px 0;border-bottom:var(--line)}
.labrow.label{color:var(--muted);padding-top:16px}
.labrow .rail{height:15px;background:var(--slate-4);display:flex;flex-direction:column;justify-content:space-between}
.rail i{height:6px;display:block}
.rail i:first-child{background:var(--slate-9)}
.rail i:last-child{background:var(--teal-9)}
.labrow b,.labrow .v{text-align:right}
.labrow b{color:var(--main)}
details{margin:12px 0}
summary{font-size:var(--small);font-weight:600;cursor:pointer;color:var(--blue-11)}
footer{border-top:var(--line);padding-top:22px;display:flex;justify-content:space-between;gap:12px}
@media(max-width:1100px) {
  :root{--gutter:26px}
  .layout{grid-template-columns:155px minmax(0,1fr);gap:32px}
  .overview{padding:22px;gap:24px}
}
@media(max-width:960px) {
  :root{--anchor:112px}
  aside{z-index:2;top:54px;background:var(--slate-1);padding:0;margin:0 calc(0px - var(--gutter));border-bottom:var(--line)}
  .head{height:54px}
  .layout{display:block}
  aside>small,.edition{display:none}
  nav{display:flex;align-items:center;overflow:auto;margin:0;padding:6px var(--gutter);scrollbar-width:none;gap:6px}
  nav a{gap:6px;padding:5px 10px}
  section:first-child{padding-top:32px}
}
@media(max-width:720px){
  :root{--gutter:18px;--large:28px}
  .overview{grid-template-columns:1fr;gap:24px;padding:18px}
  .overview .hint{min-height:auto}
  .overview figure+figure{border-top:var(--line);padding-top:20px}
  .tools a:not(.jump){display:none}
  .lab{padding:16px}
  .labrow{grid-template-columns:1fr 70px 72px}
  .labrow .rail,.labrow .scale{display:none}
  .lab .axis{margin:20px 70px 5px 66px}
  .lab .bar{grid-template-columns:60px 1fr 64px}
  .labtop select{width:100%}
  section{padding:32px 0 22px}
  th,td{padding:9px}
  .head,.brand{gap:6px}
  h1{letter-spacing:-.02em}
  .brand svg{width:20px}
  .summary{margin:8px 0 20px}
  .cellbar{right:9px}
  .scroll {scrollbar-width:thin}
  th {white-space:normal;min-width:72px;vertical-align:middle}
  th:first-child,td:first-child {position:sticky;left:0;z-index:1;background:var(--slate-2);white-space:normal;max-width:112px;min-width:84px}
  th:first-child{background:var(--slate-3)}
  #s3 td,#s6 td {min-width:170px}
  #s3 td:first-child,#s6 td:first-child{min-width:90px}
  #s7 td {white-space:normal;min-width:100px;overflow-wrap:anywhere}
  #s1 td:last-child,#s1 th:last-child{min-width:116px}
  .scroll:after{content:'向右滚动查看其余列　→';display:block;position:sticky;left:0;font-size:var(--small);color:var(--muted);padding-top:6px}
  .scroll:not(.wide):after{display:none}
  .action{gap:12px}
}
@media print{
  @page {size:A4;margin:14mm}
  :root{--gutter:0px;--large:28px;--title:20px;--small:12px}
  *{print-color-adjust:exact}
  body{font-size:14px;line-height:1.62}
  .layout{display:block}
  aside,header,.action,footer,select,summary{display:none}
  section{padding:18px 0 0;border:0}
  section:first-child{padding-top:0}
  h2,h3,th{break-after:avoid}
  p,li,figure,.lab,.overview,tr{break-inside:avoid}
  .overview{padding:14px;gap:22px}
  .scroll {overflow:visible}
  td,th{padding:7px;white-space:normal}
  #s7 td{max-width:215px;overflow-wrap:anywhere}
  .labrow{grid-template-columns:120px 1fr 110px 110px}
  .labrow .rail,.labrow .scale{display:revert}
  .labrow .rail{display:flex}
  details .scroll{display:block}
}
"""


SCRIPT = """
function tableWidth(){
  document.querySelectorAll('.scroll').forEach(el=>el.classList.toggle('wide',el.scrollWidth>el.clientWidth+1));
}
window.addEventListener('resize',tableWidth);
document.querySelectorAll('details').forEach(d=>d.addEventListener('toggle',tableWidth));
tableWidth();
const sections = [...document.querySelectorAll('section')];
const links = [...document.querySelectorAll('nav a')];
let active = -1;
function locate(){
  const at=sections.findLastIndex(e=>e.getBoundingClientRect().top<=125);
  const idx=Math.max(0,at);
  if (active===idx) return;
  active=idx;
  links.forEach((e,i)=>i===idx ? e.setAttribute('aria-current','location') : e.removeAttribute('aria-current'));
  const nav=links[idx].parentElement;
  if (nav.scrollWidth>nav.clientWidth) nav.scrollLeft=links[idx].offsetLeft-nav.clientWidth/2+links[idx].clientWidth/2;
}
window.addEventListener('scroll',locate,{passive:true});
window.addEventListener('resize',locate);
locate();
const evidence=JSON.parse(document.querySelector('#data').textContent);
function bind(id,render){
  const control=document.getElementById(id);
  control.addEventListener('change',()=>render(control.value));
  render(control.value);
}
const number=n=>n.toLocaleString('en-US');
bind('case',id=>{
  const row=evidence.cuts[id];
  const rows=[['原行',row.old_position],['重切后',row.new_position]];
  document.querySelector('#trace').innerHTML=rows.map(([name,n],i)=>
    `<div class="bar"><span>${name}</span><i><em style="width:${n/4000}%;background:var(--${i?'teal':'blue'}-9)"></em></i><b>${number(n)}</b></div>`).join('')+
    `<p>第 ${row.at} 轮后，移走 ${row.removed} 轮，保留 ${row.kept} 轮作为条件。后续 ${row.after} 轮原有 ${number(row.supervised)} 个目标，重切后全部保留。${row.rescued?'其中 884 个原本会被裁掉。':''}</p>`;
});
const percent=v=>(100*v).toFixed(3)+'%';
bind('scheme',id=>{
  const base=evidence.mix.tokens.share, test=evidence.mix[id];
  const rows=[['SWE 与 TMax','swe_tmax'],['末答','answer'],['局部命中轨迹','flagged'],['稀缺深推','late'],['七份长正文','long_visible']];
  document.querySelector('#exposure').innerHTML=rows.map(([label,k])=>
    `<div class="labrow"><span>${label}</span><span class="rail"><i style="width:${base[k]*100}%"></i><i style="width:${test.share[k]*100}%"></i></span>
    <span class="v">${percent(base[k])}</span><b>${percent(test.share[k])}</b></div>`).join('')+
    `<p>选中方案为${document.getElementById('scheme').selectedOptions[0].text}。按样本总权重计算，等效样本数从 1,801.6 变为 ${number(test.ess)}。该值为权重和的平方除以各权重的平方和，用来衡量集中程度。</p>`;
});
const folds=[...document.querySelectorAll('details')];
window.addEventListener('beforeprint',()=>folds.forEach(e=>{e.dataset.was=e.open;e.open=true}));
window.addEventListener('afterprint',()=>folds.forEach(e=>{e.open=e.dataset.was==='true'}));
"""


def bars(title, subtitle, rows, color, caption):
    def pct(x):
        return "100%" if x == 1 else f"{x:.2%}"

    chosen = rows[-1][1]
    out = [
        f'<figure style="--accent:var(--{color}-11);--fill:var(--{color}-9)">',
        f'<div class="graphhead"><h3>{title}</h3><strong>{pct(chosen)}</strong><div class="hint">{subtitle}</div></div>',
    ]
    for name, value in rows:
        out.append(
            f'<div class="bar"><span>{name}</span><i><em style="width:{value * 100}%"></em></i><b>{pct(value)}</b></div>'
        )
    out.append(f"<figcaption>{caption}</figcaption></figure>")
    return "".join(out)


def overview():
    pos = AUDIT["positions"]
    deep = AUDIT["depth"]["all"]
    a = [
        (f"≥ {n:,}", pos[str(n)]["post"] / pos[str(n)]["total"])
        for n in (0, 200000, 250000, 262144, 300000)
    ]
    b = [
        (f"> {n:,}", deep[str(n)]["flag_tail"] / deep[str(n)]["tail"])
        for n in (0, 8192, 16384, 32768, 65536)
    ]
    return (
        '<div class="overview">'
        + bars(
            "长上下文的历史错位",
            "≥ 300,000 的 82,967 个目标均沿用旧历史",
            a,
            "blue",
            "按输入与输出的绝对位置累计。蓝色为压缩后仍配旧历史的目标占比。<a href='#s1'>查看切点</a>",
        )
        + bars(
            "长推理中来自标记轨迹的占比",
            "超出 65,536 的 110,050 个目标中有 106,069 个",
            b,
            "teal",
            "按末轮连续思考深度累计。绿色为局部命中轨迹的贡献，需逐段复核。<a href='#s2'>查看判词</a>",
        )
        + "</div>"
    )


cuts = {r["id"][:8]: r for r in AUDIT["compact"] if r["after"]}
schemes = {
    "cap32768": "单条限权 32,768",
    "cap16384": "单条限权 16,384",
    "per_row": "逐条平均",
    "answer4": "末答乘四",
}


def choices(items):
    return "".join(
        f'<option value="{k}">{escape(v)}</option>' for k, v in items.items()
    )


def repair():
    labels = {
        k: ("Web" if r["domain"] == "dr_tulu2_web" else "SWE") + " / " + k
        for k, r in sorted(cuts.items(), key=lambda x: -x[1]["rescued"])
    }
    return f"""
    <div class="lab"><div class="labtop"><h3>压缩后首个监督目标的位置</h3>
    <select id="case" aria-label="选择压缩轨迹">{choices(labels)}</select></div>
    <div class="axis"><span>0</span><span>200K</span><span>400K</span></div>
    <div id="trace" aria-live="polite"></div>
    <p class="hint">相同 1214 模板，按原行与重切后第二段各自的位置计数。折算 1K 为 1,000 个 token。</p></div>"""


def weights():
    return f"""<div class="lab"><div class="labtop"><h3>各类内容在总损失中的权重</h3>
    <select id="scheme" aria-label="选择加权方案">{choices(schemes)}</select></div>
    <div class="labrow label"><span>内容</span><span class="scale">上行为原占比，下行为所选方案，满幅 100%</span><span class="v">目标等权</span><b>所选方案</b></div>
    <div id="exposure" aria-live="polite"></div></div>"""


def losses():
    values = [
        ("长度截断", 275, "blue"),
        ("正常交付后失分", 180, "teal"),
        ("其他", 21, "slate"),
    ]
    assert sum(t[1] for t in values) == 476
    widths = "".join(
        f'<span style="width:{n / 476 * 100}%;--tone:var(--{c}-9)"></span>'
        for name, n, c in values
    )
    labels = "".join(
        f'<span><b style="--tone:var(--{c}-9)"></b>{name}　{n}</span>'
        for name, n, c in values
    )
    return f"""<figure class="lab"><h3>GenV1 净少通过 476 题</h3><div class="parts">{widths}</div>
    <div class="caption">{labels}</div><figcaption>十项二值题共 2,379 道。按两侧直接失分原因相抵，AA 净分另计。来源为 Task-21 同题复核。</figcaption></figure>"""


def wrap_table(m):
    table = m.group()
    pre = post = ""
    if "损失方案" in table:
        pre = weights() + "<details><summary>五种方案完整数值</summary>"
        post = "</details>"
    if "题数" in table and "GenBio" in table:
        pre = losses()
        table = table.replace("<table>", '<table class="scores">')
        table = re.sub(
            r"<td[^>]*>([+-])(\d+)</td>\s*</tr>",
            lambda t: (
                '<td class="'
                + ("negative" if t[1] == "-" else "positive")
                + '">'
                + t[1]
                + t[2]
                + "</td></tr>"
            ),
            table,
        )
    if "局部命中" in table and "采集" in table:
        table = table.replace("<table>", '<table class="domains">')
        for item in AUDIT["domains"].values():
            count = item["loss"]
            width = count / AUDIT["whole"]["loss"] * 100
            table = table.replace(
                f">{count:,}</td>",
                f'>{count:,}<span class="cellbar" style="width:{width}%"></span></td>',
            )
    if "尾部占比" in table:
        table = table.replace(
            '<tr>\n<td style="text-align:right">65,536',
            '<tr class="hi">\n<td style="text-align:right">65,536',
        )
    return (
        pre
        + '<div class="scroll" tabindex="0" role="region" aria-label="数据表">'
        + table
        + "</div>"
        + post
    )


def main():
    source = (TASK / "report.md").read_text()
    groups = source.split("\n## ")
    assert len(groups) == len(CHAPTERS) and len(cuts) == 9
    assert PROBES["paired"]["math4096"]["loss_length"]["genv1"]["last"]["any"][-1] == 5
    intro = MD.render(groups[0].split("\n", 1)[1]).split("</p>\n")
    assert len(intro) == 4
    contents = [
        f"""
      <section id="s0"><div class="kicker meta">TASK 24　/　数据审计</div>
      <h1>Gemini 蒸馏数据审计</h1>
      <div class="summary">2026-12-16-v1　/　K3 验收，DeepSeek 1214 继续蒸馏为 GenV1</div>
      <div class="lead">{intro[0]}</p></div>
      {overview()}
      {intro[1]}</p>{intro[2]}</p>
      <div class="action"><a href="#s6" class="jump">下一版验收方案　↓</a>
      <a href="../../abra-experiments/{ROOT.name}/review.csv">复核清单（256 条）</a>
      <a href="#s7">复算与证据</a></div></section>"""
    ]
    for i, g in enumerate(groups[1:], 1):
        title, body = g.split("\n", 1)
        num, name = title.split("　", 1)
        assert num == f"{i:02}"
        text = re.sub(
            "<table>.*?</table>", wrap_table, MD.render(body), flags=re.DOTALL
        )
        if i == 1:
            marker = "<h3>已验证的修复与剩余缺口</h3>"
            assert marker in text
            text = text.replace(marker, repair() + marker)
        contents.append(
            f'<section id="s{i}"><h2><span>{num}</span>{name}</h2>{text}</section>'
        )
    links = "".join(
        f'<a href="#s{i}"><b>{i:02}</b>{name}</a>' for i, name in enumerate(CHAPTERS)
    )
    data = json.dumps({"cuts": cuts, "mix": AUDIT["mix"]}, separators=(",", ":"))
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gemini 蒸馏数据审计 | Task 24</title>
<style>{STYLE}</style></head><body>
<header><div class="head">
<a class="brand" href="#s0"><svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><path fill="var(--teal-9)" d="M1 21h5v4H1zM8 13h5v12H8zM15 5h5v20h-5z"/><path fill="var(--teal-12)" d="M1 1h24v2H1zM22 5h3v20h-3z"/></svg>Abra　/　研究报告</a>
<div class="tools"><a href="report.md">技术记录</a><a href="../../abra-experiments/{ROOT.name}/README.md">复现说明</a><a class="jump" href="#s6">验收方案　↓</a></div></div></header>
<div class="layout"><aside><small>报告目录</small><nav aria-label="报告目录">{links}</nav>
<div class="edition meta">2026 年 12 月 19 日<br>10 批，16 个来源<br>7,146 条交付轨迹<br>38,120 个助手轮<br>400K 截断</div></aside>
<main>{"".join(contents)}<footer><span>Task 24　/　2026-12-16-v1</span><a href="#s0">返回摘要　↑</a></footer></main></div>
<script type="application/json" id="data">{data}</script><script>{SCRIPT}</script></body></html>
"""
    assert html.count('class="scroll"') == 10 and 'id="scheme"' in html
    (TASK / "report.html").write_text(html)


if __name__ == "__main__":
    main()
