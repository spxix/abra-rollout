# Task-28 下一版蒸馏数据集接入实测

**已逐项核查全部 25 个来源。可从 11 个来源选取 7,295 道尚未派发的独立题。** [可用索引摘要](../../abra-experiments/task-28-next-data-integration/available/5f1817b60726cbf0af4068a87085a3efe9b1506a9617bcd7ed878fbf7859846c.json)的 `relative_path` 指向本机受限索引，`index_sha256` 用于[批次初始化](../../general-rollout/README.md#跨批采集入口)。以[实验说明](../../abra-experiments/task-28-next-data-integration/README.md)的 [剩余题生成器](../../abra-experiments/task-28-next-data-integration/available.py) 按需选择分项。后续批次一旦预留题目，需从同一工作区重新生成余量。

14 项完成小批，其中 12 项有轨迹入选。Geometry3K 已用完，ORBIT-20K 和 ScienceWorld 未产出合格轨迹。另 11 项在材料、隔离或环境验收阶段停止，见[逐源原因](#暂不派发的-11-个来源)。

建议将财务计算和通用检索分开取样。HotpotQA 占可用余量的 74.1%，FinQA 可单列 484 题。其他类按下表余量和已验证行为选用。本次仅用 DeepSeek V4.1 Flash 1214 检验可行性，未发起大规模采集。正式教师另定。每项 1 至 3 题的得分只用于判断链路和训练交付能否贯通，不能用来比较题源难度或正式教师质量。

## 小批结果

14 项实跑，冻结 37 题，已判 37 题，未决 0 题，协议满分 29 题。29 条通过训练资格，整轨筛选剔除 0 条，29 条经独立读取器复核后入选。8 题失分中，目标未完成 3 题、答案不符 3 题、约束违反和测试未通过各 1 题。已派发题含失分题全部扣除。7,301 道未派发题中有 6 道暂存，故可用索引收录 7,295 道。

| 来源及逐题证据 | 实取 | 入池 | 未派发 | 首次满分 / 已判 / 固定分母 | 入选 | K3 整轨 / 监督 tokens | 作答秒 / 排队毫秒 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [FinQA](../../abra-experiments/task-28-next-data-integration/checks/finqa.outcomes.json) | 6,251 | 487 | 484 | 3 / 3 / 3 | 3 | 5,357 / 2,078 | 58.5 / 406 |
| [HotpotQA](../../abra-experiments/task-28-next-data-integration/checks/hotpot.outcomes.json) | 90,447 | 5,410 | 5,407 | 1 / 3 / 3 | 1 | 4,081 / 3,037 | 103.0 / 469 |
| [ORBIT-20K](../../abra-experiments/task-28-next-data-integration/checks/orbit.outcomes.json) | 20,147 | 1 | 0 | 0 / 1 / 1 | 0 | 0 / 0 | 62.0 / 189 |
| [ClassicalMechanicsV1](../../abra-experiments/task-28-next-data-integration/checks/mechanics.outcomes.json) | 1,335 | 330 | 327 | 3 / 3 / 3 | 3 | 8,601 / 7,575 | 107.4 / 355 |
| [PhysReason](../../abra-experiments/task-28-next-data-integration/checks/phys.outcomes.json) | 1,200 | 8 | 5 | 3 / 3 / 3 | 3 | 34,465 / 32,381 | 345.4 / 449 |
| [ScienceWorld](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.outcomes.json) | 1,464 | 9 | 6（暂存） | 0 / 3 / 3 | 0 | 0 / 0 | 508.3 / 343 |
| [SAND-Math](../../abra-experiments/task-28-next-data-integration/checks/sand_math.outcomes.json) | 500 | 284 | 281 | 3 / 3 / 3 | 3 | 6,236 / 5,736 | 40.3 / 583 |
| [MathConstruct](../../abra-experiments/task-28-next-data-integration/checks/mathconstruct.outcomes.json) | 153 | 12 | 9 | 3 / 3 / 3 | 3 | 29,481 / 28,960 | 196.7 / 350 |
| [Geometry3K](../../abra-experiments/task-28-next-data-integration/checks/geometry.outcomes.json) | 2,101 | 1 | 0 | 1 / 1 / 1 | 1 | 1,196 / 633 | 6.5 / 258 |
| [COLLIE-v1](../../abra-experiments/task-28-next-data-integration/checks/collie.outcomes.json) | 2,080 | 739 | 736 | 2 / 3 / 3 | 2 | 1,080 / 849 | 11.2 / 466 |
| [BigCodeBench](../../abra-experiments/task-28-next-data-integration/checks/bigcode.outcomes.json) | 1,140 | 22 | 19 | 2 / 3 / 3 | 2 | 2,175 / 1,296 | 34.2 / 565 |
| [KodCode-V1](../../abra-experiments/task-28-next-data-integration/checks/kodcode.outcomes.json) | 484,097 | 9 | 6 | 3 / 3 / 3 | 3 | 6,275 / 4,941 | 55.0 / 609 |
| [OpenThoughts-Agent-v1-RL](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.outcomes.json) | 728 | 19 | 16 | 3 / 3 / 3 | 3 | 10,407 / 7,997 | 119.3 / 443 |
| [AppWorld](../../abra-experiments/task-28-next-data-integration/checks/appworld.outcomes.json) | 90 | 7 | 5 | 2 / 2 / 2 | 2 | 24,134 / 9,061 | 140.6 / 253 |
| **合计** | — | **7,338** | **7,301** | **29 / 37 / 37** | **29** | **133,488 / 104,544** | **1,788.3 / 5,738** |

实取按各源发布单位计，包含原始行、配置、变体或场景任务。入池按经隔离、定标及去重的母题计。每行链接包含全部抽查题的匿名 case、sample、Run、Session 和 Task 身份，另附终止、评分、用量和训练资格。[训练回执](../../abra-experiments/task-28-next-data-integration/pilots/)列出最终行数、图像和整轨筛选结果。整轨 tokens 覆盖完整上下文，监督 tokens 仅计参与损失的助手区间，未入选均计 0。

作答和排队取各题平台 `runMs` 与 `queuedMs` 之和。作答输入共 690,558、输出 168,494 个网关 tokens，独立定标、判分和整轨筛选开销另计。网关未提供可校验账单，各来源费用均记缺测，未按 0 元计算。小批保留首次有效结果，失分没有换题或重采。

## 保留范围和八类能力

### 检索

- **FinQA 可以补财务计算。** 从 6,251 条中排除非多步数值、操作数无法回溯、页面隔离等记录。同一份报告只留一题，保留表格 296、文本 141、混合 50。[原程序重算](../../abra-experiments/task-28-next-data-integration/checks/finqa.publisher.json)与[页面定标](../../abra-experiments/task-28-next-data-integration/checks/finqa.controls.json)覆盖 487 题，空答和错值全部被拒。三次作答都有搜索和翻页，末答均通过。其证据范围是题内财报页，操作数溯源在建池时检查，分数只衡量最终数值。
- **HotpotQA 是余量最大的来源。** 每题只读搜索 10 篇文章，入池有 4,327 题桥接和 1,083 题比较，按支持文章对排同源。[5,410 道对照](../../abra-experiments/task-28-next-data-integration/checks/hotpot.controls.json)全部拒绝漏引、空答和错答。三次作答共搜索 16 次、翻页 16 次，一题同时通过答案和支持句精确匹配。另两题答案不符。首题证据正确、联合 F1 为 0.4，[冻结批次的汇总补丁](../../abra-experiments/task-28-next-data-integration/hotpot_summary.py)只补查连续指标，保留原得分，通用适配器已同步修复。
- **ORBIT-20K 验证了离线搜索和判分，未验证合格训练交付。** 20,147 条中 19,916 条带外部模型核验，排除与 HotpotQA 重合的 57 个种子后，6,367 条所引网址齐全。限短答、小型页库和多核查点后剩 911 个初选。[24 个对照](../../abra-experiments/task-28-next-data-integration/checks/orbit.publisher.json)排除 8 个来源或内容风险、3 个长文命中，13 个进入逐事实核验，只有 1 个能以附页完整支持参考答案。合成对照区分了同义答案、错答和缺引。实跑 7 次搜索、4 次翻页，答案和两个引用核查点均未通过。没有未派发题。未验证开放互联网搜索。
- **TAT-QA 暂缺财报溯源。** 现版跨报告搜索缺口仍在。对后续训练，建议给财务计算单列配额，避免通用检索占满这一类。

### 科学

- **ClassicalMechanicsV1** 的 1,075 个双公式或三公式样本中，[713 个参考程序](../../abra-experiments/task-28-next-data-integration/checks/mechanics.publisher.json)在禁网环境重复执行通过，按母题去重剩 330。等价换算全部通过，错量纲、偏差 1% 和非有限值被拒。三题末答均合格，只有一题实际调用 Python，另两题不能计为工具复核。
- **PhysReason** 从 1,200 题中取中等、困难 600 题，526 题带图，限单图剩 501，去除近图后余 494。242 个满足显式依图的文本条件，抽取 18 个做[原解回放](../../abra-experiments/task-28-next-data-integration/checks/phys.publisher.json)。3 道判为不依图，其余有 7 道出现末答或推导分歧，仅保留 8 道。原图直接输入。按各分问参考步骤数计算加权末答分，分问全对才算协议满分，另记可见推导首错。[合成对照](../../abra-experiments/task-28-next-data-integration/checks/phys.synthetic.json)的单位等价解及两种错式得到 1、1/3、2/3，首错位置与预设一致。实跑三题共七个分问全部通过，均未检出推导错误，三幅原图包含 90、310、465 个 K3 图像 tokens。
- **ScienceWorld** 按 [1.2.3 实取包](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.publisher.json)统计目标 11 类中的 1,464 个训练变体，区别于调研量。每类选一个初态重放，两类复现不一致，九类通过两次满分、空操作与跨题错配对照。[实际 45 次工具调用](../../abra-experiments/task-28-next-data-integration/checks/scienceworld.trace.json)包含 167 次状态转移，三题各有阶段奖励，末步得分为 −100、33、−100，均未达到 100。保留交互与终态判分能力，6 个未派发初态暂不放入可用索引。没有验证该来源的合格训练交付。

### 数学

- **SAND-Math** 保留唯一可解析整数末答，Math-Verify 0.9.0 [逐题对照](../../abra-experiments/task-28-next-data-integration/checks/sand_math.controls.json)通过 284 个标准答案，拒绝全部加一错答。小批三题通过。只验证末答，不能据此认定每道题都发生了换法。
- **MathConstruct** 从 153 个配置追到 135 个目标年份条目，133 个同时有出处链接。补齐发布方模板后，[110 个检查器](../../abra-experiments/task-28-next-data-integration/checks/mathconstruct.publisher.json)成功加载。30 个可检查整数列表构造，19 个通过替代构造，15 个通过针对性反例。再排除 2 个开放要求和 1 个长文命中，剩 12 个。三题提交的对象全部通过。程序检查的是构造性质，避免将原解写法当作唯一正确答案。
- **Geometry3K** 采用 InterGPS 实际 train 划分 2,101 题。全部为选择题，[仅一条带详解](../../abra-experiments/task-28-next-data-integration/checks/geometry.figures.json)。移除选项，复核 1,361 幅通过图像比对的原图。178 题有单一线段长度目标，12 组有相邻两边数据，[两题能依据图中明确的直角复算](../../abra-experiments/task-28-next-data-integration/checks/geometry.scope.json)，同构归为一题。验收直角顶点、两条边及长度、目标线段、平方和等式与数值，绝对误差上限 0.00001。[定标](../../abra-experiments/task-28-next-data-integration/checks/geometry.controls.json)接受端点和项顺序互换，拒绝只给字母、仅报数值或错误推导。唯一的实跑题按点名与等式验收通过，回读 1 张图和 633 个监督 tokens，没有余题。

### 指令与对话

**COLLIE-v1** 排除 205 个单词级样本。10 类剩 1,875 题，原文满足检查器的有 1,323 题，单处修改会失分的有 1,220 题。[定标](../../abra-experiments/task-28-next-data-integration/checks/collie.publisher.json)和去重后保留 8 类 739 题。三次作答有两次完整满足约束，一次违反约束。可补单轮结构要求。SEQUOR 和 Multi-IF 缺真实的后续用户轮，尚无多轮保持与撤销约束的训练证据。

### 算法编程

**BigCodeBench 和 KodCode-V1 可组合使用。** [BigCodeBench](../../abra-experiments/task-28-next-data-integration/checks/bigcode.scope.json) 按 Complete 接口为 65 题做标准实现、空实现和错误实现三组隔离对照，24 道标准库题中 22 道通过，41 道 NumPy 或 pandas 题原解在受限验证进程中未成功跑完测试。仅验收标准库题。小批两题全过，一题未通过测试。[KodCode](../../abra-experiments/task-28-next-data-integration/checks/kodcode.scope.json) 的 484,097 条中目标类别实有 64,249 条，覆盖 30,298 条 Algorithm 与 33,951 条 Data_Structure。限明确调用的独立函数测试后 20 题通过定标，去重剩 9 题。三题全过。两项均在归档后独立运行测试，作答阶段没有自主复测。多库协作和 CodeContests⁺ 的全量输出检查仍未覆盖。

### 终端操作

**OpenThoughts-Agent-v1-RL** 的 [728 份实际发布包](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.harbor.json)都用字节比较检查输出文件，未附 pytest，无法验证任意环境修复。限定有只读种子、无需安装、目标唯一的文本转换。在禁网 Debian 客体替代原 Ubuntu 环境，23 道对照回放与原脚本一致，按母题去重留 19 道。[57 次字节对照](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.equivalence.json)区分正确输出、空操作和尾随空白。[实跑](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.trace.json)三题分别调用 2、2、3 次命令，交付 27、75、72 字节，全部精确通过。保留命令执行与文件交付，环境故障诊断仍需另补。

### 办公

**AppWorld** 实取 [90 个训练任务](../../abra-experiments/task-28-next-data-integration/checks/compatibility/appworld.json)，30 个场景各 3 个初态。固定官方 0.2.0 数据和应用组件，补齐兼容依赖，每题独立初始化解释器及模拟数据库。只挂载该题初态和公开 API，回答结束后才注入测试。最初直接调用标准解时，[7 个场景仅 2 个全过](../../abra-experiments/task-28-next-data-integration/checks/appworld.sealed.json)。官方判分会读磁盘状态，标准解函数没有经过工具执行后的保存步骤。按真实执行路径补一次状态保存，[7 个场景全部通过且空操作均失败](../../abra-experiments/task-28-next-data-integration/checks/appworld.persist.json)。冻结的两题分别使用 16 次及 12 次工具，均通过全部两项断言。额外 5 题做离线定标、复扫与[索引追加](../../abra-experiments/task-28-next-data-integration/checks/expanded/appworld.json)，没有追加验证作答。这 5 题已用标准解通过每题 6 至 10 条断言，复杂场景的模型执行仍须观察。Spreadsheet-RL 和 OfficeRL-500 分别缺原生重算和完整渲染环境。业务状态变化与原生文件编辑应分别验收。

### SWE

**本轮没有可放行的 SWE 来源。** 三套发布环境都没有完成干净基线和提交后独立重放。现版缺少可验证提交行为的问题仍然存在，函数测试和终端文件输出不能补足该项。


## 验收与证据范围

**题源隔离。** 以[冻结评测母表](../../abra-experiments/task-28-next-data-integration/checks/evaluation.json)的 6,351 条记录为底，含 91 个受保护仓库和 30 组长文材料，累计提取 826,207 个题文窗口、6,439,218 个长文窗口。对候选题面、相关材料及参考信息按连续 13 词或中日韩 13 字匹配，结合来源边界和分项母题键去重。FinQA、HotpotQA、MathConstruct 和 ORBIT 分别因长文命中排除 5、1、1、3 条。图像额外比对 HLE、MMMU-Pro 原图与旧视觉池摘要。[注入对照](../../abra-experiments/task-28-next-data-integration/checks/injections.json)覆盖答案反推、文档复用、旧题和换参重排。

[旧池比对](../../abra-experiments/task-28-next-data-integration/checks/historical.json)覆盖 12 池、16 分项、588,766 条记录，按规范化文本、换参及词项集合检查。[逐源建池](../../abra-experiments/task-28-next-data-integration/admit.py)独立生成两遍，摘要和顺序一致才发布。登记时再核对其他新池与 38 份历史索引，复扫命中为零。[换题验证](../../abra-experiments/task-28-next-data-integration/readback.py)把实际附件交给固定版外层解析，逐源检查输入和私有参考隔离，准备入口拒绝错版来源与索引。结论限于这些窗口、摘要和任务关系规则，跨语言意译、未标注的同源改写仍有漏检风险。对无法追溯或材料无法分离的组不计增量。

**模型与交付。** [原基线及修订](plan.md)按 eval-pre 实测固定。作答、模型判分、整轨筛选均为 `ds_flash_1214_gateway` 上的 `deepseek-v4.1-flash-1214`，用途参数分开冻结。[真实工具对照](../../abra-experiments/task-28-next-data-integration/gateway/t28-affinity-tool/verified.json)覆盖流式返回、两次 Python 调用及 0、1、2 条历史思考的逐轮回传。[已知标签对照](../../abra-experiments/task-28-next-data-integration/gateway/controls.json)在实际框架触发裁判、整轨筛选三个视角及离线回放。合成作答及其复判、两份裁判对照和六次整轨视角请求共核实 12 个独立会话。三路同模可能有共同偏差，判分分歧未用于扩充题池。模型判分仅用于 ORBIT 与 PhysReason 的语义内容，其他题按计算、程序、约束或模拟环境断言复判。

训练回读检查完整交付、协议满分、可回源、K3 整轨不超过 400,000 tokens、思考回传和工具成对，再走 whole-v1.1。逐条重算消息顺序、图像和助手监督位置。抽查可直接按表中分项的 `samples` 数组联查 [工具与会话明细](../../abra-experiments/task-28-next-data-integration/trace_audit.py)，例如 HotpotQA 第一题的支持句正确且末答错误，和第二题的两项全对形成对照。37 份有效作答均以 `stop` 结束。共核对 140 次成功请求、673 条逐轮重传的历史思考、130 次工具往返，工具错误 0 次。37 个作答会话和 4 个语义判分会话互异。整轨扫描未触发额外模型复核，三视角实际调用的证据来自保留和剔除对照。

**故障处理。** [AppWorld 首次请求](../../abra-experiments/task-28-next-data-integration/checks/7b7dc150-2d46-4553-a888-95d5d01389b7.incident.json)的所有 12 次 HTTP 尝试均返回 503，四轮错误占位，没有有效回答或工具动作。核对空回答摘要、终态和[网关恢复对照](../../abra-experiments/task-28-next-data-integration/checks/gateway-recovery.json)后，按同一清单续跑。原包保留，单独记录[失败归档释放](../../abra-experiments/task-28-next-data-integration/outage.py)。[OpenThoughts 首次初始化](../../abra-experiments/task-28-next-data-integration/checks/openthoughts.startup.json)在镜像用户 1001 创建工作区时权限不足，模型及工具调用均为 0。恢复时仅更改初始化身份，受限命令仍以 65534 执行。[前后对照](../../abra-experiments/task-28-next-data-integration/guest_recovery.py)验证输入差异，三题顺序和清单摘要保持原值。两次无效尝试均单列，未加到首份有效作答的耗时或分母中。

**运行与资源。** 2026-12-21 13:54 UTC 在 eval-pre [按回执逐个回查](../../abra-experiments/task-28-next-data-integration/checks/operations-2a380e514c30.json) 72 个 Run，包括网关对照 4 个、独立环境与定标 20 个、小批作答 39 个、独立测试 9 个。71 个平台完成，1 个原基线网关配置被拒。平台完成的 39 个作答尝试包含上述两次无效尝试，分别耗时 51.1 秒和 14.5 秒。所有自有 Run 均已终止，14 批配额归零、模板未变，无自有待清理项。共享快照有 1 个存量沙盒，未删除资源。

受单题分片和首题门禁约束，作答上限为 1，独立验证上限为 1。[控制器采样](../../general-rollout/core/timing.py)按相邻事件时长加权，14 批可观测时长合计 1,436.0 秒，作答、验证分别保留 474.5、138.3 槽秒，可见运行 532.3 槽秒、排队状态 362.9 槽秒。作答剩余 961.5 槽秒处于分片尾段，可派发却空闲为 0。各项口径有重叠。事件间隔超过中位数三倍的 3,754.7 秒排除在统计外，另有排队状态缺测 249.9 秒、轨迹缺测 92.0 槽秒。平台实际排队耗时见上表，不能从控制器快照推断整批吞吐。

**版本复核。** [目录回读](../../abra-experiments/task-28-next-data-integration/checks/catalog.json)确认旧 12 池绑定不变，14 个新增池实读 7,338 题，包含原验证视图 7,333 题和追加的 5 个办公场景。旧 AppWorld 两题仍按原偏移可读。框架回归 134 项通过。按来源限量选择时，已用 2 道 FinQA 和 1 道 HotpotQA 做纯本地索引校验。完整余量索引按每个来源首题及余题各一片模拟分配，22 片覆盖 7,295 题，未预留或派发新题。

## 暂不派发的 11 个来源

下表各项均完成原始材料或发布包的实取检查。每项本次入池、派发、入选和监督 tokens 都是 0，未发生作答计费。未进入判分的来源没有通过率，待核实的净增量也不能用原始行数代替。各行链接提供版本、数量或复现实测记录。

| 来源 | 实取与复用检查 | 停止条件与恢复所需证据 |
|---|---|---|
| [SWE-Gym-Verified](../../abra-experiments/task-28-next-data-integration/checks/compatibility/swe_gym.json) | 1,087 条复核记录筛出 419 条，全部与 2,438 条原任务映射。416 条有镜像摘要，140 条有反例测试。382 条同时有修复和回归测试。 | [发布方运行器](../../abra-experiments/task-28-next-data-integration/checks/swe_gym.harness.json)还需重建题目修订、测试挂载、补丁与结果解析。34 题改了题面，32 题删了回归项。现有镜像不能直接套用 DeepSWE 验证文件，缺干净基线和只改测试的负对照。 |
| [FeatureBench](../../abra-experiments/task-28-next-data-integration/checks/feature.harness.json) | 200 题中排除 fastapi 全仓 2 题和内容隔离 16 题，182 题可定位测试命令，153 题有两套测试。 | 需要先移除功能再从干净提交收取增量。[实测](../../abra-experiments/task-28-next-data-integration/checks/patch_contract.json)提交模式不能与作答前重建钩子同用。81 份补丁自身已超过初始化命令预算，小补丁也须重新建立不可见历史的干净仓库并回放回填对照。 |
| [SWE-smith](../../abra-experiments/task-28-next-data-integration/checks/smith.harness.json) | 50,137 条中两种目标生成法有 19,814 条。排除空缺 14,550 条及隔离 159 条，5,105 条含两组测试和补丁。 | 仓库级镜像仍需逐题注错、清除原实现历史、冻结新提交并恢复测试。工作树差异会混入注错修改，无法核实空提交边界。需另接官方测试及解析流程。 |
| [Endless Terminals](../../abra-experiments/task-28-next-data-integration/checks/endless.harbor.json) | 1,000 条中 975 条符合隔离网络范围，完整测试与奖励脚本均在。975 份配方均需装包，未提供可直接固定的题目镜像。 | [既有 TMax 入口](../../general-rollout/benchmarks/tmax/)无法直接使用这些配方。先要在 amd64 重建 975 种环境中的选定子集，再验证初态、命令和终态。原架构上的验证不能移用。 |
| [TermiGen](../../abra-experiments/task-28-next-data-integration/checks/compatibility/termigen.json) | 3,566 个完整 Harbor 包，有 3,556 份不同配方。类别和标签不能区分目标域。关键词得到的 926 个候选均需装包。 | 未发现可直接引用的成品环境，3,566 包均缺标准解脚本。除构建外还需要独立建立正例并确认测试真的覆盖目标。仅有 pytest 和奖励文件无法定标。 |
| [TAT-QA](../../abra-experiments/task-28-next-data-integration/checks/compatibility/tatqa.json) | 2,201 组表文，13,215 个问题。原始记录没有发行人或文件名。250 组有疑似发行人及年份的词面线索。 | [补查正文和 TAGOP 版](../../abra-experiments/task-28-next-data-integration/checks/tatqa.location.json)仍没有确切财报定位。不能用猜测的同年公司名核销与长文评测、旧财报池及 FinQA 的报告级重合。保留材料待取得报告映射。 |
| [SEQUOR](../../abra-experiments/task-28-next-data-integration/checks/compatibility/sequor.json) | Everything 的 200 组均有完整 50 轮，首问互异。合成 50 轮经实际读取器只还原 1 个用户轮和 50 个助手轮。 | 缺逐轮注入、旧约束撤销、压缩后续答及监督边界。拼成一条长提示会改变任务。 |
| [Multi-IF](../../abra-experiments/task-28-next-data-integration/checks/compatibility/multi_if.json) | 总计 4,501 条，中文 454 条完整，首问去重 420 条。3 轮对照只还原 1 个用户轮和 3 个助手轮。 | 同样需要改造会话及训练读取流程。后两轮无法独立验证，停止逐轮判分接入。 |
| [CodeContests⁺ HQ](../../abra-experiments/task-28-next-data-integration/checks/contests.runtime.json) | 实取 39 分片的元数据、筛选列及检查器。11,690 题中 10,405 题满足正误各十份，5,933 题满足双 0.9。最小分片的测试输入、输出分别取前 1 MiB 验明可读。 | 无页索引。批量设为 1 仍请求整列 2,251,778,659 字节，开发机探针在 64 MiB 处主动停止。[5,933 个检查器](../../abra-experiments/task-28-next-data-integration/checks/contests.checkers.json)均依赖 C++ testlib，验证镜像缺编译器。还缺全测分流、编译及多程序对照，未宣称已取得全部测试。 |
| [Spreadsheet-RL](../../abra-experiments/task-28-next-data-integration/checks/compatibility/spreadsheet.json) | train_hermes 的 5,925 份题面、初稿及目标配对完整，初稿与目标均不同。发布方依赖 Windows Excel COM 原生全量重算。 | [沙盒实测](../../abra-experiments/task-28-next-data-integration/checks/environment.json)没有 Excel 或 Wine。现有 Linux 环境不能验证 Excel 的公式、重算后区域与旁项不变。缓存值对比会接受静态填值，未采用。 |
| [OfficeRL-500](../../abra-experiments/task-28-next-data-integration/checks/compatibility/office_rl.json) | 525 个训练任务，Word 和 PowerPoint 各 175 个，350 对文档包有效，涉及 355 种规则。实取[发布方依赖和 LibreOffice 发行包](../../abra-experiments/task-28-next-data-integration/checks/office.environment.json)。 | [目标沙盒加载探针](../../abra-experiments/task-28-next-data-integration/checks/office.load.json)缺 24 项外部动态库，程序退出 127。仅验证了提取的核心文件。替代镜像只核实清单。缺完整渲染、字体及重存一两次后的正反对照，暂时保留为环境缺口。 |

**环境边界。** 三项 SWE 分别读取了代表镜像的清单和配置，压缩量约 5.56、10.18、1.42 GB。没有把检查镜像清单算作启动成功。[提交契约对照](../../abra-experiments/task-28-next-data-integration/patch_contract.mjs)验证了普通提交及工作树模式的区别。现有内网同步可复用成品镜像，分析机有 crane，禁网客体缺 Docker、Podman 和 Apptainer。两项终端构建及三项 SWE 都需要另行验收环境制作或官方运行器，超出本轮局部改动范围。各项的 [版本摘要](../../abra-experiments/task-28-next-data-integration/sources/)和[镜像证据](../../abra-experiments/task-28-next-data-integration/checks/images/)单列保留。
