# Task-39　Carbon V4 采集清单

**八个来源计划单采 4,627 题，5,000 题上限内预留 373 题。** 科学 1,200 题按[固定学科配额](#科学题分层抽样)重新抽样，其他六个来源共 3,427 题，配额不变。批次冻结、派发与验收进展见[采集计划](plan.md#执行进展)。

| 方向 | 数据集 | 题量 | 选题依据 | 采集安排 |
|---|---|---:|---|---|
| 深度检索 | [DR Tulu 2 Web][drweb] | 513 | 2026 年新题，25.8 万篇网页。多步搜索、排除同名干扰、交叉查证 | 513 题已派发，含恢复的 26 题 |
| 跨文档计算 | [DR Tulu 2 Finance][drfin] | 64 | 2026 年新题，3,939 份申报及配套材料。跨期核对表格、脚注与单位并复算 | 64 题已派发，含恢复的 32 题 |
| 数学 | [Nemotron-SFT-Math-v4][math4] | 800 | 2025 年题库收录的竞赛及论坛题，2026 年配强模型长解。优先多步探索与自验 | 12 个分片已核，冻结 800 题 |
| 数学 | [PolyMath][poly] | 800 | 2026 年整理的竞赛题。优先有竞赛原件、两组模型均未解出的难题 | 按来源题号重选，冻结 800 题 |
| 科学 | [Cisco RL Reasoning][sci266] | 600 | 2026 年论文衍生题。按学科和评分题型分层抽样 | 已按配额冻结，量表与可验证答案分别判分 |
| 科学 | [SPARK-234K][spark] | 600 | 2026 年论文衍生题。按学科抽样，覆盖 10 个学科 | 已按配额冻结，核对科研证据、推断和结论 |
| 工具调用 | [EnvFactory-RL][envfactory] | 250 | 官方 RL 单决策轮，保留历史上下文和多步工具调用 | 按来源题号重选 250 题，其中 163 题含历史对话 |
| 深度检索 | [OpenResearcher][researcher] | 1,000 | 2025 年 MiroVerse 问答，2026 年配检索轨迹。优先多步发现线索、跨站核验 | 全量官方语料、Lucene BM25 和官方判分器 |

## 科学题分层抽样

**Cisco 和 SPARK 各 600 题，合计 1,200 题。** 配额参考 [HLE-Diamond 的学科构成](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L154)、两库库存和另列的 1,600 道数学题。Cisco 主要提供物理、化学和数学，SPARK 补充生命科学、医学和工程。下表为实抽数，全部学科均按目标取满，补位数为零，Cisco 两个题型列已包含在该来源的配额内。

| 学科 | Cisco | 其中量表题 | 其中可验证题 | SPARK | 合计 |
|---|---:|---:|---:|---:|---:|
| 物理 | 180 | 125 | 55 | 20 | 200 |
| 化学 | 220 | 213 | 7 | 20 | 240 |
| 生命科学 | 1 | 1 | 0 | 150 | 151 |
| 医学与健康 | 0 | 0 | 0 | 170 | 170 |
| 数学与计算机 | 140 | 0 | 140 | 20 | 160 |
| 工程与制造 | 0 | 0 | 0 | 110 | 110 |
| 材料科学 | 16 | 16 | 0 | 20 | 36 |
| 地球与大气科学 | 0 | 0 | 0 | 35 | 35 |
| 天文与空间科学 | 0 | 0 | 0 | 35 | 35 |
| 跨学科 | 31 | 28 | 3 | 0 | 31 |
| 能源与动力 | 0 | 0 | 0 | 20 | 20 |
| 纳米科学 | 12 | 11 | 1 | 0 | 12 |
| **合计** | **600** | **394** | **206** | **600** | **1,200** |

- **抽样。** 先做安全检查、Carbon 实采去重、评测隔离和材料完整性检查。Cisco 在各学科内按原始 `rubric` 和 `verifiable` 占比分配，按最大余数法取整后分层随机抽取。SPARK 按官方学科直接随机抽取。两源均用种子 39，不放回。科学题不按关键词、题面或参考答案长度、推理连接词排序，不引入模型选题或其他难度筛选。
- **补位。** 某题型合格库存不足，先从同一来源、同一学科的其他题型补，再从另一来源的同一学科补。仍不足则缩量，记录缺口和原因。分学科、题型保留原始库存、合格库存、实抽数、种子、补位数和最终题集摘要。
- **采后分析。** [HLE-Diamond 的知识与推理分区](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L70)各 500 题，仅用于对照。评分形式不作为能力标签。采后按来源和学科分析知识与推理覆盖、Carbon 实际思考长度、正确率和最终训练留存率，单列思考在 30,000–80,000 tokens 的正确长解。

## 预约与去重

**[全局额度复核](../../abra-experiments/task-39-general-data-v4-rollout/balance/capacity-3627.json)通过。** [科学两批](../../abra-experiments/task-39-general-data-v4-rollout/science-release.json)、[EnvFactory](../../abra-experiments/task-39-general-data-v4-rollout/envfactory-release.json)和 [PolyMath](../../abra-experiments/task-39-general-data-v4-rollout/poly-release.json) 的旧池均未派发。共享预约、题池索引和调度登记已分别等额替换 1,200、250、800 题，旧池中仅预约的题仍可入选。当前登记 3,627 题，另有 OpenResearcher 1,000 题待检索环境就绪。全部 4,627 个输入互异。

**[六个新增来源的题号核查](../../abra-experiments/task-39-general-data-v4-rollout/identifier-audit.json)。** EnvFactory 和 PolyMath 分别采用 `envfactory_rl:<题号>` 和 `polymath:<题号>`。原先建池时裸数字误排 90 和 154 个候选，重选后分别更换 62 和 130 个输入。OpenResearcher 与 SPARK 已区分来源，Nemotron 和 Cisco 使用非纯数字标识。来源名只限定题号匹配范围，完整题面、原题、变体和材料继续跨来源检查。

**训练去重只看 Carbon 实采的完整题目和实际输入，评测隔离保持严格。** [Carbon 已采](../task-16-general-rollout/report.md#L108) Web 508/1,021 题、Finance 36/100 题。[本轮预约检查](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py)按模型和实际输入核对，已放行此前只由其他模型作答的 58 题。

[drweb]: https://huggingface.co/datasets/allenai/dr-tulu2-web/tree/3107632776b7d985ca7c575223912aab5617a290
[drfin]: https://huggingface.co/datasets/allenai/dr-tulu2-finance/tree/42ea10d51164c24986ea0958342e4a5f6d5e31ac
[math4]: https://huggingface.co/datasets/nvidia/Nemotron-SFT-Math-v4/tree/6ff59db36a066c3382c1febb8d0b4a87d14320c6
[poly]: https://huggingface.co/datasets/AIMO-Corpus/PolyMath/tree/22e85180acdc366c18df90701fac7f70c1307dfb
[sci266]: https://huggingface.co/datasets/fdtn-ai/sci-synthetic-data/tree/b4539b997dcbeb49cfcbcbdbf5148bedc1a05b04
[spark]: https://huggingface.co/datasets/OpenDataArena/Spark-234K/blob/9cbf7513c53bdb8d0074906d7db92edeb97aa706/README.md
[envfactory]: https://huggingface.co/datasets/LARK-Lab/EnvFactory-RL/tree/963ec0607c016b7fafbd81570987daaf8d571153
[researcher]: https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Dataset/tree/1edca18c5d7c9c105762da4f3c5c2b83855b3c6e
