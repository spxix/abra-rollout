# Task-18 DeepSeek 1017 KD 的 DeepSWE 评测

**按用户最新范围，只交付 DeepSWE 全部 113 题及其与 Task-12 的同题对比。** 最初按 [Task-17 题单](../../abra-experiments/task-17-deepseek-1214/coverage.json)启动 11 项共 2,679 题。其他 10 项停止新增派发和在途作答，保留已完成的回答和评分，退出本次交付范围。

使用 `ds41_genbio_kdv1_tmp_router` 的 `deepseek-v4.1-flash-1017` 微调版作答，沿用现行协议。评估解决率、交付完整性和轨迹输出长度，说明多轮作答耗时和失分分布。与 [Task-12 正式单采](../task-12-scalable-rollout/report.md#七项固定分母回归)的原版 1017 在同一题单上比较。按用户追加要求，作答超时题低并发补跑，独立测试超时只重放验证。并列保留首次与补跑结果，其他模型失分不重采。

作答并发按实测吞吐调节，最高 256，无独立工具并发上限。验证和模型裁判并发各 16。DeepSWE 在隔离环境中验证补丁，不使用模型裁判。

按[评测报告规范](../../docs/evaluation-report.md)交付一份离线 `summary.html`，列出同题成绩和轨迹长度。内部 `report.md` 记录失分、耗时、复判与资源核销证据。
