# Task-37　通用蒸馏 V3 复盘与复核

按 [brief.md](brief.md) 复用五模型归档和两份正式训练清单，仅在本地复算。分析脚本位于 `/SPXvePFS/users/wndai/abra-rollout` 的 [Task-37 实验目录](../../abra-experiments/task-37-general-data-v3-review/)，使用 `main` 分支，复核基线为 `c534c9402ffbc41a005b7b3cc98d37a246b9bc7f`，分析脚本与报告已推送至 `d90bba123cc1409586b4d2dc69124b01da4dcca9`。

## 统计口径与验收

1. [评测分析](../../abra-experiments/task-37-general-data-v3-review/analyze_evals.py) 按 Task-34 固定题集核对五模型各项总分，区分 128K 离线折算与 256K 结果。OfficeQA 与 BrowseComp 按同题双方压缩状态分组，各组题数、通过数及净差须能还原整项结果。
2. [数据分析](../../abra-experiments/task-37-general-data-v3-review/analyze_datasets.py) 核对 V3 与原生 V1 清单摘要，按 1214 分词器统计思考长度。两份质检清单分别与最终 V3 取交集，再按轨迹 ID 去重，末次异常栈子集不重复计数。
3. [图表生成](../../abra-experiments/task-37-general-data-v3-review/build_report.py) 读取两份汇总结果和会议版的八项问题生成离线页面。核对正文、会议版与图注中的比较对象、预算和分母，分别检查长轨中排错示范的占比及删除长轨会损失的排错示范占比。

已完成两份分析脚本的全量复算，新增分组及去重统计以外的原有指标均与复算前一致。结果与证据见 [report.md](report.md)。
