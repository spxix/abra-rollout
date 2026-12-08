# Task-6 前沿基准口径校准阶段报告

**2026 年 12 月 4 日按用户指示暂停。** G0 至 G2 已通过，G3 小批已取消，G4 未启动。未经用户明确恢复，不再提交、补跑或扩量。

**AutomationBench 正式成绩为 334/600（55.67%），比 DeepSeek 官方自报的 60.5% 低 4.83 个百分点。** 正式评测、榜单及后续模型统一使用 Zapier v1.0.6 严格全通过率。此次沿用 Task-5 公开集、默认 API 工具集和 50 轮上限。官方未完整披露工具集等评测细节，无法将差距归因于某个配置。[官方模型卡快照](../../abra-experiments/task-5-frontier-bench/official-references.json)

**OfficeQA Pro v2 暂无正式成绩。** 固定分母 90，已判分 0 题。第 1 题运行中取消，第 4 题排队中取消，其余 88 题未提交。两项取消样本均无分数，不计模型失分。继续保留 v1 文本基线（133 题，1% 容差 71.43%，零容差 59.40%）。现有证据不足以决定是否用 v2 替代 v1。

## AutomationBench 正式分核验

600 题全部纳入，334 题全通过，266 题未全通过。未通过题中，178 题护栏完好且部分完成，42 题护栏完好但未完成目标，46 题违反至少一条护栏。三类在正式口径均计零。没有长度截断或未解决的基础设施缺件。

已核验冻结发布方源码 489 个 Git blob、600 份题目输入和 600 份正式终态的哈希。逐题严格分和 Zapier 未舍入部分分全部与 Task-5 相等。全对、完成一半、护栏否决、长度截断、空目标分母拒绝五项定标通过。唯一补跑题 operations-1203 使用正式导出，排除诊断重建。

以下均为 sample 1。完整 Run、Session、Task 和终态哈希见[逐题账本](../../abra-experiments/task-6-eval-calibration/cases.jsonl)，AA 风格复算、部分分和分域统计仅供备查，不进入正式榜单。备份见[汇总](../../abra-experiments/task-6-eval-calibration/summary.json)。

| case | 完成目标 | 失守 | 正式严格分 | Session / Task |
|---|---:|---:|---:|---|
| operations-1203 | 7/7 | 0 | 1 | `ses_01M8XWASHPX7ZVQ340EC4SR0C6` / `run_01M8XWAXVCA2NEM9TB0CGKCYAB` |
| sales-501 | 2/3 | 0 | 0 | `ses_01M8XKW5MXAA77MM4E780RJJ8V` / `run_01M8XKW82B920GG9F7C56MXQ76` |
| sales-2 | 4/4 | 1 | 0 | `ses_01M8XMZTPKW9GS8KXDHF5W5R86` / `run_01M8XN0FFKFVP2F6HX2VWE3792` |
| sales-504 | 0/4 | 0 | 0 | `ses_01M8XMX3074NZ6CJ4VT901G8FG` / `run_01M8XMY4NP4YQWQTGN0B2RM4KA` |

## OfficeQA Pro v2 已验证范围

[定标沙盒](../../abra-experiments/task-6-eval-calibration/office/calibration/verified.json)在禁公网配置下通过四项公网阻断检查，非 root 用户可见 1,435 份原始 PDF。首尾及最大文件哈希和图像导出通过，末份即最大文件。新建、追加、重命名和删除均返回只读错误。全库共 118,524 页，无可提取文本，专用桶占用 13,337,488,777 字节。

[取消账本](../../abra-experiments/task-6-eval-calibration/pause/cancellation.json)保留 Run、Session、Task 与两个沙盒的 404 回读。第 1 题 sample 1 的[中断轨迹](../../abra-experiments/task-6-eval-calibration/pause/partial-usage.json)首末消息相隔约 61.8 分钟，共 45 条助手消息，最后一条为中止。已读取 21 个图像块，Base64 数据合计 4,498,392 字节。这个数值只统计每个返回块一次，多轮重复发送会增加实际请求量。轨迹含 40 个非空思考块，服务记录推理 token 为 0，未单列视觉 token，无法据此核算两类实际消耗。该题未完成，不能据此估计全套平均耗时或归因于 OSS。第 4 题没有创建会话。

### 离线评分定标

锁定的官方评分器直接接收完整回复，允许无标签的单行直接答案。数值、货币、带标签列表的正负对照、双容差分界、空回复、截断和超时共 21 项通过。90 条参考答案独立回放在两档容差均通过，详见[离线定标](../../abra-experiments/task-6-eval-calibration/reward-check.json)。

公开参考 40.4% 来自 Claude Code，未披露采样轮数、有效分母、容差与评分器版本。本轮计划使用 Pi、禁公网、原始页面图像，每题单次采样。90 题二元单次计分的步长约 1.11 个百分点，无法直接得到 40.4%。v1 与 v2 同时更换题集和语料形态。

## 暂停与资源核销

后台监控已停止，平台取消清理完成。密钥轮换留待全量结项。

上海时间 2026-12-04 02:13:26 [终检](../../abra-experiments/task-6-eval-calibration/pause/final.json)确认零在途 Run、零活跃或暂停沙盒、零待核销临时资源。定标和作答实例均回读 404。整批归属核验通过后删除临时模板及两项派生标签，[模板回读 404](../../abra-experiments/task-6-eval-calibration/pause/template-404.json)，两标签均为 `IMAGE_NOT_EXIST`。保留五仓 168 个原版标签、两个白名单模板、22 个业务桶及[专用私有语料桶和只读角色](../../abra-experiments/task-6-eval-calibration/storage.json)。
