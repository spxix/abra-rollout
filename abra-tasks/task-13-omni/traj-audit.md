# Task-13 第六轮轨迹质检

| 问题 | 对本轮结果的影响 | 处理情况与建议 |
|---|---|---|
| [1. TMax 两题缺少完整的测试记录](#tmax-两题缺少完整的测试记录) | 1 题从零分改为未决，另 1 题保留满分 | 未决题的原容器已清理，现有产物不足以重放测试 |
| [2. Gemini 七次服务中断](#gemini-七次服务中断) | 6 题未决，1 题因空补丁计零 | 正式采集前需向服务方核对超时、重试和扣费 |
| [3. DeepSeek 平台调用数比本地多四次](#deepseek-平台调用数比本地多四次) | 差额涉及 2 题，不影响成绩或入选名单 | 总量沿用平台统计，差额原因待核实 |
| [4. 三条 SWE 轨迹在工具报错后直接提交](#三条-swe-轨迹在工具报错后直接提交) | 三条均入选，但未展示如何从错误中恢复 | 建议分析工具恢复能力时单列这三条 |

## TMax 两题缺少完整的测试记录

DeepSeek 的 50 道 TMax 中，有两题需要区分测试中断和日志缺失。

- **测试中断，改列未决。** [`9281c24b8ef6`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L647) 在收集测试用例时因 `ChildProcessError` 中断，没有执行任何用例。原始奖励虽为 0，但无法判断是作答改动还是验证环境导致中断。原容器已清理，只留下奖励文件和测试日志，没有可重放的作答目录或补丁。该题不在两组同题对照中。
- **日志为空，保留满分。** [`94adb7c549c5`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L639) 的测试脚本正常退出并给出满分。日志为空，无法核对具体执行了哪些用例。该题符合现行筛选规则，已入选。

## Gemini 七次服务中断

Gemini 的 110 道公开题中，6 题在等待约 1,800 秒后收到上游超时错误，另有 1 题 OfficeQA [`399098e443d2`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L72) 遇到服务错误。**其中 6 题未决。** 另 1 题 DeepSWE [`562b4059500f`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L100) 虽然超时，但已归档的补丁为空，按协议计零。

2,208 次普通请求中，只有这 7 次缺少 token 计数。DeepSWE 和 OfficeQA 都只缺最后一次请求的用量。客户端已关闭重试，平台未提供服务端重试次数和实际扣费明细。建议正式采集前向服务方逐笔核对这 7 次请求，并确认[上游超时限制](../../docs/gemini-api-wrapper-v5.0.md#L83)，再估算每条合格轨迹的成本。

## DeepSeek 平台调用数比本地多四次

[平台记录](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/assessment-f601ff5ff74518b402cdea399f1a0ba4dae0523b1a6bb2492678ff97644571e0.json)共 19,692 次调用。本地有 19,648 次普通请求和 40 条上下文压缩记录，合计 19,688 条。DeepSeek 共作答 1,312 题，只有两题存在差额。

- **OfficeQA 多 3 次。** [`63a5a41ec753`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L353) 的平台记录比本地多出 174,327 个输入 token 和 39,321 个输出 token。
- **DR Web 多 1 次。** [`1e8ef545180f`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L865) 的平台记录包含一次错误，两边的 token 总数一致。

一次上下文压缩可能需要多次调用模型生成摘要。要确认这 4 次差额的来源，还需核对压缩和失败请求的逐次调用记录。

## 三条 SWE 轨迹在工具报错后直接提交

[入选轨迹](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)中，DeepSeek 有 55/576 条、Gemini 有 14/127 条出现过工具错误。其中 3 条 SWE 轨迹在最后一次工具报错后直接提交答案。

| 模型 | 样本 | 工具报错次数 / 调用次数 |
|---|---|---:|
| DeepSeek | [`9a0ae59c7dab`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L578) | 7 / 76 |
| DeepSeek | [`d34845148ba6`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L603) | 2 / 53 |
| Gemini | [`9e1938e98132`](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L122) | 11 / 123 |

三题均通过官方测试，工具调用和返回正确配对。建议保留入选结果，分析工具恢复能力时单列这三条。
