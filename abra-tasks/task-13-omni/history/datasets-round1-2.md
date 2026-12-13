# Task-13 前两轮数据集协议与实测档案

本文保留当时的来源、许可、配置、对照和偏差，文中“本轮”指第二轮。历史链接中的程序可能已更新，精确复现使用原批快照。新任务按[当前接入说明](../datasets.md)执行。

## 读表口径

- **单轮**使用 Abra 的 `local` 后端。平台在外层容器中调用模型，无需另起作答容器。模型一次接收文字或图文，不使用工具。收回答案后，开发机通常运行评分脚本或调用模型裁判。MathArena 评分脚本在分析机上运行。只有 [DeepCoder](#deepcoder) 需要另起无网判题容器，执行模型生成的代码和隐藏测试。
- **Agentic** 允许模型多轮调用工具。历史验收各项都在云沙盒内再启动任务容器（DinD）。共享镜像可供同一数据集的多题复用，逐题镜像要匹配具体仓库或任务环境。[网络配置](#network)按任务和阶段区分，SWE-rebench 和 TMax 允许联网。
- **判分**按数据集分别实现。下文区分直接调用发布方程序、复用其模板或指标，以及项目另写的转换和异常处理。历史模型和请求参数见[运行配置](#runtime)与[裁判设置](#judge)。
- **验收**逐题核对作答、得分和导出的轨迹。样本表逐条列出首次作答。模型失分保留，裁判或环境故障单列，原件完整时只重判。平台显示完成并不能单独确认得分。评分所用的参考答案和隐藏测试由判分侧持有。需要原地验证时，作答结束后才把验证材料交给容器。

**历史轨迹归档与导出。** 以下说明用于复现旧批次。新版按[轨迹索引](plan-round6.md#轨迹索引)执行。

**轨迹归档。** [收集器](../../../abra-experiments/task-13-omni/sources.json#L790)（`backends/collect.py:226-243`）从 AgenticFS 提取用户、助手和工具返回消息，原样保留每条消息的 `content`，包括图片、已有思考块、工具参数和返回内容。归档时不改写正文、不截短，也不删除失败轮次。分文件记录的同一会话按父子关系合并，重复记录只保留一次。逐轮上下文和压缩摘要另存。思考状态由收集器标注，源端缺失的内容不补写。

本地只保存选定字段。例如消息列表不保留 `errorMessage`，平台事件日志在轨迹中只留文件摘要。原始日志仍在 AgenticFS。

**带分导出。** 判分后运行 [`rollout export`](../../../abra-experiments/task-13-omni/sources.json#L790)（`core/trajectories.py:183`），将已判分且未隔离的样本写入受限目录 `.private/general-rollout/experiments/<批名>/exports/<摘要>.jsonl.gz`。每行对应一次作答，包含轨迹、终止原因和得分。默认保留零分和负分。

**原件核对。** 导出时校验本地归档。验收时另用[回源脚本](../../../abra-experiments/task-12-scalable-rollout/verify_export.py#L84)核对样本覆盖，并将 AgenticFS 会话和事件日志的文件摘要与归档时记录的摘要比对。这一步检查源文件是否变化，未将导出消息与源消息逐字段比对。

公开评测和训练的题数含义不同。前者是后续正式单次采样的固定分母，后者是清洗后可供抽样的条数。此次只做代表验收，未跑全榜或批量生成训练数据。模型、工具、预算、抽样和裁判差异都会影响与公开榜的比较。

<a id="protocol"></a>

## 输入、工具与计分

### 模型收到的提示和工具声明

**工具声明随每轮模型请求单独发送。** 请求中的 `tools` 字段列出可调用的函数名、用途和参数格式，与用户消息分开。系统提示无需重复这些声明，也可以补充工具使用建议。

Pi 默认系统提示会列出工具及用法，例如建议用 `read` 查看文件。本轮 OfficeQA 样本的 30 次模型请求均关联同一组四项工具声明。

[提交端](../../../general-rollout/backends/abra.py)将材料作为附件交给 [Abra 运行时](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/session.ts)。运行时用 `instruction.md` 的内容替换占位请求，作为用户消息发送，按题附图。本轮自定义工具任务另用 `system_prompt.md` 提供系统提示，用 `tools.json` 提供工具声明。所有任务均关闭子代理。

**是否使用 Pi 默认系统提示，取决于是否启用 Pi 的文件和 shell 工具。** 本轮关闭了子代理，[冻结版运行时](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/session.ts#L61-L67)按以下规则选择作答提示。

- [单轮任务](../../../general-rollout/benchmarks/material.py)和自定义工具任务保留数据集的提示安排。没有单独的系统指令时，作答要求仍可写在用户消息中。运行时不会补上 Pi 的编程助手提示。
- 使用文件和 shell 工具的任务沿用 Pi 默认提示，模型会收到编程助手角色说明和当前工作目录等信息。这是 Abra 的运行时设置，OfficeQA 也使用这套提示。

下表列出历史验收中作答模型实际收到的提示和工具。新版见[作答提示与工具](plan-round6.md#作答提示与工具)。

| 任务 | 系统提示（`system`） | 模型可调用的工具（`tools`） |
|---|---|---|
| [HLE-Diamond](#hle) | 每题使用发布方同一份固定提示，要求给出解释、末答和置信度 | 无 |
| [AA-OmniScience](#aa) | 使用发布方固定模板，按题填入领域和子主题 | 无 |
| [Nemotron 科学简答](#science) | 空，保留原用户消息 | 无。新版见[科学简答分池](../datasets.md#science) |
| 其余单轮任务 | 作答系统提示为空。题面、格式要求和题图随用户消息发送 | 无 |
| [AutomationBench](#automation) | 数据集原始系统消息 | `api_search` 查找业务接口，`api_fetch` 调用接口，`base64_encode` 编码 |
| [Workplace](#workplace) | 数据集原始系统消息 | 原题逐一列出的 26 或 27 个业务函数，涉及日历、邮件、联系人等 |
| [DR Tulu 2](#tulu) | 按子集使用发布方模板生成 | `search` 检索本域语料，`webterminal` 阅读和处理离线文档 |
| [BrowseComp-Plus](#browse) | 上游无系统指令，提交时用一个换行符占位 | 仅 `search`，检索固定语料并返回片段 |
| [OfficeQA](#office)、DeepSWE、SWE-rebench、TMax | Pi 默认提示。工作目录有匹配的指引文件时才追加。OfficeQA 本轮未采用论文的完整作答指引 | `read`、`bash`、`edit`、`write` |

自定义工具任务只开放对应的函数。以 BrowseComp-Plus 为例，模型发出 `search(query)` 调用后，Abra 将查询转给任务容器中的检索服务，再把返回的片段作为工具消息加入下一轮对话。

[工作目录指引](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/sandbox.ts#L602-L609)来自内层任务容器。运行时依次检查 `AGENTS.override.md`、`AGENTS.md`、`CLAUDE.md`，只读取首个存在的文件。本轮核对上述四项共 8 条作答的首轮系统消息，均有 Pi 编程助手提示，未见追加这些文件的标记。

[文件工具](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/tools.ts)中，read 支持分段，超长结果保留开头。bash 合并标准输出和错误输出，超长结果保留尾部。edit 和 write 修改容器文件。复核某次完整输入时，应结合本批材料、运行时版本、工具定义和受限轨迹，单看发布方题面会遗漏这些差异。

### 交付物和异常计分

文本题取最后一条助手消息的正文，不拼入思考或工具参数，也不回溯较早的回答。按产物判分的任务检查补丁、终态或现场验证结果。

| 情况 | [本轮实际处理](../../../abra-experiments/task-13-omni/sources.json#L790)（`core/grade.py:25`） |
|---|---|
| 作答长度截断 | 即使已有产物也直接记 0。新版见[作答结束与判分](plan-round6.md#作答结束与判分)。裁判截断另见[裁判设置](#judge) |
| 达到步数上限 | 停止作答，不追加一轮。仅当末轮仍请求工具、正文为空，且没有已导出或恢复的必需产物时，才按步限空答直接记 0。BrowseComp 本轮属于此情形 |
| 达步限或超时，已有交付物 | 通过终止检查后按原协议判分。例如 Automation 检查终态，即使没有最终文字回答也可得分 |
| 内容过滤 | 确认内容过滤、正文为空且有错误结束记录时记 0 |
| 缺必要材料、终止冲突或判分异常 | 保留证据并审计。能用原产物复判时只重判，未决样本留在原分母 |

[汇总](../../../general-rollout/core/ledger.py)保留逐题原分和标签。全部结清后，各列百分制值为该列总分除以计划样本数再乘 100。有未决时不发布该汇总值。AA 允许负分，Office 和 IFBench 的双列分别计算。

<a id="runtime"></a>

## 实际运行配置与读数

**下表用于复现历史批次。** 各项另列覆盖值。窗口与输出上限均以 tokens 计。

实际值依据各批冻结的 runtime、日程和任务规格、[提交实现](../../../general-rollout/backends/abra.py)、AbraNext 的 acp/config.ts、general 下的 session、sandbox、guest、tools、Pi 设置及归档请求。核对了 15 批快照与样本归属。每个样本链接指向本批 checks/acceptance.json，同批父目录的 runtime.json 定位代码快照，config.json 定位调度配置。请求参数结合适配器、任务规格、脱敏指纹和平台记录判断，未直接观测服务内部实现。eval-pre 使用 wndai/task-13-omni 的 b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b，平台 revision ac7b79d002aeae0f，外层镜像摘要 2032c8f1dba73f675e42decddcd970977bbcaafc4852a47705ae74b513ee8e72。表中短摘要用于在本批清单中定位内层镜像。版本固定不能消除服务端默认参数变化。

| 配置项 | 历史实测与配置依据 | 新版要求 |
|---|---|---|
| 生成 | 主验收 DeepSeek deepseek-v4.1-flash-1017，实际发 reasoning_effort=max。未发温度、top_p、top_k、seed 和惩罚，服务值未知。每题一次，未做多数投票。验收模型和最高思考强度由项目明确指定 | [模型分工](plan-round6.md#模型分工) |
| 历史切换验收 | [首轮](../../../abra-experiments/task-13-omni/checks/switch.json)和[整改轮](../../../abra-experiments/task-13-omni/checks/alignment-switch.json)均通过 Infron 实际调用付费模型 `moonshotai/kimi-k3.1-pro`，每轮各跑 AA 和 Automation 一题。下文只统计整改轮两条对照，不替换首次分。Pi max 映射 xhigh，温度 1、top_p 0.95，指定 Moonshot 路由、无回退 | [付费模型调用](plan-round6.md#付费模型调用) |
| 单轮 | local，窗口 409,600，单次上限 262,144，图像不自动缩放。无工具，协议一次回答，未另设步数上限。整题 10800 秒。无专属容器，平台进程 UID 1001，未核实本地算力、内存、磁盘和出网限制 | [作答窗口与训练长度](plan-round6.md#作答窗口与训练长度) |
| Agentic | DinD，窗口 320,000，单次上限 65,536。各项另列整题秒数和步数。完成一次助手消息计一步，同一步可提出多个工具调用。达到步限可能拒绝末次工具。本轮未限制整题各轮合计的输出 tokens 或工具执行次数。与上游的差异见下方[作答时限与轮数](#每题作答时限与轮数) | [作答窗口与训练长度](plan-round6.md#作答窗口与训练长度) |
| 压缩和收尾 | 自动压缩开启，预留 16384，保留近期约 20000，单轮和 Agentic 压缩阈值分别为 393,216 和 303,616。还会按窗口估算下调单次输出。无通用剩余时间、累计输出或轮数提醒，无专留末轮。耗尽可中止并导出已有产物。作答、归档和建池均未按训练轨迹长度筛选 | [作答窗口与训练长度](plan-round6.md#作答窗口与训练长度) |
| 请求与工具 | 以下为配置值，实际重试次数另计。模型 HTTP 空闲超时 3600 秒，提供方客户端 maxRetries=2，Pi 另有自动重试设置（3 次、基础延迟 2 秒），受剩余时间和错误类型约束。任务沙盒启动后开始计作答时间，自定义工具服务的初始化占用该预算。shell 缺省 300 秒，可传时限，受剩余时间约束。未覆盖的 Docker 操作通常 180 秒。自定义工具经桥接，外层受剩余时间约束，未统一自动重做有副作用的调用 | [作答时限、轮数与工具调用次数](plan-round6.md#作答时限轮数与工具调用次数) |
| 容器 | 外层 UID 1001，DinD 默认 4 CPU、12288 MiB，常规内层 2 CPU、8192 MiB，无额外交换额度。DeepCoder 判题例外见本项。内层用户与网络逐项列出。来宾盘观测总量约 29.36 GiB，非各题保底。无逐题 CPU 时间、I/O、外层峰值和费用实账 | [环境与权限](plan-round6.md#环境与权限) |
| 调度 | 项目留出启动、归档与回收时间。按批最大作答加原地验证预算另加 1200 秒作 episode，独立验证至少 2400 秒。外层截止再加 3600 秒，local 至少 27600 秒。故单轮通常为 12000 / 27600，不能当成延长答题。作答槽 8、判分 16、独立验证 4、沙盒 12、裁判 4、服务 12 属调度配置，每批 1～4 条、不额外等候合批，实际还受阶段限制，公开与综合批曾从 1 分别升至 6、3 | [调度恢复与收尾](plan-round6.md#调度恢复与收尾) |

**样本表。** 固定 12 条公开和 28 条训练，另有 Science 两题和 Kimi 两条。按批内从 0 起的序号定位，均为首次产物。秒列依次为容器作答区间、平台累计模型耗时、平台运行耗时，后两者不能相加。local 缺独立作答钟。输入和输出为平台逐请求累计用量，输入含重复历史，不能等同窗口或训练长度。中止末包可能漏报。上限为请求实际值或范围。工具列按提出次数和返回错误次数列示，含拒绝执行和普通命令失败。资源列为内层 cgroup 峰值 MiB、来宾最少余盘 GiB，可能包含原地验证。破折号表示不适用或无记录。IFBench、MMMU、DeepMath、IFEvalG 共用验证器另设地址空间 2 GiB、CPU 软硬限 50 / 55 秒。无单独读数的程序判分耗时、资源和实际重试次数均缺测。已确认的模型错误和协议规定的空答按原规则计分，未决不作零分。

复算时按验收文件中的样本身份定位同批逐题记录。作答用量取 `answer.json` 的 `artifacts.usage`，平台运行时间取 `artifacts.timing.runMs`，逐题评分字段见 `score.json`。验收文件的 `prompt_tokens` 按响应事件记录，公开批 Automation 和 BrowseComp 的末值各重复出现一次，直接求和会分别多计 197,810 和 300,286。

真实样本均未发生压缩。另三条强制续写探针只验证窗口调整和压缩，不进入 Arena 或其他真实分母。两个 320000 探针的请求上限最低分别降到 28789、4895，前者压缩一次。本轮 409,600 窗口探针在独立快照中临时让带工具任务使用单轮窗口，上限最低 28269，压缩一次。该覆盖未进入常规配置。验收样本少，模型、题型、工具和截止条件不同，不据此估计正式 Teacher 的耗时或并发。

<a id="network"></a>

### 任务容器的网络配置

本轮 SWE-rebench 和 TMax 允许联网，表中其余任务的内层容器断网。联网表示允许访问外网。上游只规定检索范围或工具时，另列是否查到容器网络要求。

| 任务 | 上游要求或默认行为 | 本轮实际设置 |
|---|---|---|
| SWE-rebench | **默认允许联网**。[任务模板](https://github.com/SWE-rebench/SWE-rebench-V2/blob/c24af324a648fe21673b253f628e42b5d596040f/lib/harbor_tasks/task_files.py#L126-L139)未指定网络，沿用 [Harbor 默认值](https://github.com/harbor-framework/harbor/blob/2bcc934e30ef8f722d648b291c7e8a23449c4901/src/harbor/models/task/config.py#L253-L258) | 作答和原地判分均联网 |
| TMax | [任务配置](survey-round3.md#逐题环境与网络)显式允许联网 | 作答和原地判分均联网 |
| DeepSWE | [113 份任务配置](survey-round3.md#逐题环境与网络)均要求作答和判分断网 | 作答和独立判分均断网 |
| OfficeQA Pro | 公报可离线检索。[论文表 1](https://arxiv.org/pdf/2603.08655#page=7)另提供网页搜索工具，供查询外部数据 | 作答容器断网，提供本地公报，无网页搜索工具 |
| BrowseComp-Plus | [论文主评测](https://arxiv.org/pdf/2508.06600#page=7)检索固定语料，未查到强制容器断网的要求 | 作答断网，搜索本地索引 |
| DR Tulu 2 | 使用各子集配套语料和检索服务，未查到强制容器断网的要求 | 作答断网，检索和阅读均在本地完成 |
| AutomationBench | 使用模拟业务接口，未查到强制容器断网的要求 | 作答断网，导出状态后在容器外判分 |
| Workplace | 使用模拟业务接口，未查到强制容器断网的要求 | 作答和原地判分均断网 |
| DeepCoder | 未查到上游要求判题容器断网 | 单轮作答无内层容器，独立判题断网 |

网络限制只作用于对应的内层容器。外层程序仍可调用作答模型，容器外的评分程序也可调用裁判模型。

### 每题作答时限与轮数

**只有 DeepSWE、SWE-rebench 和 TMax 直接读取上游逐题时限。** 下表列出本轮所跑题目的值。单轮任务沿用 Abra 默认时限，其余时限由适配器设置，未找到对应的上游规定。

整题计时包括等待模型和执行工具。模型每回复一次算一轮，一轮可以调用多个工具。时间或轮数先用完就停止，不追加一轮提交答案。“不限”表示没有单独的轮数上限。

| 任务 | 上游依据 | 本轮每题时限 | 本轮最多轮数 | 工具与验证 | 平台 episode / deadline（秒） |
|---|---|---:|---:|---|---|
| 所有单轮 | 一次作答 | 3 小时（Abra 默认） | 1 | 无工具，DeepCoder 另起任务验证 | 12000 / 27600 |
| [OfficeQA Pro](#office) | 未查到统一时限或轮数 | 1 小时 | 不限 | 文件与 shell | 4800 / 8400 |
| [Automation](#automation) | 发布方示例用 50 轮 | 1 小时 | 50 | API 搜索、调用、Base64，状态导出限 32 MiB | 4800 / 8400 |
| [DeepSWE](#deepswe) | 逐题读取 `agent.timeout_sec` | 3 小时 | 不限 | 文件与 shell，另起任务验证 | 12000 / 15600 |
| [BrowseComp-Plus](#browse) | 发布方示例客户端默认 100 轮 | 2 小时 | 100 | 仅搜索 | 8400 / 12000 |
| [SWE-rebench](#rebench) | 逐题读取 `agent.timeout_sec` | 50 分钟 | 不限 | 文件与 shell，原地验证 2400 秒 | 6600 / 10200 |
| [TMax](#tmax) | 逐题读取 `agent.timeout_sec` | 10 分钟 | 不限 | 文件与 shell，原地验证 300 秒 | 2100 / 5700 |
| [Workplace](#workplace) | 未查到统一时限或轮数 | 1 小时 | 不限 | 业务工具，动作导出限 32 MiB，原地验证 180 秒 | 4980 / 8580 |
| [DR Web、Finance 和早期 Science](#tulu) | 上游训练限 151 轮、150 次工具执行，本轮只沿用轮数 | 1 小时 | 151 | 搜索与文档终端 | 4800 / 8400 |
| [DR Science 延时补验](#tulu) | 同上 | 4 小时（历史补验值，[新版安排](plan-round6.md#dr-tulu-2)） | 151 | 搜索与文档终端 | 15600 / 19200 |

原地验证与作答共用容器，单独计时。最后一列是平台调度时限，包含启动、验证或归档等预留时间，不延长作答。本轮没有固定预算提醒。公开题按冻结评测协议选取，未送入训练母题分类器。

**历史累计限制。** 以下两项均未采用上游的累计输出上限。新版见[作答预算](plan-round6.md#作答窗口与训练长度)和[轮数与工具限制](plan-round6.md#作答时限轮数与工具调用次数)。

- [BrowseComp-Plus](#browse) 的示例客户端默认每题各轮合计最多输出 10,000 tokens。
- [DR Tulu 2](#tulu) 的训练配置限制每题合计输出 131,072 tokens，最多执行 150 次工具调用。[本项目](#tulu)保留每题 151 轮上限，不另限累计输出或工具调用总次数。

文件与 shell 指 read、bash、edit、write。平台按本次题数设 concurrency，每题一个样本。DinD 按摘要拉取，拉取超时 600 秒。AbraNext 的 general/dind.ts 统一覆盖入口为 /bin/sh，执行 sleep infinity 保持容器，再按任务目录和用户运行命令。镜像原 ENTRYPOINT 和 CMD 不会自动运行，依赖启动脚本的服务要核对实际初始化。没有额外统一清场或非 root 限制。通用 Python 验证器已移除旧的网络拦截。验证器所在机器的网络可达性未逐项测量。

<a id="judge"></a>

## 裁判共用设置

**下表对照上游与历史裁判设置。** 新版统一按[裁判配置](plan-round6.md#裁判配置)执行。仅表中任务使用 LLM 判分，训练母题预筛另计。未列出的上游参数尚未核实。

- **本轮请求。** 裁判独立调用 DeepSeek，与主验收作答模型同型号。温度为 0，未传 top_p、top_k、seed 和惩罚参数。思考强度为 medium 或未指定。未指定时无法确认服务实际采用的档位。
- **传输与重试。** [裁判客户端](../../../general-rollout/benchmarks/_llm_judge.py)的 960 秒是单次阻塞 I/O 等待上限。通常先非流式，遇中断或 401、408、425、429、500、502、503、504 可转流式，传输故障另计，累计失败达到 3 次时退出。格式重试一般每阶段最多 3 次含首次，同预算重发。Science 补项共用三次额度，切换短答阶段或另行恢复可再发请求，无统一整题墙钟上限。额度耗尽暂停，异常交由[判分调度](../../../general-rollout/core/grade.py)隔离。有效模型错误保留，无法取得有效裁决的题保留原分母和未决状态，只重放原答。
- **裁判输出截断。** [历史程序](../../../abra-experiments/task-13-omni/sources.json#L790)（`benchmarks/_llm_judge.py:216-222`）仍直接拒收科学简答和 DR Science 的截断结果，其他任务照常解析。拒收或解析报错时沿用原输出上限重试，每阶段通常共 3 次。仍无有效判定则保留未决，只重判原答。
- **费用读法。** 下表逐请求取归档 usage，秒数按请求到结果文件时间估算，含写盘等开销，串行可相加估成本，并发不能相加作墙钟。表中无独立思考用量、缓存结算和账单。逐请求表只统计本轮真实验收，另述历史与定标。作答表不含独立裁判消耗。

本轮 44 条真实作答产生 15 次正式裁判请求，含 Kimi 两条作答中的一次判等。合计输入 80645、输出 123742，约 1919 请求秒。Science 单题占输出约 95%、请求时间约 75%。旧批、母题分类和定标不计入该和数。

| 用途 | 锁定上游裁判和输出上限 | 本轮 DeepSeek 思考 / 每次上限 | 本轮请求数 | 另查到的首轮旧批调用 |
|---|---|---|---:|---|
| [HLE 提取兼判等](#hle) | o3-mini，4096 | medium / 4096 | 2 | Task-13 一次，907 入、200 出、6.6 秒。Task-12 另见本项 |
| [AA 四分类](#aa) | GPT-5.6 Luna medium，未核实上限 | medium / 未传 | 2 | 两次含切换，3038 入、179 出、7.7 秒 |
| [LCR 判等](#lcr) | GPT-5.6 Luna medium，未核实上限 | medium / 4096 | 1 | 一次，626 入、51 出、1.5 秒 |
| [BrowseComp 判等](#browse) | GPT-4.1，1024 | medium / 未传 | 0 | 首轮一次，见本项 |
| [科学简答判等](#science) | Gym 配置端点，未核实上限 | 未传 / 8192 | 1 | 旧协议一次，见本项 |
| [Web 提取、判等](#tulu) | Qwen3.8-27B，非思考，分阶段递增 | 均未传 / 8192 | 1+1 | 首轮 DR 批合计两次，812 入、182 出、12.3 秒，不并入新协议 |
| [Finance 提取、判等](#tulu) | 同 Web | 均未传 / 8192 | 1+1 | 未另计 |
| [Science 量表](#tulu) | Qwen3.8-27B，非思考，8192 | medium / 8192 后改 65536 | 5 | 工具定标另计 |

“未传上限”只表示适配器未指定，服务仍可限制。上表旧批列取能与结果配对的 Task-13 首轮样本请求，不含测试夹具。逐项表中的秒数和 tokens 可用于复核本轮总量。

## 公开评测速查

[公开验收记录](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json)覆盖 12 条。除 HLE 两条和暂缓项，其余各一条。记录中可按入口查到题号、样本号、Session、Task、停止原因、各列分数和实际请求。下表按用途分组。

| 数据集 | 正式范围 | 作答与专用镜像 | 判分依据 | 本轮原分 |
|---|---:|---|---|---|
| [ArXivMath](#arxivmath) | 151 | 单轮，无 | 数学末答等价 | 1 |
| [MathArena Apex 2025](#apex) | 12 | 单轮，无 | 数学末答等价 | 1 |
| [HLE-Diamond](#hle) | 1,000 | 单轮，可含图，无 | 官方提示的模型裁判 | 文字、图文各 0 |
| [AA-OmniScience](#aa) | 300 | 单轮，无 | 四分类净分 | −1 |
| [IFBench](#ifbench) | 300 | 单轮，无 | 逐约束检查，按题计分 | 宽松 1，严格 1 |
| [AA-LCR](#lcr) | 100 | 单轮，无 | 全文问答，模型裁判 | 1 |
| [MMMU-Pro](#mmmu) | 300 / 1,730 | 单轮图像，无 | 有效选项匹配 | 1 |
| [OfficeQA Pro](#office) | 133 | Agentic，离线公报检索，共享镜像 | 官方答案容差 | 主、副列均 1 |
| [AutomationBench](#automation) | 120 / 600 | Agentic，共享模拟服务镜像 | 导出终态，检查断言 | 0 |
| [DeepSWE](#deepswe) | 113 | Agentic，逐题镜像 | 已提交补丁，另起容器测试 | 1 |
| [BrowseComp-Plus](#browse) | 150 / 830 | Agentic，共享检索镜像 | 搜索后交终答，模型裁判 | 0 |
| [Terminal-Bench 2.1](#terminal) | 89，暂缓 | Agentic，逐题环境 | 原地运行任务测试 | 缺测 |

斜线前为正式子集，后为母表。三项[冻结抽样](../../../abra-experiments/task-13-omni/data/blacklist.py)均按稳定标识排序，每项以种子 `20261208` 无放回抽取。Automation 按六域各取 20，MMMU-Pro 按 30 学科各取 10，BrowseComp 全局取 150。数量与摘要见[母表和抽样清单记录](../../../abra-experiments/task-13-omni/data/blacklist.json)。

MMMU-Pro 和 BrowseComp-Plus 已按冻结清单限制取题范围。AutomationBench 在历史批次中须在[日程](../../../general-rollout/core/prepare.py)中指定清单，否则会加载全部 600 题。新版默认范围见[AutomationBench 计划](../datasets.md#automation)。训练去重仍覆盖完整母表，含未抽中和暂缓的题。

## 公开评测的单轮任务

<a id="arxivmath"></a>

### ArXivMath

考察研究型数学推理。[arxivmath](../../../general-rollout/benchmarks/arxivmath/) 合并 MathArena 发布的 `arxivmath`（103 题）和 `arxivmath-0626`（48 题），分别保留原题序。无单独系统提示。用户消息由各自 YAML 指令和 Parquet 原题组成，两者都要求用 `\boxed{}` 标出末答，前者还提醒遵守题内额外格式。标答只供判分。

[共享数学判分](../../../general-rollout/benchmarks/_matharena.py)只评末答。两份 YAML 和 Apex 均关闭严格格式解析。适配器根据配置和标答中是否有逗号启用列表处理，沿用带类型的分隔符解析，调用 MathArena 提取候选、解析标答并比较数学等价性。要求框答不意味着少写框就直接判零。未提取到答案或不等价得 0，依赖、会话完整性或判分进程异常另查。[历史重放](../../../abra-experiments/task-13-omni/checks/alignment/current/arxivmath.json)复现 83/151。旧批单题输出上限为 131,072。

锁定两份数据 f0a9cf83、dca0d771。赛事 YAML 规定提示和答案格式，未查到统一生成预算。历史验收采用[单轮配置](#runtime)。MathArena d98156fa 在分析机 Python 3.12 运行，每题闹钟 180 秒，一批最多 8 题，批超时 180×题数+30 秒，SSH 再留 15 秒，内存限制 12 GiB。跨批比较时注明实际输出上限。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #2](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 1199.6 / 1200.2 | 278 / 41979 | 262144 | 1 / 0 / 0 | stop · correct | 1 | — |

<a id="apex"></a>

### MathArena Apex 2025

考察高难数学题的精确求解。[apex](../../../general-rollout/benchmarks/apex/) 取 MathArena/apex_2025 的 Parquet train 分片全部 12 题。用户消息只在原题前加本赛要求末答入框的短指令，无单独系统提示。与 ArXivMath 共用提取、等价比较和异常处理。每题 0 或 1，单题占全组 1/12。[历史重放](../../../abra-experiments/task-13-omni/checks/alignment/current/apex.json)复现 9/12。旧的单项输出覆盖已移除。

数据 ac8a641d。赛事 YAML 无统一采样要求。继承[单轮配置](#runtime)和 [ArXivMath 的程序判分资源与时限](#arxivmath)，不调用裁判模型。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #3](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 3698.4 / 3699.1 | 124 / 83538 | 262144 | 1 / 0 / 0 | stop · correct | 1 | — |

<a id="hle"></a>

### HLE-Diamond

跨学科专家题，既有选择也有精确短答。测试集 Parquet 中 728 题纯文本，272 题带图。[hle_diamond](../../../general-rollout/benchmarks/hle_diamond/) 采用发布方系统提示，要求解释、末答和置信度。用户消息为原问题。有图时解码数据 URI，保留 MIME 类型和原始字节。

选择题和精确短答共用一套裁判，无单独的选项匹配器。裁判按 HLE 模板读取文字问题、标答和最终正文，不接收图片。主分只看 correct，yes 得 1，no 得 0。置信度用于格式校验，不参与主分。**逐题评分文件只保存 score 和 label。** 若要分析提取的末答、理由或置信度，需回到受限裁判记录。本轮两题均未单独计算置信度校准指标。

**裁判连续三次无法解析时保留未决。** 旧实现把这类故障记为零。按新口径复算历史 1,000 题，228 题正确、763 题已判零分、9 题未决，分母保持 1,000。本轮两题均收到有效否定判定，和历史未决分开记录。

数据 04eeb7ef，脚本 22ed3074。上游 run_model_predictions.py 由命令行选模型，输出默认未定，温度参数默认 0 但调用处未发送，HTTP 600 秒、SDK 重试 1 次。本轮按[单轮配置](#runtime)使用 256K 输出上限。

**裁判。** 上游 run_judge_results.py 用 o3-mini-2025-01-31，结构化输出 4096，300 秒、SDK 重试 1 次，未显式传思考、温度和 top_p。历史验收中沿用结构和上限，改用[共用裁判](#judge) medium，以 JSON 对象及附加字段指令适配接口，核验提取、解释、correct、置信度和严格标记。medium 属沿用设置，未见必须开启的对照依据。

**[历史九题](../../../abra-experiments/task-13-omni/checks/rescore-hle_diamond.json)。** 旧归档九题各三次均 length，27 次都到 4096，23 次无可用正文、4 次结构不全。合计输入 26466、输出 110592，约 2387 请求秒。重分类没有新调用。其余 991 题归档可见 940 次请求，输入 677132、输出 290227，约 6467 请求秒，含 9 次 length。题数和请求数不一一对应。未决使最终正确率可能在 22.8%～23.7%。建议先用统一裁判配置重判原答，并同时对照已判对与判错样本。单纯重复相同截断配置收益低。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 图 #4](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 4171.2 / 4171.8 | 1444 / 91503 | 262144 | 1 / 0 / 0 | stop · no | 0 | — |
| [公开 文 #5](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 4684.1 / 4684.8 | 149 / 146946 | 262144 | 1 / 0 / 0 | stop · no | 0 | — |

| 裁判对应作答 | 阶段 | 输入 | 输出 | 约秒 | 结束 |
|---|---|---|---|---|---|
| 公开 图 #4 | 判定 | 859 | 187 | 3.2 | stop |
| 公开 文 #5 | 判定 | 638 | 141 | 3 | stop |

<a id="aa"></a>

### AA-OmniScience Public v1.1

考察跨领域事实知识，也衡量模型在不知道时是否乱猜。[aa](../../../general-rollout/benchmarks/aa/) 读 CSV，把领域和子主题填入发布方系统提示，用户消息为原问题。模型交简短答案或明确表示不知道。

项目用官方四分类提示请求独立裁判。A 正确或等价得 +1，B 错误或矛盾得 −1，C 部分正确或详略不符、D 未尝试或明确不知道均得 0。本轮框架提前处理的空答和截断记零，保留原标签，不补记 D。正式平均净分为（A 数 − B 数）/ 300，百分制再乘 100。[历史重放](../../../abra-experiments/task-13-omni/checks/alignment/current/aa.json)复现 113 正、114 负、73 零。本轮[切换对照](../../../abra-experiments/task-13-omni/checks/alignment-switch.json)中 DeepSeek 和 Kimi 同题都判 B，负分随导出保留。

数据 1f9cbcec，继承[单轮配置](#runtime)。发布说明给出的裁判为 GPT-5.6 Luna medium，未查到固定超时、重试或其他采样值。历史验收的[共用裁判](#judge)沿用强度名称，模型不同，强度不可直接换算。官方模板填入问题、参考和回答，只解析 A～D，无显式输出上限。两次判分对应不同作答模型。切换到统一裁判配置时，分别检查影响净分的分歧（如 B 与 C）和只影响类别分布的分歧（C 与 D）。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #6](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 84.7 / 85.3 | 128 / 3444 | 262144 | 1 / 0 / 0 | stop · B | -1 | — |
| [infron Kimi #0](../../../abra-experiments/task-13-omni/alignment-switch-kimi-k31-pro-infron/checks/acceptance.json) | — / 30.5 / 31 | 195 / 923 | 262144 | 1 / 0 / 0 | stop · B | -1 | — |

| 裁判对应作答 | 阶段 | 输入 | 输出 | 约秒 | 结束 |
|---|---|---|---|---|---|
| 公开 #6 | 判定 | 1513 | 59 | 11.3 | stop |
| infron Kimi #0 | 判定 | 1523 | 70 | 1.5 | stop |

<a id="ifbench"></a>

### IFBench_test

考察能否同时满足多项可程序检查的写作指令。发布的 Parquet 分片名为 train，评测使用 `allenai/IFBench_test` 固定的全部 300 条。[ifbench](../../../general-rollout/benchmarks/ifbench/) 只发原提示，约束 ID 和参数随参考记录交给评分端。

[规则判分](../../../general-rollout/benchmarks/_validators.py)固定语言检测种子，按原 prompt 绑定正文。Strict 副列直接检查原答。Loose 主列对原文、去首行、去尾行、同时去首尾行四个版本，各另生成去掉全部星号的版本。**每条约束可分别在至多八种非空文本里找一个通过版本。** 两列都要求全部约束通过才得 1，分别除以 300 汇总。

[离线定标](../../../abra-experiments/task-13-omni/scoring/calibrate.py)把同一份合成回答送入全部 300 题的两套检查，覆盖 58 个约束 ID，验证了绑定和检查器能运行。未逐题设置期望分数。本轮真实题两列均通过。

数据 ed7c1245，程序 36e538d6。上游提供检查器，生成继承[单轮配置](#runtime)。本地 Python 3.12 验证进程外限 90 秒，内部闹钟 75 秒。两列保留，勿用只通过部分约束的轨迹充当全通过。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #9](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 90.7 / 91.3 | 160 / 3120 | 262144 | 1 / 0 / 0 | stop · pass | 1 | — |

<a id="lcr"></a>

### AA-LCR v1.1

考察跨长文档定位、整合和回答问题。100 题共享 30 组材料。[aa_lcr](../../../general-rollout/benchmarks/aa_lcr/) 按 CSV 指定顺序从 ZIP 取全文，以 NFC 规范化文件名，缺文或重名停止准备。作答系统提示为空，用户模板内每篇用带序号的 `BEGIN DOCUMENT` 和 `END DOCUMENT` 标界，附原问题。无检索、预摘要或预截文。

**按[新单轮配置](plan-round6.md#作答窗口与训练长度)，预计全部 100 题都能发送全文并保留 131,072 tokens 的输出上限。** [离线核对](../../../abra-experiments/task-13-omni/scoring/calibration.json)覆盖 776 次文档引用。按 [Pi 的估算方法](survey-round3.md#窗口与压缩)，输入约为 60,179～137,205 tokens。最长一题加上输出上限和 4,096 tokens 安全余量，合计 272,373，低于 400,000。新配置尚未实测。

**裁判**按官方模板比较问题、v1.1 修订标答和模型回答，不重读文档或独立核查引文。只读取 JSON 中的 `verdict`，CORRECT 得 1，INCORRECT 得 0。上游使用 GPT-5.6 Luna medium。本轮用 DeepSeek medium，输出上限 4,096。

数据版本 9a77ef56，继承[单轮配置](#runtime)。训练去重另比对按原顺序拼接的全文。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #0](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 16.1 / 16.7 | 93961 / 520 | 262144 | 1 / 0 / 0 | stop · CORRECT | 1 | — |

| 裁判对应作答 | 阶段 | 输入 | 输出 | 约秒 | 结束 |
|---|---|---|---|---|---|
| 公开 #0 | 判定 | 610 | 53 | 0.9 | stop |

<a id="mmmu"></a>

### MMMU-Pro Vision-only

考察从题图读取题干、图表和选项再推理。从 vision 测试集 Parquet 按 30 个学科各抽 10 题。[mmmu_pro](../../../general-rollout/benchmarks/mmmu_pro/) 系统提示为空，发送原图与官方 vision 推理指令。结构化选项和答案留给判分端，不另发一份可复制的文字题干。模型必须支持图像输入。

从上游脚本加载选项映射和提取函数。官方指令要求转述题图、推理并在末行给出答案字母。解析器先尝试末个 `Answer:` 后的字母，再检查正文选项标记，较长回答还可按选项文字匹配。多候选按对应标记的出现位置消歧。项目按本题实际选项范围判断，**取消上游提取失败时的随机猜测**，无有效选项得 0。训练去重另纳入同源 standard 文字题干和选项。

[选项分布](../../../abra-experiments/task-13-omni/scoring/vision.json)显示全集每题有 2～12 个选项，冻结子集只有 201 题恰为十选。[合成对照](../../../abra-experiments/task-13-omni/scoring/calibration.json)覆盖二选、十选、十二选和无法提取。本轮真实验收为一题十选，未实跑二选或十二选。

数据 0d7426df，程序 b26bdefc。继承[单轮配置](#runtime)，本地 Python 3.12 规则进程外限 90 秒、内部 75 秒。抽样和取消猜测影响公开可比性。训练的纯选择排除不适用于本评测。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #10](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | — / 18.7 / 19.3 | 1083 / 1096 | 262144 | 1 / 0 / 0 | stop · A | 1 | — |

## 公开评测的 Agentic 任务

<a id="office"></a>

### OfficeQA Pro v1

**本项评测离线公报检索与推理能力。** 使用 Pro v1 全部 133 题。模型可在断网容器中检索 697 份只读文本公报、编写脚本并计算。启动时核对公报数量，不预选证据段落。题表、标答和评分程序留在容器外。

[本轮实际输入](../../../abra-experiments/task-13-omni/sources.json#L790)（`benchmarks/office/__init__.py:30`）的系统消息使用 Pi 默认编程助手提示。用户消息在原题后追加公报路径 `/app/corpus/*.txt` 和用 `<FINAL_ANSWER>` 包住单行答案的要求。下列成绩均沿用当时的提示。

[Hermit 的公开基线](https://github.com/Infini-AI-Lab/hermit/blob/95164814ff01b6c3cdcc16b1d70f401c89432ef4/docs/recipes/officeqa_harbor.md#L79-L103)覆盖 93 道 OfficeQA Pro 题，保留 Codex 默认系统提示。它将适配离线环境的论文提示与题目合成[任务指令](https://github.com/Infini-AI-Lab/hermit/blob/95164814ff01b6c3cdcc16b1d70f401c89432ef4/examples/officeqa_harbor/utils/prepare.py#L109-L132)，作为 [Codex 用户输入](https://github.com/Infini-AI-Lab/hermit/blob/95164814ff01b6c3cdcc16b1d70f401c89432ef4/hermit/agent/base/cli.py#L1353-L1366)传入。

新版指引及离线适配见[OfficeQA 计划](../datasets.md#office)。

按题绑定标答，调用发布方 `reward.py` 两次。取最后一个完整答案标签，缺标签时检查整段正文。先检查是否只给所需答案，再按题型做文本规整、单位与数量级换算、数值或有序列表比对。每列整题通过得 1。主列通常允许 1% 相对误差，副列容差为零，仍接受规则认可的等价表达。评分程序内部捕获的提取或比较异常也可能返回 0。[历史重放](../../../abra-experiments/task-13-omni/checks/alignment/current/office.json)主列 98/133。本轮一题两列均通过。

与[论文表 1](https://arxiv.org/pdf/2603.08655#page=7)比较时，注明论文中的 Agent 可使用网页搜索。[发布方统计](https://arxiv.org/pdf/2603.08655#page=3)显示，约 22% 的题涉及查询历史汇率等外部数值。离线评测保留全部 133 题和原评分规则。

数据 763a8366，奖励实现 7b9a3c15。未核实发布方强制整题时限。沿用项目 [Agentic](#runtime) 3600 秒，无步限，无网 reader。非 root 是现有环境运行条件。收分为程序比对，无独立模型判等。

内层镜像 `officeqa-pro-v1@a7ccaae7ac67`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #7](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | 1135.7 / 1121.6 / 1161.7 | 2432957 / 13329 | 65536 | 30 / 38 / 0 | stop · correct | 1 | 29.1 / 18.69 |

<a id="automation"></a>

### AutomationBench v1.0.6

考察跨应用业务操作。销售、营销、运营、客服、财务和人事六域各取 20 题。每题含系统与用户消息、模拟业务初态、可用服务信息和隐藏的目标断言。

[automation](../../../general-rollout/benchmarks/automation/) 原样发送 system 和 user。准备端根据初态、断言和工具信息计算允许服务，只把初态和服务范围交给无网 Python 3.13 模拟环境。模型用 `api_search` 查接口，`api_fetch` 查询或修改模拟状态，`base64_encode` 编码。没有 shell 或真实业务连接。[工具桥](../../../general-rollout/benchmarks/automation/bridge.py)在业务调用后保存状态，业务异常可作为文本返回给模型。结束时导出 `world_state.json`。

独立进程校验终态结构和允许服务，再用隐藏断言判分。官方部分分函数生成进程内缓存，严格成功判定读取该缓存，整体满足才得 1。**逐题结果只保存分数和标签。** 要定位哪条断言失败，需用归档终态、初态和参考断言复算。缺少可信终态时审计导出，不能凭模型自述补判。本轮 DeepSeek 达到步限后按终态得 0，Kimi 同题也得 0。[历史重放](../../../abra-experiments/task-13-omni/checks/alignment/current/automation.json)覆盖全部 600 题，与正式子集分开。

版本 4a8e1061。发布示例使用 gpt-5-mini、API 模式、50 步和最大并发 100，思考可配置。历史验收采用 [Agentic](#runtime) 配置，沿用 50 步，整题 3600 秒，无网 root，桥接受剩余时间约束。项目只使用公开题，不能据此复现私有榜。导出后在 Python 3.13 调严格评分，外限 180 秒。

内层镜像 `automation-bench-v1.0.6@d4ea9f44e4a9`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #8](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | 1881.3 / 1669.4 / 1893.9 | 4564360 / 32773 | 65536 | 50 / 114 / 1 | toolUse 步限 · incorrect | 0 | 66.7 / 20.05 |
| [infron Kimi #1](../../../abra-experiments/task-13-omni/alignment-switch-kimi-k31-pro-infron/checks/acceptance.json) | 1514 / 1224.2 / 1526.4 | 3686150 / 38072 | 56425～65536 | 24 / 156 / 0 | stop · incorrect | 0 | 67.0 / 20.05 |

<a id="deepswe"></a>

### DeepSWE v1.1

使用全部 113 题，覆盖 91 个代码仓库。模型在断网容器的 `/app` 中修改代码并运行可见测试。[适配器](../../../general-rollout/benchmarks/deepswe/)直接发送发布方的 `instruction.md`。

**DeepSWE 官方规定只收已提交的改动。** 全部 113 题的 [`task.toml`](https://github.com/datacurve-ai/deep-swe/blob/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/abs-module-cache-flags/task.toml#L30-L31) 都在 `verifier.collect` 中指定用 `git diff --binary <初始提交> HEAD` 生成判分补丁。[项目导出逻辑](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/sandbox.ts#L955)沿用这一范围。未提交的改动即使已暂存，也不会进入补丁。

全部 113 题的原始指令都要求从 main 新建分支，完成后提交全部改动。适配器不重复提醒，也不代为提交。

核对基线后，在同版镜像的独立干净容器中交给官方 `test.sh` 应用补丁、运行隐藏测试并由 `grader.py` 收分。目标失败测试应修复，原通过测试应保持通过。适配器取官方二值奖励，区分空补丁、应用失败、测试失败和超时。正分与空补丁、应用状态或测试计数冲突时保留冲突标记。环境故障可用同一归档补丁重判。[历史复核](../../../abra-experiments/task-13-omni/checks/alignment/current/deepswe.json)覆盖 113 份已有结果，含 83 个正分。本轮只在一个代表环境真实作答。

旧版运行时改写了容器登录脚本，可能改变工具搜索路径。本轮已删除该改写、相关 PATH 断言和额外的 500 步限制，沿用原镜像环境及任务时限。代表题通过。训练侧 SWE-rebench 采用原地判分，不能直接复用这里的补丁交付方式。

版本 0b9fabbb。继承 [Agentic](#runtime)，113 份 task.toml 均声明作答 10800 秒、验证 1800 秒、2 CPU、8192 MiB、存储字段 20480 MB。项目未另划等额独立盘。实测作答预算 10800 秒，无步限，无网 root。独立验证同样无网 root、2 CPU / 8192 MiB，任务预算 1820 秒含测试 1800 秒，平台 3020 / 6620 秒。明确测试超时退出 124 按协议零分，判分基础设施中断单列。

内层镜像 `deep-swe-v1.1@3a4d47f52812`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #11](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | 1257.4 / 1205.3 / 1308.8 | 2534048 / 41192 | 65536 | 42 / 55 / 2 | stop · correct | 1 | 500.9 / 16.48 |

| 独立验证 | 容器秒 | 平台秒 | 峰值 MiB | 余盘 GiB |
|---|---|---|---|---|
| 公开 #11 | 41.1 | 86.644 | 376.0 | 16.50 |

<a id="browse"></a>

### BrowseComp-Plus

考察在冻结网页语料中多轮搜索、整合证据并回答问题。[browsecomp](../../../general-rollout/benchmarks/browsecomp/) 在无网共享镜像中放置 Lucene 索引、检索程序和 Qwen3 分词器，无需模型权重。用上游无全文工具的提示，模型只见 `search`。平台要求非空系统附件，项目用一个换行占位。

题表以 JSONL 保存，按查询 ID 固定抽样，只将问题填入上游模板。每次按官方 BM25 排名最多返回五条，保留文档 ID、分数和按 Qwen3 分词器截取的开头 512 tokens，短文原样返回。提示要求最终回答包含解释、引用、短答和置信度。收分复用官方裁判提示构造和结果解析，主分取正确性。首轮双工具可取全文，不能直接比较两轮得分。

[检索对照](../../../abra-experiments/task-13-omni/images/alignment/browsecomp/checked.json)覆盖长短片段。[真实检索回放](../../../abra-experiments/task-13-omni/g1/b6a7caeaa6c5/browse-replay-lucene/result.json)对照 101 次查询、505 条命中，排名、ID、分数和片段一致。

**本轮只试跑了 1 题。** 模型在第 100 轮仍请求搜索，达到轮数上限时没有提交最终回答。系统直接记 0 分，未调用裁判。每轮可以发起多次搜索，本题共请求 102 次，实际执行 101 次。

**答案提取和判分。** 模型提交回答后，裁判会对照原题和参考答案，从整段回答中提取最终答案并判断对错。项目保留正确性和置信度，不另算引用分。旧版允许读取全文，当时有 1 条真实回答走完了这一流程，也做过[正负样例测试](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T210536.json)。改为只允许搜索后，还没有用真实回答验证这一流程。

**作答预算。** 100 轮取自[发布方示例客户端的默认值](https://github.com/texttron/BrowseComp-Plus/blob/046949032b0328319cc9a02663a759ec601d9402/search_agent/openai_client.py#L559-L563)。示例使用 GPT-4.1，累计输出默认限 10,000 tokens，每轮按余量递减，尝试次数参数为 3，未显式指定温度和思考。项目采用[统一 Agentic 配置](#runtime)，未设累计输出上限，本题累计输出 24,904 tokens。作答时限 7,200 秒，工具桥接 HTTP 超时 90 秒，容器无网，用户 UID 1001。

**裁判配置。** 上游 evaluate_with_openai.py 使用 GPT-4.1 Responses，输出上限 1,024，主路径未指定思考、温度或 top_p。历史验收的[共用裁判](#judge)使用 medium 思考，未指定输出上限。旧版那次真实判分输入 810、输出 438 tokens，约 16.9 秒。

题、语料、索引分别为 144cff8e、b27b02bc、b3f37f70，程序 04694903。内层镜像 `browsecomp-plus@a383a0a50958`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [公开 #1](../../../abra-experiments/task-13-omni/alignment-eval/checks/acceptance.json) | 563.8 / 493 / 624 | 14858767 / 24904 | 16717～65536 | 100 / 102 / 1 | toolUse 步限 · step_limit | 0 | 479.4 / 15.89 |

<a id="terminal"></a>

### Terminal-Bench 2.1（暂缓）

考察安装、调试、文件处理等终端任务。已冻结 Harbor 任务包，包含说明、环境定义和验证脚本。恢复时拟沿用每题环境、工作目录和原说明，结束后保留现场、注入测试，执行发布方 `test.sh` 并读取 `reward.txt`。标准解仅供对照。以下网络调查用于判断接入可行性，本轮没有实际启用上述作答或验证路径。

[首轮调查](datasets-round1.md#dataset-12)记录了环境依赖。[任务扫描](../../../abra-experiments/task-13-omni/runtime/terminal-b43c57b0cae4.json)覆盖的 89 题均声明允许联网，其中 82 题的验证脚本默认在线安装 uv，部分作答也要下载外部资源。受网络依赖影响，本轮没有可发布分数，89 题全部保留在去重黑名单。恢复时仍需实测下载、作答和原地判分。不能用训练侧 TMax 的成功代替本项验收。

锁定 3e235dff6880。无本轮生效作答、判分或裁判设置，无样本读数。历史网络探针不能推算整题资源。未把暂缓项从去重母表移除。

## 训练来源与候选池

下表列出继续使用的来源及历史题数。科学简答按历史合池列一行，四个视觉集共用一个入口。已移除的[结构化输出](#structured)只计入历史统计。

| 数据集 | 历史题数 | 作答与专用镜像 | 分数的含义 |
|---|---:|---|---|
| [DeepCoder](#deepcoder) | [23,943](../../../abra-experiments/task-13-omni/data/alignment/deepcoder-verified.json) | 单轮，另需共享判题镜像 | Python 全部测试通过 |
| [SWE-rebench](#rebench) | [18,187](../../../abra-experiments/task-13-omni/data/alignment/swe_rebench-verified.json) | Agentic，联网逐题镜像 | 官方修复与回归测试 |
| [TMax](#tmax) | [6,908](../../../abra-experiments/task-13-omni/data/alignment/tmax-verified.json) | Agentic，联网逐题镜像 | 原地任务验证 |
| [DeepMath](#deepmath) | [85,221](../../../abra-experiments/task-13-omni/data/alignment/deepmath-verified.json) | 单轮，无 | LaTeX 末答等价 |
| [Nemotron 科学简答](#science) | [150,175](../../../abra-experiments/task-13-omni/data/alignment/science_open-verified.json) | 单轮，无 | 提取后由模型判等 |
| [Workplace](#workplace) | [1,800](../../../abra-experiments/task-13-omni/data/alignment/workplace-verified.json) | Agentic，无网共享镜像 | 业务任务是否完成 |
| [DR Tulu 2](#tulu) | [1,331](../../../abra-experiments/task-13-omni/data/alignment/dr_tulu2-verified.json) | Agentic，无网共享镜像 | 短答正确性或量表加权分 |
| [Nemotron 指令遵循](#nemotron) | [43,376](../../../abra-experiments/task-13-omni/data/alignment/nemotron_if-verified.json) | 单轮，无 | 全部约束通过 |
| [AllenAI 多约束指令](#ifevalg) | [75,740](../../../abra-experiments/task-13-omni/data/alignment/ifevalg-verified.json) | 单轮，无 | 通过比例，训练只收满分 |
| [Arena](#arena) | [84,004](../../../abra-experiments/task-13-omni/data/alignment/arena-verified.json) | 单轮，无 | 是否完成非空作答 |
| [四项原始视觉问答](#vqa) | [54,658](../../../abra-experiments/task-13-omni/data/alignment/vqa-verified.json) | 单轮图像，无 | 文字相似度、数值容差或人工投票 |

**来源与版本。** [存量来源锁](../../../abra-experiments/task-13-omni/data/sources.json)和[新增来源锁](../../../abra-experiments/task-13-omni/data/alignment-sources.json)定位原始版本。[建池目录](../../../abra-experiments/task-13-omni/data/alignment/)中，同名索引记录专项过滤，`-accepted.json` 记录题型筛选，`-verified.json` 记录最终数量、分项和摘要。早期索引里的待筛状态只描述建池中间阶段。各适配器的 `source.json` 绑定池摘要。新版按[建池与选样要求](plan-round6.md#建池与选样)另行冻结。

<a id="filters"></a>

### 候选池与确认口径的差异

**以下统计沿用历史筛选规则，包含已移除的结构化输出。** 当时的分类提示额外排除了高风险生物操作和武器实操请求。这两项未经确认，旧记录只存保留或排除，无法单独统计影响。[新规则](plan-round6.md#建池与选样)要求逐题记录排除类别，执行限制单列。

| 环节 | 实际判断及范围 | 影响与局限 |
|---|---|---|
| 来源索引 | [新入口](../../../abra-experiments/task-13-omni/data/alignment.py)调用[存量转换](../../../abra-experiments/task-13-omni/data/pools.py)时启用 indexing，绕过旧 reject、敏感词及长度标注分支。另查空输入、字段与测试可用性 | 本次新索引未发现凭关键词、词根、短语、分项编号、interactive 或单字母标答直接删除的通用分支。旧代码仍存在，历史复用另看 Arena。字段可用性、长度、任务来源和模型语义误判仍会改变分布 |
| 工具与历史 | Nemotron 指令、IFEvalG、结构化和 Arena 递归查非空 tools、functions、tool_definitions。部分适配只接受初始消息，部分只取首问 | 这四项排除带工具定义的输入有已放行方案依据。单轮不发工具与删除整题是不同操作。声明可能只是元数据。各项列出实际命中，未见对所有来源统一限制消息数或题长 |
| 防污染 | 下文“黑”指通用黑名单，“文”指另查长文重叠。按实现的暴露文本字段检查 | 范围通常是题干和可用系统字段，不覆盖全部嵌套字段、图片、隐藏参考、运行时追加说明或语义改写。来源追溯另计。零命中仅对这套规则成立 |
| 语义分类 | [提示和单题路径](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/screen.py)、[批处理与恢复](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/admit.py)。把题当数据，不解题，按实际接口判三类及上述额外限制。仅提到选项、使用简答接口或讨论某主题均不足以删除 | 给模型的是 prompt 和可用的顶层 system、system_prompt，通常不含标答、完整测试、工具或嵌套业务系统消息。无法由此证明无误删或漏留 |
| 本轮分类参数 | 与正式判分独立的项目 DeepSeek，批分类和单题温度均为 0，均未指定 top_p 等。批分类显式 none、4096，按序返回等长 JSON 标签数组。通常每批 8，视觉 16，约 48000 编码字节分批，异常时普通批依次改为 3、1，视觉改为 4、1，仍异常另走单题。单题一般 medium、2048，只收一个标签。请求等待 180 秒，单题可重试传输失败累计至 3 次，标签异常另处置 | 批大小影响上下文，字节阈值用于分包。先前单题结果可按来源、策略和配置摘要复用。最终标签无待定，不能据此消掉索引阶段待核。未留全量 usage、耗时和失败尝试明细，无法准确给出总请求或费用 |
| 验收选题 | [代表选择](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/select_cases.py)按子类和摘要顺序取小组候选复核，通常先取摘要前 12 条作备选，按顺序判到够用，SWE 和 TMax 每组取两个位置，Science 覆盖整组后又专项选补验题。视觉代表另见图。符合条件的先前单题判定可进入最终标签 | 分层、可用镜像、补验主题和对照题影响实测代表性，不是全池统一门槛。公开题沿用冻结母表与验收子样，不套训练通用筛选 |

下文“请求摘要数”是最终分类账不同请求摘要数，排除 Arena 旧复用，只能作为有记录的请求规模下界。不能把同批多题当多次请求，也不能由时间戳还原重试或单题耗时。除另注外，均由锁定来源重新索引，复用本轮兼容的先行分类，不沿用首轮旧池去留。在本次所选文件和切分内，索引计数未显示其他损失，最终分类待核均为 0。条款是冻结来源卡标注，衍生题、代码、原图和第三方内容的使用条件另计。训练分片名称不授予再发布权。

**题型与去重。** 目标是按题意和接口排除纯选择、需实时交互裁判的算法题、合成拒答模板。单字母答案或题面出现某个词不会直接触发排除。分类由模型完成，未逐题人工复审。各来源另有下述专项条件。

[文本去重](../../../abra-experiments/task-13-omni/data/dedup.py)先做 NFKC 规范化和小写转换，将标点与空白规整为空格，再比较连续 13 词窗口，以及去空白后含中日韩文字的连续 13 字符窗口。黑名单覆盖 12 项公开母表、同源文字题、长文全文和五项历史测试集。后五项为 GPQA Diamond 198 题、AIME 2026 30 题、HMMT 2026 年 2 月 33 题、SWE-bench Pro V2 642 题、OfficeQA Pro v2 90 题，仅用于防污染。工程仓库和终端任务另追溯来源。[最终复核](../../../abra-experiments/task-13-omni/checks/alignment-pools.json)逐行核对冻结数据，所有池在上述范围内复扫零命中。

**实测范围。** 训练代表集固定 28 条，含[综合批 19 条](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json)、DeepCoder 3 条、SWE-rebench 5 条和 TMax 1 条。DR Tulu 2 Science 另有两次独立补验。部分先行批次从索引或代表清单取题，后续加载器才绑定最终池摘要。全部 30 条均能在最终池中定位。该核对说明样本归属，不能倒推早期提交已读取最终池。下面未单独链接的训练样本均可在综合批按入口查到。

### 各池分类前后对账

分类前已扣除专项、格式、去重和解析预检损失。单题复用列按最终标签与代表复核账中的题号和请求摘要一致计数，包含 KEEP 与 DROP。其余通常走批分类，另有历史复用、单题补判及恢复。右列列出能确认的这些例外。语义 DROP 是该池受额外主题条件直接影响的数量上界，下界均为零。

| 来源 | 分类前 | DROP | KEEP | 最终 | 代表单题复用 | 其他处理 |
|---|---:|---:|---:|---:|---:|---|
| [DeepCoder](#deepcoder) |24026|83|23943|23943|3|另有 1 题含正负无穷，未入池 |
| [SWE](#rebench) |18203|16|18187|18187|10|单题恢复 2 条均保留 |
| [TMax](#tmax) |6924|16|6908|6908|2|定标题另选 |
| [DeepMath](#deepmath) |87385|2164|85221|85221|1|先检查标答可解析 |
| [科学简答](#science) |150637|462|150175|150175|1|历史合池统计 |
| [Workplace](#workplace) |1800|0|1800|1800|2|含 validation |
| [DR](#tulu) |1331|0|1331|1331|102|其中 Science 100 条，补验主题标签未入池 |
| [Nemotron 指令](#nemotron) |46350|2974|43376|43376|1|无其他已识别损失 |
| [IFEvalG](#ifevalg) |88057|12317|75740|75740|1|异常单题恢复 35 条 |
| [结构化（已移除）](#structured) |42348|27|42321|42321|5|单题恢复 19 条均保留 |
| [Arena](#arena) |94543|10539|84004|84004|2|另有历史保留 44511，本轮早先单题 922、单题恢复 11 |
| [视觉](#vqa) |125994|128|125866|54658|13|代表图同图题 11 留、2 去。分类后每图一题 |
| 合计 |687598|28726|658872|587664|143|分类后视觉再减 71208 |

单题与批分类的输入、思考和上限不同，即使提示原则一致，也没有证据表明逐题判定完全等价。代表单题复核只看题干，视觉另附图。已复用记录不会再经过批分类。早期中断、待审和重试不重复计入最终分母。

## 编程、仓库修复与终端操作

<a id="deepcoder"></a>

### DeepCoder Preview

**本轮候选池共 23,943 题。** 从 `agentica-org/DeepCoder-Preview-Dataset` 的 Parquet 训练分片取 PrimeIntellect 16,066 条、TACO 7,287 条和 LiveCodeBench v5 训练部分 590 条。

**作答。** 单轮无工具，系统提示为空。用户消息包含原题和已有的起始代码。项目补充输入输出要求，指定使用标准输入输出，或按给定函数名实现顶层函数或 `Solution` 方法。模型须在一个代码块中返回完整的 Python 3 解法。隐藏测试只在判题时提供。

**判分。** [DeepCoder](../../../general-rollout/benchmarks/deepcoder/) 将回答交给独立的断网容器。[判题程序](../../../general-rollout/benchmarks/deepcoder/runner.py)复用 rLLM 提取器，取**最后一个匹配的完整围栏代码块**，去首尾空白。不合并多个块，不回退执行裸代码。无可提取代码记 0。

**每题的全部测试用例都通过才得 1 分。** [rLLM 参考实现](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_reward.py#L74-L116)对 PrimeIntellect 和 TACO 默认只测输入最长的 15 个用例，不足 15 个时全测。按[已确认的判分规则](../datasets.md#deepcoder)，这两个来源取消该上限，避免漏掉短输入上的错误。LiveCodeBench v5 原本就单独判题，没有这项限制。三者均可在发现失败后提前结束并记 0 分。

只返回全对前缀或未知测试状态时进入异常。区分测试器给出的失败与整次验证未交回有效结果，后者需核对环境并优先重判原答。

[云端定标](../../../abra-experiments/task-13-omni/images/deepcoder/checked.json)覆盖三来源正负程序、超时、2 GiB 内存限制和第 16 点错误。[三来源真实作答](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/acceptance.json)各一题，均得 1。[判题中断演练](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/recovery-deepcoder.json)确认可从原答恢复。

**来源筛选。** 177913a7bd43，MIT，三个训练来源合计 24287。有 starter_code 时追加到问题，随题参与文本去重。代码检查同一测试类型、非空配对输入输出、函数名与参数结构、标准流字符串。属于可执行性转换，可能排除本可转换的题，未另按难度或单字母筛。分类请求摘要 3057。TACO 有 1 题的测试输入含正负无穷，[写入标准 JSON 时失败](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/alignment.py#L240)，按[实施计划](plan-round6.md#建池与选样)保持排除，不单独修复。

| 来源 | 原始 | 测试不适配 / JSON 写入失败 | 黑 / 文 | 分类前 | DROP | 留存 |
|---|---:|---:|---:|---:|---:|---:|
| PrimeIntellect |16252|1 / 0|76 / 38|16137|71|16066|
| TACO |7436|91 / 1|29 / 18|7297|10|7287|
| LCB v5 |599|0 / 0|4 / 3|592|2|590|

**运行。** 继承[单轮配置](#runtime)。按确认要求使用 rLLM eedfda91 全测。独立验证无网 root、2 CPU / 2048 MiB、1800 秒，镜像 deepcoder-rllm@cb1a8a046f0f。底层 run_test 的 timeout 默认值分别为 TACO 路径 90 秒（含 PrimeIntellect）、LCB 6 秒，Python 3.12 做旧接口兼容。三次验证读数另列，独立验证平台预算 3000 / 6600 秒。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [lcbv5 #0](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/acceptance.json) | — / 11.4 / 12.1 | 468 / 691 | 262144 | 1 / 0 / 0 | stop · pass | 1 | — |
| [primeintellect #1](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/acceptance.json) | — / 5.4 / 6 | 308 / 221 | 262144 | 1 / 0 / 0 | stop · pass | 1 | — |
| [taco #2](../../../abra-experiments/task-13-omni/alignment-deepcoder/checks/acceptance.json) | — / 760.9 / 761.6 | 526 / 20596 | 262144 | 1 / 0 / 0 | stop · pass | 1 | — |

| 独立验证 | 容器秒 | 平台秒 | 峰值 MiB | 余盘 GiB |
|---|---|---|---|---|
| lcbv5 #0 | 5.4 | 16.516 | 56.0 | 20.01 |
| primeintellect #1 | 190.8 | 201.665 | 108.7 | 20.01 |
| taco #2 | 170.4 | 182.225 | 109.1 | 20.01 |

<a id="rebench"></a>

### SWE-rebench V2.1 RL

训练在真实代码库中修改多语言项目。替代首轮 SWE-smith。用实例 ID 关联训练 Parquet 和 Harbor 清单，核对语言、仓库和基础镜像。保留五种语言中质量标记为空的任务，整仓排除 DeepSWE 涉及的 91 仓。专项过滤后 18,227 条，文本去重后 18,203 条，最终 Python 11,611、Go 2,155、JavaScript 1,653、TypeScript 1,656、Rust 1,112 条。

[swe_rebench](../../../general-rollout/benchmarks/swe_rebench/) 核对实例、原始问题和镜像，直接发送 problem_statement。模型在联网逐题镜像内修改工作区，无需提交 Git 补丁。作答结束后保留现场，注入发布方生成的测试文件，运行 `test.sh` 和 `grade.py`。目标失败测试必须转为通过，原应通过的测试必须继续通过。

五种语言共用 [Harbor 交接方式](../../../general-rollout/benchmarks/_harbor.py)。工作目录、用户、作答环境变量、测试命令和日志解析器由各实例的上游配置决定。同语言不同仓库也可能不同。复现时用[锁定生成器与镜像映射](../../../general-rollout/benchmarks/swe_rebench/source.json)对应的实例配置。验证脚本设置测试环境变量。本轮 Go 用 go test，Rust 用 cargo test，Python 用 pytest，各自采用对应日志解析器。JavaScript 和 TypeScript 两题通过 npm 运行，均用 parse_log_js_4。

**不能只读奖励文件。** 官方脚本可能先写 0，再因依赖或验证环境失败提前退出。项目核对最终报告、测试结果、奖励和必要日志。仅有占位零时保持未决。反过来，缺少目标接口导致 Go 测试无法编译、Rust 修改产生明确编译错误，也可能是有效失分。已有可信测试证据时不能仅凭进程退出码推翻原分。

本轮从 18,187 道候选题中按语言各选 1 题，共 5 题，逐题准备镜像并完成验收。[五语言正负对照](../../../abra-experiments/task-13-omni/checks/swe-alignment.json)中，标准补丁均得 1，空补丁均得 0，[原件重放](../../../abra-experiments/task-13-omni/checks/swe-replay.json)一致。[五道真实作答](report-round2.md#swe-rebench-分语言实测)均得 1。[加载器](../../../general-rollout/benchmarks/_harbor.py)按题号匹配镜像。扩跑时按新选题补充镜像映射并核对验证脚本。

**来源筛选。** 发布仓 ibragim-bad/SWE-rebench-V2.1，生成器 c24af324，训练表 26c0145d，Harbor 格式数据集 0e0ee91c，CC BY 4.0，仓库另有许可。明确专项依次从 21272 去其他语言 2464、质量标记 88、重合仓 493，再去长文重合 24。分类请求摘要 2399，DROP 分别为 Python 12、Go 0、JS 1、TS 2、Rust 1。没有按离线可运行性或是否已配镜像缩池。

**运行。** 上游 Harbor 声明 6 CPU、24 GiB、32 GiB 存储。按项目确认从较小的 [Agentic](#runtime) 规格起步。五题均 host、root 作答和验证，3000 秒加原地验证 2400 秒，无步限。保留按题读取，不能将这五题的用户和资源余量外推到整池。作答结束到开始清理的时间依次为 Go 6.9、JS 31.1、Python 163.8、Rust 6.7、TS 16.0 秒，含原地验证及收取结果。

内层镜像 go #0 `swe-rebench-v21@3fc5b37b8e0d`、js #0 `swe-rebench-v21@5b9abba87a48`、python #0 `swe-rebench-v21@56623bcb1ab1`、rust #0 `swe-rebench-v21@1c6cd2cc78a2`、ts #0 `swe-rebench-v21@acd269acd7c2`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [go #0](../../../abra-experiments/task-13-omni/alignment-swe-go/checks/acceptance.json) | 125.7 / 88.7 / 158.9 | 351328 / 6127 | 65536 | 18 / 20 / 0 | stop · resolved | 1 | 317.5 / 18.58 |
| [js #0](../../../abra-experiments/task-13-omni/alignment-swe-js/checks/acceptance.json) | 567.2 / 415.3 / 652.8 | 3322947 / 24340 | 65536 | 50 / 62 / 1 | stop · resolved | 1 | 1554.9 / 16.36 |
| [python #0](../../../abra-experiments/task-13-omni/alignment-swe-python/checks/acceptance.json) | 1835.4 / 1495.4 / 2043 | 3267541 / 30118 | 65536 | 63 / 85 / 4 | stop · resolved | 1 | 633.6 / 17.07 |
| [rust #0](../../../abra-experiments/task-13-omni/alignment-swe-rust/checks/acceptance.json) | 703.1 / 576.5 / 777.3 | 2091398 / 24627 | 65536 | 52 / 59 / 5 | stop · resolved | 1 | 1594.9 / 13.76 |
| [ts #0](../../../abra-experiments/task-13-omni/alignment-swe-ts/checks/acceptance.json) | 193.9 / 172.2 / 258.7 | 177917 / 4518 | 65536 | 12 / 19 / 0 | stop · resolved | 1 | 649.7 / 17.27 |

<a id="tmax"></a>

### TMax 13K v1.1

TMax 替代 UltraTerminal，训练模型在终端中处理文件、查询数据和调试程序。交付物可以是文件、程序或运行状态。

**本轮候选池共 6,908 题。** 从 13,565 题中保留上游记录有强模型通过的 7,015 题，再排除 89 道已知判分有缺陷的题、2 道与评测长文重合的题和 16 道被题型分类器排除的题。按来源检查未发现额外的 Terminal-Bench 同源题。镜像按需准备。

[tmax](../../../general-rollout/benchmarks/tmax/) 核对任务 ID、基础镜像和原说明，将原说明交给模型。已绑定的三题使用自带工作区的基础镜像。包装层沿用发布方四行 Dockerfile 的设置，以 root 准备工作、输出和日志目录，缺少 /app 时将其链接到 /workspace，工作目录设为 /app。这里没有重新安装依赖或运行任务初始化脚本。

模型在联网容器中操作。结束后向同一现场注入测试，对 ZIP 中带可执行位的测试文件显式恢复其权限位，再执行原版 `test.sh`。作答和验证用户分别读取任务声明，本轮实测两阶段均为 root。

[历史适配器](../../../general-rollout/benchmarks/tmax/__init__.py)额外要求日志包含 pytest 结果摘要，可能拒收其他测试框架的有效成绩。新版收分条件见[TMax 计划](../datasets.md#tmax)。

本轮从 6,908 道候选题中选取 2 题准备作答环境，模型[实际作答 1 题](../../../abra-experiments/task-13-omni/alignment-tmax/checks/acceptance.json)，得 1 分。另用 1 题校验评分器，参考程序得 1 分，空操作得 0 分。[镜像记录](../../../general-rollout/benchmarks/tmax/source.json)涵盖这 3 题。

**来源。** TMaxxx/tmax-13k-v1.1-harbor 的 train 与 tasks.zip（5305c260）、元数据 bd6aa1e5，ODC-BY。分类请求摘要 893。

**运行。** 已核对候选池全部 6,908 份上游任务配置，均允许联网，作答限 600 秒，原地验证限 300 秒。[发布方说明](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-harbor)允许覆盖这两个默认时限，未说明选择 600 秒的依据。[原论文表 13](https://arxiv.org/pdf/2606.23321#page=21)列出训练最多 64 个工具或环境步、单次 Bash 超时 120 秒，未给出相同的整题时限。项目按 Harbor 逐题读取时限，不另限轮数。实测题从作答结束到开始清理约 3.5 秒，含验证。参考程序仅用于校验判分。

内层镜像 `tmax-v11@9df57a1ac6f5`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [tmax #0](../../../abra-experiments/task-13-omni/alignment-tmax/checks/acceptance.json) | 49.1 / 45.4 / 66.7 | 20851 / 2595 | 65536 | 6 / 5 / 1 | stop · pass | 1 | 79.4 / 19.76 |

## 数学与科学短答

<a id="deepmath"></a>

### DeepMath-103K

历史候选池有 85,221 题，其中 31,234 题达到[新版难度门槛](../datasets.md#deepmath)。新池规模还取决于其余筛选结果。

[原论文](https://arxiv.org/pdf/2504.11456#page=8)用 GPT-4o 参照 AoPS 数学竞赛标准估分，建库时采用 5 分门槛。下表记录本轮按发布的难度字段保留至少 5 分题目的筛选结果。单字母代数答案可以保留。

| 筛选步骤 | 排除题数 | 剩余题数 |
|---|---:|---:|
| 原始训练集 | — | 103,022 |
| 难度低于 5 | 14,249 | 88,773 |
| 标答为空 | 2 | 88,771 |
| 评测文本重合 | 75 | 88,696 |
| [标答解析预检](../../../abra-experiments/task-13-omni/data/alignment/deepmath-parse.json)未通过 | 1,311 | 87,385 |
| 题型分类排除 | 2,164 | 85,221 |

**作答。** 沿用[单轮配置](#runtime)，系统提示为空。用户消息在原题后追加用 `\boxed{}` 标出最终答案的要求。

**判分。** [Math-Verify](../../../general-rollout/benchmarks/_validators.py) 从最终正文提取 LaTeX 答案，与标答数学等价得 1 分，提取失败或不等价得 0 分。只判末答，不检查推导，也不强制要求框答。[抽样前用同一解析器检查标答](../datasets.md#deepmath)，无法解析的题继续排除。

数据版本 5cf055d1fe3d，MIT。分类请求摘要数 10,966。判分使用 Python 3.12、Math-Verify 0.9.0 和 SymPy 1.14.0，进程外限 90 秒、内部限时 75 秒。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [综合 #18](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 969.7 / 970.3 | 93 / 38989 | 262144 | 1 / 0 / 0 | stop · fail | 0 | — |

<a id="science"></a>

### Nemotron-RL-Science-v1 开放简答

原始记录通过 `responses_create_params.tools` 声明是否提供 `stateful_python_code_exec(code)`。下表按该字段回查[历史合池](../../../abra-experiments/task-13-omni/data/alignment/science_open-verified.json)。新版作答方式与分池规则见[科学简答计划](../datasets.md#science)。

| 原始工具声明 | 原始题数 | 历史留存 |
|---|---:|---:|
| 无 | 60,078 | 59,898 |
| Python | 90,566 | 90,277 |
| 合计 | 150,644 | 150,175 |

**判分。** [历史适配器](../../../general-rollout/benchmarks/science_open/)使用 [NeMo Gym 判分程序](../../../general-rollout/benchmarks/science_open/official.py)（版本 bba99447857d）。按每题的 `template_metadata.output_regex` 和官方配置提取末答，再由裁判按官方模板与标答比较。等价得 1，不等价得 0。正则未匹配时，官方提取程序可能保留非空原文。无有效裁判标签或标签冲突时按异常处理。

**来源筛选。** `nvidia/Nemotron-RL-Science-v1` 的 `so_openq.jsonl`，版本 cc485d0ec5b5，CC BY-SA 4.0。本轮要求题目和标答非空，防污染排除 7 题，题型分类排除 462 题。分类请求摘要数为 18,880。

**历史验收。** 本轮[适配器](../../../general-rollout/benchmarks/science_open/)将两类题合并，全部按单轮无工具作答。下表仅记录旧配置，尚未验证跨轮 Python 执行。裁判当时未指定思考强度，输出上限为 8,192，拒收截断结果。准备和解析进程各限 90 秒。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [综合 #10](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 827.9 / 828.5 | 112 / 29685 | 262144 | 1 / 0 / 0 | stop · [[A!=B]] | 0 | — |

| 裁判对应作答 | 阶段 | 输入 | 输出 | 约秒 | 结束 |
|---|---|---|---|---|---|
| 综合 #10 | 判定 | 773 | 4585 | 409.1 | stop |

## 办公操作与离线研究

<a id="workplace"></a>

### Nemotron Workplace Assistant

训练在日历、邮件、联系人等模拟业务中完成操作。从 `nvidia/Nemotron-RL-agent-workplace_assistant` 的 JSONL 合并 train 1,255 条和 validation 545 条，按首条用户指令去重，保留来源切分。题目包含原消息、26 或 27 个业务工具及参考动作。[全部 1,800 题保留为候选，后续再选题](../datasets.md#workplace)。

[workplace](../../../general-rollout/benchmarks/workplace/) 在无网共享镜像内按题启动业务会话，装入初始业务表和通讯录。原 system、user 分开发送，按题提供函数名、说明和参数。[工具桥](../../../general-rollout/benchmarks/workplace/bridge.py)只转发获准的业务函数，记录动作名与参数。模型可以查联系人、读写业务记录，不能使用通用 shell。参考动作列表可以为空，作答期间留在验证侧。

**评分比较动作产生的业务变化。** 结束后在同一会话调用官方 [WorkbenchResourcesServer.verify()](https://github.com/NVIDIA-NeMo/Gym/blob/1c3b656c428850f908a9d33d39b44d3b3cd51dfe/resources_servers/workplace_assistant/app.py#L168-L192)。比较器从重置状态分别执行预测动作和参考动作，按官方大小写规则比较日历、邮件、分析、项目管理和客户关系五张表。全部一致才得 1。不同动作序列可以同分。模型回复的文字不参与判分。

**1,800 题中有 241 题的参考动作列表为空（13.4%）。** 在这些题上，模型不调用工具也能通过官方状态比较。若按得分筛选训练轨迹，满分本身无法保证文字回复正确或有用。

常规路径收取原地奖励，并导出 `actions.json`。收分先核对轨迹与动作日志的调用名序列。奖励文件缺失且动作可用时，[回放程序](../../../general-rollout/benchmarks/workplace/score.py)用动作和原参考重新调用同一比较器。损坏的奖励或无法完成的重放需审计。常规收分无需外部复判或逐步比对状态。异常恢复复用与其他 NeMo Gym 任务共享的 Python 环境，需要同版 Gym 和完整动作记录。[零步与正确动作对照](../../../abra-experiments/task-13-omni/checks/workplace-alignment.json)、真实两题的原地分与重放分均一致。真实分为 0、1。

**来源筛选。** 17d18b4e0e1e，CC BY 4.0。代码要求工具数 26 或 27、参考为列表、输入仅 system/user、首问非空且不重复。精确工具数和角色是工程假设，两切分均无损失。分类请求摘要 227，DROP 0。合用 validation 是方案明确保留的取数方式，不再适合作同池独立验证。

**运行。** Gym 1c3b656c。继承 [Agentic](#runtime)，无网 UID 1001，3600 秒，无步限，业务桥 HTTP 60 秒。原地验证 root 180 秒，重放进程 120 秒。两题从作答结束至开始清理约 2.4～2.6 秒，含导出和验证。无需模型裁判。

内层镜像 `nemo-gym-workplace@93a89f94cbc2`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [综合 #0](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | 43.7 / 31.6 / 62.8 | 20103 / 1595 | 65536 | 4 / 4 / 0 | stop · incorrect | 0 | 173.9 / 19.48 |
| [综合 #1](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | 22.4 / 9.8 / 41 | 14874 / 540 | 65536 | 3 / 5 / 0 | stop · correct | 1 | 174.2 / 19.48 |

<a id="tulu"></a>

### DR Tulu 2

**当前仅启用 Web 1,021 题和 Finance 100 题。** [来源配置](../../../general-rollout/benchmarks/dr_tulu2/source.json)限定新批范围。Science 不再参与建池、选题、作答、判分或训练选样。以下三域数据、镜像和验收记录为历史口径。

训练多轮检索、阅读和综合作答。AllenAI 的 Web、Finance 和 Science 各有一份问题 JSONL、配套语料和索引，共 1,331 条。每题有问题和短答参考或带权量表。Science 全部 100 条已按实际分类提示重核，包括此前隔离和疑似选择的记录。

[dr_tulu2](../../../general-rollout/benchmarks/dr_tulu2/) 按子集渲染官方 system 和用户问题，参考短答或量表仅供判分。共用无网镜像，每题只加载所属域的检索服务。项目用 Lucene 排名，用 SQLite 将文档 ID 和 URL 定位到 Parquet 分片，按需读正文，避免整库常驻内存。

[工具桥](../../../general-rollout/benchmarks/dr_tulu2/bridge.py)只提供两个函数。`search` 接受查询并返回本域命中，`webterminal` 接受受限管道命令，可按 URL 读离线文档、查找和截取文本。没有实时网页、跨域检索或通用 shell。Science 的搜索说明复用 Web 模板，阅读说明沿用 Science 模板。裁判提交量表用的函数不向作答模型开放。

[首轮镜像检查](../../../abra-experiments/task-13-omni/images/dr_tulu2/checked.json)与逐域探针覆盖文档计数、样例搜索、按 URL 读取和拒绝越界访问。历史验收中，三域均有真实工具调用。尚无全库逐查询排名等价的证据。下表的文档数指冻结语料规模。

| 子集 | 题数与语料 | 判分和真实结果 |
|---|---|---|
| Web | 1,131 题，258,477 篇文档 | 两阶段提取短答再判等，真实 1 题得 1 |
| Finance | 100 题，3,939 篇文档 | 沿用金融专用裁判模板，真实 1 题得 1 |
| Science | 100 题，13,501 篇文档 | 长答逐项判定并加权，综合批 1 题空答得 0，另有两题独立补验 |

项目复用上游模板、提取和判定函数，不套用 Qwen 专属 token 格式检查，也不叠加强化学习中的工具错误扣分。短答明确提取为空按协议记 0，裁判格式异常另列。Science 通过真实函数调用 submit_grouped_judgments 提交逐项通过或失败，用上游解析器检查覆盖，缺项时只请求剩余项。基础分等于命中条目的带符号权重之和除以全部正权重之和，可能为负，保留各项权重和命中记录。部分分可供训练筛选。

**Science 的作答超时和裁判截断要分开处理。** 综合批和[独立一小时补验](../../../abra-experiments/task-13-omni/alignment-science-supplement/checks/acceptance.json)分别在 48、41 步用尽作答时间，均无终答，原分均保留 0。随后仅 Science 作答时限改为 14,400 秒，另取未跑过的题。新题正常交出 41,584 字符的长答。两次补验均从未用的物理科学或计算类安全题中选择，分母各为 1。

延时批的冻结作答快照已含 14400 秒，裁判仍是 8192。新题的裁判三次在 8,192 tokens 截断，先保留未决。仅把 Science 裁判输出上限提高到 65,536 tokens，沿用同一原答重判。第一次仍截断，第二次真实工具调用返回全部 25 项。[核对结果](../../../abra-experiments/task-13-omni/alignment-science-extended/checks/acceptance.json)为 122/135，约 0.903704。两次空答和这次长答的预算不同，应分列。该例也说明裁判预算增大后仍可能截断。

**来源筛选。** AllenAI 的三个发布问题集分别为 Web 3107632776b7、Finance 42ea10d51164、Science 166b8fc698c1，ODC-BY，语料另有来源。取各自全部问题，要求非空且有短答或量表。三组索引、分类和最终留存分别始终是 1131、100、100。请求摘要合计 256，DROP 和待核均为 0。即使分类提示偏宽，本批也没有因此少收题。补验另用单题分类设置仅判断主题，限定物理科学、天文、数学、地球科学或计算等范围，并排除生物和武器相关请求。独立记录 5 次，3 次 DROP、2 次 KEEP，耗时和用量缺测。由此选择两题，未改变 Science 的 100 条。研究领域分布和超时率不能由这两题估算。

#### 三个子集的作答预算

对照 AllenAI [锁定训练配置](https://github.com/allenai/dr-tulu2/tree/9ef5fd0db83cdd7b2c69f9670bd4bfc9e39c8c0a/drtulu2-client/drtulu2/configs/experiments) 的 general-web、finance、science 各自 rl.toml、环境实现 environment.py 和训练入口 training/environment.py。下列相同项逐一适用于三者。训练脚本、验证模式和项目生成不能混用。

| 配置 | 上游训练 | 历史配置及原因 |
|---|---|---|
| 作答策略 | Web 为 Qwen3.5-4B，Finance 接搜索训练 step 400，Science 接金融阶段 step 200。开启思考，按工具周期保留，温度 1、top_p 1、top_k −1、min_p 0 | 三者均用项目 [Agentic](#runtime)，DeepSeek max，采样参数走服务默认，Pi 管理历史 |
| 窗口与输出 | 模型长度 131072，单次 32768，累计生成另限 131072 | 沿用项目统一窗口 320,000、单次输出上限 65,536，不限累计输出 |
| 轮次与工具 | 151 轮，另限 150 次执行。工具额度到顶时提示、阻止多余调用并留最终作答机会 | 本轮只限 151 轮，未限制工具执行次数，也未预留终答 |
| 提醒与收尾 | 输出和轮数各自在剩约 10% 时通过后续工具结果提醒一次 | 未移植，超时可直接空答。两次空答都远未到步限，无法证明补提醒必然解决超时 |
| 工具 | 超时 65 秒，max_retries=3，搜索通常 10 条，terminal 截取 10000、阅读内容限 64000 | 同一无网 UID 1001 镜像和本地服务，按子集换索引，搜索取 10 条，终端截取 10000。无效管道或语料网址的部分 400、404、422 响应转换成工具错误供继续作答。桥接 HTTP 130 秒，内部搜索、获取和终端客户端 60 秒、max_retries=1。锁定客户端按 range(max_retries) 循环，相应路径从最多三次尝试降至一次，失败后由模型再次调用另计。检索实现和模板差异见上文 |
| 整题时间 | 未发现必须给 Science 四小时的规定 | Web、Finance 保持 3600 秒。Science 原 3600，补验时将适配器默认值改为 14400。两次超时只说明原题未交答。两条中止记录的累计用量可能缺最后一次响应。第三题实际 2354.4 秒，换题且额外选主题，不能归因于延时 |

新版见[作答时限与轮数](plan-round6.md#作答时限轮数与工具调用次数)和[Science 补验配置调整](plan-round6.md#dr-tulu-2)。

#### 分阶段裁判

依据同版本的[短答裁判](https://github.com/allenai/dr-tulu2/blob/9ef5fd0db83cdd7b2c69f9670bd4bfc9e39c8c0a/drtulu2-client/drtulu2/training/judging.py)和[量表裁判](https://github.com/allenai/dr-tulu2/blob/9ef5fd0db83cdd7b2c69f9670bd4bfc9e39c8c0a/drtulu2-client/drtulu2/training/rubric_judging.py)。三者训练裁判均为 Qwen/Qwen3.8-27B，关闭思考，240 秒，客户端关闭隐式 SDK 重试。历史验收均使用[共用裁判](#judge)，960 秒等待。项目明确改模型并只取基础分，舍去工具错误 −0.05 和缺答 −1 等训练惩罚。其余参数差异需单独判断。

| 子集 | 官方训练流程 | 历史实现与差异 |
|---|---|---|
| Web | browsecomp 模板先给问题和长答，取最后完整 extracted_answer，空或 none 计零。再给问题、格式化标答和提取结果，读 explanation 和 judgement 中 yes/no | 保留两阶段和解析，均未发思考，温度 0、固定 8192，每阶段至多三次格式尝试。两次请求均成功 |
| Finance | 使用金融专用模板，输入、提取与判等顺序同 Web | 同 Web 覆盖。两次请求均成功。应保留金融模板单独核对数值、单位和等价性 |
| Science | 题目、长答和带编号待判项一次送入量表模板，强制调用判定函数，按项解析，缺项补问。温度 0、8192，未见另指定 top_p。并发 16，最多重试 3 次即共 4 次 | 保留真实工具与逐项汇总。medium 为项目选择，每轮恢复一般最多三次尝试。原上限 8192，补验时将适配器默认值改为 65536 |

Web、Finance 的上游训练提取和判等**各自**从 1024、1024、2048、4096 到 8192，共五档尝试。验证模式每阶段一次。训练温度 0.7、top_p 0.8、top_k 20、min_p 0、presence_penalty 1.5、repetition_penalty 1，seed 从 42 随尝试递增。传输最多三次，退避后维持同档和种子。历史验收省略递增和这些额外采样参数。标签缺失或裁判不可用进入异常，完整标签明确无答案才按提取失败计零。

**Science 成本与独立复算。** 两次空答没有裁判开销。第三题同一份回答先后三次 8192、两次 65536，前四次截断。累计输入 73345、输出 117874，约 1442 请求秒即 24 分钟。最后一次输出 27762，不能据此推定关闭思考也需要超过 8192。25 项中 20 项正权、命中 18，漏掉的两项权重分别为 6 和 7，5 项扣分条件均未触发。按归档判定重算 122/135，复算只检查汇总公式和结果一致性，未另请裁判判断各项是否应当命中。另有[合成对照](../../../abra-experiments/task-13-omni/checks/science-judge-fixture.json)显式 none，一次工具调用、两项得 0.5，只验证接口。两个放宽值都源于验收，未见批准作为正式默认值。

内层镜像 `dr-tulu2-search@c29afa28cd5d`。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [finance #7](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | 340.6 / 313.2 / 420.7 | 609428 / 21823 | 65536 | 24 / 46 / 0 | stop · correct | 1 | 262.3 / 12.07 |
| [science #8](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | 3601.8 / 3553.2 / 3680.9 | 4233102 / 68488 | 65536 | 48 / 85 / 0 | aborted 超时 · empty | 0 | 581.4 / 12.07 |
| [web #9](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | 423.5 / 404.8 / 504.1 | 228219 / 9997 | 65536 | 15 / 23 / 0 | stop · correct | 1 | 380.7 / 12.07 |
| [science 补验 #0](../../../abra-experiments/task-13-omni/alignment-science-supplement/checks/acceptance.json) | 3602.3 / 3571.1 / 3680.3 | 3313006 / 73498 | 65536 | 41 / 54 / 0 | aborted 超时 · empty | 0 | 319.2 / 12.07 |
| [science 延时 #0](../../../abra-experiments/task-13-omni/alignment-science-extended/checks/acceptance.json) | 2354.4 / 2327.6 / 2434.1 | 756132 / 115193 | 65536 | 18 / 36 / 0 | stop · partial | 0.903704 | 433.2 / 12.07 |

| 裁判对应作答 | 阶段 | 输入 | 输出 | 约秒 | 结束 |
|---|---|---|---|---|---|
| finance #7 | 提取 | 502 | 464 | 23.4 | stop |
| finance #7 | 判等 | 286 | 143 | 8 | stop |
| web #9 | 提取 | 301 | 108 | 13.7 | stop |
| web #9 | 判等 | 295 | 58 | 3.3 | stop |
| science 延时 #0 | 量表 1 | 14669 | 8192 | 140.3 | length |
| science 延时 #0 | 量表 2 | 14669 | 8192 | 115.5 | length |
| science 延时 #0 | 量表 3 | 14669 | 8192 | 127.3 | length |
| science 延时 #0 | 量表 4 | 14669 | 65536 | 708.6 | length |
| science 延时 #0 | 量表 5 | 14669 | 27762 | 350 | tool_calls |

## 指令、结构化输出与开放对话

保留两项指令遵循和 Arena。三项均为单轮文本任务，无专用镜像，建池时排除带工具定义的输入。

<a id="nemotron"></a>

### Nemotron 指令遵循

训练在同一回答中满足措辞、布局、长度等可检查约束。输入来自 `nvidia/Nemotron-RL-instruction_following` 的 JSONL。[nemotron_if](../../../general-rollout/benchmarks/nemotron_if/) 系统提示为空，原样发送用户提示。参考端保存指令 ID 列表和一一对应的参数。最终 43,376 条。

项目把最终正文封装成 Gym 接受的回复对象，在独立 Python 环境直接调用 [NeMo Gym 验证器](../../../general-rollout/benchmarks/_gym.py)，无需启动在线 Gym 服务。固定语言检测种子并检查分句资源。措辞、布局和长度等约束由对应检查器分别处理。使用官方默认二值奖励，同时保留是否全部通过和原顺序的逐约束布尔列表。列表不完整时不能可靠定位失分，按异常处理。真实题得 1。该分只覆盖题目列出的检查项。

**来源筛选。** 训练集版本 bcdec57a62a1，ODC-BY。原始 46,391 题均无工具声明，题目和约束非空，约束与参数一一对应。防污染排除 41 题，题型分类再排除 2,974 题，剩余 43,376 题。未另设长度门槛。分类请求摘要数为 6,240。

**运行。** 继承[单轮配置](#runtime)。Gym 1c3b656c，本地独立环境 120 秒。官方捕获的单项检查异常可表现为未通过，进程失败另列。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [综合 #12](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 213.2 / 213.8 | 50 / 2459 | 262144 | 1 / 0 / 0 | stop · pass | 1 | — |

<a id="ifevalg"></a>

### AllenAI 多约束指令与 IFEvalG

**本轮候选池共 75,740 题。** 数据来自 `allenai/IF_multi_constraints_upto5` 训练集（版本 2e3a77407b7f，ODC-BY）。每题最多五项约束。[作答](../../../general-rollout/benchmarks/ifevalg/)采用单轮无工具，系统提示为空，只发送首条用户请求。约束编号和参数从 `ground_truth` 读取，供判分使用。

| 筛选步骤 | 排除题数 | 剩余题数 |
|---|---:|---:|
| 原始训练集 | — | 95,373 |
| 官方规则标记约束问题 | 3,636 | 91,737 |
| 评测文本重合 | 3,680 | 88,057 |
| 题型分类排除 | 12,317 | 75,740 |

建池时调用 Open Instruct（c1342e93）的 `if_training_issues()` 检查约束标注，例如指定的段落编号超过总段数。题型分类只保存了保留或排除，无法拆分 12,317 题的具体排除原因。分类请求摘要数为 11,771。35 题改用单题补判，其中 2 题又调整了请求配置。

**判分保留部分分，训练选样只收满分。** [评分程序](../../../general-rollout/benchmarks/_validators.py)调用官方 IFEvalG 检查器，以通过的约束数除以总约束数。[边界测试](../../../general-rollout/tests/test_ifevalg.py)确认五项通过四项时记录 0.8 分，该回答不进入训练选样。本轮实测一题得 1 分，[选样结果](../../../abra-experiments/task-13-omni/alignment-train/checks/ifevalg-selection.json)与原记录一致。

**运行。** 继承[单轮配置](#runtime)，Python 3.12 规则进程外限 90 秒、内部 75 秒。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [综合 #11](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 133.3 / 133.9 | 182 / 1402 | 262144 | 1 / 0 / 0 | stop · pass | 1 | — |

<a id="structured"></a>

### Nemotron Structured Outputs v2（已移除）

该来源已[移出训练范围](../datasets.md#公开评测速查)。保留的两项指令遵循来源已满足本阶段需求，结构校验也无法充分判断抽取内容是否正确。

历史使用 `nvidia/Nemotron-RL-Instruction-Following-Structured-Outputs-v2` 训练分片 `b0187e180294`（CC BY 4.0）和 NeMo Gym `1c3b656c`。[历史候选池](../../../abra-experiments/task-13-omni/data/alignment/structured-verified.json)共 42,321 题。[五格式验收](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json)中 JSON、YAML、XML 通过，TOML、CSV 未通过。详见[首轮接入](datasets-round1.md#dataset-22)、[历史报告](report-round2.md)和[评分器](../../../general-rollout/benchmarks/structured/)。

<a id="arena"></a>

### Arena Human Preference

历史候选池有 84,004 题。新版首问准入见[Arena 计划](../datasets.md#arena)。

**作答。** [Arena](../../../general-rollout/benchmarks/arena/) 用真实用户请求补充开放写作和日常对话。Teacher 只看 A 侧首条用户消息的纯文本，按[单轮配置](#runtime)无工具作答。原回复、后续对话和偏好标签均不发送。

**得分只表示是否交回答复。** 通过共用终止检查后，去掉首尾空白，正文非空得 1，否则得 0。拒答、跑题也可能得 1。沿用[已确认的判分方式](../datasets.md#arena)，不另加质量裁判。

**历史筛选。** `lmarena-ai/arena-human-preference-140k` 训练集版本 6322995ab34d，用户内容标注 CC BY 4.0，模型输出另受提供方条款限制。原始 135,634 条中，旧规则排除短于 40 字符的 35,697 条，再去重 5,361 条、防污染排除 33 条，剩余 94,543 条。

其中 44,511 条沿用[旧分类](../../../abra-experiments/task-13-omni/checks/screen-final.json)的保留结果。其余 50,032 条由 DeepSeek 重新分类，保留 39,593 条，排除 10,539 条。旧规则还按领域筛题，无法直接从这些计数推算放宽条件后会新增多少题。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [综合 #2](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 85.5 / 86.1 | 87 / 5624 | 262144 | 1 / 0 / 0 | stop · complete | 1 | — |

<a id="vqa"></a>

## 四项原始视觉问答

四组合计分类请求摘要 8031。代码还核对可读原图、非空问题、非空字符串标注列表及 TextVQA 十票，未额外剔除。批分类只给文本和自由短答接口，未全量看图，图中选项可能漏判。视觉 DROP 合计 128，余 125866 题，按图选题再减 71208。图像尺寸和每图一题均为确认专项。四项原图和标注受限保存。DocVQA 和 InfographicVQA 镜像卡标注 Apache-2.0，原图再分发权未核实。ChartQA 仓卡标注 GPL-3.0。TextVQA 标注 CC BY 4.0，图片来自 OpenImages。

四项共用 [vqa](../../../general-rollout/benchmarks/vqa/)，单轮图文，无专用镜像。用户消息为原问题加一句只返回短答的要求，随附原图。发送前按字节校验，不切图、不缩放、不重编码。模型服务内部的图像处理未测。**评分取去掉首尾空白的整段最终正文**，不另找末行或剥离解释。多写的推导也会进入指标。各题保存 0～1 原分，按来源分别统计，部分分保留原精度。

[原图建池](../../../abra-experiments/task-13-omni/data/alignment/vqa_candidates.json)从四个训练集 Parquet 共读取 126,310 题，按原图字节摘要识别 54,819 张。剔除短边不足 256 像素的 316 题，余 125,994 题进入题型筛选。全池按原问题和自由短答接口分类，代表图另连同原图复核。历史建池时，筛选和去重后，每张仍有合格题的图[选取题号 SHA-256 最小的一题](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/admit.py)，保留该题全部标注。这里按文件字节判重，同一画面的不同编码可能保留为不同图。

[最终池](../../../abra-experiments/task-13-omni/data/alignment/vqa-verified.json)共 54,658 张，每张一题。每项各一条真实样本，均核对了发送字节与原图摘要。未按图像尺寸分层实测，超大图的输入成本和识别效果仍缺测。评分端从锁定版 Pix2Struct 6fe25c1d 和 MMF 2dc099af 源码加载需要的指标定义，避开无关的图像描述评分依赖。[边界测试](../../../general-rollout/tests/test_vqa.py)覆盖多标注、数值与投票。以下都是训练集筛选分。

| 来源 | 原始题数 | 最终图数 | 指标 | 本轮各一题 |
|---|---:|---:|---|---:|
| [DocVQA](#docvqa) | 39,463 | 10,181 | ANLS | 0 |
| [InfographicVQA](#infographic) | 23,946 | 4,387 | ANLS | 0.928571 |
| [ChartQA](#chartqa) | 28,299 | 18,138 | 容差准确率 | 0 |
| [TextVQA](#textvqa) | 34,602 | 21,952 | 十人软准确率 | 1 |

<a id="docvqa"></a>

### DocVQA

从扫描文档的单页图像中读出日期、名称、编号等信息。使用 `lmms-lab/DocVQA` 的 DocVQA 训练分片，记录含页面、问题和可接受答案列表。依赖原图分辨率，模型自行读图，没有额外 OCR 工具或识别文本输入。

采用 Pix2Struct 实现的 ANLS，即按归一化编辑距离计算的答案相似度。预测和标答先转小写，编辑距离除以两者中较长的字符数得到 `d`。当 `d < 0.5` 时得 `1 − d`，否则得 0。对所有标答取最高值。项目将上游百分制结果还原到 0～1。拼写接近可能得到部分分，表达不同但语义等价也可能低分。

训练分片 539088ef。原始题减短边不合格题后进入分类，最后按图选题。39463 − 10 → 39453，DROP 3，余 39450 → 10181。继承[单轮配置](#runtime)，本地指标直接判分，没有模型裁判，未见单独的逐题指标超时设置。使用条件与分类限制见[四项共用说明](#vqa)。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [docvqa #4](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 21.7 / 22.3 | 1026 / 437 | 262144 | 1 / 0 / 0 | stop · incorrect | 0 | — |

<a id="infographic"></a>

### InfographicVQA

从信息图中结合文字、布局、图例和数值作答。读取同一仓库的 InfographicVQA 训练分片，保留整图和多份短标答，不抽取局部图块。与 DocVQA 共用 ANLS。真实样本的非整数分来自最相近标答的字符差异，完整导出保留该分。指标不会另行判断图表推理过程。

训练分片 539088ef。原始题减短边不合格题后进入分类，最后按图选题。23946 − 30 → 23916，DROP 110，余 23806 → 4387。继承[单轮配置](#runtime)，本地指标直接判分，没有模型裁判，未见单独的逐题指标超时设置。使用条件与分类限制见[四项共用说明](#vqa)。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [infographicvqa #5](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 12.1 / 12.7 | 453 / 219 | 262144 | 1 / 0 / 0 | stop · partial | 0.928571 | — |

<a id="chartqa"></a>

### ChartQA

考察图表读数、比较和计算。取 `ahmed-masry/ChartQA` 原图、问题、标签和来源类型。历史建池时两类题同等参与按图选题，保留人工题 3,179 条、增强题 14,959 条。新版优先顺序见[视觉问答计划](../datasets.md#vqa)。

复用 Pix2Struct 的宽松正确率。可解析的数值先处理百分号，例如 50% 按 0.5 比较。非零标答允许相对误差不超过 5%。其余走忽略大小写的文本匹配。**零标答沿用上游文本分支**，例如标答 `0`、预测 `0.0` 得 0。没有额外做单位推断或宽松语义判等。

训练分片 af8b6f5c。原始题减短边不合格题后进入分类，最后按图选题。28299 − 276 → 28023，DROP 11，余 28012 → 18138。继承[单轮配置](#runtime)，本地指标直接判分，没有模型裁判，未见单独的逐题指标超时设置。使用条件与分类限制见[四项共用说明](#vqa)。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [chartqa #3](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 2.3 / 2.8 | 347 / 62 | 262144 | 1 / 0 / 0 | stop · incorrect | 0 | — |

<a id="textvqa"></a>

### TextVQA

考察读取自然场景中的文字，例如标牌、包装或店名。使用 `facebook/textvqa` 训练分片。每题有十份人工答案，同一字符串可能出现多次。准备阶段保留重复票，缺少十票时不能按本口径收分。

复用 MMF 的 `TextVQAAccuracyEvaluator`。预测与十份标注都做小写、空白和标点规整，按词表处理数字词、冠词及缩写。规整后相同的答案仍分别计票。轮流留出一位标注者，在其余九票中统计与预测匹配的票数，每次取匹配票数除以 3 与 1 的较小值，再对十次结果取平均。匹配一、二、三票分别得 0.3、0.6、0.9，至少四票得 1。

训练分片 adeddaaa。原始题减短边不合格题后进入分类，最后按图选题。34602 − 0 → 34602，DROP 4，余 34598 → 21952。继承[单轮配置](#runtime)，本地指标直接判分，没有模型裁判，未见单独的逐题指标超时设置。使用条件与分类限制见[四项共用说明](#vqa)。

| 批次或子类 | 作答 / 模型 / 平台秒 | 累计输入 / 输出 | 单次上限 | 步 / 工具 / 错 | 停止与判定 | 原分 | 峰值 / 余盘 |
|---|---|---|---|---|---|---|---|
| [textvqa #6](../../../abra-experiments/task-13-omni/alignment-train/checks/acceptance.json) | — / 3.3 / 3.9 | 540 / 42 | 262144 | 1 / 0 / 0 | stop · correct | 1 | — |

## 已替换来源

以下三项只保留首轮证据。当前训练范围见[需求](../brief.md#训练范围)。

| 历史来源 | 首轮接入和局限 | 当前来源 |
|---|---|---|
| [SWE-smith](datasets-round1.md#dataset-14) | 在仓库注入故障，模型用逐题环境多轮修复。独立容器重建故障、应用补丁、恢复测试，调用上游测试与判定程序。部分语言的测试恢复或离线依赖未跑通 | SWE-rebench 使用自身任务环境和原地验证 |
| [UltraTerminal](datasets-round1.md#dataset-15) | 逐题终端环境，多轮操作。首轮只贯通一条可独立重放补丁的代表路径。依赖现场和特定文件交付的路径没有一并验收，来源还有训练用途限制 | TMax 按任务声明保留现场 |
| [FineVision](datasets-round1.md#dataset-24) | 单轮图文，无专用镜像。首轮从聚合数据取单个短标答，交视觉模型做等价二分类，丢失多标注和各来源原分信息。旧批四次裁判共输入 2478、输出 321，约 39.2 请求秒 | 四项原始视觉训练集分别计分 |

<a id="decisions"></a>

## 复现与后续工作

复现旧批时使用该批冻结的输入、运行快照、预算和评分版本，入口见[实验说明](../../../abra-experiments/task-13-omni/README.md)。新增运行按[实施顺序与验收](plan-round6.md#实施顺序与验收)记录新证据，分别报告协议变化、实际覆盖和未决项。
