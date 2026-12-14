# 通用训练集清单

共 **16 个分项，合计 588,766 题**。题数按[最终入池清单](../../abra-experiments/task-14-general-rollout/pool/active.json)统计。

[首批 rollout](report.md#领域与分项产量) 共派发 **1,000 题**。DeepCoder 占 **9%**，SWE-rebench、Terminal 各占 **13.5%**，数学与科学占 **26%**，办公与检索、指令遵循与对话各占 **16%**，多模态理解占 **6%**。表中比例仅指首批派发题数，最终训练占比见[筛后监督量](report.md#领域与分项产量)。

| 分类 | 数据集名称 | 入池题数 | 首批 rollout 占比 |
|---|---|---:|---:|
| 算法编程 | DeepCoder Preview | 23,894 | 9.0% |
| 仓库级开发 | SWE-rebench V2.1 RL | 18,187 | 13.5% |
| 终端操作 | TMax 13K v1.1 | 6,851 | 13.5% |
| 数学与科学 | DeepMath-103K（难度 ≥ 3） | 97,988 | 16.5% |
| 数学与科学 | Nemotron-RL-Science-v1（无工具） | 59,805 | 4.5% |
| 数学与科学 | Nemotron-RL-Science-v1（可用 Python） | 90,116 | 5.0% |
| 办公与检索 | Nemotron Workplace Assistant | 1,800 | 8.0% |
| 办公与检索 | DR Tulu 2 Web | 1,021 | 7.2% |
| 办公与检索 | DR Tulu 2 Finance | 100 | 0.8% |
| 指令遵循与对话 | Nemotron-RL-instruction_following（Nemotron IF） | 43,805 | 6.0% |
| 指令遵循与对话 | IF_multi_constraints_upto5（IFEvalG） | 79,454 | 6.0% |
| 指令遵循与对话 | Arena Human Preference 140K | 111,122 | 4.0% |
| 多模态理解 | DocVQA | 10,181 | 1.5% |
| 多模态理解 | InfographicVQA | 4,354 | 1.5% |
| 多模态理解 | ChartQA | 18,137 | 1.5% |
| 多模态理解 | TextVQA | 21,951 | 1.5% |
| **合计** | **16 个分项** | **588,766** | **100%** |
