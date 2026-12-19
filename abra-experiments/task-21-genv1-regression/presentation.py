"""Refresh the figures of the self-contained Chinese research report from signed-off aggregates."""

import argparse
import csv
import hashlib
import io
import json
import re
from html import escape
from pathlib import Path

from ablation import PARTS

ROOT = Path(__file__).resolve().parent
MODELS = {"teacher": "教师", "kd": "原版", "genv1": "GenV1", "genbio": "GenBio"}
LANE = {"教师": "teacher", "原版": "kd", "原版 1214": "kd", "GenV1": "gen"}
PLACEHOLDER = re.compile(r"<!--fig:([a-z_]+)-->.*?<!--/fig-->", re.DOTALL)


def check(condition):
    if not condition:
        raise ValueError("report does not match audited source")


def number(x):
    return (
        f"{x:,.1f}".removesuffix(".0")
        if isinstance(x, (int, float))
        else escape(str(x))
    )


def frac(n, d):
    return f"{100 * n / d:.1f}%"


def signed(n):
    return f"{n:+,}".replace("-", "−")


def figure(title, content, legend, kind=""):
    return (
        f'<figure class="{kind}">\n<strong>{escape(title)}</strong>\n{content}\n'
        f"<figcaption>{escape(legend)}</figcaption>\n</figure>"
    )


def table(headers, rows, kind="numbers", labels=None):
    """Scope both axes and keep explicit cell labels when a table stacks on a phone."""
    rows = list(rows)
    if labels is None:
        labels = headers
    out = [f'<table class="{kind}">', "<thead><tr>"]
    for h in headers:
        out.append(f'<th scope="col" class="{LANE.get(h, "")}">{escape(h)}</th>')
    out.extend(["</tr></thead>", "<tbody>"])
    for row in rows:
        check(len(row) == len(headers) == len(labels))
        out.append(f'<tr><th scope="row">{number(row[0])}</th>')
        for h, a, v in zip(headers[1:], labels[1:], row[1:], strict=True):
            c = LANE.get(h, "")
            out.append(f'<td data-label="{escape(a)}" class="{c}">{number(v)}</td>')
        out.append("</tr>")
    out.extend(["</tbody>", "</table>"])
    return "\n".join(out)


def strip(weights, colors):
    check(all(w >= 0 for w in weights) and sum(weights) > 0)
    result = [
        '<svg aria-hidden="true" class="strip" viewBox="0 0 1000 10" preserveAspectRatio="none">'
    ]
    pos = 0
    for weight, color in zip(weights, colors, strict=True):
        width = weight * 1000 / sum(weights)
        result.append(
            f'<rect x="{pos:.5f}" width="{width:.5f}" height="10" class="{color}"/>'
        )
        pos += width
    return "".join(result) + "</svg>"


def bar(title, lane, value, scale, label=None, sep=False):
    name = MODELS[lane]
    c = LANE[name]
    tag = "barline pair" if sep else "barline"
    content = strip([value, scale - value], [c + "-bar", "track"])
    return (
        f'<div class="{tag}"><span>{escape(title)}</span><b class="{c}">{name}</b>'
        f"{content}<span>{number(value) if label is None else escape(label)}</span></div>"
    )


def opening(pairs, contrasts):
    data = pairs["summary"]
    amounts = data["loser_buckets"]

    def counts(side):
        c = amounts[side]
        n = sum(c.values())
        stop = c["length"]
        ready = c["tests_failed"] + c["other_incorrect"]
        return [stop, ready, n - stop - ready]

    lower = counts("genv1")
    better = counts("kd")
    gap = [a - b for a, b in zip(lower, better, strict=True)]
    total = sum(gap)
    check(gap == [275, 180, 21] and total == data["net_loss"])
    body = strip(gap, ["cut", "delivered", "rest"]) + '\n<div class="legend">\n'
    tags = ["输出额度耗尽", "正常交付未通过", "其他结局"]
    for i, tag in enumerate(tags):
        body += (
            f"<div><div><strong>{gap[i]}</strong><b>{frac(gap[i], total)}</b></div>"
            f"<span>{tag}</span><em>GenV1 独输 {lower[i]}，独赢 {better[i]}</em></div>\n"
        )
    loss = figure(
        f"净少 {total} 题的构成",
        body + "</div>",
        f"十项二值评测共 {data['binary_n']:,} 题。按分低一方的失败结果互斥记账。其他结局含空补丁、无答、超时及工具步限。",
        "chart",
    )
    slices = contrasts["topics"]
    rows = []
    for group, title in [
        ("combined_math", "三项中的数学"),
        ("other_hle", "HLE 其余学科"),
        ("other_benchmarks", "其他七项"),
    ]:
        record = slices[group]["vs_kd"]
        diff = -record["diff"]
        cut = record["loss_labels"].get("length", 0) - record["gain_labels"].get(
            "length", 0
        )
        rest = record["both_delivered"]["other"] - record["both_delivered"]["genv1"]
        rows.append([title, record["n"], diff, cut, rest, diff - cut - rest])
    check(
        [sum(r[i] for r in rows) for i in range(1, 6)]
        == [data["binary_n"], total, *gap]
    )
    topics = figure(
        "同一批净差，按互斥题组拆开",
        table(
            ["题组", "题数", "净少", "截断", "正常交付", "其他"],
            rows,
            "stack stats",
            ["题组", "题数", "净少", "截断", "正常交付", "其他结局"],
        ),
        "右三列均为净少的题数。数学组含 Apex、ArXivMath 和 HLE-Diamond 中按发布方标签归为数学的题目。",
    )
    return {"loss": loss, "topics": topics}


def comparison(data):
    a = data["style"]
    soft = data["contrasts"]["software"]
    p = data["contrasts"]["placement"]
    themes = [a["teacher"]["deepmath"]["prefix"]] + [
        a["evaluation"]["arxivmath"][l]["total"]["prefix"] for l in ("kd", "genv1")
    ]
    software = [soft["teacher"], soft["all"]["kd"], soft["all"]["genv1"]]
    # Present paired behavior, keeping reference demonstrations explicitly separate.
    local = data["deepswe"]["after_turn"]["local_pass"]
    green = [local["teacher"], *[local["paired_all"][l] for l in ("kd", "genv1")]]
    rows = [
        [
            "数学开头",
            *[
                f"公式标记 {r['latex']} 次，等待或重查提示 {r['wait']} 次"
                for r in themes
            ],
        ],
        [
            "软件探索",
            *[
                f"专用读取占 {frac(r['read_calls'], r['total_calls'])}，每题调用 {r['calls']:g} 次"
                for r in software
            ],
        ],
        [
            "验证以后",
            *[f"首次本地通过后，再调用 {x['median']['calls']:g} 次" for x in green],
        ],
        [
            "任务收尾",
            *[
                f"检出提交命令 {r['commit_signals']}/{r['n']}，" + label
                for r, label in zip(
                    software, ["工作区验证", "按提交判分", "按提交判分"], strict=True
                )
            ],
        ],
    ]
    patterns = figure(
        "从展开推演到交付的三方对照",
        table(["观察点", "教师", "原版 1214", "GenV1"], rows, "stack prose"),
        "次数用中位数。数学取 863 条教师 DeepMath 与 151 对 ArXivMath 的前 1,024 个思考 token。软件取教师 344 条与 DeepSWE 113 对。首次本地通过后仅用能定位该信号的教师 172 条和学生 41 对。",
    )
    vals = [
        ("教师长解", "teacher", p["teacher_math"]),
        ("同题通过", "kd", p["matched_long_loss"]["kd"]),
        ("同题截断", "genv1", p["matched_long_loss"]["genv1"]),
        ("另组通过", "genv1", p["pass_on_genv1"]["genv1"]),
    ]
    bars = []
    for i, (what, l, x) in enumerate(vals):
        n = x["long"]
        found = x["late"]["mathbox"]["any"]
        bars.append(bar(what, l, found, n, f"{found}/{n}", sep=i == 3))
    endings = figure(
        "思考末段开始写答案框的比例",
        "\n".join(bars),
        "每条横轴均为 0–100%。中间两行是两路同题且三路思考均够长的 99 题。上下两行是教师长示范和 GenV1 成功对照。仅检测框的开始标记，不判断答案对错。",
        "chart",
    )
    return {"patterns": patterns, "endings": endings}


def readout_counts(math):
    """Use one set of per-method totals for the original, control, and shifted questions."""
    lanes = ("genv1", "kd", "shifted")
    groups = math["prefixes"]["loss_length"]
    broad = math["at_signals"]["loss_length"]
    tables = {}
    for l in lanes:
        early = groups[l]
        cues = broad[l]
        tables[l] = {
            "all_rule_union": (
                early["by_time"]["full"]["hit"],
                early["by_time"]["full"]["unresolved"],
            ),
            **{
                name: (
                    early[name]["any_including_full"],
                    early[name]["errors_without_hit"],
                )
                for name in ("fixed", "with_trims")
            },
            "direct": (cues["direct"]["hit"], cues["direct"]["unresolved"]),
            "wide": (cues["all"]["hit"], cues["all"]["unresolved"]),
            "combined": (
                cues["all"]["with_history"],
                cues["all"]["unresolved_with_history"],
            ),
        }
    return {
        "math": {
            l: {
                key: math["loss_length"][l][key]
                for key in ("n", "nonempty_box", "any_correct_box", "oracle_union")
            }
            | {key: v[0] for key, v in tables[l].items()}
            for l in lanes[:2]
        },
        "accidental": {key: v[0] for key, v in tables["shifted"].items()},
        "unresolved": {
            key: [tables[l][key][1] for l in lanes] for key in tables["genv1"]
        },
    }


def candidate_rows(data):
    totals = readout_counts(data["math"])
    rows = []
    for key, where in [
        ("all_rule_union", "完整思考，七种读法"),
        ("with_trims", "再取固定位置和去尾"),
        ("combined", "再合并全文提示处"),
    ]:
        rows.append(
            [
                where,
                totals["math"]["kd"][key],
                totals["math"]["genv1"][key],
                totals["accidental"][key],
                totals["unresolved"][key][0],
            ]
        )
    return figure(
        "104 道截断失分中可读出正确候选的题数",
        table(["读取范围", "原版", "GenV1", "错配", "未决"], rows, "numbers"),
        "列间为同题对照，逐行扩大搜索范围。错配使用其他题的 GenV1 候选。未决为 GenV1 尚未命中且有公式判分异常的题数，单列不算命中。",
    )


def resampling(data):
    budget = data["budget"]
    groups = budget["groups"]
    rows = []
    for k, title in [
        ("contest", "Apex 和 ArXivMath"),
        ("hle_math", "HLE 数学"),
        ("hle_other", "HLE 其他学科"),
        ("mmmu_pro", "MMMU-Pro"),
        ("ifbench", "IFBench"),
        ("binary", "合计"),
    ]:
        g = groups[k]["kd_pass"]
        counts = g["outcomes"]
        rows.append(
            [
                title,
                g["n"],
                counts.get("truncated", 0),
                counts.get("other", 0) + counts.get("empty", 0),
                g["fits"],
                g["correct_above"],
            ]
        )
    check(all(sum(row[2:]) == row[1] for row in rows))
    check(
        [sum(t) for t in zip(*(r[1:] for r in rows[:-1]), strict=True)] == rows[-1][1:]
    )
    g = groups["binary"]["all"]
    kd = groups["binary"]["kd_pass"]
    summary = figure(
        "原本输给原版的单轮截断题，改用 256K 重新作答",
        table(
            [
                "原始分歧",
                "题数",
                "再次截断",
                "停下未得分",
                "原额度内答对",
                "超原额度答对",
            ],
            rows,
            "stack stats",
            ["项目", "题数", "再截断", "停下未得分", "≤128K 对", ">128K 对"],
        ),
        f"全部重采 543 题，二值项目 {g['n']} 题中答对 {g['outcomes']['correct']} 题。这里只列原版答对的 {kd['n']} 题，另有 4 题来自倒扣分项目。新答卷实际长度仅用于分组，不能分离增加额度与换一次采样的作用。",
    )
    cells = budget["replay"]["prior"]["genv1"]
    rows = []
    for k, text in [
        ("full", "完整思考直接命中"),
        ("other", "仅扩大搜索后命中"),
        ("pending", "未命中，有未决候选"),
        ("none", "未命中，无未决候选"),
    ]:
        c = cells[k]
        counts = c["outcomes"]
        rows.append(
            [
                text,
                c["n"],
                counts.get("truncated", 0),
                counts.get("other", 0) + counts.get("empty", 0),
                counts.get("correct", 0),
            ]
        )
    check(
        [sum(t) for t in zip(*(r[1:] for r in rows), strict=True)] == [104, 81, 12, 11]
    )
    marks = []
    for tag, n, _, _, correct in rows:
        line = strip([correct, n - correct], ["pre", "track"])
        marks.append(
            f'<div class="recovery"><span>{tag}</span>{line}<b>{correct}/{n}</b><span>{frac(correct, n)}</span></div>'
        )
    prior = figure(
        "用原轨迹中读出的候选分组，比较重采后的答对率",
        "\n".join(marks),
        "两项数学的 104 道原始分歧。横轴均为 0–100%。每题按最先命中的检查归到一组。完整思考取每种读法最后一个可用候选，出现位置可以早于末段。",
        "chart",
    )
    return {"budget": summary, "prior": prior}


def software(data):
    phases = data["phases"]
    pair = phases["pairs"]["paired"]
    bars = []
    for i, label in [(0, "写入前"), (2, "写入后")]:
        for l in ("kd", "genv1"):
            x = pair[l]["median_thought"][i]
            bars.append(bar(label, l, x, 100_000, sep=i == 2 and l == "kd"))
    editing = figure(
        "同题每个阶段的思考量中位数",
        "\n".join(bars),
        "106 对 DeepSWE，按 1214 逐轮重分词。各条横轴均为 0–100,000 个思考 token。首次写入当轮另计，原版为 884，GenV1 为 1,827。",
        "chart",
    )
    patch = phases["patch"]["tested"]
    trio = phases["triple"]
    rows = []
    for l in ("kd", "genv1"):
        o = patch[l]
        rows.append(
            [
                MODELS[l],
                o["test_plus"]["median"],
                o["old_test_plus"]["any"],
                o["src_plus"]["median"],
                patch["n"] - o["f2p_miss"] - o["p2p_miss"] + o["both_miss"],
            ]
        )
    tests = figure(
        "两边都提交并得到独立测试判决的 85 题",
        table(
            [
                "模型",
                "测试增加行数",
                "给已有测试加行的题数",
                "其他增加行数",
                "通过题数",
            ],
            rows,
            "stack stats",
            ["模型", "测试加行", "改已有测试", "其他加行", "通过"],
        ),
        "行数取逐题中位数，按最终补丁路径分类。三路都能判定的 82 题，"
        + "，".join(
            f"{MODELS[l]} 增加测试 {trio[l]['test_median']:g} 行、通过 {trio[l]['correct']} 题"
            for l in ("kd", "genbio", "genv1")
        )
        + "。",
    )
    reminder = phases["reminders"]["genv1"]["groups"]["stop"]
    rows = []
    for group, label in [("absent", "提示缺失"), ("present", "仍有提示")]:
        a = reminder[group]
        rows.append(
            [
                label,
                a["n"],
                a["post_commit"],
                a["terminal"].get("empty_patch", 0),
                a["terminal"].get("correct", 0),
            ]
        )
    memory = figure(
        "最后一次压缩后保留的提交提示与最终交付",
        table(["提交提示", "题数", "随后提交", "空补丁", "通过"], rows),
        "随后提交指检出提交命令，不保证通过，后三列不互斥。再查工具参数和返回，仍完全无提示的 3 例全部漏交。缺提示的样本少，不能据此估算强制保留提醒能挽回几题。",
    )
    rows = []
    for l in ("kd", "genbio", "genv1"):
        t = phases["channels"][l]["tool_tasks"]
        c = t["counts"]
        rows.append(
            [
                MODELS[l],
                t["turns"],
                c.get("thought_unmatched", 0) - c.get("terminal_thought_unmatched", 0),
                c.get("terminal_thought_unmatched", 0),
            ]
        )
    check(not any(r[2] for r in rows))
    components = "，".join(f"{lane} 为 {n}/{turns:,}" for lane, turns, _, n in rows)
    channels = figure(
        "残缺标记只出现在末轮",
        f"<p>逐轮检查三路共 87,792 个助手轮。四项工具任务里，按思考末尾出现此类残缺的轮次统计，{components}。</p>",
        "分母为工具任务的全部助手轮。GenV1 的 7 例中，6 例在 DeepSWE，1 例在 BrowseComp。闭卷正文偶见的标记另计。",
        "chart",
    )
    return {"editing": editing, "tests": tests, "memory": memory, "channels": channels}


def cross_task(data):
    rows = []
    for k, title in [("hle_diamond", "HLE"), ("mmmu_pro", "MMMU")]:
        a = data[k]["same_proposals"]
        for l in ("kd", "genv1"):
            c = a[l]
            check(
                c["first"] - c["changed_to_wrong"] + c["changed_to_correct"]
                == c["final"]
            )
            rows.append(
                [
                    title + " " + MODELS[l],
                    a["both_marked"],
                    c["first"],
                    c["changed_to_wrong"],
                    c["changed_to_correct"],
                    c["final"],
                ]
            )
    choices = figure(
        "首次明确选择和最终判分",
        table(
            ["题组与模型", "题数", "首选对", "对转错", "错转对", "最终对"],
            rows,
            "numbers",
        ),
        "每组两行是相同子集。在 HLE 双方正常作答的 170 道选择题、MMMU-Pro 的 292 题中，分别有 89、249 题双方都能提取首选。",
    )
    rows = []
    for k, label in [
        ("deepswe", "DeepSWE"),
        ("office", "OfficeQA"),
        ("browsecomp", "BrowseComp"),
        ("automation", "Automation"),
    ]:
        c = data["contrasts"]["tool_turns"][k]["by_lane"]
        rows.append(
            [
                label,
                *[c[l]["calls"] for l in ("kd", "genv1")],
                *[round(c[l]["mean_tool_output"]) for l in ("kd", "genv1")],
            ]
        )
    calls = figure(
        "同是工具任务，新增开销出现在不同环节",
        table(
            ["基准", "原版调用", "GenV1 调用", "原版单轮输出", "GenV1 单轮输出"],
            rows,
            "stack stats",
            ["基准", "原版调用", "GenV1 调用", "原版单轮", "GenV1 单轮"],
        ),
        "调用为全项累计次数。单轮输出为每个调用工具的助手轮平均生成 token 数，包含思考和调用，并行多次仍算一轮。",
    )
    c = data["ifbench"]["gap_replay"]["4c627ae2"]["checks"]
    rows = []
    for k, label in [
        ("normalized", "原有词界"),
        ("through_1", "修正第一处"),
        ("through_2", "两处都修正"),
        ("elsewhere", "同量改在别处"),
    ]:
        x = c[k]
        check(x["strict"] == x["loose"])
        rows.append(
            [
                label,
                x["n"],
                f"{x['miss']}/{x['slots']}",
                "通过" if x["strict"] else "未过",
            ]
        )
    gaps = figure(
        "同一份回答，只改变词的边界",
        table(["处理", "词数", "错位数 / 槽位", "判分"], rows),
        "在归一化文本上离线重放。定位到的两处分别多出 1、2 个空白分界。严格与宽松判决一致，原成绩保留。",
    )
    return {"proposals": choices, "tools": calls, "gaps": gaps}


def supervision(data, delivery):
    p = data["phases"]
    deep = data["contrasts"]["placement"]["combined_math_kd_correct"]
    rows = []
    for key in ("65536", "98304"):
        raw = delivery["final_positions"][key]
        rows.append(
            [
                f"超过 {int(key):,}",
                raw["late_rows"],
                raw["deep_rows"],
                raw["deep_domains"].get("deepmath", 0),
                *[deep[l]["exceed"][key]["rows"] for l in ("kd", "genv1")],
            ]
        )
    depth = figure(
        "进入末答的位置与末轮思考长度",
        table(
            ["阈值", "末答位置", "连续思考", "其中 DeepMath", "原版", "GenV1"],
            rows,
            "stack stats",
            ["阈值", "末答位置", "连续思考", "DeepMath", "原版", "GenV1"],
        ),
        "前三列数字来自 7,146 条交付原轨。最后两列为跨三项中原版答对的 248 题，统计连续思考超过同一阈值的题数。一个是训练示范分布，一个是评测时实际到达的状态。",
    )
    rows = []
    for key, title in (("deepmath", "DeepMath"), ("science_open", "无工具科学")):
        r = p["selection"][key]["65536"]
        s = r["stages"]
        check(
            sum(s.get(k, 0) for k in ("zero", "retained", "screen_exclusion")) == r["n"]
        )
        rows.append(
            [title, r["n"], s["zero"], s.get("screen_exclusion", 0), s["retained"]]
        )
    selection = figure(
        "筛选前，连续思考超过 65,536 个 token 的轨迹",
        table(["来源", "原有", "零分", "质检剔除", "交付"], rows),
        "在同一条 1214 参考路径下重分词。原有 21 条中，15 条原判零分，2 条被整轨质检排除，剩余 4 条。交付中的第 5 条来自指令遵循数据。",
    )
    body = '<div class="by-stage">'
    same = p["pairs"]["paired"]
    for label, values in [
        ("教师全部", p["write"]["target"]["mass"]),
        ("教师工具", p["write"]["tool"]["mass"]),
        ("教师思考", p["write"]["thought"]["mass"]),
        ("原版思考", same["kd"]["thought"]),
        ("GenV1 思考", same["genv1"]["thought"]),
    ]:
        body += f'<div class="stage"><b>{label}</b>' + strip(
            values, ["pre", "while", "post"]
        )
        body += (
            "<span>"
            + "".join(f"<span>{x / sum(values):.2%}</span>" for x in values)
            + "</span></div>\n"
        )
    body += (
        '</div><div class="key small">'
        + "".join(
            f'<span class="swatch">{tag}</span>'
            for tag in ("首次写入前", "发起写入当轮", "看到反馈后")
        )
        + "</div>"
    )
    stage = figure(
        "教师的监督集中在修改前，学生的一半思考发生在修改后",
        body,
        "前三行是教师 344 条示范的目标 token，已计入 400K 截断。工具含前导正文，全部目标另含末答和标记。后两行是 DeepSWE 106 对实际生成的思考。每行各自合计 100%，顺序与图例一致。",
        "chart",
    )
    cut = p["truncation"]
    lost = cut["lost"]
    counts = delivery["total"]
    check(
        cut["initial"] == counts["loss"]
        and cut["retained"] == counts["cuts"]["400000"]["if_prefix_retained"]
    )
    check(tuple(PARTS) == ("reasoning", "call_body", "final_text", "control_labels"))
    rows = []
    for raw, key, title in zip(
        PARTS,
        ("thought", "tool", "answer", "boundary"),
        ("思考", "工具与前导", "末答正文", "切换与终止标记"),
        strict=True,
    ):
        n = counts[raw] - lost[key]
        rows.append([title, n, f"{n / cut['retained']:.2%}"])
    check(sum(r[1] for r in rows) == cut["retained"])
    weights = figure(
        "按 400K 截断后保留的目标 token",
        table(["监督内容", "目标数", "等权占比"], rows),
        "若每个助手目标等权，保留 53,548,792 个目标。工具与前导含非末轮的正文及序列化调用，标记为思考结束与回合终止。",
    )
    cap = figure(
        f"400K 截断只损失 {lost['target'] / cut['initial']:.5%} 的参考监督量",
        f"<p>共损失 {lost['thought']} 个思考 token、{lost['tool']} 个工具与前导正文 token、{lost['answer']} 个末答 token，以及两个思考结束标记和两个回合终止标记。</p>",
        f"共 {counts['rows']:,} 条，1 条超长，丢失 {lost['target']:,}/{cut['initial']:,} 个助手目标。采用完整 1214 模板和实际图像展开。",
        "chart",
    )
    return {
        "depth": depth,
        "selection": selection,
        "stage": stage,
        "weights": weights,
        "cap": cap,
    }


def interventions(findings):
    arms = findings["variants"]
    labels = {
        "genv1": "默认 max",
        "200k": "200K",
        "380k": "380K",
        "high": "high",
        "medium": "medium",
    }
    bars = [
        '<div class="pairhead"><span>GenV1</span><span>在 ≥200K 生成</span><span>独立测试通过</span></div>'
    ]
    rows = []
    for key, label in labels.items():
        a = arms[key]
        d = a["default"]
        check(
            a["pass"] - arms["genv1"]["pass"]
            == d["quality"] + d["delivery"]
            == d["won"] - d["lost"]
        )
        long = a["ge200"]
        passed = a["pass"]
        if key == "genv1":
            split = "—"
            flips = "—"
        else:
            split = f"{signed(d['quality'])} / {signed(d['delivery'])}"
            flips = f"{d['won']} / {d['lost']}"
        left = strip([long, 100 - long], ["gen-bar", "track"])
        right = strip([passed, 113 - passed], ["pre", "track"])
        bars.append(
            f'<div class="pairrow"><b>{label}</b><div>{left}<span>{long:.2f}%</span></div>'
            f"<div>{right}<span>{passed}/113</span></div></div>"
        )
        rows.append(
            [
                label,
                f"{a['output'] / 113000:.1f}K",
                a["handoff"]["n"],
                a["read"]["same"],
                a["empty"],
                flips,
                split,
            ]
        )
    exposure = figure(
        "长上下文占比变化很大，得分仍集中在 46 至 54 题",
        "\n".join(bars),
        "两侧横轴均为 0–100%。左侧分母是各组全部主生成 token，右侧分母是相同的 113 题。"
        "200K、380K 调压缩时机，high、medium 调思考档位。摘要与判分用量另计。",
        "chart",
    )
    changes = figure(
        "同题得失拆开后，提前压缩主要输在交付",
        table(
            [
                "配置",
                "每题生成",
                "压缩次数",
                "完全重读",
                "空补丁",
                "胜 / 负",
                "实现 / 交付",
            ],
            rows,
            "stack stats",
        ),
        "均与默认 GenV1 配对。最后一列先列双方均交出非空补丁的净增通过数，再列仅一方交付的净增通过数。"
        "完全重读要求同一作答内跨轮参数与返回均与上次一致。",
    )
    names = {
        "59a1fe75": "纯思考，残缺 DSML",
        "90f5931e": "可见总结，未提交",
        "ce74c5fa": "可见总结，未提交",
    }
    cases = []
    for tag, end in names.items():
        c = findings["cases"][tag]
        check(c["dsml"] == (c["last_visible"] == 0))
        cases.append([tag, c["at"], c["output"], c["remaining"], end])
    blank = figure(
        "默认组有三次摘要消耗了输出额度，写入的正文却为空",
        table(
            ["样本", "压缩前轮次", "摘要输出", "此后轮数", "最后一轮"], cases, "stack"
        ),
        "三题均有一次 HTTP 200，压缩内容进入下一请求。摘要输出为服务记账 token。"
        "三题原版 1214 都通过，GenV1 都交了空补丁。",
    )
    t = findings["teacher"]
    kept = t["screen"]["retained"]
    all_rows = [sum(col) for col in zip(*t["screen"].values(), strict=True)]
    check(all_rows == [459, 23, 21, 623, 778])
    history = figure(
        "教师在压缩后继续工作的示范很少",
        table(
            ["SWE 候选", "轨迹", "压缩过", "仍续写", "后续助手轮", "后续调用"],
            [["筛选前", *all_rows], ["实际交付", *kept]],
            "stack stats",
        ),
        "每条最多压缩一次。交付组共有 11,997 个助手轮和 20,690 次调用。"
        "未交付的 14 条压缩轨迹中，7 条得零、4 条未决、2 条基础排除、1 条质量筛除。",
    )
    return {
        "exposure": exposure,
        "changes": changes,
        "blank": blank,
        "history": history,
    }


def plans():
    rows = [
        [
            "A　配方基线",
            "复现真实配方，另核对每个目标等权时的参考占比。",
            "若基线不复现退化，先核对模型、样本顺序及服务。",
        ],
        [
            "B　末答正文",
            "域内思考与末答的单 token 权重调为 1∶4，固定工具与标记总权重。",
            "正常交卷的正确数要上升。只让正文更长则不采用。",
        ],
        [
            "E　转入正文",
            "仅将最后一轮思考结束标记加权至 4 倍，从同域思考中扣回。",
            "若更早切换却在正文继续发散，单独加权不足。",
        ],
        [
            "C 和 D　来源",
            "工具仍膨胀时单测两类长轨迹配比，再与 B 交叉。",
            "区分来源效应与末答效应。须同步守住独立测试和工具任务收益。",
        ],
    ]
    return figure(
        "分阶段对照与否决条件",
        table(["对照", "只改变的因素", "判断依据"], rows, "stack prose"),
        "权重实验内先做 A、B、E。C 将 SWE 和 TMax 的总权重调到样本占比 17.69%，D 叠加 B。各组控制总权重。直接降低所有思考权重会提高工具的相对权重。",
    )


def scores(pairs):
    names = {
        "deepswe": "DeepSWE v1.1",
        "office": "OfficeQA Pro　1% 容差",
        "browsecomp": "BrowseComp-Plus 子集",
        "automation": "AutomationBench 严格",
        "apex": "Apex 2025",
        "arxivmath": "ArXivMath",
        "hle_diamond": "HLE-Diamond",
        "mmmu_pro": "MMMU-Pro 纯图子集",
        "ifbench": "IFBench 宽松",
        "aa_lcr": "AA-LCR v1.1",
        "aa": "AA-OmniScience 净分",
    }
    check(names.keys() == pairs["units"].keys())
    rows = []
    for k, title in names.items():
        v = pairs["units"][k]
        pair = v["kd"]
        f = signed if k == "aa" else int
        rows.append(
            [
                title,
                pair["n"],
                *[f(v["lanes"][l]["score"]) for l in ("kd", "genv1", "genbio")],
                f"{pair['loss']} / {pair['gain']}",
                signed(pair["diff"]),
                f"{pair['pp']:+.2f}".replace("-", "−"),
            ]
        )
    return figure(
        "GenV1 相对原版 1214 的同题差异",
        table(
            [
                "项目",
                "题数",
                "原版 1214",
                "GenV1",
                "GenBio",
                "独输 / 独赢",
                "净差",
                "百分点",
            ],
            rows,
            "stack stats",
            [
                "项目",
                "题数",
                "原版 1214",
                "GenV1",
                "GenBio",
                "负 / 胜",
                "净差",
                "百分点",
            ],
        ),
        "三路各 2,679 题都有判决。百分点按净差除以固定分母换算。OfficeQA 精确匹配为原版 80、GenV1 62。IFBench 严格为原版 221、GenV1 210。",
    )


def report_path(folder):
    return folder.parents[1] / "abra-tasks" / folder.name / "diagnosis.html"


def rendered(folder, *, source=None):
    def load(name):
        return json.loads((folder / (name + ".json")).read_text())

    data = load("mechanisms")
    pairs = load("pairs")
    delivery = load("delivery")
    audit = load("audit")
    findings = load("findings")
    check(pairs["config"]["certified"])
    html = (source or report_path(folder)).read_text()
    figures = {
        **opening(pairs, data["contrasts"]),
        **comparison(data),
        "readouts": candidate_rows(data),
        **resampling(data),
        **software(data),
        **interventions(findings),
        **cross_task(data),
        **supervision(data, delivery),
        "experiments": plans(),
        "scores": scores(pairs),
    }
    tags = PLACEHOLDER.findall(html)
    check(len(tags) == len(set(tags)) == len(figures) and set(tags) == figures.keys())
    cases = set(re.findall(r"<samp>([a-f0-9]{8})</samp>", html))
    teachers = set(data["phases"]["teacher_examples"])
    teachers.update(
        x["projection"][:8] for x in data["math"]["teacher_candidates"]["examples"]
    )
    check(cases <= set(audit["examples"]) | teachers | set(findings["cases"]))

    def render_one(m):
        name = m[1]
        return f"<!--fig:{name}-->\n{figures[name]}\n<!--/fig-->"

    return PLACEHOLDER.sub(render_one, html)


def evidence_files(folder):
    """Keep one row per benchmark or selected trace, with digests for local details."""
    pairs = json.loads((folder / "pairs.json").read_text())
    audit = json.loads((folder / "audit.json").read_text())
    check(pairs["config"]["certified"])
    scores_out = io.StringIO()
    writer = csv.writer(scores_out, lineterminator="\n")
    lanes = ("kd", "genv1", "genbio", "suwen")
    stats = ("loss", "gain", "diff", "pp", "p", "holm_p")
    writer.writerow(
        [
            "unit",
            "n",
            *lanes,
            "suwen_scored",
            *stats,
            "both_delivered",
            "delivered_genv1",
            "delivered_kd",
        ]
    )
    for unit, row in pairs["units"].items():
        kd = row["kd"]
        both = kd["both_delivered"]
        writer.writerow(
            [
                unit,
                row["n"],
                *(row["lanes"][k]["score"] for k in lanes),
                row["lanes"]["suwen"]["scored"],
                *(kd[k] for k in stats),
                both["n"],
                both["genv1"],
                both["other"],
            ]
        )
    cases = io.StringIO()
    writer = csv.writer(cases, lineterminator="\n")
    writer.writerow(
        [
            "group",
            "unit",
            "case_sha256",
            "sample",
            "lane",
            "run",
            "session",
            "task",
            "archive_sha256",
        ]
    )
    audit["followup"] = json.loads((folder / "derived/case_links.json").read_text())
    check(
        audit["followup"].keys()
        == json.loads((folder / "findings.json").read_text())["cases"].keys()
    )
    for group in (
        "columns",
        "examples",
        "budget_columns",
        "budget_examples",
        "followup",
    ):
        for _, record in sorted(audit[group].items()):
            by_lane = {"retry": record} if group == "budget_examples" else record
            for lane, item in sorted(by_lane.items()):
                writer.writerow(
                    [
                        group,
                        item["unit"],
                        item["case_sha256"],
                        item["sample"],
                        lane,
                        *(item["identity"][k] for k in ("run", "session", "task")),
                        item["archive_sha256"],
                    ]
                )
    files = {"scores.csv": scores_out.getvalue(), "cases.csv": cases.getvalue()}
    files["results.sha256"] = "".join(
        f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
        for name in ("pairs.json", "mechanisms.json", "audit.json", "findings.json")
    )
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--final",
        action="store_true",
        help="Refresh figures in the standalone document",
    )
    update = parser.parse_args().final
    outputs = {ROOT / name: text for name, text in evidence_files(ROOT).items()}
    outputs[report_path(ROOT)] = rendered(ROOT)
    for path, text in outputs.items():
        if update:
            path.write_text(text)
        else:
            check(path.read_text() == text)
