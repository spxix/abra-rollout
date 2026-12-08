# DeepSeek 在指定 Abra 分支上的 18 题评测

2026-11-30，Suwen 公用 `deepseek-v4.1-flash-1017` 在 `eval-pre` 完成全部 18 题，合计 **15/18**。三列分别得 **GSM8K 5/6、MATH-500 6/6、MMLU-Pro 4/6**。全部回答均来自 `feat/rollout-light-harness` 的固定提交 `ff27eb4d386e38758c741aa6fae94750afba7985`。同一版本在独立验收中成功执行了多轮工具调用；18 条正式轨迹均为 1 次模型调用、0 次工具调用。[逐题评分](../../abra-experiments/task-1-easy-bench/results/grades.json) · [分组汇总](../../abra-experiments/task-1-easy-bench/results/summary.json)

| Benchmark 与主指标 | 计划 / 完成 / ready | 得分 | 正式轨迹 | 失分与扩测判断 |
|---|---:|---:|---|---|
| GSM8K · lm-eval `gsm8k_cot` 八示例，flexible exact match | 6 / 6 / 6 | **5/6** | 6 题均 1 轮、0 工具 | 六条均提取成功，严格过滤器也为 5/6。唯一失分来自参考解推导与末行标签冲突。可扩大样本，并保留争议标签标记，以便解释误差。 |
| MATH-500 · LightEval `math_500` 零示例，单样本 pass@1 | 6 / 6 / 6 | **6/6** | 6 题均 1 轮、0 工具 | Level 4、5 各 3/3，全部通过表达式等价检验。六题都是整数答案，下一批宜增加非整数、符号表达式和更难的题型。 |
| MMLU-Pro · TIGER 生成式五示例 CoT | 6 / 6 / 6 | **4/6** | 6 题均 1 轮、0 工具 | 历史 1/2、哲学 2/2、心理学 1/2。两道错题都成功提取了字母。最值得优先扩测，可按学科补样并单列选项语义重叠的题目。 |

每组分母为原定全部 6 题。GSM8K 六条回答均未命中任务的生成停止串。MMLU-Pro 六条均未触发随机回退或 `Question:` 停止串。MATH-500 用 LightEval 配置内的单样本数学表达式比较器，三列均无需额外的模型裁判。每组只有 6 题，不能据此估计完整测试集上的稳定得分。[协议、实现提交与选择依据](plan.md) · [冻结清单](../../abra-experiments/task-1-easy-bench/hashes.json)

## 每组抽查一题

下列记录均为 sample 1，按 Session、Task 对齐 Puck 的最终 ready 回答，并用计算出的回答 SHA-256 确认计分输入来源。[首题回答原文](../../abra-experiments/task-1-easy-bench/results/pilot.answers.json) · [主批回答原文](../../abra-experiments/task-1-easy-bench/results/main.answers.json) · [发布方参考](../../abra-experiments/task-1-easy-bench/references.json)

| Case | 实际回答、参考与得分 | Session / Task |
|---|---|---|
| 首题 · `gsm8k-1039` | 回答计算学贷与损失收入合计 300,000 美元，年收入增量 50,000 美元，结论为 **“The answer is 6 years.”**。两个过滤器均提取 6。发布方解题过程也算出 6，末行却是 `#### 4`。按冻结标签 4 计 **0/1**。 | `ses_01M8P92GAHWBDH1THHF8F7K2F8` / `run_01M8P92GARNMVCHGF615E0TW0N` |
| 主批 · `math500-test-number_theory-13` | 回答求出最小正解 39、89，最终写出 `\boxed{64}`。LightEval 从预测与发布方解答中提取的值均为 64，得 **1/1**。 | `ses_01M8P94A78P439NFMKRFH05QWX` / `run_01M8P94A7GF5H677X0GGB0NNR1` |
| 主批 · `mmlu-pro-2650` | 回答同时提到高估个人因素、低估情境因素，结论为 **“The answer is (B).”**。B 是高估个人因素，参考 H 是低估情境因素。作者提取器正确读出 B，该题得 **0/1**。 | `ses_01M8P94ABKSG320R4YX4W1XZVD` / `run_01M8P94ACK7AV6KCHKSCKKXV2R` |

另一道 MMLU-Pro 错题是历史题 `mmlu-pro-4672`。模型选 I“庙宇和作坊群”，认为它更能描述整个城市中心；发布方标签为 E“太阳金字塔”。[主批回答](../../abra-experiments/task-1-easy-bench/results/main.answers.json)

## 运行、输入比对与复算

| 正式批次 | 题数 / 并发 | 完成状态 | Run ID 与回执 |
|---|---:|---|---|
| 首题 | 1 / 1 | COMPLETED，ready 1/1 | [`cb68b0c9-8dce-43cd-bb9d-9d8c12c35971`](../../abra-experiments/task-1-easy-bench/results/pilot.receipt.json) |
| 主批 | 17 / 17 | COMPLETED，ready 17/17 | [`b772afe8-3717-4c48-8399-b9263418d139`](../../abra-experiments/task-1-easy-bench/results/main.receipt.json) |

**重新生成 18 条，沿用旧回答 0 条。** 已逐题比对同分支既有归档和最终提交文本。GSM8K 6 题新增标准八示例，MATH-500 6 题换用 LightEval 模板。MMLU-Pro 6 题的文本、示例、选项顺序及计分入口相同，但既有同分支 Run 未配置本次的思考历史回传。18 条因此均重新采样。归档中 benchmark 题面与 harness 追加的运行时文本分别核验，最终 18 个题面哈希均与冻结清单一致。[逐题输入对照与两侧轨迹标识](../../abra-experiments/task-1-easy-bench/results/input-audit.json)

两批均使用 CLI 0.1.14、v2、`disable-dag-filter=true`，原始提交体省略 `config`。Run profile revision 为 `887b2b909d13a546`，平台逐条记录镜像 `sha256:a3cb8a6d578b5b5893dbca1d919c2e7bc3df7a2ae8df7ada022ad260f7ae24ec`。18 条 Pi 响应均记录目标模型、provider `spx-llm`、实际档位 `max`，每条均有一个非空思考块。正式题模型调用合计 18 次，工具调用、模型错误、工具错误、缺答和补跑均为 0。[首题平台记录](../../abra-experiments/task-1-easy-bench/results/pilot.platform.json) · [主批平台记录](../../abra-experiments/task-1-easy-bench/results/main.platform.json)

用 `prepare` 从发布方数据和固定实现重建了全部输入，再用 `run.py score` 离线复算。逐题及汇总 SHA-256 前后分别保持为 `c8a94e47cceb5ad082e855b14f4de4bfa2dbd9aaea52fa40fc48281437c05f6e`、`e4c8f834b81aaffe559d90247b18b4a110352c398be864b2124d9e2b2b5c400b`。生成使用指定 DeepSeek 和 Abra 默认 system、运行时策略；分数描述该配置下一次采样的表现。[源码和数据锁定](../../abra-experiments/task-1-easy-bench/sources.json) · [复算入口](../../abra-experiments/task-1-easy-bench/run.py)

## 同分支的工具与思考历史验收

定向验收 Run `516bd751-442c-4ef7-817f-f03fbbe94dc9`，case `deepseek-tool-roundtrip`，sample 1，Session `ses_01M8P90753H5A0XEAFD47VF6ES`，Task `run_01M8P9075CGDVT76HGFWS5QZQ8`。在同一 Task、同一 Pi 会话中观察到 **3 次模型调用、2 次成功的 bash 调用**。[逐轮事件、响应 ID 与 ready 回答](../../abra-experiments/task-1-easy-bench/results/probe.answers.json) · [平台计数](../../abra-experiments/task-1-easy-bench/results/probe.platform.json)

1. 第一次 `bash` 调用 `call_bb59051a20ec4c2c9c54a789` 返回随机数 `80222670298344201715`。该值首次出现在工具返回中。
2. 第二次模型响应 `7b36ffceae5c4032a47e757250f5c5fc` 成功返回，其新调用 `call_2bd435c626a64d0692fb2482` 的参数逐字使用了该数。工具返回 SHA-256 `20070bb4e4bf9060f59526bc8d1a438fb676571f7edad661324e814b05be0f02`。
3. 第三次模型响应 `ec0d75eee60a431083caef509c68caec` 给出同一随机数和摘要。Puck 归档状态为 `ready`，提交机对这 20 个 ASCII 数字独立重算，摘要逐字一致。

profile 中 `thinkingLevel` 为空，模型仅声明 `max → max`，三轮实际均为 max。模型级 `compat.requiresReasoningContentOnAssistantMessages=true` 已进入 profile。第二轮有非空、签名为 `reasoning_content` 的思考块，随后第三轮成功。该版本 Pi 的 OpenAI-completions 适配器按签名回填历史块；需要该字段而无内容时补空串。验证覆盖已提交配置、运行时响应及结果传递，未采集网关 HTTP 请求体。[验收回执](../../abra-experiments/task-1-easy-bench/results/probe.receipt.json) · [固定 Pi 依赖](https://github.com/spxix/AbraNext/blob/ff27eb4d386e38758c741aa6fae94750afba7985/package-lock.json) · [共享样例独立实跑记录](../../examples/deepseek/README.md)

另以同镜像、同 profile 在工作区执行临时文件检查。Run `3bdc7ea3-4e2f-4a6d-8948-1cc10703be1e`，case `harness-workspace-tools`，sample 1，Session `ses_01M8P906VFERNNQT50K11WSPNN`，Task `run_01M8P906WEHETMEC9MFZ9MFPF2`。5 次模型调用依次驱动 `write`、`edit`、`read`、`bash` 各成功一次。`read` 返回修改后的 `bravo`，shell 返回的摘要与提交机对 `bravo\n` 这 6 个字节的重算一致。镜像源码说明了默认 system、AGENTS 和扩展的加载路径，实际执行证据覆盖上述四种工具。两项验收均排除在正式分母外。[四种工具的回执](../../abra-experiments/task-1-easy-bench/results/harness.answers.json) · [分支 ACP 加载逻辑](https://github.com/spxix/AbraNext/blob/ff27eb4d386e38758c741aa6fae94750afba7985/acp/main.ts)
