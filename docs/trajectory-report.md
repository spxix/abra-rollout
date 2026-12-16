# 训练轨迹收集报告写作 SOP

**先回答收集了多少、哪些能用于训练、监督量来自哪里。** 面向训练人员交付可独立打开的 `summary.html`。需要文字版时，同步更新 `report.md`，两者使用同一份统计。五批和十批分别保留在各自目录，文件名都用 `summary.html`，不用周次、项目编号或版本后缀区分。

版式可参考[五批汇总](../abra-tasks/task-15-general-rollout/summary.html)和[十批汇总](../abra-tasks/task-16-general-rollout/summary.html)。本手册中的证据链接供撰写和复核使用。训练文件的生成、回读和共享按[训练轨迹交付 SOP](trajectory-delivery.md)执行。

## 1. 确定统计范围

1. 写明截止日期、已验收批次和数据版本。按最后一批的[累计清单](../abra-experiments/task-16-general-rollout/t16-b05/checks/cumulative.json)确定顺序和每批生效版本。历史批次有修订时只计生效版本。进行中的批次单列，不并入已交付总量。
2. 区分单批、本次新增和含历史累计。累计快照已经包含此前各批，不能把多份快照相加。先按批次身份匹配，再转换成连续的读者批号。例如[阶段统计表](../abra-experiments/task-16-general-rollout/checks/retention.csv)中的第 1 至 5 批是后五批，在十批报告中对应第 6 至 10 批。
3. 核对跨批去重结果。采集题数包含未决、零分及被筛除的题，每题按首次有效结果计一次。重试请求、裁判调用和工具调用都不增加题数。报告复用已验收统计，不为写报告重新采集、判分、筛选或导出。

| 要写的内容 | 取数依据 |
| --- | --- |
| 采集题数、入选条数、整轨与监督量 | 累计清单的逐批记录和独立回读总量。已发布时再对照[正式训练集验收记录](../abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json) |
| 阶段通过率、损耗与缺测 | [留存统计](../abra-experiments/task-16-general-rollout/t16-b05/checks/retention.json)中的阶段绝对量、缺测题数和分母定义 |
| 领域、数据集、工具与图像 | 沿用交付说明中的分类映射和数据集原名。工具使用按实际调用统计，原图按不同图片数统计，工具返回图片按输入次数统计 |
| 耗时、用量与费用 | [逐批计量](../abra-experiments/task-16-general-rollout/t16-b05/checks/metrics.json)和可归属的账单。分别注明采集窗口、包含质检的全程、实付、均摊、估算和缺测 |

## 2. 统一计量口径

**先加总原始整数，再计算比例和均值，最后统一舍入。** 不平均各批百分比。M 表示百万，K 表示千。比较比例变化用百分点，比较产量变化注明基期。分母为零或没有有效计量时显示缺测。

| 指标 | 算法与分母 |
| --- | --- |
| 轨迹入选率 | 入选轨迹条数 ÷ 采集题数 |
| 生成模型输出留存率 | 入选轨迹对应的作答输出 tokens ÷ 筛前可计量的作答输出 tokens |
| 监督量留存率 | 入选监督 tokens ÷ 筛前可计量的监督 tokens，前后使用同一训练分词器和监督规则 |
| 整轨中参与训练损失的比例 | 入选监督 tokens ÷ 入选整轨 tokens。整轨还包括系统与用户输入、图像和工具返回 |
| 领域条数占比、监督量占比 | 分别以全部入选条数、全部入选监督 tokens 为分母 |
| 整轨均长、每条监督量、思考占比 | 前两项分别用组内整轨量、监督量除以组内入选条数。思考文本按训练分词器逐轮计量，再除以组内监督量 |
| 每千题产量、每百万监督 tokens 成本 | 入选监督量 ÷ 采集题数 × 1,000。同期可归属费用 ÷ 入选监督量 × 1,000,000 |

**按条数、生成模型输出、训练监督量分别核对损耗。** 每列都应满足“采集量 = 未决 + 零分 + 基础排除 + 整轨淘汰 + 入选”。某题只缺一个字段时只在该列排除，列明缺测题数，不补零。

单关通过率以进入该关的量为分母，顺序为采集 → 已判分 → 满分 → 基础候选 → 入选。例如，整轨筛选通过率为入选量除以基础候选量。完整性以采集量为分母独立统计，不能再扣一次。

例如，十批入选监督量为 52,213,797，除以筛前可计量监督量 97,752,099，留存率是 **53.41%**。同一分子除以入选整轨量 120,564,672，得到 **43.31%**，表示入选轨迹中参与训练损失的比例。

## 3. 组织报告

| 顺序 | 读者需要看到的内容 |
| --- | --- |
| 首屏 | 日期、批数、采集题数、入选条数及入选率、整轨量、监督量及留存率。用一句话概括最重要的变化 |
| 分批产量 | 按采集顺序逐批列出题数、入选条数、作答输出和监督量及各自留存率。新增、历史和累计分行显示 |
| 数据构成 | 同表比较领域的条数占比与监督量占比。用同尺度条形图展示整轨均长和每条监督量，长尾明显时补充中位数、P95 或最长一成的贡献 |
| 数据集与能力覆盖 | 列出各数据集的采集、入选和监督量。区分允许使用工具与实际调用，说明多轮检索的计数单位和子集关系 |
| 筛选与损耗 | 同时列出各阶段绝对量和比例。解释损耗集中在哪一关、长轨如何影响留存率。未决单列，不归入模型失分 |
| 耗时与费用 | 注明统计范围、币种和估算依据。含估算的合计与单位成本也标为估算。采集用时之和与全程历时分别列示 |

**用可复算的差异解释结果。** 例如“后五批比前五批多入选 30 条，但每条平均监督量从 7.52K 降至 7.09K，因此总监督量减少 1.32M。”缺少直接证据时只描述观察到的差异。训练选样的满分率不能直接解释为公开基准成绩。

## 4. 制作可独立分享的文件

- 标题直接说明数据内容。用日期、批号、领域和数据集名称定位结果。只呈现实测产量及有依据的费用估算，省去内部规模目标、完成进度、配额与缺口推算。
- 对外正文、图注、折叠区、链接、页面元数据和源码注释均不含内部任务编号、仓库名称或路径、提交标识、运行与会话标识、账号、凭据或受限样本。逐题抽查、原始凭证、调度与恢复记录留在内部执行记录中。
- 样式、图表和必要字体随 HTML 内嵌，保留字体与样式许可。移除依赖本机目录、仓库或网络的资源和页脚链接。文字版如需链接图表，只引用同目录交付的 `summary.html`。
- 首屏直接展示结论，明细可折叠。图表标清单位、分母和范围。手机上保留列名与数值对应关系，不让长数据集名称遮挡数字。

## 5. 发布前复核

在采用上述清单格式的末批 `checks/` 目录中运行以下只读检查。它核对版本、逐批合计和各阶段损耗，只输出汇总数字。核对失败时先查批次范围和筛选版本。

```bash
python3 - <<'PY'
import hashlib
import json
from pathlib import Path

raw = Path("cumulative.json").read_bytes()
manifest = json.loads(raw)
stats = json.loads(Path("retention.json").read_bytes())
assert stats["cumulative_sha256"] == hashlib.sha256(raw).hexdigest()
batches = manifest["batches"]
assert len(set(stats["batches"])) == len(batches)
assert set(stats["batches"]) == {b["campaign"] for b in batches}
total = manifest["cumulative"]["readback"]
for key in ("rows", "full_tokens", "supervision_tokens"):
    assert sum(b[key] for b in batches) == total[key]
assert stats["columns"] == ["rows", "gemini_output", "k3_supervision"]
amount = stats["cumulative"]["total"]["amount"]
parts = ("pending", "zero", "base_exclusion", "screen_exclusion", "retained")
for i, value in enumerate(amount["collected"]):
    if value is not None:
        assert sum(amount[k][i] for k in parts if amount[k][i] is not None) == value
assert amount["collected"][0] == sum(b["planned"] for b in batches)
assert amount["retained"][0] == total["rows"]
assert amount["retained"][2] == total["supervision_tokens"]
print(len(batches), amount["collected"][0], total["rows"],
      total["full_tokens"], total["supervision_tokens"])
PY
```

- [ ] 将输出的批数、采集题数、入选条数、整轨量和监督量逐一对照首屏、合计行、文字版及正式交付统计。领域与数据集分别加总，抽查一批和一个数据集的分母。
- [ ] 将 HTML 单独复制到空目录，断网打开，展开全部明细。检查桌面和手机布局、图例、字体、外部请求与源码中的内部信息。
- [ ] 多份报告按统计范围分目录保存。改名时同步修改引用，确认旧文件和失效链接已清除。报告放在训练集版本目录之外，保持已验收的文件集合不变。
- [ ] 回读最终副本，核对内容摘要与验收过的报告一致。仅提交本次文档、报告及对应入口，保留无关改动。
