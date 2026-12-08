# 五维前沿基准首行评测

**七项均有明显提升空间。** `deepseek-v4.1-flash-1017` 已完成全部 **2,309/2,309** 题（零排除、零未解决基础设施缺测），其中原排除的两道 DeepSWE 题已沿用同一正式提交与协议补跑归档并通过独立干净 FC 判分。[归档复核](../../abra-experiments/task-5-frontier-bench/operations/archive-audit.json)与[补跑验收](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/verified.json)逐题核验了正式原件。HLE-Diamond 的知识分区仅 16.4%，AutomationBench 有 266 题未通过全部断言。OfficeQA 放宽到 1% 容差可多通过 16 题，比较时必须对齐容差。AA 使用净分指数，各项不合并为一个准确率。跨模型区分度仍需第二个模型按相同协议验证。

[逐题结果](../../abra-experiments/task-5-frontier-bench/results.jsonl) · [校验清单](../../abra-experiments/task-5-frontier-bench/checksums.sha256) · [实测指标](../../abra-experiments/task-5-frontier-bench/operations/metrics.json) · [运行说明](../../abra-experiments/task-5-frontier-bench/README.md) · [版本与门禁](plan.md)

## 固定分母与参考成绩

| 基准 | 首行实测 | 外部参照与可比范围 |
|---|---:|---|
| ArXivMath，151 题 | 86/151（56.95%） | 基础集 59/103，六月集 27/48。上一版 V4.1-Flash 在 MathArena 六月子集为 57.64%，本轮同月为 56.25%。[MathArena 模型页](https://matharena.ai/models/deepseek_deepseek_v41_flash) |
| MathArena Apex，12 题 | 8/12（66.67%） | 上一版 V4.1-Flash 模型卡给出同项 65.6%。本轮每题采样一次，单题对应 8.33 个百分点。1017 模型卡另列的 Apex Bench v1.1 与本项题集不同。[上一版模型卡](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash/blob/314113f8a7dadb388215396ba5fbee2c610a04d6/README.md) |
| HLE-Diamond，1,000 题 | 254/1,000（25.40%） | 1017 在原版 2,500 题 HLE 无工具为 42.6%，表面差值 −17.2 个百分点。两次题集和裁判口径不同。[1017 模型卡](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017/blob/08c8657f02291e11b6f6b63e0e16014f8e748518/README.md) |
| AA-Omniscience-Public v1.1，300 题 | +4.33 | 同模型 Max 档在官方 3,000 题全集为 +0.90。本轮使用公开子集和固定同家族裁判，点差 +3.43。[官方方法](https://artificialanalysis.ai/evaluations/omniscience) · [官方成绩快照](../../abra-experiments/task-5-frontier-bench/official-references.json) |
| DeepSWE v1.1，113 题 | 85/113（75.22%） | 全量 113 题均已实测归档（111 题主正式轮 85/111 + 2 题补跑 0/2）。[1017 模型卡](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017/blob/08c8657f02291e11b6f6b63e0e16014f8e748518/README.md)为 77.0%（Mini-SWE-V2），本轮使用 Pi，差值 −1.78 个百分点。 |
| OfficeQA Pro，133 题 | 1% 容差 95/133（71.43%），零容差 79/133（59.40%） | [Databricks 技术报告表 1](https://arxiv.org/pdf/2603.08655#page=7)的全文解析语料、零容差成绩为 GPT-5.4 56.39%、Opus 4.6 54.14%。本轮零容差分别高 3.01 和 5.26 个百分点。模型、工具和联网条件不同。 |
| AutomationBench v1.0.6，600 题 | 334/600（55.67%） | 比 1017 官方 60.5% 低 4.83 个百分点。模型卡未披露工具集。本轮指定上游默认 API 工具集。[模型卡快照](../../abra-experiments/task-5-frontier-bench/official-references.json) |

MathArena 的 Apex 原始输出快照更新于 2026-09-11，六月 ArXivMath 输出快照更新于 2026-10-14，均早于被测模型的 10 月 17 日发布日。表中将上一版模型明列为参照。[Apex 输出快照](https://huggingface.co/datasets/MathArena/apex_2025_outputs/tree/5ab8263f6f0b5bf720a7accf44853fe4df3b3e5e) · [六月 ArXivMath 输出快照](https://huggingface.co/datasets/MathArena/arxivmath-0626_outputs/tree/495c9bbb7e3c84b98925e3da6e1be081adfa636b)

## 工程验证与正式计分边界

DeepSWE 第一轮只用于工程验证。正式轮重新冻结运行时、定标和作答，所有分数取自同一轮。已归档的错误答案、截断和未提交补丁保留原记录。工程轮中 51 题初始化失败，均无模型及工具调用，已按原输入定向补跑。原回执未保留 HTTP 原因，服务端日志查询受限。开发机直连突发和错峰各 110 次均成功，不能据此给原故障定性。

| 工程问题 | 处置与验收 |
|---|---|
| SDK 异常信息丢失 | 对创建请求采集状态、服务码和请求 ID，另记失败阶段、异常类型及耗时。缺失字段留空。真实 SDK 对合成 429 响应的回归通过，未保留响应正文。 |
| 判分登录环境覆盖镜像 PATH | 显式恢复原环境，验证直接及嵌套 Shell。工程轮前 38 份判分按原补丁重新核验，保留初值。 |
| 四张原版镜像已有未提交差异 | 各取两次全新实例交叉验证，固定镜像、基线与差异摘要，保留原状。其他未登记差异阻断判分。[原版差异](../../abra-experiments/task-5-frontier-bench/g2/image-baselines.json) |
| 回放进程组提前终止 | 独立进程组运行官方测试，核对退出码、奖励和逐测证据。 |
| DELETE 偶发 503 | 记录删除回执，复核归属后回查至 404。已验证判分可直接恢复，避免再次执行测试。 |
| 模板超过首屏容量 | 按游标翻页，整批核对归属、保留摘要和引用后才删除。 |
| 共享模板批次引用 | 子批从所属基准读取模板账本，逐批独立校验成绩。 |

工程轮 111 题中 86 题通过、25 题未通过官方测试，只作工程记录。42 题追加 43 次独立判分，均按原补丁哈希复核。38 份 PATH 复核中，原有 37 个有效分数全部一致，原缺失的一份恢复为有效 0 分。另四份由初始差异核验恢复。新镜像复验闭卷输入、输出和零工具约束通过，沿用 G1。[运行时验收](../../abra-experiments/task-5-frontier-bench/g2/formal/runtime/verified.json)

### 必需产物丢失与正式补跑

AutomationBench 的 `operations-1203` 首次会话完成 32 轮，记录 93 次工具调用。原实例已 404，缺少状态文件及摘要，只有通用导出错误。无法确定故障发生在读取、传输还是落盘。两次独立重建的 22 项断言均一致，但时间戳和生成标识可能不同，其他完整样本的严格重建也出现响应差异。原会话和两次重建均排除出计分。

唯一计分依据为同一冻结配置下的[正式补跑](../../abra-experiments/task-5-frontier-bench/g3/automation/scale/answers/operations-1203.json)。第 27 轮结束后取得实际状态文件，复核字节数和 SHA-256，官方判分为 1，实例回读 404。与诊断重建的分值一致，对 600 题总分的数值影响为零。

## 自动恢复与复用条件

实际 A/B 测试使用第一版可观测运行时。后续提交增加有界创建重试，未重采已完成的闭卷结果。SDK 每次调用发送一个创建请求，Harness 每次外层尝试最多创建三次。外层只在明确耗尽且无作答时按题补跑，最多两次。判分只复用原补丁。首次成功、恢复和最终成功分开核算。

在 G2、G3 正式提交上注入一次合成 429，随后故意丢弃唯一一次真实创建的成功响应。程序按创建标识和会话归属找回原实例并重连，最终核销 404。此演练不进入正式成功率。[演练与回执](../../abra-experiments/task-5-frontier-bench/g2/formal/recovery-runtime/drill/) · [一键运行、恢复与新模型适配](../../abra-experiments/task-5-frontier-bench/README.md)

首行闭卷使用 `caa0010a69126ca1e39b20ca7428b41a8b0381d0`，正式 FC 轮及唯一补跑使用 `ac43ccd3004f74e4364d658a1df271417274339b`。后续统一入口使用独立验收的 `8ce797f1813320b41c15a6f1bbb107ae06637622`。同一分支已推送，Dockerfile 未变。后续模型对比应注明导出处理版本差异。

新版本分别记录结束、导出步骤、异常类型、可得的 HTTP 状态、服务码、请求标识、大小、耗时、归档和核销。必需文件原子落盘并回读核验。传输瞬时错误最多追加两次，失败后申请最长 15 分钟恢复窗口，按实例与会话归属接续，最终核销至 404。合法空补丁可计分，工作区快照仅供诊断。

真实 FC 对状态文件和补丁分别验证成功导出及连续校验失败后从原实例取回，四项均核销。另一次选错缺 Git 的镜像，已单独核销。CI 462 的无 Key 探针与真实 Abra 合成状态导出均通过。统一入口经过 32 项回归、全部输入组装、历史配置及一份 Apex 归档判分复核。跨项补位、换配置及中断恢复有模拟覆盖，未另跑第二个模型全量实验。[新版本验收](../../abra-experiments/task-5-frontier-bench/g2/formal/export-runtime/) · [复用范围](../../abra-experiments/task-5-frontier-bench/g2/formal/export-runtime/reuse.json)

后续对兼容模型固定题库、裁判和预算，独立目录保存每轮。按项先验收首题，再依指定顺序补位，队列计入全局额度。前项待提交题耗尽后可立即为下一项分配空槽。优先观察首次成功率、恢复分母、实际创建峰值和平台排队。若换服务后吞吐下降，应分开核对推理容量、环境激活等待与 FC 创建耗时。

## 真实 Abra 创建对照

**本轮选择 A。** 两组使用相同的 110 个私有模板，均为 2 vCPU、8 GiB、禁网，初始化成功后保持 360 秒。背景实例为零。每个请求均取得请求 ID，两组无模型和工具调用，不占正式题补跑。下表耗时从 SDK 发出请求计至创建返回。发起跨度按各进程的毫秒时间戳计算，包含 B 的跨 Run 调度等待。

| 实测项 | [A 同步创建](../../abra-experiments/task-5-frontier-bench/g2/abra-creation/A/summary.json) | [B 错峰创建](../../abra-experiments/task-5-frontier-bench/g2/abra-creation/B/summary.json) |
|---|---:|---:|
| 初始化成功，HTTP 201 | 110/110 | 110/110 |
| 每秒最多发起 / 在途创建峰值 / 常驻峰值 | 110 / 110 / 110 | 9 / 11 / 110 |
| 首末请求跨度 | 0.209 秒 | 346.481 秒 |
| 创建 P50 / P95 | 1.517 / 2.249 秒 | 1.342 / 3.232 秒 |
| 完整初始化 P50 / P95，扣除同步等待 | 2.195 / 3.023 秒 | 1.975 / 3.799 秒 |
| 终态后另行核销 / 最终确认 404 | 2 / 110 | 4 / 110 |

B 将 110 题分给五个重叠 Run，每组最多 22 个，上一组出现实例后间隔至少 1.1 秒。两组成功率相同，A 更快达到目标并发。各做一次，无法据此确定服务的硬上限或追溯旧轮 51 次失败。正式调度保留 128 个作答槽位，单次放行上限取实测的 110。集中失败或持续限流触发后续错峰，已提交样本保持原 UUID。跨模型复用时应按对应模板和运行时重新核对容量、请求分布与失效率。

## 失败归因与协议差异

ArXivMath 有 65 题判错，Apex 有 4 题判错。两项均无提取失败或长度截断。ArXivMath 输出 token 中位数为 75,450，峰值为 155,683，Apex 中位数为 81,399，峰值为 104,890。两项的中位数均超过前序评测使用的 65,536 输出上限。

AA 答对 123 题、答错 110 题，另有 9 题部分作答、58 题未作答，后两类计零分。指数按 `100 × (123 − 110) / 300` 计算。AA 的一题有一次服务请求失败，Pi 与 Puck 均仅记录一次有效回答。[数学批次逐题结果](../../abra-experiments/task-5-frontier-bench/g1/math/results.json) · [AA 批次逐题结果](../../abra-experiments/task-5-frontier-bench/g1/aa/results.json) · [服务请求核验](../../abra-experiments/task-5-frontier-bench/g1/aa/provider-retry.json)

HLE-Diamond 推理 172/500（34.4%），知识 82/500（16.4%）。纯文本 208/728（28.57%），含图 46/272（16.91%）。272 张图的轨迹哈希均匹配原图，其中 26 张超过 2,000 像素。204 道选择题均成功提取，确定性核对与裁判 204/204 一致。发布方同一分区的 Kimi K3.1 Pro 参考分为 33.6%，采用 high 思考档和 128K 输出上限。本轮使用 DeepSeek 的最高思考档和 256K 上限。发布方总体榜中该 Kimi 模型为 29.5%。[HLE-Diamond 官方对照](https://lastexam.ai/blog/hle-diamond)

外层使用专享服务、最高思考档、1M 上下文和 262,144 输出上限。1,463 题均为一次有效首答、零工具、零外层补跑。合成门禁探针和两次独立题型分类请求单独统计。HLE 与 AA 使用同一专享模型裁判，思考档 medium、温度 0。与 HLE 上游示例 o3-mini 和 AA 官方 GPT-5.6 Luna 的判分存在裁判差异。网关拒绝严格 JSON Schema 后，HLE 保留官方裁判提示，另加字段类型说明并校验 JSON 对象。[配置与定标](../../abra-experiments/task-5-frontier-bench/g1/protocol.json) · [终态核验](../../abra-experiments/task-5-frontier-bench/g1/gate.json)

17 份 HLE 首答共重放裁判 20 次。首批四份无有效判定的初次裁判正文未留存，无法逐份还原初次格式异常。回放记录显示，裁判在 4,096 token 处截断时可能返回空正文。遇到该情况按原首答哈希回放，将裁判预算提高到 32,768。全部 1,300 份需裁判的首答均取得有效判定。[首批回放](../../abra-experiments/task-5-frontier-bench/g1/hle-1/judge-replays.json) · [后续预算记录](../../abra-experiments/task-5-frontier-bench/g1/hle-2/judge-replays.json)

DeepSWE 正式轮 113 题共 28 题零分：主正式轮 26 份补丁未通过测试；补跑 2 题（Run `c42c2b8f-be7e-43cc-b21f-ec75779c912f`，沿用同一冻结提交 `ac43ccd3004f74e4364d658a1df271417274339b`）中 `bandit-interprocedural-taint-checks` 通过 `p2p` 293/293、`f2p` 64/66（`tests_failed`），`pwntools-tube-multiplexing` 通过前 84% 测试后在 `TestFlowControl::test_sender_resumes_after_drain` 发生流控死锁直至 1,800 秒判分限时终止（`tests_timeout`，exit 124），两题均保留首次记录计 0 分。OfficeQA 主口径 38 题判错，零容差共 54 题判错。AutomationBench 使用默认 API 工具集，由模拟器按预计算服务白名单执行。逐题断言通过比例的均值为 83.33%，主分只统计全部通过的题。一次会话发起两次未注册调用，均逐个匹配到调度器拒绝记录，未执行。

AutomationBench 有 126 题达到第 50 轮，其中 38 题通过全部断言。117 题平台显示失败，经核对属于预算终止，实际状态导出完整，其中 34 题通过。均按原状态计分。600 题中首次取得可核验原件 599 题（99.83%），唯一丢件补跑恢复 1/1，最终 600/600。DeepSWE 的 113 份正式补丁全部可核验。[逐题核销及原因](../../abra-experiments/task-5-frontier-bench/operations/cases.json) · [补跑 2 题明细](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/results.json)

## 逐项抽查

以下均为 `eval-pre` 对应 Run 内的 sample 1。各批次回执可按 case 定位冻结输入和 Run，Session 与 Task 可定位原始轨迹。

| 基准与 case | 结果 | Session ID | Task ID |
|---|---|---|---|
| ArXivMath · `arxiv-0002` | 判错 | `ses_01M8WGV6ARW9WADB3HDRVQ1CYF` | `run_01M8WGVZQE8FW4ZR93M85RYDAR` |
| Apex · `apex-0003` | 正确 | `ses_01M8WHD55XF672TH1MGE54H827` | `run_01M8WHDV72JM2N34EXDZ5ZBH1N` |
| HLE · `hle-diamond-0001` | 判错 | `ses_01M8WFKKXPPRTWRG9FKK6QAJ7M` | `run_01M8WFMBYT7GPAM11TXVJ87PQY` |
| AA · `aa-0025` | 部分作答，0 分 | `ses_01M8WJM1CK1YZCBY3SKP21320R` | `run_01M8WJMSZQYPXTBMHG5EQM9Q7G` |
| DeepSWE 正式轮 · `abs-module-cache-flags` | 正确 | `ses_01M8XD4Y6TTWQFZHSZWHZ3GHEW` | `run_01M8XD52D9PPD2527JHJBW09D8` |
| DeepSWE 补跑 · `bandit-interprocedural-taint-checks` | 判错（f2p 64/66） | `ses_01M8Y00R7T2Y5W13YHZVBVYQPJ` | `run_01M8Y010KG7C2NRJSHXD04WBT6` |
| DeepSWE 补跑 · `pwntools-tube-multiplexing` | 判分超时（流控死锁） | `ses_01M8Y00R8F6DMEY89ED2RWEE1N` | `run_01M8Y01R598BQ15DD94CN0KG91` |
| OfficeQA · `office-1` | 两列均判错 | `ses_01M8XK5T3FCBTBRN51YGX3112S` | `run_01M8XK5Y8T8RR1RMPJCMYKD4HB` |
| AutomationBench · `sales-501` | 断言通过 2/3，主分 0 | `ses_01M8XKW5MXAA77MM4E780RJJ8V` | `run_01M8XKW82B920GG9F7C56MXQ76` |
| AutomationBench · `operations-1203` | 补跑，主分 1 | `ses_01M8XWASHPX7ZVQ340EC4SR0C6` | `run_01M8XWAXVCA2NEM9TB0CGKCYAB` |

## 分段耗时

从平台受理到批次产物核销，六题串行 Pilot 用时 37 分 32 秒，数学余量 160 题用时 28 分 50 秒，AA 余量 299 题用时 9 分 32 秒。Pilot 的 6 份首答均计入各自固定分母。[Pilot 验收](../../abra-experiments/task-5-frontier-bench/g1/pilot/verified.json) · [数学验收](../../abra-experiments/task-5-frontier-bench/g1/math/verified.json) · [AA 验收](../../abra-experiments/task-5-frontier-bench/g1/aa/verified.json)


上海时间 12 月 3 日 06:39:23 受理 Pilot，11:08:57 完成 G1 逐题终检，共 4 小时 29 分 34 秒，超过计划的 1.2～1.5 小时。HLE 四批依次执行，分别用时 46:02、44:16、32:01、58:32（分:秒），合计 3 小时 51 秒。串行批次耗时已超过原先对整个 G1 的预算。[各批次时间和 Run ID](../../abra-experiments/task-5-frontier-bench/g1/summary.json)

DeepSWE 正式扩跑从启动到核销用时 1 小时 10 分 10 秒，含最后 84 秒的模板与标签回收。110 题全部首次创建成功，实测在途创建峰值 19，每秒最多发起 10 次，常驻峰值 110。受理回执写入前，提前回放线程退出，现场按原账本恢复，未重复作答。编排器现等待 UUID 受理确认并对短暂查询故障限次重试。正式轮 26 个零分均为官方测试失败。[正式轮逐题核验](../../abra-experiments/task-5-frontier-bench/g2/results.json)

上海时间 05:33 启动盘点至 20:38 轮换验收约 15 小时 6 分，包含工程轮、对照、修复和独立验收。后续单模型耗时需按服务吞吐重新估计。G2 正式轮从首题启动到门禁通过共 1 小时 43 分 10 秒。G3 从 17:15:55 到 20:37:58（上海时间）共 3 小时 22 分 3 秒，含两次按原账本接续。扩跑从第一批受理到最后一题终态观测用时 2 小时 51 分 17 秒，731 题平均每分钟 4.27 题。334 个重叠或连续 Run 含一次补跑。修复了等待整组空槽的问题，保留已受理会话。实测占槽和活跃实例峰值均为 128，创建请求在途峰值 14，每秒最多发起 10 次。未触发降级。首行 G3 批量判分，后续入口支持逐题判分。

下表为正式计分样本的 P50 / P95，单位秒，采用向上取整的样本序位。平台会话含初始化和收尾，各列不可相加。核销列计 Harness 发出销毁请求至返回的时间，另有独立的 404 核验。

| 基准 | FC 创建 | 完整初始化 | 平台会话 | 归档 | 销毁请求 |
|---|---:|---:|---:|---:|---:|
| DeepSWE | 1.44 / 2.31 | 2.08 / 2.95 | 1474 / 2506 | 1.91 / 2.74 | 1.54 / 8.09 |
| OfficeQA | 1.25 / 1.97 | 1.75 / 2.47 | 486 / 1187 | 1.45 / 1.75 | 0.65 / 1.33 |
| AutomationBench | 0.81 / 1.76 | 1.20 / 2.19 | 1646 / 2588 | 1.65 / 1.95 | 0.53 / 0.93 |

DeepSWE 独立回放 P50 / P95 为 27.30 / 172.88 秒。OfficeQA 两批判分合计 0.096 秒，AutomationBench 两批合计 18.21 秒，均不含归档。两项模板及标签核销分别约 4.1、3.9 秒。[阶段事件](../../abra-experiments/task-5-frontier-bench/operations/events.jsonl)

## 资源状态

上海时间 12 月 3 日 22:15 终检复盘，`eval-pre` 在途 Run 和上海 FC 沙盒均为零，仅保留两个白名单模板。开发机镜像与启动基线一致。上海四仓完整保留 52、113、1、1 个原版标签，共 167 个，摘要全部匹配。补跑两题的 2 个临时模板与 4 个临时标签已全部核销，并再次完成 FC 密钥轮换（旧值 401、新值 200）。[终检](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/final-inventory.json) · [轮换核验](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/rotation/verified.json)

<!-- generated-metrics -->
## 自动核算明细

| 基准 | 得分 / 实测 | FC 首次成功 | 首次失败后恢复 | 最终创建成功 | 内部追加创建 | 外层补跑 | 判分重放 |
|---|---:|---:|---:|---:|---:|---:|---:|
| DeepSWE | 85/113 | 113/113 | 无适用样本 | 113/113 | 0 | 0 | 0 |
| OfficeQA Pro | 95/133 | 133/133 | 无适用样本 | 133/133 | 0 | 0 | 0 |
| AutomationBench | 334/600 | 601/601 | 无适用样本 | 601/601 | 0 | 1 | 0 |

FC 以每次外层作答的创建流程为分母，恢复率只统计首次失败的流程。模型分数按题计，基础设施补跑不增加分母。七项共 2,309 题已全部实测计分。
