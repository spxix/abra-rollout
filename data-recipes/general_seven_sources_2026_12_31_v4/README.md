# Carbon V4 七源训练合版

训练时只读取[合版 OCC JSONL](/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_seven_sources_2026_12_31_v4/general_seven_sources_2026_12_31_v4.jsonl)，按 LF 分行。每行对应一条完整原轨，只监督未屏蔽的助手轮。合版已包含七份基础资产的全部入选轨迹，同时加载基础资产会重复训练。

本版含 **2,130 条独立原轨**，整轨共 42,778,406 tokens，有效监督 22,397,050 tokens。使用 DeepSeek V4.1 Flash 1214 分词器计量。[配方](recipe.yaml)从 2026-12-30-v4 基础资产全取 DR Tulu 2 Web、DR Tulu 2 Finance、Nemotron、PolyMath、Cisco、SPARK 和 EnvFactory，以种子 39 混排，无过采样。本版不含 OpenResearcher 和历史版本数据。

## 验收与复现

七份基础资产和合版均通过离线全量回读。[逐来源统计](statistics.json)与[随数据提供的说明](/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_seven_sources_2026_12_31_v4/README.md)中内嵌的统计逐字节一致，配方也已比对。合版 JSONL 的 SHA-256 为 `9b908e116b68cd1bb1a9f4d07796e904d2d8fe4ba5d99b55660c5a2ad3463796`。

[训练数据概览](../../abra-tasks/task-39-general-data-v4-rollout/summary.html) · [筛选与判分报告](../../abra-tasks/task-39-general-data-v4-rollout/report.md) · [验收摘要](../../abra-experiments/task-39-general-data-v4-rollout/checks/occ/verified.json)
