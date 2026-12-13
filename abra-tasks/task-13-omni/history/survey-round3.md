# Task-13 协议与实现调研

**现有调度、工具桥和大部分评分器可以复用。** 本次改动主要涉及作答预算、分类和裁判请求、科学简答的 Python 环境，以及从 AgenticFS 直接读取作答。最后一项影响采集、审计、判分和恢复，只改导出格式仍会在开发机保存整条轨迹。

本次核查截至 2026 年 12 月 10 日，依据工作区源码、锁定的上游版本、数据元信息汇总和[历史验收](report-round2.md)。未调用模型或重新运行沙盒。本文解释依据与实现差距。[计划](../plan.md)给出执行要求，[数据集说明](../datasets.md)保留各项协议、版本、环境和历史读数。

## 作答预算的依据

### 窗口与压缩

[提交端](../../../abra-experiments/task-13-omni/sources.json#L790)（`backends/abra.py:70`）按任务是否使用工具、内层环境等信息选择预算，构造实际模型配置时会覆盖静态模型表。现有单轮值仍是 409,600 和 262,144。改动要覆盖实际提交、日程覆盖、预检、[请求审计](../../../general-rollout/backends/audit.py)和[测试](../../../general-rollout/tests/test_run.py)。科学简答新增工具池后，同一数据来源会使用两档预算。

[Pi 的实际预算行为](../datasets.md#runtime)涉及两种不同的余量。自动压缩预留 16,384 tokens。单次请求还会按输入估算和安全余量下调输出。冻结版 Pi 对首轮纯文本按约 4 个 UTF-16 码元折算 1 token，另留 4,096 tokens。[新版预算](plan-round6.md#作答窗口与训练长度)下，[AA-LCR 离线估算](../datasets.md#lcr)仍可保留全文和完整输出上限，实际请求待验证。

### 作答时限与轮数

| 任务 | 参考依据 | 当前实现与处理建议 |
|---|---|---|
| 单轮及缺少整题标准的任务 | [冻结版 Abra](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/sandbox.ts#L436)在非 FC 路径缺省为 10,800 秒 | 单轮已经沿用。无上游时限的任务可共用这一默认值，作为候选方案，尚未定案 |
| DeepSWE、SWE-rebench、TMax | Harbor 的作答与判分分别有逐题时限 | [适配器](../../../general-rollout/benchmarks/_harbor.py)分别读取。不要把历史样本的值写成全库常量 |
| OfficeQA、Workplace | 未找到统一整题时限或轮数要求 | 两个适配器均写了 3,600 秒，未另限轮数 |
| AutomationBench | [发布示例](../datasets.md#automation)为 50 轮 | 50 轮有依据，3,600 秒为项目值 |
| BrowseComp-Plus | [示例客户端](https://github.com/texttron/BrowseComp-Plus/blob/046949032b0328319cc9a02663a759ec601d9402/search_agent/openai_client.py#L559-L563)为 100 轮，另限累计输出 | 采用 100 轮，未采用累计输出限制。7,200 秒为项目值 |
| DR Tulu 2 | [训练配置](../datasets.md#tulu)区分 151 轮与 150 次工具执行，另有提醒和输出限制 | 项目只采用轮数。Web、Finance 的 3,600 秒和 Science 补验的 14,400 秒均无通用上游依据 |
| 科学简答 Python 池 | 数据给出工具接口，未据此查到整题预算 | 适用 Agentic 档。单次 Python 执行超时不能代替整题时限 |

[冻结版轮数检查](https://github.com/spxix/AbraNext/blob/b6a7caeaa6c564954a9ac9a0140dc4a7c8d6075b/packages/pi/abra-core/general/sandbox.ts#L660)仅在显式配置上限时触发。缺少上游依据时，建议沿用该行为，不额外设置轮数或工具次数。确定共用时限后同步校对[平台调度时限](../../../abra-experiments/task-13-omni/sources.json#L790)（`backends/abra.py:158`），为启动、原地验证和收集留足时间。延长平台等待不会延长模型作答。

### 逐题环境与网络

[网络对照表](../datasets.md#network)按作答和判分分别列出要求。DeepSWE 锁定版 `0b9fabbb` 的 113 份任务配置均要求断网。SWE-rebench 沿用 Harbor 联网默认值。OfficeQA 离线公报方案有[保留默认系统提示的公开先例](../datasets.md#office)，其样本范围和工具与本项目有差异。

[TMax 发布版](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-harbor)声明允许联网，作答 600 秒、判分 300 秒，工作目录为 `/app`。这解释了时限来源，未找到 600 秒适合本项目 Teacher 的证据。继续使用预初始化镜像，入选后按摘要同步并按题包装，避免重跑初始化。记录等待模型占用的时间，超时时结合现场判断瓶颈。

[TMax 收分程序](../../../general-rollout/benchmarks/tmax/__init__.py)先读二值奖励，再匹配 pytest 摘要。后一项会拒收其他测试框架的合法结果。移除项目侧格式门槛，保留官方测试所需依赖以及执行状态和日志。若验证根本没有运行，残留或占位的零值无法证明模型答错。SWE-rebench 同样要区分验证器故障与正常测试失败。

## 模型配置与截断

[DeepSeek 公开接口](https://api-docs.deepseek.com/guides/thinking_mode/)列出思考开关和 `low` 档。可先核对这两个选项在项目服务上的映射。服务使用单独的模型别名，公开参数表无法证明该路由实际支持的档位。[模型分工](plan-round6.md#模型分工)和[裁判配置](plan-round6.md#裁判配置)规定请求目标。仅凭请求成功无法确认实际思考档位或温度是否生效。

- **分类。** [批量请求](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/admit.py)发送 `reasoning_effort=none`，单题补判会调用[旧分类器](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/screen.py)的 `medium`，另有[恢复脚本](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/screen_finish.py)。需核对实际仍使用的所有入口。仅传 `none` 是否关闭思考待核实。
- **作答。** [终止检查](../../../abra-experiments/task-13-omni/sources.json#L790)（`core/grade.py:25`）扫描每轮停止原因，发现长度标记就提前返回。取消提前记零时仍要允许截断的末条消息进入正常判分，并保留步限、缺产物和证据冲突检查。
- **裁判。** [现有参数](../datasets.md#judge)散在各适配器。[当时的共用客户端](../../../abra-experiments/task-13-omni/sources.json#L790)（`benchmarks/_llm_judge.py:216-222`）既有按适配器拒收截断的分支，又有工具响应截断一律拒收的分支。初次请求、两阶段判等、量表补项、重试与独立重判均需采用相同模型设置。保留各项原消息、工具、输出格式和解析方法。客户端恢复时核对请求摘要，改用新配置重判应另存结果，避免与原请求混用。
- **8K 上限的实证边界。** [DR Science 历史长答](../datasets.md#tulu)在旧配置下三次用满 8,192，放宽后才取得完整判定。低档思考能否判完仍须复测。[量表程序](../../../abra-experiments/task-13-omni/sources.json#L778)（`benchmarks/dr_tulu2/__init__.py:196`）可累积有效项、只补缺项。最后一次补判仍缺项时，只能记录已取得的分项，整题仍未决。验收要求见[共用流程定标](report-round3.md#第三轮结论)。

## 科学简答的 Python 工具

**可以直接按原始工具声明分池。** 对[锁定来源](https://huggingface.co/datasets/nvidia/Nemotron-RL-Science-v1/tree/cc485d0ec5b5)的 150,644 条记录只汇总工具元数据。60,078 条无工具，90,566 条均只声明同一个函数，必填参数为字符串 `code`。按键排序后只有一种非空工具声明。这里是原始条数，[历史筛选后数量](../datasets.md#science)另计。

[现有转换](../../../abra-experiments/task-13-omni/data/pools.py)保留消息和提取元数据，[建池脚本](../../../abra-experiments/task-13-omni/data/alignment.py)只统计有无工具，[准备端](../../../general-rollout/benchmarks/_pool.py)统一生成单轮任务。重建时需传递原始声明、分别绑定池摘要和作答方式。不能从历史回答有没有调用工具反推分池。

[准备程序](../../../abra-experiments/task-13-omni/sources.json#L790)（`core/prepare.py:50`）按适配器限制后端，[提交程序](../../../abra-experiments/task-13-omni/sources.json#L790)（`backends/abra.py:164`）要求同批只有一种预算档。建议保留无工具入口，新增独立的工具入口，分别准备和提交，共用题目转换和判分。这样无需改动其他任务的后端选择。

**同名函数不保证相同的状态行为。** 锁定版 Gym 的 [Litmus 工具](https://github.com/NVIDIA-NeMo/Gym/blob/bba99447857d3d5ffe9e1f0779badc67d6f8e4ea/resources_servers/litmus_agent/app.py#L170-L179)重放此前成功的代码，文件追加等副作用可能重复。这只能作为实现参考。现用[科学简答版本锁](../../../general-rollout/benchmarks/science_open/source.json)绑定的是等价性判分组件，未锁定原始 Python 执行服务。

建议沿用现有自定义工具桥，在隔离的任务容器中为同一题复用 Python 会话，按顺序执行每次调用，题间隔离。按原声明传参，核对返回文本、异常和状态。执行环境、依赖、单次时限及错误后的状态行为需在接入时与可获得的上游实现对照，记录差异。禁止在开发机执行模型代码。无工具池和两池的[答案提取与判等](../../../general-rollout/benchmarks/science_open/official.py)可复用。

## AgenticFS 原件与索引

**应在分析机完成需要整条轨迹的读取和核验。** 当前链路有三处会依赖本地副本。

| 环节 | 现状 | 调整 |
|---|---|---|
| [采集](../../../abra-experiments/task-13-omni/sources.json#L790)（`backends/collect.py:129`）与[归档](../../../general-rollout/core/archive.py) | 读取会话、拼接分段、回传轨迹，本地保存完整或异常轨迹 | 在源端核对分段、工具和请求记录。仅回传定位、核验摘要和本次判分所需材料，异常分支也不落整轨 |
| [判分](../../../general-rollout/core/grade.py)与[恢复](../../../general-rollout/core/reconcile.py) | 读取本地归档及其摘要，恢复流程也检查本地证据 | 收集时先在账本保存定位。判分前即可回源，避免依赖判分后才生成的带分索引。现场产物仍在释放前收取 |
| [导出](../../../general-rollout/core/trajectories.py) | 按本地轨迹引用读回并内嵌正文 | 按账本写出索引。历史批次保留原读取路径，避免修改冻结文件 |

[分析机挂载](../../../abra-experiments/task-13-omni/sources.json#L790)（`backends/analysis_host.py:22`）通常为 `/mnt/agenticfs/eval-pre/<tenant>/<owner>/sessions/<Session ID>/`。若存在 `.attempts`，索引路径须落到对应的 `.attempts/<executionId>/`。多次执行时按回执确定归属，不能猜最新目录。原件可能包含多份状态文件，读取时沿用已有分段关联和压缩前后核对逻辑。路径指向执行目录即可。

[任务验收脚本](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/check.py#L91)也依赖本地轨迹读取，需同步调整新版验收。现有账本可保存核验摘要、用量和异常，无需新增存储服务。从空的本地轨迹目录验证回源，覆盖范围见[共用流程定标](report-round3.md#第三轮结论)。

## 建池依赖与复用边界

[新版建池规则](plan-round6.md#建池与选样)与[逐项验收](report-round3.md#第三轮结论)由计划维护。下表列出旧实现中会影响结果的环节。

| 范围 | 核查结果及影响 |
|---|---|
| 分类与旧账 | [准入程序](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/admit.py)仅解析保留或排除，旧账没有具体原因。同步调整批量、补判、恢复和统计。旧结果不能直接推算取消过滤后的数量 |
| DeepMath、Arena | [源转换](../../../abra-experiments/task-13-omni/data/pools.py)先应用难度 5 和首问 40 字符条件。只重跑后续分类无法改正这两个门槛。DeepMath 提高门槛后需重算标答预检分母，Arena 从原始首问重筛 |
| ChartQA | [第二轮按图选题记录](datasets-round1-2.md#vqa)仅按题号摘要排序，后续复扫复用同一选择逻辑。应在同图合格题中先按人工优先，再沿用摘要排序。仅调整最终抽样权重无法恢复已淘汰的人工题 |
| 入口和数量 | 结构化输出退出，科学简答一拆二，池数恰好不变。单看总数无法发现旧清单误用，须核对来源与作答方式 |
| 评测抽样 | [Automation](../datasets.md#automation)的历史日程显式传入抽样清单。[适配器](../../../abra-experiments/task-13-omni/sources.json#L790)（`benchmarks/automation/__init__.py:5`）在未指定题号时遍历全部公开题。[防污染母表](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/data/blacklist.py#L110)也依赖该默认行为。调整[评测默认范围](../datasets.md#automation)时要保留全量取数入口 |
| 评分与选样 | 复用[逐题原分与分项](datasets-round1-2.md#交付物和异常计分)。Arena 完答分、Workplace 状态分和视觉文字相似度各有适用范围，不自动推断回复质量 |

## 可复用的上游依据

以下入口沿用锁定版本，便于复查来源和判分边界。各项实测结果在数据集说明中维护。

| 任务 | 版本依据与复用范围 |
|---|---|
| SWE-rebench | 按实例关联[训练表](https://huggingface.co/datasets/ibragim-bad/SWE-rebench-V2.1/tree/26c0145ded93168b0d5d095420155901ad2d5a2f)与 Harbor 清单。[上游转换](https://github.com/SWE-rebench/SWE-rebench-V2/blob/c24af324a648fe21673b253f628e42b5d596040f/scripts/to_harbor.py)提供任务环境和验证材料，按题核对仓库、语言与镜像 |
| TMax | [Harbor 发布清单](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-harbor/blob/5305c26042bf4c312fe24cb1b6e3191a0057040a/dataset_release.json)用于定位原任务包，[审计仓发布清单](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-metadata/blob/bd6aa1e576948162025249e9bcd0401a73573f98/dataset_release.json)用于复核强模型通过和验证缺陷标记 |
| DeepCoder | 复用 rLLM 的[答案提取](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_reward.py#L98-L116)和分来源测试器。[TACO](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_utils/taco.py#L69-L137)与[LiveCodeBench](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_utils/livecodebench.py#L399)的测试输入处理分别核对 |
| 科学简答 | 以[锁定判分配置](https://github.com/NVIDIA-NeMo/Gym/blob/bba99447857d3d5ffe9e1f0779badc67d6f8e4ea/resources_servers/equivalence_llm_judge/configs/equivalence_llm_judge.yaml#L44-L59)为准。[类默认值](https://github.com/NVIDIA-NeMo/Gym/blob/bba99447857d3d5ffe9e1f0779badc67d6f8e4ea/resources_servers/equivalence_llm_judge/app.py#L214-L230)对长标答和补判有不同处理，保留长标答及提取失败对照 |
| Workplace 与 Nemotron 指令遵循 | 两者沿用[同一版 Gym](https://github.com/NVIDIA-NeMo/Gym/blob/1c3b656c428850f908a9d33d39b44d3b3cd51dfe/pyproject.toml#L28)。Workplace 比较动作造成的状态变化，指令遵循核对逐项约束。科学简答单独锁版 |
| IFEvalG | [约束标注检查](https://github.com/allenai/open-instruct/blob/c1342e93c019b553fca6a86b8565c55b251ca865/open_instruct/ifeval_constraints.py#L63-L104)在建池时运行，[约束通过比例](https://github.com/allenai/open-instruct/blob/c1342e93c019b553fca6a86b8565c55b251ca865/open_instruct/ground_truth_utils.py#L333-L381)用于作答判分。两种失败分开统计 |
| 视觉问答 | 复用[Pix2Struct 指标模块](https://github.com/google-research/pix2struct/blob/6fe25c1dc815/pix2struct/metrics.py#L20)的逐题指标，[TextVQA](../datasets.md#textvqa)按十票计算。保留原分和全部标注 |

[来源锁与建池摘要](../datasets.md#训练来源与候选池)、[已有环境](report-round2.md#离线与数据证据)和[上游版本锁](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/upstream.py)可继续复用。改动后的验收范围和通过条件见[实施计划](plan-round6.md#实施顺序与验收)。
