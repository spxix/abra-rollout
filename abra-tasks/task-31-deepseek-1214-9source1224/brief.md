# Task-31 DeepSeek 1214 9source1224 完整评测

验证指定网关服务 `dsflash1214_9source1224_gateway`（模型 `dsflash1214-9source1224`）能否稳定完成真实生成、工具调用与图像输入。服务测试通过后将其接入 [general-rollout](../../general-rollout/README.md)，在 `eval-pre` 启动与 [Task-30 主批](../task-30-deepseek-1214-alldata1221/plan.md)和 [Task-23 主批](../task-23-deepseek-1214-genv1-genbiov1/plan.md#样本与判分)同范围的完整独立评测，用于同题横向评估 9source1224 的综合能力。

评测范围为 11 项、2,679 题，每题作答一次。沿用历史题序、题面、工具环境、判分口径与推理预算；服务可用性验证使用合成输入并独立留证。正式批次保留首次有效结果与固定分母，区分模型失分与基础设施异常。并发方面，网关可用上限为 700 路，考虑 Agent 任务的 RPM 压力，初始以 512 路作答并发启动，运行期间根据限流与吞吐表现灵活升降并发。

评测完成并核销资源后，交付一份可离线打开的四模型评测报告（`summary.html`），逐项对比 9source1224、AllData1221、GenV1 GenBioV1 和原版 1214 KD 的成绩与轨迹输出长度，并注明历史补测与裁判路由差异。
