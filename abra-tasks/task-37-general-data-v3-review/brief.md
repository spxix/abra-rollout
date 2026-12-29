# Task-37　通用蒸馏 V3 实测复盘与数据 Pattern 深度诊断

在 [Task-32](../task-32-general-data-v3-synthesis/feishu.md) 对 V1 退化机理做复盘并评估 V3（[Task-29](../task-29-general-rollout/report.md)，80.0M / 37 源）改进预期时，使用 V3 数据训练的模型尚未完成评测。此后相继完成了两版 V3 训练模型的完整 11 项 2,679 题同题评测——[Task-31 9source1224](../task-31-deepseek-1214-9source1224/summary.html)（单轮 128K）与 [Task-34 11source1226](../task-34-deepseek-1214-11source1226/summary.html)（11 源 1:1 训 2ep 并 mask 低质轮，纯 256K 及离线纯 128K 同口径对照），同时完成了原版 `deepseek-v4.1-flash-1214` 对 V3 同题池的原生轨迹封板（[Task-33 原生 V1](../task-33-deepseek-1214-v3-native-rollout/report.md)，67.3M / 12,301 轨）。需要对 Task-32 的分析做系统改写与补完，用实测结果核验此前预期，并更精准地定位 V3 训练数据的真实 Pattern 问题。

本次不新增线上采样或训练，基于全部五模型（原版 1214 KD、GenV1 GenBioV1、AllData1221、9source1224、11source1226）共 13,395 份已核验脱敏归档轨迹、学科与文档分层元数据，以及 V3（13,165 条）与原生 V1（12,301 条）全量 OCC JSONL 的直接扫描统计，完成三项工作：一是用统一 128K 同口径与 256K 拆分全面展示五模型成绩演变，逐项核验 Task-32 预期的命中与偏差；二是按能力域将两次 V3 实测暴露的作答坏模式直接反推至 V3 真实数据 Pattern，并与原版 1214 原生轨迹对照揭示师生轨迹长度与行为分布失配；三是以原生 V1 为对照，给出基于既有 Carbon 数据的 V3.1 清洗与重采样建议、V4 定向补采清单以及后续合版的数据 Pattern 前置检验门禁。

交付一份面向飞书与会议的精简结论版 [feishu.md](feishu.md)、一份留存完整分析与明细的专题报告 [report.md](report.md)，配套可离线打开的五图页面 [report.html](report.html)，以及存放脱敏分析脚本与汇总统计的 [实验目录](../../abra-experiments/task-37-general-data-v3-review/)。
