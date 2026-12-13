# Task-13 第六轮轨迹质检

| 问题 | 影响 |
|---|---|
| [1. TMax 两份测试记录不足以核验执行情况](#tmax-两份测试记录不足以核验执行情况) | 高，1 题未决，另 1 题缺少测试明细 |
| [2. Gemini 七次服务中断缺少用量和扣费明细](#gemini-七次服务中断缺少用量和扣费明细) | 高，正式采集前需核清费用 |
| [3. DeepSeek 平台调用数多出四次](#deepseek-平台调用数多出四次) | 中，差额来源待确认 |
| [4. DeepSeek 满分轨迹因思考缺失落选](#deepseek-满分轨迹因思考缺失落选) | 已接受，66 条落选，等待服务侧修复 |
| [5. 两条入选轨迹在工具报错后直接交答](#两条入选轨迹在工具报错后直接交答) | 中，示范质量风险 |

## TMax 两份测试记录不足以核验执行情况

DeepSeek 50 道 TMax 中，[`9281c24b8ef6`](../../abra-experiments/task-13-omni/checks/round6/offline/deepseek-2ac19c39482a7de67c42f70e423a61aad893983677f0ebe8c407781a07328f9c.jsonl#L647) 收集到 0 个用例，因 `ChildProcessError` 中断。原始奖励为 0，复核列为未决。现有日志无法区分作答改动和验证环境故障。该题不在同题对照中。原容器已清理，验证产物只有奖励文件和测试日志，没有可直接重放的作答目录或补丁。建议维持未决。

另 1 题 [`94adb7c549c5`](../../abra-experiments/task-13-omni/checks/round6/offline/deepseek-2ac19c39482a7de67c42f70e423a61aad893983677f0ebe8c407781a07328f9c.jsonl#L639) 的测试脚本正常退出并给出满分，但测试日志为空。保留发布方奖励，因缺少思考未入选。

## Gemini 七次服务中断缺少用量和扣费明细

Gemini 110 道公开题中，6 次请求在约 1,800 秒时上游超时，另有 1 次 OfficeQA 服务错误。5 道超时题和 OfficeQA 未决，DeepSWE [`562b4059500f`](../../abra-experiments/task-13-omni/checks/round6/offline/gemini-a4661b9a4bfcf73ba3a80b3b580b2e0ce6b1406fa2e90002061efc084eb5a386.jsonl#L100) 有可核验的空补丁，按协议计零。

这 7 次请求均缺 token 计数，占普通请求的 7/2,208。DeepSWE 和 OfficeQA [`399098e443d2`](../../abra-experiments/task-13-omni/checks/round6/offline/gemini-a4661b9a4bfcf73ba3a80b3b580b2e0ce6b1406fa2e90002061efc084eb5a386.jsonl#L72) 均只缺末次用量。客户端已关闭重试，平台没有返回 Wrapper 的内部重试和实际扣费明细。正式采集前建议按这 7 次请求向服务方核对扣费、重试和[上游时限](../../docs/gemini-api-wrapper-v5.0.md#L83)，再估算每条合格轨迹的成本。

## DeepSeek 平台调用数多出四次

[平台统计](../../abra-experiments/task-13-omni/checks/round6/offline/assessment-a60462c7cb5ec3ea15620b1e85dc70b0a313d570ed412a1ac4ed2398f8ba5f6e.json)为 19,692 次，普通请求 19,648 次，另有 40 条压缩记录。差额集中在 1,312 题中的两题。OfficeQA [`63a5a41ec753`](../../abra-experiments/task-13-omni/checks/round6/offline/deepseek-2ac19c39482a7de67c42f70e423a61aad893983677f0ebe8c407781a07328f9c.jsonl#L353) 差 3 次，平台记录比本地多出输入 174,327、输出 39,321 tokens。DR Web [`1e8ef545180f`](../../abra-experiments/task-13-omni/checks/round6/offline/deepseek-2ac19c39482a7de67c42f70e423a61aad893983677f0ebe8c407781a07328f9c.jsonl#L865) 差 1 次，平台有一次错误，token 总数一致。

一条压缩记录可能对应多次摘要调用。总量沿用平台统计，逐笔归因需要压缩和失败请求的明细。该差额不影响判分和入选。

## DeepSeek 满分轨迹因思考缺失落选

DeepSeek 166/1,312 条缺思考，其中 134 条涉及正常助手回合，32 条仅在附加错误回合缺失。800 道训练题中有 66 条满分轨迹仅因此落选，涉及 SWE 29、TMax 25、Workplace 7、DR Web 4、DR Finance 1，例见 [`642817895521`](../../abra-experiments/task-13-omni/checks/round6/offline/deepseek-2ac19c39482a7de67c42f70e423a61aad893983677f0ebe8c407781a07328f9c.jsonl#L563)。Gemini 8/270 条缺失均在错误末轮，没有满分轨迹因此落选。

同题训练集上，Gemini 多入选的 38 条中有 12 条来自 DeepSeek 满分轨迹缺思考。SWE 两组满分为 8 对 9，入选为 2 对 9。比较解题能力时应分开看满分和入选差距。按[现行规则](brief.md#rollout-前后固定筛选规则)继续排除缺思考轨迹，暂停本地排查，等待服务侧修复。

## 两条入选轨迹在工具报错后直接交答

[入选记录](../../abra-experiments/task-13-omni/checks/round6/offline/verified-53da4356b3df3946621dcb9d5d625bd4b574acc67fc2efbd94b3f68c7e476243.json)中，DeepSeek 23/510 条、Gemini 14/127 条含工具错误。两组各有 1 条 SWE 轨迹在最后一次工具报错后直接交答。DeepSeek [`d34845148ba6`](../../abra-experiments/task-13-omni/checks/round6/offline/deepseek-2ac19c39482a7de67c42f70e423a61aad893983677f0ebe8c407781a07328f9c.jsonl#L603) 有 2/53 次调用报错，Gemini [`9e1938e98132`](../../abra-experiments/task-13-omni/checks/round6/offline/gemini-a4661b9a4bfcf73ba3a80b3b580b2e0ce6b1406fa2e90002061efc084eb5a386.jsonl#L122) 有 11/123 次调用报错。

两题均达到官方测试目标，工具调用和返回正确配对。轨迹缺少后续成功操作，不能用于示范错误恢复。建议保留现有入选结果，分析工具恢复能力时单列这两条。
