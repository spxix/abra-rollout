# Task-35 通用训练数据版本整理与协作文档

整理当前已封版交付的各版本通用训练数据（V1、V1.1、V2、V3），将分散在 [Task-16](../task-16-general-rollout/report.md)、[Task-24](../task-24-gemini-audit/report.md)、[Task-26](../task-26-genv1-synthesis/feishu.md)、[Task-29](../task-29-general-rollout/report.md) 与 [Task-32](../task-32-general-data-v3-synthesis/feishu.md) 中的既有事实汇总为一份供团队共享和持续更新的协作文档。原生轨迹数据（[Task-33](../task-33-deepseek-1214-v3-native-rollout/report.md) 首阶段 R1–R4 已产出本地验收资产但未归档 OSS，当前正在追加 R5–R8 补采以产出终版 `2026-12-27-v2`）暂不在本次收录范围，待终版正式封版归档后按文档模板增量补录。

文档仅如实整合现有信息，不做额外分析或跨版本点评，聚焦每个版本的四项核心内容：数据来源、能力域与数据集比例、已确认暴露的数据 pattern 问题，以及新增数据修复了哪些 pattern。结构按固定列总表加独立分版本小节组织，便于后续迭代新版本时直接按行或按节增量补充。

交付可直接导入飞书文档的标准 Markdown 文件 [feishu.md](feishu.md)，以及配套的单图离线 HTML 页面 [report.html](report.html)（由内置 JSON 数据块绘制各版本能力域有效监督占比堆叠图，导入飞书后按文内标注截图插入，后续新增已封版版本在 JSON 中追加一条即可重绘）。
