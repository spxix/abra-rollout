# Task-13 第六轮实跑与轨迹验收

**同题训练集上，Gemini 4 Carbon 比 DeepSeek 多入选 26 条。** 160 道同题中，Gemini 入选 127 条，DeepSeek V4.1 Flash 1017 入选 101 条，相差 16.25 个百分点。两组均入选 98 题，仅 Gemini 入选 29 题，仅 DeepSeek 入选 3 题。每获得一条合格轨迹，Gemini 平均需要作答 1.26 题，DeepSeek 需要 1.58 题。

**建议保留 Gemini 为候选 Teacher，优先考虑 DeepMath、InfographicVQA 和 ChartQA。** 这三项在同题中分别多入选 5、4、4 条。SWE 和 TMax 各多 1 条，科学简答 Python 少 1 条。每项仅 10 对，Arena 只校验非空，分项差异用于确定优先级。Gemini 在同题训练集的累计运行时间较长，公开题又有 6 次上游超时和 1 次服务错误。正式采集前应核清服务时限和费用。

**两组共派发并归档 1,582 份首次作答，复核后 1,574 份有效、8 份未决、未派 0 题。** DeepSeek 一道 TMax 的测试在收集阶段中断，原零分转为未决。按现行规则，DeepSeek 入选 576 条，Gemini 入选 127 条。详见[剩余问题](traj-audit-round6.md)。作答保留名额峰值 128，按原件重建的同时作答峰值 125。12 月 13 日 00:12 复查时账号在途与待核销临时资源均为零。以下时间均为北京时间。

[需求和筛选规则](brief-round6.md) · [版本和实测记录](plan-round6.md#执行进展) · [数据集与协议](datasets-round6.md) · [验收总表](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/assessment-f601ff5ff74518b402cdea399f1a0ba4dae0523b1a6bb2492678ff97644571e0.json) · [逐题索引核对](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)

## 两组固定分母

按协议正式交付、正常终止且无截断、超步或超时的作答计入完成。有效判分含可确认的零分和负分。完成率、有效判分率和训练入选率均以对应冻结题数为分母。8 份未决在复核索引中留空。各项主指标不同，不合并计算总均分。

| 模型与范围 | 题数 | 完成 | 有效判分 | 满分 | 零分 | 负分 | 未决 | 训练入选 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek 公开 | 512 | 482（94.14%） | 512（100.00%） | 322 | 172 | 18 | 0 | — |
| DeepSeek 训练 | 800 | 788（98.50%） | 798（99.75%） | 577 | 221 | 0 | 2 | 576（72.00%） |
| DeepSeek 全部 | 1,312 | 1,270（96.80%） | 1,310（99.85%） | 899 | 393 | 18 | 2 | — |
| Gemini 公开 | 110 | 102（92.73%） | 104（94.55%） | 88 | 15 | 1 | 6 | — |
| Gemini 训练 | 160 | 159（99.38%） | 160（100.00%） | 127 | 33 | 0 | 0 | 127（79.38%） |
| Gemini 全部 | 270 | 261（96.67%） | 264（97.78%） | 215 | 48 | 1 | 6 | — |

[DeepSeek 题单](../../../abra-experiments/task-13-omni/data/round6-deepseek.json)按分层种子 20261217 优先取新题，含 196 道历史题。[Gemini 题单](../../../abra-experiments/task-13-omni/data/round6-gemini.json)按种子 20261218 在每项无放回抽 10 题，含 45 道历史题。两组 270 对材料摘要逐一一致，Session 独立。全轮复用 12 个训练池的 521,957 题，题单冻结后直接派发。DR Science 暂缓。Terminal-Bench 2.1 因外网依赖缺测，全部 89 题仍参与防污染。

本轮为链路扩测，11 项公开评测正式范围为 2,679 题。仅 DeepSeek 的 Apex 取全量。相对[公开协议](datasets-round6.md#公开评测速查)，HLE、AA、AA-LCR、BrowseComp-Plus 使用统一的 DeepSeek 裁判。AA 保留 −1、0、1，IFBench 取宽松列，MMMU-Pro 用纯视觉输入，无法提取记零。OfficeQA 只读 697 份本地公报，按 1% 容差。AutomationBench 限 50 轮，BrowseComp-Plus 限 100 轮且只用本地检索。DeepSWE 只收已提交补丁，在干净断网容器运行 1,800 秒限时测试。与外部公开榜比较须计入这些差异。

## 分项成绩与耗时

下表中均分仅使用有效判分，适用于同项比较。峰值为原件作答区间同时重叠的最大题数，秒数为累计作答时长除以该行题数，包含模型等待和工具执行，独立验证另计。前 11 行是公开评测，后 16 行是训练来源。各行未派均为零。

### DeepSeek 分项结果

[逐题记录](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl) · [入选索引](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-selected-11e8a3476448a2a4fb4a9685658f29dd42ab30e8f7a9a7d3f6e0e3dd0b56d320.jsonl) · [分项抽查](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-panel.json)

| 分项 | 题数 | 完成 | 有效判分 | 满分 | 均分 | 未决 | 训练入选 | 峰值 | 秒/题 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ArXivMath | 50 | 47（94.00%） | 50（100.00%） | 27 | 0.540 | 0 | — | 50 | 637.7 |
| MathArena Apex | 12 | 10（83.33%） | 12（100.00%） | 7 | 0.583 | 0 | — | 12 | 832.4 |
| HLE-Diamond | 50 | 48（96.00%） | 50（100.00%） | 16 | 0.320 | 0 | — | 48 | 475.6 |
| AA-OmniScience | 50 | 50（100.00%） | 50（100.00%） | 22 | 0.080 | 0 | — | 8 | 14.2 |
| IFBench | 50 | 50（100.00%） | 50（100.00%） | 38 | 0.760 | 0 | — | 18 | 57.8 |
| AA-LCR | 50 | 50（100.00%） | 50（100.00%） | 43 | 0.860 | 0 | — | 17 | 45.5 |
| MMMU-Pro | 50 | 50（100.00%） | 50（100.00%） | 43 | 0.860 | 0 | — | 33 | 117.5 |
| OfficeQA Pro | 50 | 50（100.00%） | 50（100.00%） | 34 | 0.680 | 0 | — | 49 | 622.6 |
| AutomationBench | 50 | 43（86.00%） | 50（100.00%） | 27 | 0.540 | 0 | — | 49 | 884.8 |
| DeepSWE | 50 | 50（100.00%） | 50（100.00%） | 33 | 0.660 | 0 | — | 50 | 1179.0 |
| BrowseComp-Plus | 50 | 34（68.00%） | 50（100.00%） | 32 | 0.640 | 0 | — | 31 | 309.0 |
| DeepCoder | 50 | 50（100.00%） | 50（100.00%） | 46 | 0.920 | 0 | 46（92.00%） | 16 | 50.5 |
| SWE-rebench | 50 | 50（100.00%） | 49（98.00%） | 43 | 0.878 | 1 | 43（86.00%） | 46 | 282.6 |
| TMax | 50 | 47（94.00%） | 49（98.00%） | 43 | 0.878 | 1 | 42（84.00%） | 38 | 923.9 |
| DeepMath | 50 | 50（100.00%） | 50（100.00%） | 15 | 0.300 | 0 | 15（30.00%） | 32 | 142.0 |
| 科学简答无工具 | 50 | 50（100.00%） | 50（100.00%） | 38 | 0.760 | 0 | 38（76.00%） | 39 | 134.7 |
| 科学简答 Python | 50 | 50（100.00%） | 50（100.00%） | 36 | 0.720 | 0 | 36（72.00%） | 25 | 85.4 |
| Workplace | 50 | 50（100.00%） | 50（100.00%） | 48 | 0.960 | 0 | 48（96.00%） | 16 | 21.1 |
| DR Web | 50 | 41（82.00%） | 50（100.00%） | 37 | 0.740 | 0 | 37（74.00%） | 48 | 687.8 |
| DR Finance | 50 | 50（100.00%） | 50（100.00%） | 48 | 0.960 | 0 | 48（96.00%） | 48 | 272.4 |
| Nemotron IF | 50 | 50（100.00%） | 50（100.00%） | 32 | 0.640 | 0 | 32（64.00%） | 14 | 41.3 |
| IFEvalG | 50 | 50（100.00%） | 50（100.00%） | 29 | 0.580 | 0 | 29（58.00%） | 18 | 35.1 |
| Arena | 50 | 50（100.00%） | 50（100.00%） | 50 | 1.000 | 0 | 50（100.00%） | 27 | 60.3 |
| DocVQA | 50 | 50（100.00%） | 50（100.00%） | 32 | 0.640 | 0 | 32（64.00%） | 7 | 1.7 |
| InfographicVQA | 50 | 50（100.00%） | 50（100.00%） | 33 | 0.660 | 0 | 33（66.00%） | 6 | 3.8 |
| ChartQA | 50 | 50（100.00%） | 50（100.00%） | 17 | 0.340 | 0 | 17（34.00%） | 8 | 3.5 |
| TextVQA | 50 | 50（100.00%） | 50（100.00%） | 30 | 0.600 | 0 | 30（60.00%） | 5 | 3.4 |

### Gemini 分项结果

[逐题记录](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl) · [入选索引](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-selected-8e48bf407d3435f63a285cd44d829da7f923e06e2e16cc22ec6c77af0abf9f35.jsonl) · [分项抽查](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-panel.json)

| 分项 | 题数 | 完成 | 有效判分 | 满分 | 均分 | 未决 | 训练入选 | 峰值 | 秒/题 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ArXivMath | 10 | 8（80.00%） | 8（80.00%） | 8 | 1.000 | 2 | — | 10 | 1138.8 |
| MathArena Apex | 10 | 9（90.00%） | 9（90.00%） | 9 | 1.000 | 1 | — | 10 | 1169.0 |
| HLE-Diamond | 10 | 8（80.00%） | 8（80.00%） | 8 | 1.000 | 2 | — | 10 | 1205.8 |
| AA-OmniScience | 10 | 9（90.00%） | 10（100.00%） | 6 | 0.500 | 0 | — | 10 | 448.1 |
| IFBench | 10 | 10（100.00%） | 10（100.00%） | 8 | 0.800 | 0 | — | 9 | 430.2 |
| AA-LCR | 10 | 10（100.00%） | 10（100.00%） | 9 | 0.900 | 0 | — | 10 | 483.9 |
| MMMU-Pro | 10 | 10（100.00%） | 10（100.00%） | 9 | 0.900 | 0 | — | 10 | 238.3 |
| OfficeQA Pro | 10 | 9（90.00%） | 9（90.00%） | 6 | 0.667 | 1 | — | 10 | 1050.9 |
| AutomationBench | 10 | 10（100.00%） | 10（100.00%） | 8 | 0.800 | 0 | — | 9 | 503.7 |
| DeepSWE | 10 | 9（90.00%） | 10（100.00%） | 7 | 0.700 | 0 | — | 10 | 3913.4 |
| BrowseComp-Plus | 10 | 10（100.00%） | 10（100.00%） | 10 | 1.000 | 0 | — | 10 | 326.8 |
| DeepCoder | 10 | 10（100.00%） | 10（100.00%） | 10 | 1.000 | 0 | 10（100.00%） | 10 | 475.8 |
| SWE-rebench | 10 | 10（100.00%） | 10（100.00%） | 9 | 0.900 | 0 | 9（90.00%） | 10 | 1525.4 |
| TMax | 10 | 9（90.00%） | 10（100.00%） | 9 | 0.900 | 0 | 9（90.00%） | 9 | 597.6 |
| DeepMath | 10 | 10（100.00%） | 10（100.00%） | 7 | 0.700 | 0 | 7（70.00%） | 8 | 289.0 |
| 科学简答无工具 | 10 | 10（100.00%） | 10（100.00%） | 6 | 0.600 | 0 | 6（60.00%） | 8 | 194.7 |
| 科学简答 Python | 10 | 10（100.00%） | 10（100.00%） | 4 | 0.400 | 0 | 4（40.00%） | 9 | 146.6 |
| Workplace | 10 | 10（100.00%） | 10（100.00%） | 10 | 1.000 | 0 | 10（100.00%） | 9 | 103.1 |
| DR Web | 10 | 10（100.00%） | 10（100.00%） | 9 | 0.900 | 0 | 9（90.00%） | 10 | 424.8 |
| DR Finance | 10 | 10（100.00%） | 10（100.00%） | 9 | 0.900 | 0 | 9（90.00%） | 10 | 477.8 |
| Nemotron IF | 10 | 10（100.00%） | 10（100.00%） | 9 | 0.900 | 0 | 9（90.00%） | 10 | 291.7 |
| IFEvalG | 10 | 10（100.00%） | 10（100.00%） | 6 | 0.600 | 0 | 6（60.00%） | 10 | 277.6 |
| Arena | 10 | 10（100.00%） | 10（100.00%） | 10 | 1.000 | 0 | 10（100.00%） | 9 | 118.0 |
| DocVQA | 10 | 10（100.00%） | 10（100.00%） | 8 | 0.800 | 0 | 8（80.00%） | 7 | 91.2 |
| InfographicVQA | 10 | 10（100.00%） | 10（100.00%） | 8 | 0.800 | 0 | 8（80.00%） | 7 | 140.6 |
| ChartQA | 10 | 10（100.00%） | 10（100.00%） | 5 | 0.500 | 0 | 5（50.00%） | 6 | 132.1 |
| TextVQA | 10 | 10（100.00%） | 10（100.00%） | 8 | 0.800 | 0 | 8（80.00%） | 10 | 45.3 |

## 同题比较

270 对中 263 对双方都有有效成绩。公开题 104 对有分，DeepSeek 较高 5 对、同分 72 对、Gemini 较高 27 对。训练题 159 对有分，相应为 3、127、29 对。入选数保留全部 160 对训练题，含一方未决的题。

| 分项 | 对数 | DeepSeek 高 | 同分 | Gemini 高 | 缺测 | DeepSeek 入选 | Gemini 入选 | 双方入选 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ArXivMath | 10 | 0 | 4 | 4 | 2 | — | — | — |
| MathArena Apex | 10 | 0 | 6 | 3 | 1 | — | — | — |
| HLE-Diamond | 10 | 0 | 4 | 4 | 2 | — | — | — |
| AA-OmniScience | 10 | 2 | 4 | 4 | 0 | — | — | — |
| IFBench | 10 | 0 | 9 | 1 | 0 | — | — | — |
| AA-LCR | 10 | 1 | 9 | 0 | 0 | — | — | — |
| MMMU-Pro | 10 | 0 | 9 | 1 | 0 | — | — | — |
| OfficeQA Pro | 10 | 0 | 9 | 0 | 1 | — | — | — |
| AutomationBench | 10 | 0 | 8 | 2 | 0 | — | — | — |
| DeepSWE | 10 | 2 | 5 | 3 | 0 | — | — | — |
| BrowseComp-Plus | 10 | 0 | 5 | 5 | 0 | — | — | — |
| DeepCoder | 10 | 0 | 8 | 2 | 0 | 8 | 10 | 8 |
| SWE-rebench | 10 | 0 | 8 | 1 | 1 | 8 | 9 | 8 |
| TMax | 10 | 1 | 7 | 2 | 0 | 8 | 9 | 7 |
| DeepMath | 10 | 0 | 5 | 5 | 0 | 2 | 7 | 2 |
| 科学简答无工具 | 10 | 1 | 7 | 2 | 0 | 5 | 6 | 4 |
| 科学简答 Python | 10 | 1 | 9 | 0 | 0 | 5 | 4 | 4 |
| Workplace | 10 | 0 | 10 | 0 | 0 | 10 | 10 | 10 |
| DR Web | 10 | 0 | 9 | 1 | 0 | 8 | 9 | 8 |
| DR Finance | 10 | 0 | 10 | 0 | 0 | 9 | 9 | 9 |
| Nemotron IF | 10 | 0 | 8 | 2 | 0 | 7 | 9 | 7 |
| IFEvalG | 10 | 0 | 9 | 1 | 0 | 5 | 6 | 5 |
| Arena | 10 | 0 | 10 | 0 | 0 | 10 | 10 | 10 |
| DocVQA | 10 | 0 | 8 | 2 | 0 | 6 | 8 | 6 |
| InfographicVQA | 10 | 0 | 6 | 4 | 0 | 4 | 8 | 4 |
| ChartQA | 10 | 0 | 6 | 4 | 0 | 1 | 5 | 1 |
| TextVQA | 10 | 0 | 7 | 3 | 0 | 5 | 8 | 5 |

同题训练部分的运行时间取平台 `runMs` 求和，各题可同时运行。Gemini 累计多用 2.67 小时，平均每条入选耗时约 442 秒，DeepSeek 约 461 秒。监督 tokens 为 K3 模板下实际参与监督的部分，与作答平台的输出计数口径不同。

| 模型 | 满分 | 入选率 | 整轨 tokens | 监督 tokens | 运行小时 | 调用 | 输入 tokens | 输出 tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek | 101 | 63.125% | 2,662,779 | 1,022,031 | 12.92 | 1,812 | 124,176,145 | 2,089,732 |
| Gemini | 127 | 79.375% | 3,153,959 | 1,165,052 | 15.59 | 997 | 60,869,444 | 1,505,475 |

## 训练轨迹验收

[唯一选样入口](../../../abra-experiments/task-13-omni/selection.py)同时供验收、导出和汇总使用。按[六项规则](brief-round6.md#rollout-前后固定筛选规则)依次统计首次未通过条件，单条只扣一次。得分条件包括有效非满分和未决。全量思考、工具和长度诊断存在重叠，不重复扣除。

| 模型 | 起始 | 不完整 | 未获满分 | 原件不全 | 超 400,000 | 思考不合格 | 工具不配对 | 入选 | 整轨 tokens | 监督 tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek | 800 | 12 | 211 | 0 | 1 | 0 | 0 | 576 | 13,245,761 | 5,235,448 |
| Gemini | 160 | 1 | 32 | 0 | 0 | 0 | 0 | 127 | 3,153,959 | 1,165,052 |

**允许部分正常回合无可见思考后，DeepSeek 新增 66 条，Gemini 名单不变。** [逐条对照原名单](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)，新增轨迹来自 SWE 29 条、TMax 25 条、Workplace 7 条、DR Web 4 条、DR Finance 1 条。这 66 条轨迹都至少有一个回合包含可见思考，已返回的思考内容与归档一致。160 道同题中 DeepSeek 新增 12 条，Gemini 的入选优势从 38 条缩小到 26 条。得分不变。

| 模型 | 正常回合无可见思考 | 报错回合无可见思考 | 截断回合无可见思考 |
|---|---:|---:|---:|
| DeepSeek | 289 / 19,640（1.47%） | 34 / 34 | 0 / 8 |
| Gemini | 0 / 2,199 | 8 / 9 | 无截断回合 |

DeepSeek 有 134/1,312 条轨迹在正常回合出现空思考，另有 32 条仅在附加错误回合缺失。Gemini 仅有 8/270 条在错误回合缺失。模型可能在部分回合跳过思考。DeepSeek 的具体机制尚未确认，现有证据不足以认定服务故障。专项排查已结束，保留常规统计。

DeepSeek 有 1 条满分 TMax 轨迹超过长度上限。13 条轨迹因工具调用未配对而无法计算整轨长度，其中 3 条训练轨迹均在此前条件排除。Gemini 的 TMax 过滤题未正式交付，首次淘汰原因是作答不完整。

科学简答 Python 按最终答案判分。DeepSeek 有 5/50 题实际调用 Python，共 16 次，Gemini 有 3/10 题调用，共 9 次。分别入选 36 条和 4 条，其中各 2 条调用过 Python。Arena 两组非空完成率均为 100%，该列只表示作答完成。四项部分分保留在逐题索引的 `raw` 字段，IFEvalG、DocVQA、InfographicVQA、TextVQA 分别有 DeepSeek 17、12、10、7 题和 Gemini 4、1、1、0 题从部分分记为零。

## 失败与未决

**DeepSeek 的 42 份不完整作答均判零。** 长度截断 8 份，分布为 ArXivMath 3、Apex 2、HLE 2、BrowseComp-Plus 1。到步限未提交 31 份，分布为 BrowseComp-Plus 15、AutomationBench 7、DR Web 9。整题超时 3 份均在 TMax。完整性先于原地测试分判定。末步正常提交照常计分。

**DeepSeek 两份未决均缺少有效测试结论。** TMax 样本 [`9281c24b8ef6`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L647) 的 pytest 收集到 0 项，因 `ChildProcessError` 中断。脚本退出码为 0，原始奖励为 0，无法判定是作答改动还是验证环境导致。复核按 `test_collection_error` 单列，分项均分由 43/50 改为 43/49。该题不在同题对照中。

SWE-rebench [50 题对账](../../../abra-experiments/task-13-omni/round6-deepseek-swe/checks/assessment.json)得到 43 满分、6 零分。样本 `31be483f86d6` 在断网原地测试时 Cargo 下载失败，复核官方日志和结果文件仍无测试执行记录，保留 `no_test_execution`。未运行额外镜像探针或追查 Git 历史。

Workplace 样本 `ce9322bb2391` 的一次调用在执行前被参数校验拒绝。[独立 Gym 重放](../../../abra-experiments/task-13-omni/workplace.py)核实 20 个已执行动作的返回值一致，与原地奖励均为 1。沿用原件，保留隔离记录。

**Gemini 的 110 道公开题中有 7 次服务中断，6 题未决。** [5 次导致未决的上游超时](../../../abra-experiments/task-13-omni/checks/round6/upstream-timeout-bec72549cd48436a8bd764b281eafd31d88ead34772772d149a10f69f879fc35.json)分布为 ArXivMath 2、Apex 1、HLE 2。HTTP 200 后约 1,800 秒收到流内超时，未取得交付。[OfficeQA 另 1 题](../../../abra-experiments/task-13-omni/checks/round6/service-ed2f6d8fd25d25772968a90283f7bb423beb0af2085983475766f610e48926fa.json)在 20 次调用后服务报错，仅有启动和失败事件。六者均无有效交付，未重发付费请求。第 6 次上游超时发生在 DeepSWE 样本 [`562b4059500f`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L100)。第 33 次请求等待约 1,800 秒后中断，已归档的空补丁按协议计零。该题同时计入服务中断和零分。

**Gemini 另有两题因内容过滤计零。** TMax 和 AA 均无正式交付。AA 样本 `4e1ac8733234` 有中途文字，回读事件确认无正式提交，按未尝试独立计零，未将片段送交裁判。

### 样本抽查

[DeepSeek 63 条](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-panel.json)与[Gemini 51 条](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-panel.json)各覆盖 27 项。以下补列关键判定，case、sample 显示各自 SHA-256 的前 12 位，样本序号均为 1。按逐题记录中的 Run、Session、Task 在 `eval-pre` 同一 owner 回源。

| 模型与判定 | case | sample | Session ID | Task ID |
|---|---|---|---|---|
| DeepSeek Workplace 满分入选 | `d3723fbd944e` | `ce9322bb2391` | `ses_01M9N4TSQ67FSASKN8WSJRMNZ6` | `run_01M9N4VKXVHC3J0A5P3FX2RC1H` |
| DeepSeek TMax 超时零分 | `3474c494b37d` | `04a08bdc8978` | `ses_01M9N5V2TRKKZHRVB5M9DYR5TQ` | `run_01M9N5W6NJAK77HCAH4P5ASZ0V` |
| DeepSeek TMax 收集错误未决 | `c5dbe80cc07a` | `9281c24b8ef6` | `ses_01M9N5W8GVZ3CS0QEKEWMYJ3SS` | `run_01M9N5WCPTCZRZH6PFYZW24HAD` |
| DeepSeek SWE 未决 | `9eabca327b35` | `31be483f86d6` | `ses_01M9N5PMR8A7J46FY7410ZV3NY` | `run_01M9N5QRB0P299367TMB56DJ8B` |
| DeepSeek AA 负分 | `4b3c20c43338` | `4e1ac8733234` | `ses_01M9N2PMZQ9KA36C966G8QJ7DE` | `run_01M9N2QMMKSX7Q41AXX0FMED7W` |
| Gemini AA 过滤零分 | `4b3c20c43338` | `4e1ac8733234` | `ses_01M9N7Z3ACJJVHAA2ZZF7J5KTZ` | `run_01M9N7Z9YQJBPA06N233ACCNK9` |
| Gemini DocVQA 满分入选 | `30cb0b4568b5` | `0f6347133582` | `ses_01M9N6XKX0D3X9ZCSB20PZE7MC` | `run_01M9N6XR405BVHMY7XJRDF1H2D` |
| Gemini IFEvalG 部分分记零 | `62f44645fa07` | `ed38bf0c4c94` | `ses_01M9N8KNFMHGMF75VNWFTCGQ5X` | `run_01M9N8KSYS39BPMTVEJSSP300V` |
| Gemini DeepSWE 超时空补丁 | `936842642d2a` | `562b4059500f` | `ses_01M9N80BCGHDWCQKKE2MAHKNMB` | `run_01M9N81F5KTM878GRZY9Y85S1S` |
| Gemini OfficeQA 未决 | `21b556141deb` | `399098e443d2` | `ses_01M9N7ZQNHCF7C2H0FJZWBN8F7` | `run_01M9N80X59J7939Y64301YHGNH` |

## 模型配置、用量与费用

DeepSeek 作答使用 `max`，Gemini 使用 HTTPS `/onerouter/v2` 和 `high`。两组单轮上下文 400,000、单次输出上限 131,072 tokens，工具任务 320,000 和 65,536，整题作答均为 10,800 秒。原件中每题请求上限的最大值按这两档分别核实，DeepSeek 812 和 500 题，Gemini 170 和 100 题。两组共用独立 DeepSeek 裁判，最低思考档、温度 0、单次 32,768 tokens，按阶段取首次有效判定，第三次传输失败耗尽预算。

**Gemini 的客户端没有叠加自动重试。** [付费前离线模拟](../../../abra-experiments/task-13-omni/checks/round6/carbon-offline-2221a6f7371b.json)验证可重试的 503 无重发。Provider 重试 0，Agent 自动重试关闭且次数为 0，客户端单请求 3,600 秒，Wrapper 服务端保持默认。[清单内三题](../../../abra-experiments/task-13-omni/round6-gemini-pilot/checks/accepted.json)逐题并发 1，覆盖文本、图片、多轮工具，均得 1 分。共 12 次请求、1 张图片、26 次工具调用。工具题 10 次请求中累计回传的 45 个历史助手回合，其思考和 `reasoning_details` 摘要与原响应一致。全部 270 份作答均核过实际传输配置。未增加付费探针。

| 账本 | 平台调用或裁判请求 | 输入 tokens | 输出 tokens | 用量覆盖 |
|---|---:|---:|---:|---|
| DeepSeek 作答 | 19,692 | 1,712,995,158 | 25,763,301 | 1,312/1,312 题 |
| Gemini 作答 | 2,217 | 195,397,739 | 5,138,363 | 265/270 题有回报，263 题普通请求用量齐全 |
| DeepSeek 组裁判 | 464 | 342,087 | 371,900 | 464/464 次 |
| Gemini 组裁判 | 97 | 90,797 | 135,194 | 97/97 次 |

Gemini 的 2,208 次普通请求中，2,201 次有输入和输出计数。6 次上游超时和 1 次 OfficeQA 服务错误均缺计数，其中 DeepSWE 和 OfficeQA 只缺末次请求。另有 9 次压缩，两者相加与平台调用数一致。缺失用量不能按免费处理。

DeepSeek 的 31 条步限和 3 条超时轨迹在本地追加终止消息时各重复记录一次末条响应。按实际请求核对后，19,648 次普通请求对应 19,648 条响应，保留全部助手回合。另有 40 条压缩记录，与平台调用数相差 4 次，OfficeQA 差 3 次、DR Web 差 1 次。按平台口径保留总数。两组裁判传输失败均为 0。平台未返回作答金额，无法据此核定实际费用、服务端内部重试次数或每条合格轨迹的单价。调用数不等同于独立计费笔数。

## 并发与耗时

12 月 12 日 20:01:34 至 13 日 00:09:04，控制器观察窗口共 4 小时 7 分 31 秒。DeepSeek 先启动，20:10 主批分配 127 个名额。20:31:35 首次保留满 128 个名额，含 Gemini 等待启动的名额。21:03 开始补位 SWE，21:07:52 已派完 DeepSeek。21:43 Gemini 主批 124 和 DeepSeek TMax 4 同时占满 128。21:58:49 全轮派完。[DeepSeek 主批事件](../../../abra-experiments/task-13-omni/round6-deepseek-main/events.jsonl) · [TMax 事件](../../../abra-experiments/task-13-omni/round6-deepseek-tmax/events.jsonl) · [Gemini 主批事件](../../../abra-experiments/task-13-omni/round6-gemini-main/events.jsonl)

| 范围 | 观察起止 | 保留峰值 | 排队峰值 | 可见峰值 | 作答峰值 | 保留槽时 | 作答槽时 | 观测不明槽时 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek | 20:01:34 至次日 00:09:04 | 127 | 127 | 120 | 117 | 138.20 | 101.29 | 7.97 |
| Gemini | 20:31:35 至次日 00:03:18 | 124 | 124 | 123 | 121 | 54.34 | 45.11 | 2.59 |
| 全轮 | 20:01:34 至次日 00:09:04 | 128 | 128 | 127 | 125 | 192.54 | 146.40 | 10.56 |

一个名额持续占用一小时记 1 槽时。平台排队与可见运行可重叠，可见量取已观测到的运行容器或待返模型请求。作答区间由 600 份环境初始化完成时间和 982 份首请求时间起算，到各自作答结束，缺测为 0。各模型峰值不同时出现。验证独立计时，DeepSeek 100 题累计 4.30 小时，Gemini 20 题累计 0.64 小时。

按 128 名额计算，共 528.03 槽时，保留占比 36.5%。335.49 空闲槽时中，尾批占 244.16（DeepSeek 8.02、Gemini 236.14），实验间未分配 74.47，平台清单核验 16.85。末次派发后空闲 249.25 槽时，已包含在上述分类中。调度快照中满足全部条件后仍可派发的余量峰值为 0，未发现超过 180 秒的快照缺口。启动和预分预算间隔均计入全轮窗口。

## 平台与资源核销

[按固定 UUID 回读](../../../abra-experiments/task-13-omni/checks/round6/readback-a30cec5eae7a2a8eada90a2bb245252e8504a06a29bed341951f8841bf0c8564.json)覆盖 661 个 Run，含 564 个作答、94 个验证、2 个 DeepSeek 构建对照和 1 个未启动尝试。660 个完成，1 个取消，关联 1,705 个 Session 和 1,704 个 Task。Gemini 首次启动遇到 `instance_not_ready`，确认无 Task、模型调用和会话产物后取消。[清理回读](../../../abra-experiments/task-13-omni/checks/round6/unstarted/round6-gemini-pilot/checks/no-task.json)通过后，使用修复版镜像和原题、原材料启动。没有重复作答。平台终态与样本判分分别核对。

12 月 13 日 00:12:49 完成账号回读，在途 0，容器清理核验通过。[00:09 云端快照](../../../abra-experiments/task-13-omni/checks/cloud-2026-12-12T16-09-10.812524+00-00.json)保留上海 FC 2 个既有受保护模板，活跃沙盒 0。[镜像逐项核对](../../../abra-experiments/task-13-omni/checks/round6/mirror-audit-2026-12-12T16-09-26.564523+00-00.json)保留两仓 300 个原有标签及 150 个有绑定引用的新增长期标签（SWE 50、TMax 100）。待核销临时资源、未绑定新增标签、本机和中继暂存目录均为 0。云端删除调用 0 次。

## 导出与复现

**第六轮公用导出保留 1,575 份原判，复核索引列出 1,574 份有效成绩。** [逐条核验](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)覆盖两份独立裁决，Workplace 满分样本已入选，AA 过滤样本为零分。TMax 收集错误的原分保存在 `recorded_score`，当前 `score` 留空。训练取数使用两组入选索引，原有 637 条全部保留，新增 66 条，共 703 条。对照规则调整前的复核索引，全部 1,582 题次的样本身份、得分和 K3 计数均未变化。

[更名回归](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/renamed.json)在 6 个新目录中按冻结清单和首批凭证重做验收与汇总，1,582 题逐条一致。[同题材料](../../../abra-experiments/task-13-omni/checks/round6/offline/materials.json)按源数据重建后合并 1,125 对重复文件，减少约 34 MiB。作答、判分及验证记录各自独立。[历史题单](../../../abra-experiments/task-13-omni/checks/round6/offline/history.json)合并两组已派记录，去重后新增 1,116 题。

**第五轮历史结果逐题一致。** [迁移前](../../../abra-experiments/task-13-omni/checks/round6/before.json)与[迁移后](../../../abra-experiments/task-13-omni/checks/round6/after.json)的检查覆盖固定 1,312 题、46 批。按原协议有效 1,303、未决 3、未派 6，历史入选 517 条，名单身份相同。SWE 48 份官方结果中 42 份满分、3 份零分、3 份未决。

**按现行规则重选第五轮轨迹，入选 586 条。** [逐题差集](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/round5/comparison.json)覆盖已归档的 794 条训练轨迹。第五轮历史入选 517 条。取消额外内容检查后，[此前重选](../../../abra-experiments/task-13-omni/checks/round6/comparison.json)新增 1 条 SWE，达到 518 条。本次允许部分正常回合无可见思考，再增加 68 条。其中 63 条在第五轮仅因思考缺失落选，另 5 条 SWE 当时还未通过内容检查。第五轮原判和历史名单保留。

**迁移与代码收尾。** 题库和题池索引按版本迁入 Git 忽略的 `.data`，私密配置保留在 `.private`，受限目录和文件分别按 0700 和 0600 隔离。[题池](../../../abra-experiments/task-13-omni/checks/round6/pools-retired.json)与[材料](../../../abra-experiments/task-13-omni/checks/round6/materials-retired.json)核对后清除旧副本。2,743 份材料可重建 2,620 份，含第五轮全部 1,315 份。清除 10,810 个冗余文件。123 份旧协议或停用来源材料无法按当前版本等价重建，保留原件。[源码映射](../../../abra-experiments/task-13-omni/sources.json)经 284 个对象和 128 份清单核对后，[移除](../../../abra-experiments/task-13-omni/checks/round6/sources-retired.json)历轮 113 个源码包、解压副本和旧 `runtime.json`。

[公用框架](../../../general-rollout/README.md)负责构建、预检、调度、复判和导出，实验目录保留选题、配置和验收。版本管理中的 Task-13 Python 文件从 76 个减至 24 个，根部保留 11 个。[跨配置验证](../../../abra-experiments/task-13-omni/checks/round6/independent.json)与[实验入口](../../../abra-experiments/task-13-omni/README.md)可复核跨任务、跨轮次复用边界。源码版本、测试覆盖和批次凭据见[实施记录](plan-round6.md#版本与进度)。
