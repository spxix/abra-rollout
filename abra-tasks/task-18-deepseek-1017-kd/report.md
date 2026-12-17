# DeepSWE 同题对比

**1017 KD 通过 52/113（46.02%），Task-12 原版 1017 通过 83/113（73.45%）。本次少通过 31 题，下降 27.43 个百分点。** 两次都通过 44 题，仅 KD 通过 8 题，仅 Task-12 通过 39 题，两次都未通过 22 题。

[离线汇总](summary.html) · [同题统计](../../abra-experiments/task-18-deepseek-1017-kd/comparison.json) · [计划](plan.md)

| 结果 | KD 首轮 | KD 收尾 | Task-12 |
|---|---:|---:|---:|
| 通过 | 52 | 52 | 83 |
| 测试未通过 | 38 | 45 | 29 |
| 空补丁 | 5 | 6 | 0 |
| 长度截断 | 6 | 6 | 0 |
| 作答超时 | 11 | 3 | 0 |
| 独立测试超时 | 1 | 1 | 1 |

每列分母均为 113。首轮 11 题用尽 3 小时作答预算。8 题完成补跑，其中 7 题测试未通过、1 题空补丁。其余 3 题按要求停止补跑，保留首轮超时。独立测试超时的 1 题只重放原补丁，30 分钟后仍超时。此前因拥塞取消的 85 次无交付尝试均从原账本恢复，未将取消直接计零。

本次平均输出 183.9K token，为历史的 2.48 倍。中位数 149.1K 对 70.9K，P95 为 412.2K 对 111.4K。各计 113 份作答，按题累计逐轮输出，排除被替换的尝试。45 题与平台汇总值不同，采用逐轮响应计量，1 轮使用助手输出计量，2 条本地终止记录无对应模型响应。

每题耗时中位数从 30.8 分钟增至 127.3 分钟，累计等待响应头中位数从 1.0 分钟增至 41.4 分钟。按[在途记录](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/deepswe-throughput.jsonl)，14:24 UTC 附近五分钟每轮等待中位数约 107 秒，停止其他题组后 14:34 降到 0.9 秒。此前按全场吞吐调额，未及时依据 DeepSWE 的排队时间降并发。拥塞和运行协议差异影响成绩，分差不能全部归因于模型。

两次同题的指令、参考、初始代码提交、镜像和工具均一致。使用 max 思考，在隔离容器中取提交的 Git 补丁并独立测试，无模型裁判。本次工具上下文 320,000 token，单轮输出上限 65,536，要求完整交付。历史单轮预算 262,144，最多 500 步。单采、工具和时间预算与外部榜单未统一。

DeepSWE 实际作答峰值 113，独立验证峰值 9。主批 113 份与完成的 8 份补跑均已核对归档和复判。两列的 case、sample、Session 和 Task 身份见[抽查记录](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/deepswe-only/examples.json)。[主批回读](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/deepswe-only/main-readback.json)、[补跑回读](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/t18-deepswe-timeout/checks/readback.json)、[停止回读](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/t18-deepswe-timeout-late/checks/readback.json)和[资源核销](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/resources.json)确认本任务无在途 Run、无待回收沙盒。
