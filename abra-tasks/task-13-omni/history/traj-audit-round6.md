# Task-13 第六轮轨迹质检

| 问题 | 对本轮结果的影响 | 处理意见 |
|---|---|---|
| [1. TMax 和 SWE-rebench 的测试异常](#tmax-和-swe-rebench-的测试异常) | 2 题未决，另 1 题日志为空但判分有效 | 已结案，维持现有归档方式，未决轨迹不入选 |
| [2. Gemini 七次服务中断](#gemini-七次服务中断) | 6 题未决，1 题因空补丁计零 | 正式采集前向服务方核对超时上限、重试次数及实际扣费 |
| [3. DeepSeek 平台调用数比本地多四次](#deepseek-平台调用数比本地多四次) | 差额涉及 2 题，不影响成绩或入选名单 | 用量以平台记录为准，结束专项排查 |
| [4. 三条 SWE 轨迹在工具报错后直接提交](#三条-swe-轨迹在工具报错后直接提交) | 三题均通过官方测试，三条轨迹均入选 | 保留三条轨迹，不增加筛选条件 |
| [5. 部分正常回合缺少思考内容](#部分正常回合缺少思考内容) | 按现行规则，DeepSeek 多入选 66 条，Gemini 名单不变 | 已结案，允许部分正常回合没有可见思考 |

## TMax 和 SWE-rebench 的测试异常

两组模型在 TMax 和 SWE-rebench 各作答 60 题次，共 120 题次。其中 2 题因测试未能执行而保留未决，均来自 DeepSeek。

- **TMax** [`9281c24b8ef6`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L647) 在收集测试用例时因 `ChildProcessError` 中断。脚本虽给出零分，但没有执行任何测试用例，复核后改列未决。
- **SWE-rebench** [`31be483f86d6`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L591) 在断网环境中用 Cargo 下载依赖失败。官方日志和结果文件均无测试执行记录，无法判定作答是否正确。

DeepSeek 的另一道 TMax 题 [`94adb7c549c5`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L639) 测试日志为空，但脚本正常退出并给出满分。[该项协议](datasets-round6.md#tmax)不要求提供 pytest 摘要，保留满分和入选结果。

**维持现有归档方式，按现行规则结案。** 测试异常导致无法判分时，样本保留在原分母中，记为未决，不入选训练集。接受由此造成的少量采集损耗，不重采，也不为重放测试额外保存工作区快照或模型补丁。

## Gemini 七次服务中断

Gemini 的 110 道公开题中，6 题在等待约 1,800 秒后收到上游超时错误，另有 1 道 OfficeQA 题 [`399098e443d2`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L72) 遇到服务错误。其中 5 道超时题和这道 OfficeQA 题均未取得有效交付，保留未决。另 1 道超时的 DeepSWE 题 [`562b4059500f`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L100) 已归档的补丁为空，按协议计零。

2,208 次普通请求中，只有这 7 次缺少 token 计数。客户端单次请求超时为 3,600 秒，Provider 和 Agent 均已关闭自动重试。Wrapper 服务端仍使用默认重试设置。

**正式采集前需向服务方核实超时和扣费情况。** 确认约 1,800 秒的[上游超时限制](../gemini-1800s-timeout.md)能否调整，逐笔核对这 7 次请求的服务端重试次数、失败和重试的计费规则及实际扣费。估算采集成本时，缺失的用量不能按零计算。

## DeepSeek 平台调用数比本地多四次

[平台记录](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/assessment-f601ff5ff74518b402cdea399f1a0ba4dae0523b1a6bb2492678ff97644571e0.json)共 19,692 次调用。本地有 19,648 次普通请求和 40 条上下文压缩记录，合计 19,688 条。DeepSeek 共作答 1,312 题，只有两题存在差额。

- **OfficeQA 多 3 次。** [`63a5a41ec753`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L353) 的平台记录比本地多出 174,327 个输入 token 和 39,321 个输出 token。
- **DR Web 多 1 次。** [`1e8ef545180f`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L865) 的平台记录包含一次错误，两边的 token 总数一致。

**用量以平台记录为准，结束专项排查。** 差额占平台调用数的 0.02%，可能与压缩摘要或失败请求的计数方式有关。现有记录不足以逐次归因，也没有发现重复作答或轨迹丢失。保留原成绩和入选名单。

## 三条 SWE 轨迹在工具报错后直接提交

[入选轨迹](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)中，DeepSeek 有 55/576 条、Gemini 有 14/127 条出现过工具错误。其中 3 条 SWE 轨迹在最后一次工具报错后直接提交答案。

| 模型 | 样本 | 工具报错次数 / 调用次数 |
|---|---|---:|
| DeepSeek | [`9a0ae59c7dab`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L578) | 7 / 76 |
| DeepSeek | [`d34845148ba6`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L603) | 2 / 53 |
| Gemini | [`9e1938e98132`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/gemini-07c2cdd1c54998c45e0d410a31bff321680e266c53dbcde910cf49e3668ed2c7.jsonl#L122) | 11 / 123 |

**保留三条轨迹，按现行规则结案。** 三题均通过官方测试，工具调用与返回正确配对。最后一次工具报错不足以判定作答失败，不增加筛选条件。分析工具报错后的恢复能力时，可将这三条单列。

## 部分正常回合缺少思考内容

DeepSeek 的 1,312 条轨迹中，134 条在正常助手回合缺少可见的 `thinking`，均使用过工具。另有 32 条仅在系统追加的错误回合缺失。Gemini 的 270 条轨迹中，8 条仅在错误回合缺失，2,199 个正常回合均有可见思考。

原规则要求每个助手回合都有思考内容。DeepSeek 的 800 道训练题中，66 条满分轨迹仅因此落选。例如，SWE 样本 [`642817895521`](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/deepseek-7ed22e6c474d98f23e3aeca4120f00038eb7d0bd49f78f56778837012335683a.jsonl#L563) 的 12 个助手回合中有 2 个未返回可见思考。[离线重选](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)后，这 66 条全部入选，DeepSeek 从 510 条增至 576 条，Gemini 仍为 127 条。两组成绩均未改变。

**思考缺失专项已结案，无须等待服务侧修复。** 模型可能在部分回合跳过思考，现有证据不足以认定 DeepSeek 服务故障。保留首次作答，不重采、不补写，继续分别统计正常、报错和截断回合的缺失情况。

[现行筛选规则](brief-round6.md#rollout-前后固定筛选规则)允许部分正常回合没有可见思考。整条轨迹须至少有一个助手回合包含非空思考。已返回的思考内容如有遮蔽、截断或丢失，整条轨迹仍不入选。
