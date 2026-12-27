# Task-34 DeepSeek 1214 11source1226 完整评测

验证指定网关服务 `dsflash1214_11source1226_gateway`（模型 `dsflash1214-11source1226`，1226 全量 11 源 1:1 合版训 2ep 并 mask 低质轮）能否稳定完成真实生成、工具调用与图像输入。服务测试通过后将其接入 [general-rollout](../../general-rollout/README.md)，在 `eval-pre` 启动与 [Task-31 主批](../task-31-deepseek-1214-9source1224/plan.md)、[Task-30 主批](../task-30-deepseek-1214-alldata1221/plan.md)和 [Task-23 主批](../task-23-deepseek-1214-genv1-genbiov1/plan.md#样本与判分)同范围的完整独立评测，用于同题横向评估 11source1226 的综合能力。

评测范围为 11 项、2,679 题，每题作答一次。主批单轮闭卷按 1M 上下文窗口（`1,000,000`）启动、多轮工具保持 `320,000 / 65,536` 不变；对高并发期因服务端 SSE 中途断流且无有效回答而被隔离的样本，待主批自然完结后独立建立低并发（64–128 路）补测子批，按单轮 **256K（`262,144`）** 补跑完，不重采已有有效回答的题目。

正式批次保留主批原始 1M 审计记录不动，最终五模型离线对比报告（`summary.html` 与 `results.json`）统一按**纯 256K 口径**汇总：主批中单轮实际输出超过 `262,144` tokens 的样本折算为 `length` 截断计 0 分，并在附注中写明折算口径与受影响题数。同题对比 11source1226、9source1224、AllData1221、GenV1 GenBioV1 和原版 1214 KD 的成绩、轨迹输出长度与简明失败模式，并沉淀版本化评测配方 [eval-recipes/](../../eval-recipes/general_eval_v2/README.md) 与 1M vs 256K 经验总结。
