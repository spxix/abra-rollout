# Task-39　Carbon V4 采集清单

**八个来源合计 4,627 题，预留 373 题额度。** 实际批次及进展见[采集计划](plan.md#执行进展)。

| 方向 | 数据集 | 题量 | 选题依据 | 开采条件 |
|---|---|---:|---|---|
| 深度检索 | [DR Tulu 2 Web][drweb] | 513 | 2026 年新题，25.8 万篇网页。多步搜索、排除同名干扰、交叉查证 | 513 题已冻结，含恢复的 26 题 |
| 跨文档计算 | [DR Tulu 2 Finance][drfin] | 64 | 2026 年新题，3,939 份 SEC 申报。跨期核对表格、脚注与单位并复算 | 64 题已冻结，含恢复的 32 题 |
| 数学 | [Nemotron-SFT-Math-v4][math4] | 800 | 2025 年题库收录的竞赛及论坛题，2026 年配强模型长解。优先多步探索与自验 | 12 个分片已核，冻结 800 题 |
| 数学 | [PolyMath][poly] | 800 | 2026 年整理的竞赛题。优先有竞赛原件、两组模型均未解出的难题 | 已冻结 800 题 |
| 科学 | [Cisco RL Reasoning][sci266] | 600 | 2026 年据论文构题。全学科选题，兼顾专业知识判断与多步推导 | 已冻结 600 题 |
| 科学 | [SPARK-234K](https://huggingface.co/datasets/OpenDataArena/Spark-234K/blob/9cbf7513c53bdb8d0074906d7db92edeb97aa706/README.md) | 600 | 2026 年论文衍生题。侧重根据证据辨别机制、推断结果，补充 Cisco 覆盖较少的学科 | 接入训练集和判分器 |
| 工具调用 | [EnvFactory-RL][envfactory] | 250 | 2026 年多轮交互任务。优先能在同一轮发起多项独立查询的场景 | 接入工具环境和判分器 |
| 深度检索 | [OpenResearcher][researcher] | 1,000 | 2025 年 MiroVerse 问答，2026 年配检索轨迹。优先多步发现线索、跨站核验 | 全量官方语料、Lucene BM25 和官方判分器 |

**科学 1,200 题对齐 [HLE-Diamond](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L70)。** 评测中知识与推理各占一半。两个来源均优先选闭卷可作答、需要专业判断、结论可核对的难题，不设学科配额。

**训练去重只看 Carbon 实采的完整题目和实际输入，评测隔离保持严格。** [Carbon 已采](../task-16-general-rollout/report.md#L108) Web 508/1,021 题、Finance 36/100 题。[本轮预约检查](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py)按模型和实际输入核对，已放行此前只由其他模型作答的 58 题。

[drweb]: https://huggingface.co/datasets/allenai/dr-tulu2-web/tree/3107632776b7d985ca7c575223912aab5617a290
[drfin]: https://huggingface.co/datasets/allenai/dr-tulu2-finance/tree/42ea10d51164c24986ea0958342e4a5f6d5e31ac
[math4]: https://huggingface.co/datasets/nvidia/Nemotron-SFT-Math-v4/tree/6ff59db36a066c3382c1febb8d0b4a87d14320c6
[poly]: https://huggingface.co/datasets/AIMO-Corpus/PolyMath/tree/22e85180acdc366c18df90701fac7f70c1307dfb
[sci266]: https://huggingface.co/datasets/fdtn-ai/sci-synthetic-data/tree/b4539b997dcbeb49cfcbcbdbf5148bedc1a05b04
[envfactory]: https://huggingface.co/datasets/LARK-Lab/EnvFactory-RL/tree/963ec0607c016b7fafbd81570987daaf8d571153
[researcher]: https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Dataset/tree/1edca18c5d7c9c105762da4f3c5c2b83855b3c6e
