# Task-34 11source1226 评测方案与验收

**[11source1226 全量评测](../../abra-experiments/task-34-deepseek-1214-11source1226/t34-deepseek-1214-11source1226.json)已完成，11 项共 2,679 题全部复判一致（主批 2,528 题 + 256K 补测子批 151 题），云端资源已核销。** 依照[需求](brief.md)在 `eval-pre` 完成与 [Task-31 主批](../task-31-deepseek-1214-9source1224/plan.md)、[Task-30 主批](../task-30-deepseek-1214-alldata1221/plan.md)和 [Task-23 主批](../task-23-deepseek-1214-genv1-genbiov1/plan.md#样本与判分)同范围的独立评测，底层主批保留原始 1M 审计记录不动，按标准“三件套”交付[五模型离线报告](summary.html)、[详细分析与坏模式归因](analysis.md)、[飞书群发小卡片](feishu.md)及[汇总数据](../../abra-experiments/task-34-deepseek-1214-11source1226/results.json)，统一按**纯 256K 口径**汇总对比 11source1226、9source1224、AllData1221、GenV1 GenBioV1 与原版 1214 KD。

## 服务与版本

[开发机合成请求](../../abra-experiments/task-34-deepseek-1214-11source1226/checks/service.json)确认网关模型列表包含 `dsflash1214-11source1226`，缺省 `X-Digest-Session-ID` 返回 HTTP 400。带会话头的流式/非流式短答、工具调用及同会话续轮（回传思考并命中缓存 `cached_tokens=256`）、纯红图像辨色均返回 HTTP 200，模型标识、思考、终止原因与结果核验通过；补充合成探针确认服务端硬上下文上限为 `1,048,576` tokens（`max_tokens=1,000,000` 返回 HTTP 200）。裁判入口 `ds_flash_1214_gateway`（`deepseek-v4.1-flash-1214`）同步核验正常。

- 编排仓库 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 提交：
  - `d09289381b13dbaa66696ca89c890d6afb3a8137`：登记 `dsflash1214_11source1226_gateway`、白名单，并在 [abra.py](../../general-rollout/backends/abra.py)、[campaign.py](../../general-rollout/core/campaign.py) 与 [audit.py](../../general-rollout/backends/audit.py) 中支持可选 `single_turn_context_window` / `single_turn_max_tokens`（210 项单测通过）；
  - `f40a1d498836e21afeaa85390d0fd0dfbe974b26`：放行 `cap == contextWindow` 首轮安全余量区间审计校验；
  - `bb0d9a587107f2cc7b6ab3fad5ff3a1fce5ec8e7`：在 [audit.py](../../general-rollout/backends/audit.py) 与 [decisions.py](../../general-rollout/core/decisions.py) 新增 `skipped_turns()`，跳过非末轮且无 `finish_reason`、`totalTokens == 0` 的中途 SSE 断流重试轮次。
- 外层 Harness 沿用已验证的 `dfed971a449e83620d13d2982086f9894b70b789`（复用构建 `465f0306be7295d62e3494ab505f8c496539166c34c3a7c3d05416b4e4e93ed3`），每份提交顶层显式指定该 SHA。
- 作答采用 `max` 思考，显式指定 `temperature=1.0`、`top_p=1.0` 和流式返回；主批单轮闭卷按 `contextWindow=1,000,000` / `maxTokens=1,000,000` 执行，补测子批按 `contextWindow=400,000` / `single_turn_max_tokens=262,144`（256K）执行；多轮工具保持 `320,000 / 65,536` 不变；整题作答限 10,800 秒，独立验证限 1,800 秒。
- 模型裁判沿用 `ds_flash_1214_gateway` / `deepseek-v4.1-flash-1214`（`minimal` 思考、`temperature=0`、上限 32,768），共享 16 路裁判并发。

## 评测执行与 256K 补测

[清单对齐](../../abra-experiments/task-34-deepseek-1214-11source1226/t34-deepseek-1214-11source1226/checks/alignment.json)逐条核对 Task-31 / Task-30 / Task-23 / Task-19 的题序与隐藏材料摘要，完全一致（`order: d693f0ba...`，`materials: 2b5d111d...`，Task-17 题池索引 SHA-256 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`）。

- **主批（`t34-main`）**：`2026-12-27 06:27:00 UTC` 以 512 路启动（批次上限 700 路）。`07:25–07:42 UTC` 期间 1M 单轮长思考题与多轮工具题叠加触发集中 SSE 断流（单分钟最高 39 次），`07:58 UTC` 通过 `rollout allocate` 在线降至 **256 路**后断流清零。`11:52 UTC` 按用户指示取消最后 2 个卡在 1M 长尾的 HLE Run（`bda60c20` 中 `hle-diamond-0818` 已自然完结出分、仅取消 `hle-diamond-0819`，`ab617597` 取消 `hle-diamond-0893`），其余在途 Run 自然完结。主批最终已出分 **2,528 / 2,679**，全部通过复判封存至 `t34-main/decisions.json`（SHA-256 `80b500ed...`，保留原始 1M 审计记录）。
- **256K 补测子批（`t34-retry-256k`）**：对主批未出分的 **151 题**（140 题 512 路阶段 4 轮均 SSE 断流无有效答案隔离 + 2 题取消 + 9 题未确认 404：`apex 5 / arxivmath 44 / hle_diamond 94 / mmmu_pro 1 / aa 7`，不重采任何已有有效回答题目）独立建立[补测配置](../../abra-experiments/task-34-deepseek-1214-11source1226/supplement/t34-retry-256k.json)，于 `11:56:03 UTC` 按单轮 **256K + 96 路低并发**启动，全程零隔离，于 `13:09:52 UTC` 自动完成 `certify / report / retire / settle`（[评估导出](../../abra-experiments/task-34-deepseek-1214-11source1226/supplement/t34-retry-256k/t34-retry/evaluation.json) 151/151、[核销回读](../../abra-experiments/task-34-deepseek-1214-11source1226/supplement/t34-retry-256k/resources.json)确认 `live: 0`、`templates_unchanged: true`、`cloud_delete_calls: 0`）。

## 纯 256K 折算与五模型汇总

主批 2,528 题中，单轮输出落于 `128K–256K` 共 **93 题**、答对 **18 题**（`apex 2/2`、`arxivmath 9/12`、`hle_diamond 6/74`、`mmmu_pro 1/2`）；超过 `256K` 仅 **21 题**（`arxivmath 4`、`hle_diamond 17`），仅 **3 题**答对。按纯 256K 口径将这 21 题折算为 `length` 截断计 0 分（净分影响 `arxivmath -1`、`hle_diamond -2`），[报告生成程序](../../abra-experiments/task-34-deepseek-1214-11source1226/publish_summary.py)校验全量 2,679 题后生成[汇总数据](../../abra-experiments/task-34-deepseek-1214-11source1226/results.json)与[五模型离线报告](summary.html)：

| 基准 | 题量 | 11source1226 (256K) | 9source1224 (128K) | AllData1221 (128K) | GenV1 GenBioV1 (128K) | 1214 KD 原版 (128K) |
|---|---:|---:|---:|---:|---:|---:|
| DeepSWE | 113 | 50.44% (57) | 58.41% (66) | 60.18% (68) | 51.33% (58) | 81.42% (92) |
| OfficeQA | 133 | 65.41% (87) | 60.15% (80) | 66.17% (88) | 66.17% (88) | 72.18% (96) |
| BrowseComp-Plus | 150 | 57.33% (86) | 52.67% (79) | 67.33% (101) | 66.00% (99) | 72.67% (109) |
| AutomationBench | 120 | 54.17% (65) | 62.50% (75) | 60.00% (72) | 55.00% (66) | 56.67% (68) |
| Apex | 12 | 41.67% (5) | 16.67% (2) | 8.33% (1) | 0.00% (0) | 100.00% (12) |
| ArXivMath | 151 | 45.03% (68) | 29.14% (44) | 22.52% (34) | 7.28% (11) | 72.85% (110) |
| HLE-Diamond | 1,000 | 13.60% (136) | 11.50% (115) | 12.70% (127) | 9.10% (91) | 33.00% (330) |
| MMMU-Pro | 300 | 74.33% (223) | 75.33% (226) | 72.67% (218) | 74.00% (222) | 83.00% (249) |
| IFBench | 300 | 76.67% (230) | 73.67% (221) | 74.00% (222) | 75.33% (226) | 79.67% (239) |
| AA-LCR | 100 | 76.00% (76) | 82.00% (82) | 74.00% (74) | 73.00% (73) | 78.00% (78) |
| AA-OmniScience | 300 | +5.33% (+16) | +3.00% (+9) | +8.33% (+25) | +7.67% (+23) | -1.33% (-4) |
| **全量平均输出 / 中位数** | 2,679 | 56.8K / 21.7K | 56.8K / 25.7K | 61.4K / 28.7K | 64.7K / 39.5K | 26.3K / 13.4K |

- **简明失败模式对比**：11source1226 在 256K 口径下全量 `length` 截断降至 **99 题**（对比 9source1224 `389`、AllData1221 `443`、GenV1 GenBioV1 `598`、原版 KD `27`）；`timeout` 为 **36 题**（含 1M 主批 16 题 10,800s 超时中止），`empty / empty_patch` 为 **31 题**（9source1224 `26`），DeepSWE `tests_failed` 为 **33 题**（9source1224 `30`），AA-OmniScience 错答/未尝试为 **87 / 98**（9source1224 `82 / 115`）。
- **配方沉淀**：同步归档 [eval-recipes/general_eval_v1/](../../eval-recipes/general_eval_v1/README.md)（128K 历史基线）并建立当前默认配方 [eval-recipes/general_eval_v2/](../../eval-recipes/general_eval_v2/README.md)（单轮 256K、多轮 320K / 64K）。
