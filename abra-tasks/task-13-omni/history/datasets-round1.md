# Task-13 首轮数据集接入记录（历史）

以下清单记录首轮接入情况，保留原锚点供调研和历史验收引用。当前逐项接入情况见[整改后数据集说明](../datasets.md)，运行结论与证据见[第二轮报告](report-round2.md)及[有效池核验](../../../abra-experiments/task-13-omni/data/active.json)。DeepCoder 已恢复，SWE-smith、UltraTerminal 和 FineVision 分别由 SWE-rebench、TMax 和四项原始视觉问答替代。

## 人工核验清单

勾选表示已核对该项结论，挂起项也可以勾选。点击名称查看接入说明和真实样本。核验时先确认选题与模型可见信息，再看环境、交付物和判分，最后按实测覆盖决定放量范围。训练桶 4A 拆为三个独立来源，故下列共有 24 个核验项。

### 公开评测

- [ ] [ArXivMath](#dataset-1) · 通过。数学末答提取与等价判分。
- [ ] [MathArena Apex](#dataset-2) · 通过。独立参考与历史回放。
- [ ] [HLE-Diamond](#dataset-3) · 通过。图题经裁判，文本仅验证截断结算。
- [ ] [AA-OmniScience](#dataset-4) · 通过。核对 B 类负分和切换结果。
- [ ] [OfficeQA](#dataset-5) · 通过。核对两列容差。
- [ ] [AutomationBench](#dataset-6) · 通过。核对步数耗尽后的状态判分和切换结果。
- [ ] [DeepSWE](#dataset-7) · 代表通过。本次仅重新验证一个逐题镜像。
- [x] [IFBench](#dataset-8) · 通过。核对宽松与严格两列。
- [x] [AA-LCR](#dataset-9) · 历史接入通过。核对有序全文和修订标答。新窗口下预计全部 100 题保留完整输出上限，自动结算待验。
- [x] [MMMU-Pro](#dataset-10) · 通过。按逐题选项提取，失败计零。
- [x] [BrowseComp-Plus](#dataset-11) · 专项通过。自动审计仍需验证。
- [ ] [Terminal-Bench](#dataset-12) · 挂起。原地判分隔离未通过。

### 训练来源

- [ ] [DeepCoder](#dataset-13) · 挂起。材料就绪，内存限制未生效。
- [ ] [SWE-smith](#dataset-14) · 部分通过。四语言各一仓，C++、Java 挂起。
- [ ] [UltraTerminal](#dataset-15) · 部分通过。仅 hard 的一个补丁任务通过接入验收。
- [x] [DeepMath](#dataset-16) · 通过。正式抽样前补充标答可解析性预检。
- [x] [Nemotron 科学简答](#dataset-17) · 通过。统一无工具，待接入官方提示词和判分程序。
- [ ] [Workplace](#dataset-18) · 通过。两切分各一题，均开放 27 项工具。
- [ ] [dr-tulu2](#dataset-19) · 部分通过。Web、Finance 已判内容，Science 仅空答结算。
- [ ] [Nemotron 指令](#dataset-20) · 通过。核对全部约束同时满足的规则。
- [ ] [IFEvalG](#dataset-21) · 通过。核对 54 个约束 ID。
- [ ] [Structured](#dataset-22) · 部分通过。五格式已测，长文缺样。
- [ ] [Arena](#dataset-23) · 通过。仅核验完成度。
- [ ] [FineVision](#dataset-24) · 通过。四切分各一题，核对客户端图像。

## 正式运行决策与通用协议

### 两类作答方式与预算

**单轮**使用 `eval-pre` 的 `local` 后端。外层运行时读取一份用户输入，可附系统消息和原图。模型无工具、无子代理，一次提交最终正文。未注明系统提示的单轮项使用空系统提示，不注入编程助手指令。无需逐题作答镜像。独立判分可以另用 Python 环境、分析机或模型服务。DeepCoder 另需执行代码的评分容器。

**Agentic** 允许模型在同一任务内多轮调用工具、读取结果后继续作答。已运行的此类任务使用 DinD，即外层沙盒中再启动独立任务容器。每次模型请求都可能带回先前消息、工具结果与模型要求的历史思考。选择 DinD 的原因是这些工具需要真实文件系统、运行时依赖或跨轮持久的业务状态。工具轮数、单次输出和整题时限分别约束。下文的工具次数与请求次数可以不同。

[已确认的新配置](review-round1.md)同时用于公开评测和训练采样。单位均为 token。

| 作答类型 | contextWindow | maxTokens | compaction.reserveTokens |
|---|---:|---:|---:|
| 单轮无工具 | 409600 | 262144 | 16384 |
| Agentic | 320000 | 65536 | 16384 |

后续取消 ArXivMath、Apex、HLE-Diamond 的 131072 特例。`maxTokens` 是单次生成上限，Pi 可按剩余空间下调。开启自动压缩时，单轮和 Agentic 的压缩阈值分别为 393216 和 303616。长输入可能压缩输出空间，工具结果也可能让下一轮突然超窗。训练侧整条轨迹的长度限制另算。提交前核对日程、激活模型与 `harnessSettings.maxTokens` 合并后的值。

**历史口径。** 主作答模型为 DeepSeek V4.1 Flash 1017，max 思考。旧 DeepSeek 档案窗口 1048576、输出上限 262144，[日程](../../../abra-experiments/task-13-omni/omni-evaluation/schedule.json)将上述三项降为 131072。工具任务当时也可请求长输出。[切换演练](../../../abra-experiments/task-13-omni/checks/switch.json)在 EAS 返回 503 后改用 Infron 的 Kimi K3.1 Pro，映射为 xhigh，只复跑 AA 和 Automation，裁判保持 DeepSeek。训练源没有做 Teacher 切换实测。按 15 批冻结模型档案与日程核对，38 条中 4 条配置上限为 131072，其余 34 条为 262144。具体请求可能低于上限。新旧分数比较须标明模型、预算、抽样、工具与裁判差异。

**动态预算审计待改造。** [现行审计](../../../abra-experiments/task-13-omni/sources.json#L792)（`backends/audit.py:19`）要求每轮请求的输出上限指纹与配置值一致，会拦截 Pi 按剩余窗口正常下调的请求。按[已确认的审计规则](review-round1.md#L27)，后续仍核对生效配置，允许单轮和多轮请求在上限内正常下调。用代表样本验证调整行为，常规收集无需逐轮重建上下文。预算越界、无效、误配或关键证据不足时再隔离。误拦样本优先复核原归档。

**放量判断。** “通过”或“可用”指历史接入已验证，适用范围和新配置待验事项见各节。新配置放量前，先以并发 1 跑 1–3 题，核对请求、归档和评分，正常失分也可放量。代表通过只覆盖已定标环境，部分通过只放行列明的分支，专项通过需单独复核同类异常。挂起项只保留材料和诊断证据。历史冒烟中评测 12 条、训练 24 条，另有切换 2 条，分母独立，不能据此估计全集准确率。

### 任务、环境与交付物速查

| 范围 | 输入与工具 | 作答镜像 | 计分依据 | 当前范围 |
|---|---|---|---|---|
| ArXivMath、Apex、DeepMath | 单轮文本 | 无 | 末答数学等价 | 可用，前两项与后者评分器不同 |
| HLE、AA、AA-LCR、科学简答 | 单轮文本，HLE 可带图，LCR 带全文 | 无 | 独立参考裁判 | 可用，HLE 文本样本截断 |
| IFBench、两种训练指令、Structured | 单轮文本 | 无 | 约束或结构校验 | 可用，Structured 缺长文 |
| MMMU-Pro、FineVision | 单轮原图加文字指令 | 无 | 选项提取、图文裁判 | 可用 |
| Arena、DeepCoder | 单轮文本 | 无 | 完成度、代码单测 | 前者可采，后者执行挂起 |
| OfficeQA | 文本，文件与命令 | 共享公报 | 最终值双容差 | 可用 |
| Automation、Workplace | 文本，业务 API | 各自共享模拟环境 | 终态断言、动作重放 | 可用 |
| BrowseComp、dr-tulu2 | 文本，离线搜索与阅读 | 各自共享语料 | 短答或带权量表 | 前者专项通过，后者 Science 待补 |
| DeepSWE、SWE-smith、UltraTerminal 补丁 | 文本，代码与命令 | 按题或仓库 | 交补丁，在新容器测试 | 按已核验环境放行 |
| Terminal-Bench、UltraTerminal 其他路径 | 终端操作 | 按任务 | 原地测试或文件交接 | 挂起 |

### 容器边界与镜像存量

通用框架负责冻结材料、调度、调用模型、取回产物、记录终止原因与导出轨迹。外层 AbraNext 持有模型调用配置，由 Pi 组织对话并调用工具。内层按摘要拉取 Linux amd64 任务镜像，每题新建可丢弃的写层，结束后仅取约定产物。提交时清空默认模板的环境变量与密钥注入，内层不传外层凭据和独立参考包。外层 UID 1001 与内层镜像用户分别核验。已有仓库测试、公开文档和业务初态可以是题目的一部分。每题输入清单将作答附件与外部参考分开。[材料准备](../../../general-rollout/core/prepare.py)决定发什么，[请求审计](../../../general-rollout/backends/audit.py)核对实际身份、工具和资源。

- **文件工具任务**沿用 Pi 默认系统提示，工作目录如有匹配的项目指引会作为上下文。开放 `read/bash/edit/write`。模型能在镜像用户权限内读写文件、执行程序。工作目录是起点，工具不构成只读限制。代码题须单独考虑历史、隐藏文件、测试篡改和补丁导出边界。
- **专用工具任务**关闭四个内置工具，使用逐项系统提示与白名单。外层把调用交给容器内的转发程序（工具桥），模型通过声明的函数和返回值与环境交互。需要常驻服务时，只在容器内部回环地址监听。即使底层进程能写文件，模型也没有通用 shell。
- **已实跑的作答容器**均关闭外网。镜像预装运行依赖，启动时传入题目及必要状态。独立判分在容器外执行或另起干净容器。原地判分依赖原文件系统，无法保护判分工具时挂起。
- **历史资源**默认外层 4 vCPU、12 GiB，内层 2 核、8 GiB。SWE-smith 和 UltraTerminal 补丁外层为 4 核、16 GiB，前者内层为 4 核、12 GiB。15 个 DinD 作答样本记录的最小剩余临时盘约 12.1 GiB。扩展镜像前仍要核对解压、编译和写层峰值。

上海 ACR 是内网镜像仓。以下为[结项回读](../../../abra-experiments/task-13-omni/checks/registry-cloud-2026-12-09T06-34-59.877786+00-00.json)和历史锁定记录，重新派发前按摘要确认可拉取。标签数包含诊断和派生版本。下文分别标明压缩传输量或本机构建大小，不能直接推算运行磁盘。

| 来源 | 已准备 | Task-13 实际边界 |
|---|---|---|
| 历史 OfficeQA、Automation、DeepSWE | 前两项各一张共享镜像，DeepSWE 已有 113 个题目标签 | 本次各跑一题，另有 Automation 切换。历史七项回放包括这三项全集 |
| [新建共享镜像](../../../abra-experiments/task-13-omni/images/) | BrowseComp、dr-tulu2 各一张，Workplace 原件及派生版各一张 | 三项实跑，Workplace 用派生版 |
| [新同步任务镜像](../../../abra-experiments/task-13-omni/runtime/checks/reconciled-6e59e801aebe.json) | SWE-smith 10、Terminal-Bench 3、UltraTerminal 2 个标签 | 分别只有 4、0、1 个代表获准作答 |

后两行合计 19 个保留标签，不能直接换算成 19 个可派发环境。共享镜像从锁定 Python 基础镜像和离线依赖[自行构建](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/shared.py)。逐题或按仓镜像从上游仓取 OCI 层，按摘要经分析机[同步](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/runtime/mirror.py)，保留原环境。多数批次的外层提交前缀为 [`4cd91b38`](https://github.com/spxix/AbraNext/tree/4cd91b38db1eaabab9f12d7c537ebd99ed0a49e2/packages/pi/abra-core/general)，UltraTerminal 补丁使用 [`3b4d2fc9`](https://github.com/spxix/AbraNext/tree/3b4d2fc9957f835faeebd6e63daa10b1017d5f96/packages/pi/abra-core/general)。两者与内层镜像独立锁定。完整提交、镜像摘要与资源见各批配置和[结项报告](report-round1.md)。

### 数据准备与防污染

**评测母表。** 先冻结全部 12 项。按稳定标识排序后，用种子 `20261208` 无放回抽样，Automation 按领域、MMMU-Pro 按学科、BrowseComp 全局抽取。这三项本次冒烟也从冻结子集选题。后续正式分母为各节所列全集或冻结子集。训练屏蔽仍用未缩编全集，含挂起项。另纳入历史 GPQA Diamond 198、AIME 2026 30、HMMT 2026 年 2 月 33、SWE-bench Pro V2 642、OfficeQA Pro v2 90，仅用于去重。除这五套历史题外，内部补充表为 0 条。[冻结与抽样摘要](../../../abra-experiments/task-13-omni/data/blacklist.json)

**训练准入。** 下文数量为原始 → 初筛 → 最终候选，合计 **763,104 → 583,751 → 576,846**。只用指定切分，去掉现成作答和偏好票，保留必要指令、图片、工具与环境定位。参考、测试、约束、参考动作和量表单独交给评分器。题面本身说明的格式、示例或约束仍可见。

1. 按来源检查可独立作答性和材料完整性，过滤选择或歧义题。下文“隔离”指按敏感主题等规则排除。桶 4 排除工具定义。Arena 另做模型预筛。精确去重只用于明确标出的来源。
2. 对系统与题干等选定文本做 Unicode NFKC、小写、标点及空白规整。连续 13 词，或去空白后含中日韩文字的连续 13 字，只要一个窗口与屏蔽表相同就剔除。另扫 AA-LCR 保序全文、MMMU 同源文字及选项，按项目排除 DeepSWE 仓和 Terminal 任务 ID。
3. 初筛后发现异构选项漏检，再排除选项提示、连续选项标签、部分单字母标答和额外隔离项。最终复扫按上述规则零命中。短改写、图像语义和未纳入比对的文件仍可能重合。单字母过滤也会损失数学变量答案。

[数据源锁定](../../../abra-experiments/task-13-omni/data/sources.json)和[交付核对](../../../abra-experiments/task-13-omni/data/delivery.json)覆盖 27 仓、1,482 个文件。正文写提交前缀。各节链接可查摘要。[清洗程序](../../../abra-experiments/task-13-omni/data/pools.py)、[去重实现](../../../abra-experiments/task-13-omni/data/dedup.py)与[补筛规则](../../../abra-experiments/task-13-omni/data/clean.py)可用于复查过滤范围。[初筛](../../../abra-experiments/task-13-omni/data/audit.json)和[补筛](../../../abra-experiments/task-13-omni/data/clean.json)按首次剔除原因计数。部分历史批读取初筛池，已核实 24 条训练输入在最终池逐行一致。新训练批只从 `.private/task-13-omni/pools/clean/` 选题，还需满足执行准入。可对照[挂起清单](../../../abra-experiments/task-13-omni/shelved_datasets.json)排除受阻分支。

### 计分与验收证据

**评分。** 默认每题保留首次有效作答，二值分按固定题数取均值，双列分别汇总。AA 用有符号净分，Science 可部分得分，Arena 只记完成度。训练侧宜按来源、切分和标签保留逐题结果。不同量纲不合并。模型自报置信度、工具调用数和思考长度不加分。

- 只判最终正文或指定产物。独立思考通道不送入评分器。新增闭卷与指令等使用共用清洗器的任务另剥离正文开头完整思考块，嵌套、未闭合或残留标签按不可用正文处理。新增的指令、结构、视觉选项和 DeepMath 规则共用锁定的 [Python 3.12 校验环境](../../../general-rollout/benchmarks/_validators.py)，核对依赖和上游文件摘要，禁止联网。
- 需要裁判时，另发温度 0、medium 思考的 DeepSeek 请求。沿用官方模板的评测也更换了底层裁判模型。训练短答使用项目统一等价判断。下文所称“在线对照”实际调用裁判服务，和不调用模型的离线定标分开。除特别说明外，[在线正负对照](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/calibration.py)用同一合成算术问题的对错答案检验接口和分值方向，覆盖不到各领域难例。
- [通用结算](../../../general-rollout/core/grade.py)优先处理长度截断，直接记零。文本空答和提取失败记零。有效但答错或拒答按各项协议保留首次结果。步数或时间预算耗尽要看是否有协议认可的产物。状态和补丁按各项约定核验。明确模型失分不重采。材料损坏、未知终止、评分环境异常或证据冲突保持未决，保留分母。若只有判分失败，直接重放已核验原件。只有核实基础设施故障且无法沿用原件时，才在既定上限内受控补跑。裁判格式连续三次无效时，HLE 有专门零分规则，其他无兜底的路径进入审计。

**历史回放。** 沿用七项在 Task-12 已正式跑过。Task-13 [复算](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/rescore.py)核验归档和参考摘要，重新执行终止分流、规则判分及结果比对。模型裁判重新构造请求比对摘要，解析旧回复。DeepSWE 解析旧测试产物。回放不重新采样、不重发历史裁判请求，也不重跑 113 套测试。2,309 条均复现。下文另列的新作答才计入本次冒烟。

**真实作答。** [选题逻辑](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/select_cases.py)与[沿用项选题](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/baseline.py)优先覆盖图文、工具、语言和格式，部分样本按主题或长度挑选。[逐样本账本](../../../abra-experiments/task-13-omni/checks/acceptance.json)中 38/38 条已结算、导出并回源。15 个受限包在 `.private/general-rollout/experiments/<批名>/exports/`，按 `source.file` 定位。包内保留 489 条助手消息，其中思考可用 477、源端缺失 11、截断 1。导出成功不保证每条都适合训练。各节末的真实作答链接直达账本记录，挂起项只有材料和环境证据，可核对 `identity`、终止、指标和工具。若不支持行号跳转，在账本搜数据集键。批次 `manifest.json` 和 `runtime.json` 定位当时输入摘要及源码。版本链接供对照，运行事实以冻结批为准。

## 沿用的七项评测

<a id="dataset-1"></a>

### 1. ArXivMath

考察从研究型数学问题推导可核验末答的能力。合并 [MathArena](https://github.com/eth-sri/matharena) 的 `arxivmath` 103 题（`f0a9cf83`）与 `arxivmath-0626` 48 题（`dca0d771`）。两份发布题表均全取，保留各自题序和比赛配置，正式共 151 题。

**输入与交付。** 单轮文本。各自 YAML 的官方指令置于 `problem` 前，要求遵守题内格式并将末答写入 `\boxed{}`。`answer` 留在参考端。无需给模型计算工具。

**判分与准入。** 适配工作是固定比赛配置并接通分析机的 [MathArena 评分适配](../../../general-rollout/benchmarks/_matharena.py)（上游 `d98156fa`） 和 LaTeX/SymPy 依赖。按配置提取末答，处理列表和分隔符，分别解析候选和标答，调用数学等价比较。等价得 1，提取不到或不等价得 0，不评证明过程。判分进程异常或 180 秒保护超时需重放。本次[历史复算](../../../abra-experiments/task-13-omni/checks/rescore-arxivmath.json)保持 83 对、68 错。另抽一题重新作答得 1/1。可按两份原表运行，注意输出预算已变。

`arxivmath` · local · [来源与版本](../../../general-rollout/benchmarks/arxivmath/arxivmath-f0a9cf83-dca0d771.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L18) · [比赛配置](../../../general-rollout/benchmarks/arxivmath/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2044)

<a id="dataset-2"></a>

### 2. MathArena Apex 2025

独立的小型高难数学题集，考察多步推理后给出精确值。[MathArena/apex_2025](https://huggingface.co/datasets/MathArena/apex_2025) 的 train 分片 `ac8a641d` 全部 12 题入评，不与 ArXivMath 混算。

单轮纯文本，无工具和专用作答镜像。用 Apex 自己的 YAML 指令要求用 `\boxed{}` 标出末答，拼接 `problem`，仅评分端持有 `answer`。分析机上的 MathArena `d98156fa` 按 Apex 配置解析和比较，正确 1，错误或无可提取末答 0。两项数学的正负证据主要来自真实历史归档，未为每题另造标准解。[12 条回放](../../../abra-experiments/task-13-omni/checks/rescore-apex.json)复现 9 对、3 错，真实新作答 1/1。可按全集运行，一题对应约 8.33 个百分点。

`apex` · local · [来源与版本](../../../general-rollout/benchmarks/apex/apex-2025-ac8a641d.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L14) · [比赛配置](../../../general-rollout/benchmarks/apex/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2077)

<a id="dataset-3"></a>

### 3. HLE-Diamond

跨学科专家问答，既有要求精确末答的题，也有选择题。`cais/hle-diamond` 测试集 `04eeb7ef` 全部 1,000 题，728 题纯文本、272 题含图。作答和裁判模板来自 [HLE 官方代码](https://github.com/centerforaisafety/hle)的 `22ed3074`。

**输入与交付。** 单轮。官方 system 要求解释、答案和 0–100% 置信度。用户消息为 `question`，有图时解码 `image` 的数据 URI，按原 MIME 和字节附一图。`answer` 不下发。适配器另校验图片类型和裁判 JSON。

**判分。** 裁判看文字问题、标答和最终正文，不重看图片。按官方模板提取末答并判断是否匹配。返回对象须含提取结果、理由、整数置信度、`strict=true` 和 `correct`。yes 得 1，no 得 0。置信度不参与主分。三次无有效格式按锁定协议记 `judge_failed` 零分，单列裁判失败。与使用其他裁判或报告校准误差的榜单分开比较。

[合成对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T205302.json)对正确和错误候选各测一次。[历史复算](../../../abra-experiments/task-13-omni/checks/rescore-hle_diamond.json)复现 228 个正分。真实图题正常结束，裁判判错。文本题触及旧长度上限，未调用裁判。合计 0/2。两路均可继续，文本非截断判分有历史证据，新预算下需观察完整回复。

`hle_diamond` · local · [来源与版本](../../../general-rollout/benchmarks/hle_diamond/hle-diamond-04eeb7ef.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L51) · [适配器](../../../general-rollout/benchmarks/hle_diamond/) · [图题](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2110) · [文本截断](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2143)

<a id="dataset-4"></a>

### 4. AA-OmniScience Public v1.1

考察跨专业事实知识及不确定时能否克制猜测。`ArtificialAnalysis/AA-Omniscience-Public-v1.1` 版本 `1f9cbcec`，CSV 全部 300 题。将 `domain`、`subtopic` 填入官方系统提示，要求只给答案、信息不足时明确说明。单轮用户消息为原 `question`。

**净分。** 独立裁判按发布方模板比较问题、`answer` 和模型正文，解析单个字母。A 完整正确或等价记 +1，B 错误或矛盾记 −1，C 部分正确或详略不符记 0，D 未尝试或明确不知道记 0。项目按固定分母汇总平均净分，即（A 数减 B 数）除以题数。按百分制展示时再乘 100。另存类别。框架提前处理的空答、截断为零，不伪造 D。例如遇到证据不足的问题，明确表示不知道得 0，猜错会使净分降低。

[在线对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T205302.json)验证 +1 和 −1。[历史复算](../../../abra-experiments/task-13-omni/checks/rescore-aa.json)复现 113 正、114 负、73 零。DeepSeek 与 Kimi 同题均为 B，各 −1，分别记账。[中断对照](../../../abra-experiments/task-13-omni/omni-evaluation/checks/recovery-aa.json)验证已拿到裁判结果但未写分时可恢复，摘要损坏则保持未决。可用。

`aa` · local · [来源与版本](../../../general-rollout/benchmarks/aa/aa-omniscience-v1.1.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L2) · [适配器](../../../general-rollout/benchmarks/aa/) · [DeepSeek](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2176) · [Kimi](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2844)

<a id="dataset-5"></a>

### 5. OfficeQA Pro v1

从美国财政部历史公报中找到数据，处理年份、单位、表格和计算后交付一个值或有序列表。Databricks 数据 `763a8366` 的 Pro 表含 `uid/question/answer`，全取 133 题。697 篇发布方解析文本共用，v2 只用于去重。

**检索环境。** 原任务要求基于资料回答。沿用 Task-5 [自建镜像](../../../abra-experiments/task-5-frontier-bench/shared_image.py)，从固定 Python 3.13 slim 安装 ripgrep、jq、Bash、NumPy、SciPy 和 SymPy，预装纯文本公报。每题在 `/app` 以非 root 的 `reader` 使用四个文件工具，可写临时计算文件。启动先验 `/app/corpus` 恰有 697 份不可写文本。题表、标答与评分代码留在外部。模型可自行搜索和计算，无公网或预选段落。

Pi 默认系统提示下，用户收到原问题及本项目追加的语料路径和提交格式。1 小时内将单行值放入 `<FINAL_ANSWER>` 标签，系统交接最终正文，外部按 `uid` 对应的 `answer` 判分。自行检索的工具与成本不同于预先提供证据的问答。

**双列评分。** 外部调用 [OfficeQA](https://github.com/databricks/officeqa) `7b9a3c15` 的 `reward.py`。取最后一个完整标签，缺标签回退整段。先检查是否只给所需答案，再按题型做文本规整、单位及数量级换算、数值或有序列表匹配。主列允许通常数值相对误差 1%，副列容差为 0。两列均用同一解析规则，零容差仍允许等价表达。各列整题通过为 1，无部分分。

[旧定标](../../../abra-experiments/task-5-frontier-bench/g3/office/calibration.json)出现主副列 1/0、0/0、1/1。[复算](../../../abra-experiments/task-13-omni/checks/rescore-office.json)重跑两列，主列 98/133。真实题经 52 次请求正常结束，两列均 0/1。放宽容差没有改变结果，不能仅据此定位到检索或计算。可复用[共享镜像](../../../abra-experiments/task-5-frontier-bench/g3/office/image.json)，但历史单次输入峰值 277,995，按新窗口需观察压缩和剩余输出。

`office` · DinD · [来源与版本](../../../general-rollout/benchmarks/office/officeqa-pro-v1-763a8366.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L77) · [适配器](../../../general-rollout/benchmarks/office/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2209)

<a id="dataset-6"></a>

### 6. AutomationBench v1.0.6

模拟跨应用办公自动化，例如查询记录后更新另一个应用。`zapier/AutomationBench` 锁 `4a8e1061`。销售、营销、运营、客服、财务和人事各 100 题，全表 600 题，按域保留 20 题，正式 120 题。每题带 system/user、模拟世界初态、可用服务线索和最终必须成立的断言。

**执行。** 从[发布方实现](https://github.com/zapier/AutomationBench)取原两条提示。准备端从初态、断言和工具信息算出服务白名单，只把初态和允许服务交给工具桥。[自建 Python 3.13 镜像](../../../abra-experiments/task-5-frontier-bench/g3/automation/image.json)只打包模拟器的数据结构、工具与必要依赖，删去题库和 rubric。镜像沿用基础镜像的 root 用户，在 `/app` 工作。运行时只读传入初态与桥接脚本，逐题初始化独立世界。模型只能用 `api_search` 找接口、`api_fetch` 读取或修改获准服务的模拟状态、`base64_encode` 编码。没有 shell 或真实业务连接。按 API 工具组运行，最多 50 步、1 小时。

**交接与评分。** 导出 `world_state.json`（上限 32 MiB）。独立 Python 3.13 进程持有完整版官方库、初态和隐藏断言。先校验终态结构与允许服务，再执行严格断言。官方部分分函数用于生成断言缓存，对外只取全部要求满足的完成指标 1/0。自然语言声称完成不计分，缺少可信状态需审计。

[工具对照](../../../abra-experiments/task-5-frontier-bench/g3/automation/calibration.json)验证白名单允许和拒绝。[终态对照](../../../abra-experiments/task-5-frontier-bench/g3/automation/rubric-controls.json)中满足断言得 1，未满足得 0。[全量复算](../../../abra-experiments/task-13-omni/checks/rescore-automation.json)用旧终态重新执行断言，341/600。DeepSeek 单次输入峰值 208,354，达 50 步，有可核验终态，判 0/1。Kimi 同题 23 次请求、162 次工具返回，判 1/1。[切换依赖](../../../abra-experiments/task-13-omni/checks/switch-tree.json)逐字节一致。可用冻结 120 题。框架保留 600 题能力，派发时显式选子集。

`automation` · DinD · [来源与版本](../../../general-rollout/benchmarks/automation/automationbench-v1.0.6.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L22) · [适配器](../../../general-rollout/benchmarks/automation/) · [DeepSeek](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2243) · [Kimi](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2877)

<a id="dataset-7"></a>

### 7. DeepSWE v1.1

在真实代码仓修复工程问题，要求测试证明目标故障消失且已有行为未退化。`datacurve-ai/deep-swe` 版本 `0b9fabbb`，113 题涉及 91 仓，全部保留。`instruction.md` 是需求，`task.toml` 绑定镜像、基线提交和时限，官方测试包只交判分器。

**环境与提交。** 沿用前序从公开 ECR `d3j8x8q7/swe-bench-202605` 按题同步的 v1.1 原版镜像，上海仓 `deep-swe-v1.1` 有 [113 个锁定条目](../../../abra-experiments/task-5-frontier-bench/g2/images.json)，按摘要去重是 106 个镜像，单镜像压缩约 0.70–2.37 GiB。仓和依赖已在镜像，模型沿用每张镜像的默认用户，在 `/app` 用 Pi 默认系统和四工具读代码、修改、跑可见测试。作答最长 3 小时、500 步。收取基线到 HEAD 的**已提交差异**。未提交工作区修改不会进入正式补丁。核验基线和补丁哈希。

**独立执行。** 同镜像新容器接收 `model.patch` 和可信 `test.sh/test.patch/grader.py/config.json`。执行官方脚本应用修改与测试，核对需从失败变通过及应保持通过的测试。取合法二值 reward，检查正分是否与空补丁、应用失败或测试统计冲突。脚本限时 1,800 秒，明确脚本超时按此协议记零。缺少有效结果、环境故障或冲突进审计。保留日志和奖励，允许按原补丁复判。

[历史 83/113](../../../abra-experiments/task-13-omni/checks/rescore-deepswe.json)复用了测试输出。本次在一个代表环境重新执行[标准修复](../../../abra-experiments/task-13-omni/g1/4cd91b38db1e/omni-oracle/result.json)得 1、[不修复](../../../abra-experiments/task-13-omni/g1/4cd91b38db1e/omni-nop/result.json)得 0。真实作答经 42 次请求交回补丁，得 1/1。全套有历史运行基础。扩跑先逐题核对旧摘要、可拉取性、基线和资源，新增或变化环境重做对照。[前序全量观测](../../task-10-dind/report.md#L207)有三题出现内存耗尽但仍留有完整补丁，均按原件复判。应保留资源异常标记。

`deepswe` · DinD · [来源与版本](../../../general-rollout/benchmarks/deepswe/deepswe-v1.1.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L43) · [适配器](../../../general-rollout/benchmarks/deepswe/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1564)

## 新增的五项评测

<a id="dataset-8"></a>

### 8. IFBench_test

考察能否严格服从可程序验证的自然语言指令，例如限定词数、重复次数或输出结构。[allenai/IFBench_test](https://huggingface.co/datasets/allenai/IFBench_test) 版本 `ed7c1245`，发布文件名为 train，实际取该测试仓全部 300 题，覆盖 58 个约束 ID。

**单轮纯文本。** 模型只收到原 `prompt`（任务要求和需要遵守的自然语言约束都在其中），空 system，无图片、工具、额外文件或专用作答镜像，直接返回正文。`key` 用于区分题目，`instruction_id_list` 和同序 `kwargs` 指定检查器与阈值，仅判分端持有。无需标准作文或模型裁判。适配器将正文按原 prompt 绑定到该题，在独立 Python 环境调用 [IFBench 官方库](https://github.com/allenai/IFBench) `36e538d6`，预置分词等依赖。

| 指标 | 对每条约束做的检查 | 单题与全集 |
|---|---|---|
| Strict 副列 | 直接检查非空最终正文 | 全部约束满足得 1，否则 0 |
| Loose 主列 | 原文、去首行、去尾行、同时去首尾行，各再生成去掉所有星号的版本。每条约束在至多八种非空文本中任选一种通过即可 | 每条都能通过得 1，各条可使用不同版本 |

完整评测每列都用通过题数除以 300。项目采用题级准确率，不按通过的约束比例给部分分。Loose 仍执行同一规则，只容忍部分包裹文字或 Markdown 标记。

**验收强度。** [定标程序](../../../abra-experiments/task-13-omni/scoring/calibrate.py)把**同一份两行合成回答**送入全部 300 行的两套检查，确认 300 个不同的键、58 个 ID、零工具和可执行性，循环没有逐题断言期望分数。

另对“恰好两词”构造独立对照。正文为 `red blue` 时两列都通过，只有 `red` 时两列都失败，放入相反的思考内容也不改变结果。在两词正文前另加一行 `intro` 后，Strict 数到三词，Loose 可去首行，实测 Loose=1、Strict=0。

真实只跑 1 题，两列均 1/1。可运行全表。[定标记录](../../../abra-experiments/task-13-omni/scoring/calibration.json)中独立正负对照仅覆盖这一个词数规则。

`ifbench` · local · [来源与版本](../../../general-rollout/benchmarks/ifbench/source.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L59) · [适配器](../../../general-rollout/benchmarks/ifbench/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2276)

<a id="dataset-9"></a>

### 9. AA-LCR v1.1

考察在一组长文档中定位、关联和归纳事实。`ArtificialAnalysis/AA-LCR` 版本 `9a77ef56`。100 题共享 30 组材料。CSV 的类别和文档组定位目录，`data_source_filenames` 指定阅读顺序，`question_id` 绑定问题与修订标答。

**单轮全文。** 适配器从发布的文本压缩包解出文件，处理 ZIP 文件名编码和 Unicode 规整，拒绝重名或缺文。按逐题清单顺序编号，用 BEGIN/END DOCUMENT 边界拼入官方用户模板，附问题。无系统指令、检索工具、PDF 渲染或预截断。交付最终答案。屏蔽表同时纳入保序全文，避免训练只命中文档而漏检。

**评分与覆盖。** 独立裁判按同版 README 模板看问题、修订标答和候选正文，检查答案是否满足参考，解析 JSON 的 `verdict` 为 CORRECT/INCORRECT，计 1/0。裁判不重读长文，所以该指标衡量与标答的一致性，不单独检查引文。[拼接核对](../../../abra-experiments/task-13-omni/scoring/calibration.json)遍历 100 题、776 次文档引用并构造裁判输入。[合成对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T205810.json)验证两类。旧配置下实跑一题，完整输入 93,961 token，得 1/1。

**新窗口下自动结算待验。** 按[新预算离线推算](review-round1.md#L35)，保留全文时，100 题均可请求 262,144 token 的输出上限。先用代表题确认全文按原序送入、实际请求预算符合预期且能自动归档和判分，再扩跑。实际超窗单列，禁止静默裁文。

`aa_lcr` · local · [来源与版本](../../../general-rollout/benchmarks/aa_lcr/source.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L6) · [适配器](../../../general-rollout/benchmarks/aa_lcr/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2310)

<a id="dataset-10"></a>

### 10. MMMU-Pro Vision-only

考察从题图读出跨学科问题、图表和选项再推理。`MMMU/MMMU_Pro` 版本 `0d7426df`。vision 测试集 1,730 题按 30 学科各取 10 题，正式 300。按 ID 和学科关联同源 standard (10 options) 的文字题干与选项用于去重。评分选项和标答直接取 vision 行。

**单轮图文。** 发送原图字节和官方视觉 CoT 指令，要求转述题图、求解并在末行写 `Answer: 字母`。空 system，不附 standard 文本。`subject` 只用于分层，答案与机器可读选项留在评分端。

**提取差异。** [MMMU 代码](https://github.com/MMMU-Benchmark/MMMU)锁 `b26bdefc`。官方解析器先检查最后一个 `Answer:` 后能否唯一确定字母，再查正文中的选项标记。较长回答仍未命中时尝试匹配选项文本，多候选取对应标记最后出现者，与标答一致得 1。项目按每题实际选项生成有效字母集合，提取失败固定 0，取消上游随机猜测。全集实际 2–12 项，仅一题有 12 项。子集仅 201 题恰为十项。固定 A–J 会错误处理边界。

[图像与分布核对](../../../abra-experiments/task-13-omni/scoring/vision.json)覆盖抽样材料。[合成对照](../../../abra-experiments/task-13-omni/scoring/calibration.json)逐测 A–J，另测二选 B、十二选 K/L、无法解析和思考干扰。真实只跑一题十选会计题，附件一致，得 1/1。可用冻结子集，比较公开结果时同时注明分层抽样和取消猜测。

`mmmu_pro` · local · [来源与版本](../../../general-rollout/benchmarks/mmmu_pro/source.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L67) · [适配器](../../../general-rollout/benchmarks/mmmu_pro/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2343)

<a id="dataset-11"></a>

### 11. BrowseComp-Plus

考察跨网页多跳找证据。用 `Tevatron/browsecomp-plus`（`144cff8e35b5`）官方脚本解密 830 题，按 `query_id` 无放回抽 150。`query` 入题，`answer` 留作参考。冻结语料 `b27b02bc3e45` 与索引 `b3f37f70c338`，保证各模型在同一文档库中搜索。

**离线搜索。** 为固定检索范围和排名，不依赖实时网页或外部搜索服务。自建一张 Python 3.12 slim 共享镜像，本机构建约 4.21 GiB。内置 100,195 篇 Parquet 文档、预建 Lucene BM25 关键词索引、文档 ID 到分片和行的只读 SQLite 映射、Java 与工具桥。每题在 `/app` 以 UID 1001 启动回环服务，JVM 堆上限 1 GiB。`search` 每次返回最多五条 ID、分数及内容。虽然字段叫 snippet，桥接端直接取索引保存的正文，单轮返回可能很长。`get_document` 按 ID 分批取原文。无公网、shell 或整库直接访问。[断网对照](../../../abra-experiments/task-13-omni/images/browsecomp/checked.json)及[云端检查](../../../abra-experiments/task-13-omni/g1/4cd91b38db1e/omni-check-browsecomp/result.json)验证索引规模和五条命中文本与原文一致。

**作答与评分。** [发布方模板和解析器](https://github.com/texttron/BrowseComp-Plus)锁 `046949032b03`。用户提示要求交替检索和推理，最终给带文档 ID 引用的解释、简短答案和置信度。系统附件只含换行。最多 100 步、2 小时。裁判看原问题、整段终答和参考，抽取末答、解释等价性。解析 `correct` 的 yes/no 计 1/0，置信度若有则记录。没有单独的引用覆盖分，也不重放搜索给裁判。[合成对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T210536.json)一对一错。

**两次提交只产生一次作答。**

1. 原方案用空系统提示，但专用工具需要传附件，零字节文件在调用前被拒。[首批核账](../../../abra-experiments/task-13-omni/omni-browsecomp/checks/reconciled.json)确认零模型请求。改为单换行，核对题目、工具、镜像和参考未变，重新冻结同题。[预检](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/preflight.py#L47)增加非空检查。此提交问题已处理。
2. 第二次第 14 轮，旧 Pi 估算输入为 857,252，按旧窗口扣除估算输入和 4,096 余量后只请求 187,228 输出。服务端实际计入 862,488，低估了 5,236，合计超过 1,048,576 窗口 1,140，返回 HTTP 400。Pi 压缩历史后继续，第 26 轮产生完整终答。平台最终失败事件仍携带第 14 轮的同一错误。第 13、14 轮的动态输出上限又与常规审计预期不符，因此不能只看最后一句就自动放行。
3. [专项重建](../../../abra-experiments/task-13-omni/checks/context-replay.json)按冻结 Pi 逐轮核对上下文、思考回传、预算及唯一终答，并用改动参数、回传或上下文的负对照检验。另验证替换终答或换成无关错误不能通过。只对该原件判分得 1/1，保留错误轮、压缩边界和平台状态，未再次采样。

**有条件使用。** 空附件已修复，超窗后的自动审计和错误终态仍缺少通用处理。按有用量记录的响应统计，历史输入峰值为 810,902。该口径不含被服务拒绝的第 14 轮。新窗口只有 320,000，应先验证长工具返回下的压缩、预算审计和归档。未自动闭合的样本继续隔离，不能据此次特判直接批量放行。

`browsecomp` · DinD · [来源与版本](../../../general-rollout/benchmarks/browsecomp/source.json) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L32) · [适配器](../../../general-rollout/benchmarks/browsecomp/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L172)

<a id="dataset-12"></a>

### 12. Terminal-Bench 2.1

考察在真实终端完成安装、配置、调试或文件处理，使环境达到指定状态。`harborframework/terminal-bench-2.1` 锁 `3e235dff6880`。89 题全部冻结，任务 ID 和指令均用于训练排除。每题有 `instruction.md`、`task.toml`、环境定义、标准解与测试。标准解只用于对照。

**原定路径。** 使用发布方逐题环境（按题预装所需文件、软件和依赖），按任务工作目录给 Pi 四工具和原指令。模型修改文件、服务或已安装组件。没有统一可独立移交的补丁。需保留现场，清场后再注入官方测试，执行 `test.sh` 并读取 `reward.txt`。拟按官方奖励逐题记录并在固定分母上取均值，不能凭最后一句自述完成判分。[任务扫描](../../../abra-experiments/task-13-omni/runtime/terminal-b43c57b0cae4.json)显示 89 项均声明允许联网。若恢复，须另验证允许的网络边界与外层隔离。

**整项挂起。** 核对镜像元数据发现 89 项默认均为 root。只同步 3 个 Docker Hub 代表至上海，压缩层约 28–81 MiB，做无模型现场权限探针。三次均可读到探针输出并连接外部包站，但只有一次通过完整归档检查。权限观测只用于诊断。即使隐藏测试最后才出现，模型也可改动其解释器和工具。重启进程保留文件系统，降权又使所查工作目录不可写。对另选的 7 项按镜像层元数据复查，观察到 `/app` 属 root、权限 0755，其中 6 项层检查不完整。[隔离证据](../../../abra-experiments/task-13-omni/runtime/isolation-48343eb578ea.json)支持暂停这条共用路径，未对 89 项逐一执行测试。

目标分母仍是 89，本次无准入镜像和真实作答，不报 0/89。恢复需在保留原任务行为的同时保护判分依赖，验证标准解、空解和干扰对照，补做存续期复判。现场丢失且无等价交接时保持未决。

`terminal` · 未作答 · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L5) · [冻结题数与摘要](../../../abra-experiments/task-13-omni/data/blacklist.json#L89)

## 训练桶 1 · 算法、工程修复与终端

<a id="dataset-13"></a>

### 1A. DeepCoder Preview

给算法题生成可运行 Python 解法。`agentica-org/DeepCoder-Preview-Dataset` 锁 `177913a7bd43`。为覆盖标准流和函数两类可验证接口，选取 PrimeIntellect、TACO、LCB v5 训练分片，不取 Codeforces 或测试切分。**24,287 → 22,938 → 22,860**。初筛去交互题 55、测试或编码无效 93、选择或歧义 497、隔离 542、评测重合 105、全文重合 57。补筛再去 78 条。

| 来源 | 原始 | 最终标准流 | 最终函数 |
|---|---:|---:|---:|
| PrimeIntellect | 16,252 | 14,109 | 1,217 |
| TACO | 7,436 | 5,978 | 1,014 |
| LCB v5 | 599 | 285 | 257 |

**从题到程序。** 单轮文本，原 `problem` 后保留可用 `starter_code`。适配器根据 `tests` 和元数据说明从标准输入读取或实现指定函数，要求只交一个 Markdown 代码块，内含完整 Python 3 程序。函数入口名对模型可见，可在顶层或 `Solution` 中实现。隐藏测试输入与预期输出仅供判分。已有解法不用。

**已实现但未获准执行的评分契约。** 作答走 `local`，判分计划在评分机用[固定摘要的 Python 镜像](../../../general-rollout/benchmarks/deepcoder/source.json)为每个测试新开无网容器，以非特权用户运行，根文件系统只读，临时目录可写。仅传代码和当前输入，期望值在外部比较。标准流要求成对字符串，去首尾空白后精确匹配。函数题规范为位置参数列表，解开单元素期望值包装。LCB 按行解码 JSON 参数，返回值本身即使是列表也保持完整。实际值与期望按键排序后比较 JSON。提取失败、异常、超时、输出超限或任一测试错误均为 0，全过为 1。配置为 1 核、2 GiB、禁交换、128 个进程上限，每测 10 秒、输出 8 MiB。该 Python 专用协议比允许多语言或浮点宽容的评测更窄。

**代表材料通过，执行挂起。** [两种材料](../../../abra-experiments/task-13-omni/scoring/clean-deepcoder.json)各检查一个代表的提示和测试形状。[执行探针](../../../abra-experiments/task-13-omni/scoring/deepcoder_probe.json)能回显、返回函数值并终止死循环，但 rootless Docker 的 cgroup 驱动为 none。虽然接受 2 GiB 配置，分配 3 GiB 仍成功。执行器因此拒绝该环境。没有派发模型代码，也没有完成两类完整评分正负对照。恢复需在能实际限制 CPU、内存、交换和进程数的隔离环境重做越限终止、超时和正确/错误程序对照。

`deepcoder` · 未作答 · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L9) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L29) · [适配器](../../../general-rollout/benchmarks/deepcoder/)

<a id="dataset-14"></a>

### 1B. SWE-smith

从已有项目人为注入故障，让模型在可运行的仓库里修复。适合训练定位、编辑和回归验证。上游 `SWE-bench/SWE-smith-*` 六个训练仓版本见表，环境映射与判分代码锁 [SWE-smith](https://github.com/SWE-bench/SWE-smith) `9b74ac08118a`。

**83,097 → 59,904 → 59,644**。按原仓名排除 DeepSWE 的 91 仓，实际命中 171 条。另排除空题干 18,745、选择或歧义 703、隔离 3,544、题面或长文重合 30 条。补筛再去 260 条。`instance_id` 关联仓和镜像，`problem_statement` 生成用户任务。这里 `patch` 是**注入故障**所需的差异。`FAIL_TO_PASS` 与 `PASS_TO_PASS` 分别给出应修复和不得破坏的测试集合。

**环境与防泄露。** 上游可联网拉取实例分支，直接保留历史会暴露修复线索。本项目复用发布方 Docker Hub 仓库基线镜像及依赖，按锁定映射在离线环境重建每题。已同步 10 个代表标签，压缩层约 198–1,262 MiB，默认 root。按仓复用镜像仍须逐题核对故障、测试路径和基线。

1. 准备端检查故障文件与需恢复测试的路径不重叠，再生成初始化差异，含故障和目标测试移除。作答前应用并清理初始化材料，重建无远端的单提交仓。模型收到 Pi 默认系统提示和原题面，只能从故障现场和可见测试推断修复方式，在 `/testbed` 最多 500 步、1 小时。交相对初始化基线的工作树补丁，可以包含未提交修改。
2. 新容器从原基线重放故障，先将故障状态写入可信 Git 索引，再移除隐藏文件、应用模型补丁，从索引恢复指定测试。运行官方命令，取本次测试日志。独立 Python 环境用上游解析器核对两组测试数量和 `resolved`。目标全修复且回归要求满足得 1。空补丁、应用失败或测试未通过得 0。缺日志、无法解释的执行失败需审计。
3. 每个准入代表均验证标准修复（反向撤销故障）得 1、不修复得 0、伪造测试或日志不能改变零分。另查初始化后只有一个提交，无远端、标签和旧日志，目标文件已移除。干扰对照验证了指定恢复路径。原镜像可写，迁移到新仓时仍须核对测试映射，不能将一次对照外推给任意仓。

| 语言与数据版本 | 最终候选 | 实际困难、处理及真实结果 |
|---|---:|---|
| Go `d2f6ecc2cf8a` | 1,480 | 首仓对照通过但无最终池可用题，换池内代表重新定标。[通过](../../../abra-experiments/task-13-omni/runtime/admission/go.json) 1/1 |
| JavaScript `d6aeb41ba9fb` | 5,785 | 首仓 MongoMemoryServer 依赖下载，换离线可执行仓。[通过](../../../abra-experiments/task-13-omni/runtime/admission/js.json) 1/1 |
| Python `77cab9055d42` | 36,509 | 故障与隐藏测试可分离。[通过](../../../abra-experiments/task-13-omni/runtime/admission/py.json) 1/1 |
| Rust `1ae20d63edd6` | 5,150 | 候选出现故障文件与隐藏文件重叠、构建依赖异常，换代表。[通过](../../../abra-experiments/task-13-omni/runtime/admission/rs.json) 1/1 |
| C++ `b1554a5f1260` | 4,700 | 三仓缺可靠目标测试文件映射，无法验证隐藏和恢复，挂起 |
| Java `1172df9919a8` | 6,020 | 两仓 Gradle 离线依赖不齐，标准修复无有效测试结果，挂起 |

**仅四个实例准入。** 四批冻结时的准入表随定标逐步增加。结项表包含四项，各批已登记的映射与结项表一致。换仓均发生在模型作答前，未恢复原有受阻仓。[映射检查](../../../abra-experiments/task-13-omni/runtime/coverage-c044d6719a35.json)和[环境记录](../../../abra-experiments/task-13-omni/runtime/README.md)区分失败、定标和准入。另在 [JS 恢复测试](../../../abra-experiments/task-13-omni/omni-code-js/checks/recovery-swe_smith.json)验证写分中断可重用原日志，摘要损坏不结算。正式扩展须为新实例生成并核验映射、补足镜像与依赖、做对照并登记到适配器的实例表。仅有候选行无法生成任务。

`swe_smith` · DinD · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L10-L15) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L251) · [适配器](../../../general-rollout/benchmarks/swe_smith/) · [Go](../../../abra-experiments/task-13-omni/checks/acceptance.json#L767) · [JavaScript](../../../abra-experiments/task-13-omni/checks/acceptance.json#L900) · [Python](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1168) · [Rust](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1302)

<a id="dataset-15"></a>

### 1C. UltraTerminal

涵盖终端中的代码修改、系统操作和特定文件交付。是否能评分取决于任务声明保留什么。`harness-hub/UltraTerminal` 锁 `bcf979587219`，配套 `harness-adapters` 锁 `5d320e93b783`。限定 knowledge_work、hard、cyber 三切分，按范围不取 coding，避免扩大到另一套代码来源。

**4,038 → 784 → 778**。knowledge_work 的 712 条和 cyber 的 1,000 条均未获明确训练准入。hard 的 2,326 条中，去掉未明确准入 1,409、非训练切分或用途受限 87、选择或歧义 19、隔离 27，剩 784。补筛去 6 条。按任务 ID 排除 Terminal-Bench 89 题，最终零交集。

**材料恢复。** 原计划取现成归档，实际指针为空。改为按上游任务树核文件并本地封包，比对 `instruction.md` 与元数据指令，保留任务 ID、内部来源、镜像及归档摘要。`task.toml` 决定工作目录、网络、时限与移交物。`solution` 仅用于对照，`tests` 单独待判分时注入。[取数](../../../abra-experiments/task-13-omni/data/ultra.json)完成 784 包。hard 内的 mimo_cyber 与被排除的顶层 cyber 切分分开计数。

| 最终路径 | 数量 | 准入决定 |
|---|---:|---|
| mimo_code 独立补丁 | 215 | 仅一个代表通过 |
| 必须保留作答现场 | 331 | 默认或显式 root，[代表探针](../../../abra-experiments/task-13-omni/runtime/controls/omni-ultra-hard-dcc1d2601c44/result.json)显示判分依赖可写。与 Terminal 相同，隔离未解决 |
| mimo_cyber 独立文件 | 232 | 需交特定非补丁文件。当前完整终端工具路径无法按声明导出，专用工具桥又会关闭内置工具。需补文件交接和独立复判 |

**已通的补丁路径。** 从 `cr.hf.co` 同步两个诊断或定标标签，压缩层约 279 和 725 MiB。两张中一张用于原地诊断，只为另一张对应的补丁实例登记正式映射。作答用上游预装仓和依赖的镜像，按声明执行健康检查，核对基线、无远端、无测试包与标准解目录。模型收到原指令和 Pi 默认系统提示，四工具以镜像的 root 身份在 `/testbed` 执行。代表任务禁网，限 500 步、1 小时。结束调用上游导出脚本，从工作树生成 `agent.diff`。外层适配了工作目录、初始化与指定导出，复现需用该批外层版本。

独立判分容器接收该差异和可信测试包，以任务要求的 root 身份按原权限与时限运行 `test.sh`。校验退出码和 `reward.txt` 的 0/1，正分还要求正常退出且补丁非空。缺失或冲突进审计。[标准解与空解](../../../abra-experiments/task-13-omni/runtime/admission/mimo_code.json)经同一导出和回放分别得 1、0。真实补丁测试失败，保留 0/1。[分组依据](../../../abra-experiments/task-13-omni/runtime/retained-d94a23e99ca2.json)。新增实例先核对独立环境、产物路径、镜像、附件和测试可回放性，再登记。其余两路仍挂起。

`ultraterminal` · DinD · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L16-L17) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L283) · [适配器](../../../general-rollout/benchmarks/ultraterminal/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1034)

## 训练桶 2 · 数学与科学短答

<a id="dataset-16"></a>

### 2A. DeepMath-103K

训练高难数学短答，要求给出可符号验证的结果。`zwhe99/DeepMath-103K` 训练分片 `5cf055d1fe3d`，**103,022 → 86,892 → 84,792**。用 `difficulty` 保留至少 5 分的题，去掉 14,249 条低难度、2 条无参考、1,783 条选择或歧义、24 条隔离、72 条评测或长文重合。补筛去 2,100 条，其中 1,545 条为难以区分变量和选项的单字母标答。

**单轮文本。** 只给 `question`，追加本项目的框答要求。`final_answer` 单独保存，原解题轨迹不作示范。模型提交带 `\boxed{}` 的最终答案。

**符号判分。** 采用 `math-verify 0.9.0` 与 `SymPy 1.14.0`。去除参考两端空白和美元符号后包成框答，双方用 LaTeX 提取并禁用文本回退。候选可解析且数学等价得 1，例如分数与等值小数。候选无可提取值或不等价记 0。标答本身无法解析属于材料异常。与ArXivMath 和 Apex的 MathArena 解析口径分开。

[合成定标](../../../abra-experiments/task-13-omni/scoring/calibration.json)用同一分数的等值小数和错误整数，交换思考与正文方向验证。[材料抽检](../../../abra-experiments/task-13-omni/scoring/clean-deepmath.json)及真实 1/1 支持接入。入池时只检查标答非空等形式条件，正式生成时仍需隔离无法解析的参考。

`deepmath` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L18) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L60) · [适配器](../../../general-rollout/benchmarks/deepmath/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1434)

<a id="dataset-17"></a>

### 2B. Nemotron-RL-Science-v1 开放简答

训练无需选项提示、可用简短标答核验的科学问答。`nvidia/Nemotron-RL-Science-v1` 版本 `cc485d0ec5b5` 只取 `so_openq`。**150,644 → 144,582 → 144,291**。开放切分仍含选择或歧义题 544 条，另隔离 5,511、排除评测重合 7。补筛去 291 条，含单字母歧义 27 条。

单轮纯文本直接给 `problem`，无额外解题模板。`expected_answer` 规整成非空参考。项目短答裁判看原题、参考和最终正文，接受语义等价，JSON 的 `CORRECT` 得 1、`INCORRECT` 得 0。无量表部分分，不使用上游解答引导作答。

[材料检查](../../../abra-experiments/task-13-omni/scoring/clean-science_open.json)确认能构造裁判请求，[在线对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T205810.json)验证正误。实际 1/1。可用于参考明确的闭卷短答，和下文需要检索及逐条打分的 Science 分池。

`science_open` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L19) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L194) · [适配器](../../../general-rollout/benchmarks/science_open/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L362)

## 训练桶 3 · 办公操作与离线检索

<a id="dataset-18"></a>

### 3A. Nemotron Workplace Assistant

模拟日历、邮件、项目、客户和分析业务。例如用户要求改会并通知同事，模型要找联系人、改记录并发出通知。多条动作序列可能实现同一结果。`nvidia/Nemotron-RL-agent-workplace_assistant` 锁 `17d18b4e0e1e`，[NeMo Gym](https://github.com/NVIDIA-NeMo/Gym) 锁 `1c3b656c4288`。

**1,800 → 1,800 → 1,800**。train 1,255 与 validation 545 合入候选池，跨切分按首条用户指令精确去重，保留原切分供分别抽样。逐题读取 `responses_create_params` 中的原 system、user 和 26 或 27 项业务工具定义。`ground_truth` 为参考动作列表，可以为空。若后续需要独立验证集，应按标签留出 validation。

**接入与修复。** 上游是有状态 NeMo Gym。自建 Python 3.13 共享镜像（原件本机构建约 0.57 GiB），装入业务代码、依赖、初始 CSV 表和工具桥。初始化还要读取通讯录，故补入只读地址表。非 root 验证进程需写 `/logs`，保留原件，另加 UID 1001 可写目录层形成[派生镜像](../../../abra-experiments/task-13-omni/images/workplace/guest/receipt.json)，正式沿用派生摘要。

每题在 `/app` 新建回环会话，从固定数据初始化业务表，运行时下发只读工具白名单。模型仅能调用本题函数，最多 80 步、1 小时。工具桥在初始及动作后记录调用名、参数和业务终态，导出 `state.json`（上限 32 MiB）。最终回复可供阅读，得分取决于业务效果。

**评分与验证。** Gym 的比较入口接收动作。仅保存回复或终态无法直接重现。外部 Python 3.13 先查所有动作均获授权，重放后必须与现场导出一致，否则审计。再让官方逻辑从重置状态分别执行预测和参考，严格比较日历、邮件、分析、项目管理和客户关系五张表。全部相同得 1，否则 0。无需操作时空动作也可得分，动作名字序列不必逐项相同。

[本机对照](../../../abra-experiments/task-13-omni/images/workplace/checked.json)在确需操作的题上用空动作得 0、参考动作得 1，与官方验证接口一致，未授权命令被拒。[派生环境检查](../../../abra-experiments/task-13-omni/g1/4cd91b38db1e/omni-check-workplace/result.json)只开放通讯录查询，验证获准查询可执行，shell 和未授权发信被拒，动作与状态可导出。真实作答两个切分各 1/1，每题开放 27 项工具，经 3 次请求完成。该路径可用。仅开放 26 项工具和无需动作的分支仍缺真实样本。

`workplace` · DinD · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L20) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L310) · [适配器](../../../general-rollout/benchmarks/workplace/) · [训练](../../../abra-experiments/task-13-omni/checks/acceptance.json#L3025) · [验证](../../../abra-experiments/task-13-omni/checks/acceptance.json#L3058)

<a id="dataset-19"></a>

### 3B. dr-tulu2

训练离线检索、阅读多份材料后作答。`allenai/dr-tulu2-{web,finance,science}` 取三个完整问题文件及各自语料和索引，[上游客户端及量表](https://github.com/allenai/dr-tulu2)锁 `9ef5fd0db83c`。**1,331 → 1,232 → 1,231**。Web 隔离 46 条后补筛再去 1 条。Science 隔离 51、排除选择或歧义 2。Finance 全留。

| 域与版本 | 原始 → 最终 | 文档数 | 交付及结果 |
|---|---:|---:|---|
| Web `3107632776b7` | 1,131 → 1,084 | 258,477 | 检索事实后交短答，1/1 |
| Finance `42ea10d51164` | 100 → 100 | 3,939 | 从金融材料提取或推算答案，1/1 |
| Science `166b8fc698c1` | 100 → 47 | 13,501 | 多要点长答，预算耗尽空答 0/1 |

**环境。** 自建一张约 4.38 GiB 的 Python 3.12 共享镜像，含三域 Parquet、Lucene 索引、URL/文档 ID 到分片位置的 SQLite 表、Java 和上游客户端。启动时按本题域在 `/app` 以 UID 1001 只服务对应目录。直接全载正文会占用大量内存，故将行组重排到最多八条，仅常驻定位信息，按需读取并复核 ID，JVM 堆限 1 GiB。[本机](../../../abra-experiments/task-13-omni/images/dr_tulu2/checked.json)和[云端](../../../abra-experiments/task-13-omni/g1/4cd91b38db1e/omni-check-dr_tulu2/result.json)逐域核对文档量、样例读取和内存。每域检查一次十条命中、读取首条 URL 和拒绝越界读取本地文件。

**模型交互。** 按上游 general-web、finance 或 science 模板渲染系统检索指令，用户消息是 `question`。系统说明如何先搜 URL 再定向阅读材料。`search` 请求十条域内命中。`webterminal` 按 URL 取离线文档并在受限管道中查找、截取文本，可用 grep、sed 等缩小范围，工具输出限 10,000 字符。Science 搜索工具说明复用 Web。无通用命令行、其他域或实时网页。最多 151 步、1 小时，交最终正文。参考和量表不进工具服务的题目输入。

**两种判法。** Web、Finance 用项目短答裁判，将问题、`answer`、候选交给独立模型，按等价性二值判分。Science 持有 `rubrics`，裁判看问题、长答、编号准则和惩罚条件。保留上游分组判断指令，因共用通道接收文本，改用 JSON 返回官方工具参数，再交官方解析器。逐条 pass/fail，缺项拒收。

Science 得分为**所有命中条目的带符号权重之和除以全部正权重之和**。例如权重 +2、+1、−1，仅触发惩罚得 −1/3。全中正项且未触发惩罚才完全通过。保留权重、命中和连续分，分别按域汇总，不能把正分一律记为满分。

[离线对照](../../../abra-experiments/task-13-omni/checks/dr-clean-controls.json)覆盖 1、0、1/3、−1/3 和缺项拒收。[在线对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T210954.json)为 1 与 −1/3。Web、Finance 可用。Science 真实题经 43 次请求耗尽预算，终止为 aborted，空答直接记零，未调用量表裁判。保留此分。正式扩大该域采样前用新题核对完整长答、逐项解析和分数。

`dr_tulu2` · DinD · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L21-L23) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L87) · [适配器](../../../general-rollout/benchmarks/dr_tulu2/) · [Web](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1698) · [Finance](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1731) · [Science 空答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L1764)

## 训练桶 4 · 指令、结构化输出与开放写作

前三项合称 4A，分别保留约束协议。均为单轮文本，剥离思考后只校验最终正文。原始校验参数不作为额外提示发送。适配器从[锁定上游文件](../../../general-rollout/benchmarks/validators.json)装载规则。[合成定标](../../../abra-experiments/task-13-omni/scoring/calibrate.py)让思考中放错误答案而正文正确，再反向测试。指令任务按每个 ID 取一组参数和正负回答，验证单规则分值方向。真实多约束组合另看逐题结果。

<a id="dataset-20"></a>

### 4A-1. Nemotron 指令遵循

训练在生成自然语言时同时满足可计算条件，例如词数、大小写、重复或组合计数。`nvidia/Nemotron-RL-instruction_following` 训练来源 `bcdec57a62a1`。**46,391 → 44,637 → 44,551**。首筛去选择或歧义 563、隔离 1,150、题干重合 5、AA-LCR 全文重合 36。补筛去 86 条。此来源没有单独做源内题干精确去重。

直接发送 `prompt`。判分端按 `instruction_id_list` 和 `kwargs` 构造检查器，逐项检查正文。采用 `verifiable-instructions` 的 `f46a5ac87b14`，另接 Gym `1c3b656c4288` 的唯一计数与组合计数两种检查器。全部为真才得 1，不删首尾行，不给部分分。与 AllenAI 规则同名时仍按本源实现，例如 NVIDIA 的小写计数检查累计小写词，AllenAI 对应规则按词检查重复次数。

[定标](../../../abra-experiments/task-13-omni/scoring/calibration.json)覆盖 48 个 ID。[材料](../../../abra-experiments/task-13-omni/scoring/clean-nemotron_if.json)可判，真实 0/1，正常结束但至少一项约束未满足。整题汇总无法定位具体失败条件。可用于整题二值筛选。

`nemotron_if` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L24) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L167) · [适配器](../../../general-rollout/benchmarks/nemotron_if/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L395)

<a id="dataset-21"></a>

### 4A-2. AllenAI 多约束指令与 IFEvalG

训练同时满足多条可验证写作指令。`allenai/IF_multi_constraints_upto5` 训练分片 `2e3a77407b7f` 是题目源，IFEvalG 是评分实现。**95,373 → 86,045 → 82,987**。首筛去选择或歧义 2,794、隔离 2,991、题干重合 3,435、长文重合 108。补筛去 3,058，其中 2,505 含选项提示。

取 `messages` 第一条用户内容独立作答，不拼接其余消息。用 [open-instruct](https://github.com/allenai/open-instruct) 版本 `c1342e93c019` 解码 `ground_truth` 中的约束组合，得到 ID 与参数。逐条对同一正文调用 IFEvalG 检查器，全部通过才得 1。无需参考作文，也没有 IFBench 的 Loose 变体。

原先预计 29 类，遍历原始约束后实得 54 个 ID。[定标](../../../abra-experiments/task-13-omni/scoring/calibration.json)核对实测集合与正负用例集合相同，覆盖到每种 ID，未穷举参数与组合。[材料检查](../../../abra-experiments/task-13-omni/scoring/clean-ifevalg.json)中另用固定合成正文试调一个真实规则组合，只检查能返回二值。新作答满足该题全部约束，1/1，可用于整题筛选。

`ifevalg` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L25) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L140) · [适配器](../../../general-rollout/benchmarks/ifevalg/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L428)

<a id="dataset-22"></a>

### 4A-3. Nemotron Structured Outputs v2

训练按指定结构生成或提取字段。`nvidia/Nemotron-RL-Instruction-Following-Structured-Outputs-v2` 版本 `b0187e180294`。**62,696 → 36,175 → 35,220**。只保留无需工具或历史回复即可独立作答的输入。

**转换。** 原始直接生成 28,145、混合任务 25,768、工具抽取 8,783。带工具定义的最后一类全去。另排除含 system/user 以外角色 10,539、选择或歧义 186、隔离 6,109、题面重合 4、长文重合 900。补筛再去 955。将请求中的 system 按原相对顺序拼为系统提示，user 同样拼为一条用户消息，角色间交错和消息边界不保留。模型按原指令直接交目标格式文本。另存 `schema_type` 和 `schema_str`，不额外插入隐藏校验信息。

**评分。** 从 Gym `1c3b656c4288` 提取官方解析、类型转换及严格结构检查逻辑，无需启动 Gym 服务。先核对目标模式有效，再直接解析正文。按官方规则把对象声明的字段设为必需并禁止额外字段，XML 和 CSV 按目标做类型转换，再验证 OpenAPI 结构。全过得 1。空答、解析错误、结构校验错误得 0，目标模式异常需审计。一般不检查字段内容是否忠实于来源，除非目标约束本身限制了值。

| 格式 | 解析结果 | 最终候选 | 真实得分 |
|---|---|---:|---:|
| JSON | 原生 JSON 值 | 11,370 | 1/1 |
| TOML | 表与键值 | 1,720 | 1/1 |
| XML | 元素映射后转型 | 10,083 | 0/1 |
| YAML | 安全加载的值 | 10,404 | 0/1 |
| CSV | 表头映射的逐行对象列表 | 1,643 | 0/1 |

[格式对照](../../../abra-experiments/task-13-omni/scoring/calibration.json)每种各用一个整数字段的正确值与非法类型，CSV 用行数组。[材料抽检](../../../abra-experiments/task-13-omni/scoring/clean-structured.json)每种一题，用固定合成文本确认评分器可返回二值。真实 2/5，三条零分均正常返回且为 `validation_error`，已进入类型转换或结构检查阶段，不能据此认定语法解析失败。

**常规长度可用，长文目标未覆盖。** [长度复查](../../../abra-experiments/task-13-omni/data/lengths.json)用 `o200k_base` 统计原始消息文本（含历史）最长 23,730，初筛合并输入最长 6,211。最终池是其子集。32K–128K 缺样在清洗前就存在，增大窗口也不会补齐。需要真实长文来源并重新去重。

`structured` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L26) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L220) · [适配器](../../../general-rollout/benchmarks/structured/) · [XML](../../../abra-experiments/task-13-omni/checks/acceptance.json#L461) · [YAML](../../../abra-experiments/task-13-omni/checks/acceptance.json#L494) · [JSON](../../../abra-experiments/task-13-omni/checks/acceptance.json#L527) · [CSV](../../../abra-experiments/task-13-omni/checks/acceptance.json#L560) · [TOML](../../../abra-experiments/task-13-omni/checks/acceptance.json#L593)

<a id="dataset-23"></a>

### 4B. Arena Human Preference

从真实对话偏好数据中选可独立完成的开放写作和对话请求。`lmarena-ai/arena-human-preference-140k` 训练分片 `6322995ab34d`。**135,634 → 44,511 → 44,461**。保留问题以扩展开放表达场景，不学习原回答、胜负票或历史风格。

**母题预筛。** 取 `conversation_a` 首条用户消息，拼接纯文本并去首尾空白。排除短于 40 字符 35,697 条、精确重复 5,179、选择或歧义 1,027、隔离 1,699、题面重合 12，剩 92,020。另用 DeepSeek medium、温度 0 读请求并返回 KEEP/DROP，排除寒暄、残缺或过时问题、数理代码、依赖工具及诱导拒答等。[合成对照](../../../abra-experiments/task-13-omni/checks/screen-controls.json)验证各一个保留和剔除。该步骤只分类。

预筛期间服务重启，仍有部分请求无法确认。按原 SQLite 账本和摘要续收，[逐请求核销](../../../abra-experiments/task-13-omni/checks/screen-final.json)按互斥去向得到全文重合 19、明确淘汰 47,413、判定异常 49、未确认 28、保留 44,511。两类未决均排除，补筛另去 50。中断已按账本收口，未决样本没有被推定为有效。

**真实生成。** 直接发清洗后的首问，单轮文本。无唯一参考、无偏好对战。通过通用终止检查后，适配器只检查清洗后的正文非空，完成为 1，否则为 0。真实抽一条短写作请求，正常结束得 1/1。可用于采样和完成率统计。若要选优，仍需另行评价质量，不能用该分数当事实正确率或偏好胜率。

`arena` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L27) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L2) · [适配器](../../../general-rollout/benchmarks/arena/) · [真实作答](../../../abra-experiments/task-13-omni/checks/acceptance.json#L42)

## 训练桶 5 · FineVision

<a id="dataset-24"></a>

### 5. FineVision 单图视觉短答

训练从图表、文档和场景文字中获取信息。`HuggingFaceM4/FineVision` 版本 `3c380a731a34`，选择四种带短标答的 train 分片，避免把同一图上多组独立问答拼成伪多轮。**54,791 → 54,251 → 54,231**。

**样本转换。** 要求 `images` 恰一图，短边至少 256 像素。只保留 `texts[0].user` 和对应非空 `assistant`。后者在这里充当短标答，仅供评分。按图像字节摘要去重，保存文件位置、行偏移和摘要。初筛去小图 191、选择或歧义 3、隔离 346。补筛再隔离 20。单轮用户输入为首问和按原位置取回的原图，空 system，无 OCR 工具或专用镜像。

| 分片 | 能力 | 原始 → 初筛 → 最终 | 真实结果 |
|---|---|---:|---:|
| ChartQA | 图表读数与关系 | 18,265 → 17,980 → 17,973 | 1/1 |
| DocVQA | 文档页面问答 | 10,189 → 10,126 → 10,126 | 1/1 |
| InfographicVQA | 信息图问答 | 4,394 → 4,253 → 4,240 | 1/1 |
| TextVQA | 场景文字问答 | 21,943 → 21,892 → 21,892 | 1/1 |

**评分与验证。** 项目短答裁判同时看原图、问题、短标答和候选，等价记 1，否则 0，解析 JSON 二分类。没有使用四个原始基准各自的字符串距离、多标注投票或数值容差指标。只能按本协议比较。

[材料定标](../../../abra-experiments/task-13-omni/scoring/calibrate.py#L197)逐切分检查一张源图、作答附件和本地构造的裁判请求图像字节一致。[真实归档核验](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/accept.py#L71)另比对作答附件摘要。[在线对照](../../../abra-experiments/task-13-omni/checks/judge-2026-12-08T205810.json)对合成色块给对错颜色，验证两类分值。没有检查服务端内部缩放。真实四题均判对，可用于这四个单图首问池。新 Teacher 仍须确认支持图片输入。

`finevision` · local · [来源与版本](../../../abra-experiments/task-13-omni/data/sources.json#L28) · [最终池与剔除数](../../../abra-experiments/task-13-omni/data/clean.json#L113) · [适配器](../../../general-rollout/benchmarks/finevision/) · [DocVQA](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2597) · [ChartQA](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2630) · [InfographicVQA](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2663) · [TextVQA](../../../abra-experiments/task-13-omni/checks/acceptance.json#L2696)
