"""Build the 5-model offline comparison (unified pure-256K for 11source1226) from sealed Task-34 main + retry decisions."""

import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "abra-tasks" / HERE.name
ROOT = HERE / "t34-deepseek-1214-11source1226"
BATCH = ROOT / "t34-main"
RETRY_ROOT = HERE / "supplement/t34-retry-256k"
RETRY_BATCH = RETRY_ROOT / "t34-retry"
T31 = HERE.parent / "task-31-deepseek-1214-9source1224"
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
from core.files import encoded, read, sha, write

CURRENT = "11source1226"
S9 = "9source1224"
ALLDATA = "alldata1221"
GENV1 = "genv1_genbiov1"
KD = "kd"
LABELS = {
    CURRENT: "11source1226 (256K)",
    S9: "9source1224",
    ALLDATA: "AllData1221",
    GENV1: "GenV1 GenBioV1",
    KD: "1214 KD（原版）",
}
SINGLE_TURN = frozenset(
    ("apex", "arxivmath", "hle_diamond", "mmmu_pro", "ifbench", "aa_lcr", "aa")
)
CAP_256K = 262144


def check(ok, msg="Task-34 comparison mismatch"):
    if not ok:
        raise ValueError(msg)


def output_tokens(item):
    """Compute total model output tokens across turns from archived wire + usage."""
    batch, sample, row = item
    path = (
        archive.packet(batch, sample, "answer")
        / row["identity"]["run"]
        / "archive.json"
    )
    raw = path.read_bytes()
    check(sha(raw) == row["archive_sha256"], f"archive sha mismatch: {sample}")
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


def load_main_decisions(all_rows):
    raw = (BATCH / "decisions.json").read_bytes()
    check(sha(raw) == read(BATCH / "decisions.sha256"), "main decisions sha mismatch")
    scored_rows = [s for s in all_rows if (BATCH / s.path / "score.json").exists()]
    vals = json.loads(raw)
    check(len(vals) == len(scored_rows) == 2528, f"main decisions count {len(vals)}")
    return dict(zip(scored_rows, vals, strict=True))


def summarize_failures(label_counts_by_unit):
    """Aggregate concise cross-benchmark failure modes."""
    out = Counter()
    for unit, counts in label_counts_by_unit.items():
        for k, v in counts.items():
            if k == "length":
                out["length"] += v
            elif k in ("timeout", "tests_timeout"):
                out["timeout"] += v
            elif k == "step_limit":
                out["step_limit"] += v
            elif k in ("empty", "empty_patch"):
                out["empty"] += v
            elif k == "tests_failed":
                out["tests_failed"] += v
            elif unit == "aa" and k == "B":
                out["aa_wrong"] += v
            elif unit == "aa" and k == "D":
                out["aa_unattempted"] += v
    return dict(out)


def historical_failure_summary():
    """Load exact failure mode breakdowns for the 4 historical controls."""
    out = {}
    for lane, rpath in [
        (S9, T31 / "t31-deepseek-1214-9source1224/t31-main/report.json"),
        (ALLDATA, T30 / "t30-deepseek-1214-alldata1221/t30-main/report.json"),
    ]:
        groups = read(rpath)["groups"]
        out[lane] = summarize_failures(
            {u: groups[u].get("labels", {}) for u in groups}
        )
    t23 = read(T23 / "supplement/comparison.json")["results"]
    out[GENV1] = summarize_failures(
        {u: t23[u]["timeout_replaced"].get("failures", {}) for u in t23}
    )
    t19 = read(T19 / "comparison.json")["results"]
    out[KD] = summarize_failures(
        {u: t19[u]["kd"].get("failures", {}) for u in t19}
    )
    return out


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
        T31 / "t31-deepseek-1214-9source1224",
    ]:
        prior = read(src / "checks/alignment.json")
        check(all(align[k] == prior[k] for k in ("order", "materials", "rows")))

    t31 = read(T31 / "results.json")
    check(
        read(RETRY_BATCH / "retirement.json")["readback"]
        and not read(RETRY_ROOT / "resources.json")["live"],
        "retry batch not retired/settled",
    )

    main_dec = load_main_decisions(rows)
    retry_rows = ledger.manifest(RETRY_BATCH, prepare.BASE, archived=True)
    retry_dec = decisions.effective(RETRY_BATCH, retry_rows)
    check(retry_dec is not None and len(retry_dec) == 151, "retry decisions invalid")
    check(not (main_dec.keys() & retry_dec.keys()), "overlap between main and retry")

    merged = {}
    batch_of = {}
    for s in rows:
        if s in main_dec:
            merged[s] = main_dec[s]
            batch_of[s] = BATCH
        elif s in retry_dec:
            merged[s] = retry_dec[s]
            batch_of[s] = RETRY_BATCH
        else:
            raise ValueError(f"missing sample {s}")
    check(len(merged) == 2679)
    check(
        all(
            x["archive_verified"]
            and x["replay_verified"]
            and x["score"] == x["recorded_score"]
            and x["state"] == "scored"
            and x["teacher"]["model"] == "dsflash1214-11source1226"
            for x in merged.values()
        )
    )

    items = [(batch_of[s], s, merged[s]) for s in rows]
    with ThreadPoolExecutor(8) as pool:
        raw_outputs = dict(zip(rows, pool.map(output_tokens, items), strict=True))

    # Pure-256K conversion for single-turn main-batch samples with output > 262,144
    converted = {}
    eff_scores = {}
    eff_labels = {}
    eff_outputs = {}
    conv_by_unit = Counter()
    conv_score_delta = Counter()
    for s in rows:
        row = merged[s]
        out = raw_outputs[s]
        sc = row["score"]
        lbl = row["result"]["label"]
        if (
            batch_of[s] == BATCH
            and s.dataset in SINGLE_TURN
            and out is not None
            and out > CAP_256K
        ):
            converted[s] = dict(
                dataset=s.dataset,
                case_sha256=row["case_sha256"],
                raw_output=out,
                raw_score=sc,
                raw_label=lbl,
            )
            conv_by_unit[s.dataset] += 1
            if sc != 0:
                conv_score_delta[s.dataset] += -sc
            eff_scores[s] = 0
            eff_labels[s] = "length"
            eff_outputs[s] = CAP_256K
        else:
            eff_scores[s] = sc
            eff_labels[s] = lbl
            eff_outputs[s] = out

    results, checks = {}, {}
    fields = ("n", "scored", "pending", "score", "lengths", "failures")
    cur_label_map = {}
    for unit, n in align["coverage"].items():
        group = [s for s in rows if s.dataset == unit]
        check(len(group) == n)
        labels = Counter(eff_labels[s] for s in group)
        cur_label_map[unit] = dict(labels)
        score = sum(eff_scores[s] for s in group)
        lengths = distribution([eff_outputs[s] for s in group if eff_outputs[s] is not None])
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
        spots = t31["spot_checks"][unit]
        case = spots[S9]["case"]
        (sample,) = (s for s in group if merged[s]["case_sha256"] == case)
        chosen = merged[sample]
        checks[unit] = {
            CURRENT: dict(
                case=case,
                sample=sample.index,
                source="main" if batch_of[sample] == BATCH else "retry_256k",
                identity=chosen["identity"],
                score=eff_scores[sample],
                output=eff_outputs[sample],
                converted_256k=sample in converted,
            )
        }
        for lane in (S9, ALLDATA, GENV1, KD):
            col = t31["results"][unit][lane]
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
        CURRENT: distribution([n for n in eff_outputs.values() if n is not None]),
        S9: t31["total"][S9],
        ALLDATA: t31["total"][ALLDATA],
        GENV1: t31["total"][GENV1],
        KD: t31["total"][KD],
    }
    failure_modes = historical_failure_summary()
    failure_modes[CURRENT] = summarize_failures(cur_label_map)

    return dict(
        results=results,
        total=total,
        failure_modes=failure_modes,
        spot_checks=checks,
        main_decisions_sha256=read(BATCH / "decisions.sha256"),
        retry_decisions_sha256=read(RETRY_BATCH / "decisions.sha256"),
        history=sha((T31 / "results.json").read_bytes()),
        sources=dict(main_scored=2528, retry_256k=151, total=2679),
        conversion_1m_to_256k=dict(
            cap=CAP_256K,
            affected_total=len(converted),
            affected_by_unit=dict(conv_by_unit),
            score_delta_by_unit=dict(conv_score_delta),
            score_delta_total=sum(conv_score_delta.values()),
            raw_1m_total_lengths=distribution(
                [n for n in raw_outputs.values() if n is not None]
            ),
        ),
        date=read(RETRY_ROOT / "resources.json")["at"][:10],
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
        check(
            data["total"][k]["n"] == 2679
            if k != CURRENT
            else 2600 <= data["total"][k]["n"] <= 2679
        )

    scores, lengths = [], []
    for unit in web.order(results):
        n = results[unit][CURRENT]["n"]
        cells = []
        for lane, label in LABELS.items():
            g = results[unit][lane]
            check(
                g["n"] == g["scored"] == n
                and (g["lengths"]["n"] == n if lane != CURRENT else g["lengths"]["n"] <= n)
                and not g["pending"]
            )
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

    fm = data["failure_modes"]
    fm_defs = [
        ("length", "长度截断 (length)", "全部 11 项"),
        ("timeout", "作答/测试超时 (timeout)", "工具与编码"),
        ("step_limit", "步数上限 (step_limit)", "多轮工具"),
        ("empty", "空答 / 空补丁 (empty)", "全部 11 项"),
        ("tests_failed", "补丁测试未通过 (tests_failed)", "DeepSWE"),
        ("aa_wrong", "AA-OmniScience 错答 (B)", "AA-Omni"),
        ("aa_unattempted", "AA-OmniScience 拒答/未尝试 (D)", "AA-Omni"),
    ]
    fm_rows = []
    for key, title, scope in fm_defs:
        cells = []
        for lane, label in LABELS.items():
            cnt = fm[lane].get(key, 0)
            cells.append(f'<td data-label="{label}"><b>{cnt:,}</b></td>')
        fm_rows.append(
            f'<tr><th scope="row">{title}</th><td class="ability"><span>{scope}</span></td>'
            f'<td class="count">—</td>{"".join(cells)}</tr>'
        )

    conv = data["conversion_1m_to_256k"]
    conv_detail = "、".join(
        f"{web.NAMES[u][0]} {c} 题（净分变动 {conv['score_delta_by_unit'].get(u, 0):+d}）"
        for u, c in conv["affected_by_unit"].items()
    )

    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DeepSeek V4.1 Flash 1214 11source1226 五模型评测对比</title><link rel="icon" href="data:,">
<style>{CSS}</style></head><body><main>
<header><div><div class="family">DeepSeek V4.1 Flash 1214</div><h1>11source1226 五模型评测对比（纯 256K 口径）</h1></div>
<p><time>{data["date"]}</time><span>每个模型 11 项基准，共 2,679 题</span></p></header>
<section id="scores"><div class="heading"><h2>评测成绩</h2><div><a href="#lengths">查看轨迹输出长度 ↓</a> · <a href="#failures">查看失败模式对比 ↓</a></div></div>
{web.table("评测成绩", scores, LABELS.values())}
<p>AA-OmniScience 净分为答对数减答错数。部分正确、未尝试和截断计零。其余基准显示答对率或通过率。平均输出按每题累计，1 K 为 1,000 tokens。</p>
<p><strong>11source1226 纯 256K 折算口径</strong>：主批 2,528 题（单轮 1M 窗口）与低并发补测子批 151 题（纯 SSE 断流无有效回答样本，按单轮 256K 补齐，不重采已有有效回答题目）合并覆盖全量 2,679 题；主批单轮实际输出超过 262,144 tokens 的 {conv["affected_total"]} 题（{conv_detail}）按 length 截断折算计 0 分且输出长度截断至 262,144，底层主批 decisions.json 保留原始 1M 审计记录不动。</p>
<p>9source1224、AllData1221 与原版 1214 KD 沿用单轮 128K（131,072）首次有效作答；GenV1 GenBioV1 沿用已发布成绩（单轮 128K，含 59 题作答超时补测和 1 题原补丁重验）。BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 均使用同名 1214 裁判（11source1226 / 9source1224 / AllData1221 经网关判分，GenV1 GenBioV1 与原版 1214 KD 沿用原版 1214 KD 服务）。</p>
</section>
<section id="lengths"><div class="heading"><h2>轨迹输出长度</h2><a href="#scores">返回评测成绩 ↑</a></div>
{web.table("轨迹输出长度", lengths, LABELS.values(), True)}
<p>按 11source1226 (256K) 的平均输出降序排列。条形表示均值，统一刻度为 0 至 {scale // 1000}K。每题累计模型各轮输出，含思考和工具调用，排除输入、工具返回和裁判输出。</p>
<p>1 K 为 1,000 tokens。P95 为第 95 百分位数。11source1226 有 {2679 - data["total"][CURRENT]["n"]} 题（ArXivMath 9、HLE-Diamond 7）在 1M 主批触发 10,800s 超时中断且服务端未返回 usage，不计入输出长度统计（按实测有 usage 的 {data["total"][CURRENT]["n"]:,} 份作答计算，成绩仍按固定分母 2,679 计 0 分）。</p>
</section>
<section id="failures"><div class="heading"><h2>简明失败模式对比</h2><a href="#scores">返回评测成绩 ↑</a></div>
{web.table("简明失败模式对比", fm_rows, LABELS.values())}
<p>11source1226 单轮上限提升至 256K 后，长度截断（length）大幅下降，且未引入多轮超时或空答反弹；与 9source1224 / AllData1221（单轮 128K）相比，剩余失分主要集中在模型能力本身（错答与 DeepSWE 测试未通过）。</p>
</section></main></body></html>"""


CSS = """
:root, .light, .light-theme {
  --slate-1: #fcfcfd; --slate-2: #f9f9fb; --slate-3: #f0f0f3; --slate-4: #e8e8ec;
  --slate-5: #e0e1e6; --slate-6: #d9d9e0; --slate-7: #cdced6; --slate-8: #b9bbc6;
  --slate-9: #8b8d98; --slate-10: #80838d; --slate-11: #60646c; --slate-12: #1c2024;
  --indigo-2: #f7f9ff; --indigo-4: #e1e9ff; --indigo-7: #abbdf9; --indigo-8: #8da4ef;
  --indigo-9: #3e63dd; --indigo-11: #3a5bc7; --indigo-12: #1f2d5c;
  --teal-3: #e0f8f3; --teal-10: #0d9b8a; --teal-12: #0d3d38;
  --plum-9: #ab4aba; --orange-9: #f76b15; --amber-9: #e59300;
}
:root{
 --page:var(--slate-2);--paper:var(--slate-1);--ink:var(--slate-12);--muted:var(--slate-11);
 --rule:var(--slate-6);--head:var(--slate-3);--track:var(--slate-4);
 --focus-bg:var(--indigo-2);--focus-head:var(--indigo-4);
 --title:var(--indigo-12);--accent:var(--indigo-11);--badge:var(--teal-3);--badge-text:var(--teal-12);
 --m1:var(--indigo-9);--m2:var(--teal-10);--m3:var(--plum-9);--m4:var(--orange-9);--m5:var(--amber-9);
 --fine:12px;--base:14px;--large:24px
}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:var(--base)/1.45 Inter,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",Arial,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1560px;margin:auto;padding:34px 28px 52px}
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
section p{font-size:var(--fine);color:var(--muted);line-height:1.65;margin-top:5px}
table+p{margin-top:13px}
table{width:100%;table-layout:fixed;border-spacing:0;background:var(--paper);border:.5px solid var(--rule);border-radius:10px;overflow:hidden}
th,td{text-align:right;vertical-align:middle;padding:10px 10px}
thead th{font-weight:650;background:var(--head);color:var(--title);vertical-align:bottom;padding-block:12px}
th:first-child{width:17%;text-align:left}
tbody th{font-weight:600}
.condition{display:block;font-size:var(--fine);color:var(--muted);font-weight:400}
.ability{width:7.5%;text-align:left;padding-inline:6px}
.ability span{display:inline-block;white-space:nowrap;font-size:var(--fine);padding:2px 6px;border-radius:4px;background:var(--badge);color:var(--badge-text)}
.count{width:5.5%;padding-inline:4px 8px;color:var(--muted)}
tbody tr>*{border-top:.5px solid var(--rule)}
tr>:nth-child(4){--bar:var(--m1)}
tr>:nth-child(5){--bar:var(--m2)}
tr>:nth-child(6){--bar:var(--m3)}
tr>:nth-child(7){--bar:var(--m4)}
tr>:nth-child(8){--bar:var(--m5)}
thead th:nth-child(n+4)::before{content:"";background:var(--bar);display:inline-block;width:8px;height:8px;border-radius:2px;margin:0 5px 1px 0}
thead th:nth-child(4){background:var(--focus-head)}
td:nth-child(4){background:var(--focus-bg)}
td:nth-child(4) b{color:var(--accent)}
.value{display:flex;gap:6px;align-items:baseline;justify-content:flex-end}
.value span,small,.aa-counts{font-size:var(--fine);color:var(--muted)}
.value span{min-width:8ch}
small{display:block;margin-top:2px}
.aa-counts{display:grid;grid-template-columns:auto auto;justify-content:end;gap:2px 8px;margin-top:6px}
.aa-counts span{white-space:nowrap}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:3px;align-items:baseline}
td .stats{font-size:var(--fine)}
i,em{display:block;border-radius:4px}
i{background:var(--track);height:5px;margin-top:7px}
em{background:var(--bar);height:100%}
#lengths tbody tr:last-child>*{font-weight:650;background:var(--head)}
#lengths tbody tr:last-child td:nth-child(4){background:var(--focus-head)}
"""


if __name__ == "__main__":
    os.umask(0o077)
    check(len(sys.argv) == 1)
    data = collect()
    write(HERE / "results.json", encoded(data), replace=True)
    write(DOCS / "summary.html", render(data).encode(), replace=True)
    print("Published results.json and summary.html successfully!")
