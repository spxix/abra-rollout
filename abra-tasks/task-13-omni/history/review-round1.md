# Task-13 第一轮复核（已冻结）

> 2026 年 12 月 10 日归档。两轮复核的有效结论已合入[需求](../brief.md)、[实施计划](../plan.md)和[数据集说明](../datasets.md)。以下保留当时的决定和依据，文中的时态及优先级仅适用于该轮。

**[general-rollout](../../../general-rollout/README.md) 只负责组织、打包、调度 rollout 请求，并收集分数。** 运行记录、产物交接和故障恢复仅保留完成这些职责及明确交付要求所需的部分。需要独立判分时，由框架调度配套程序并收回分数。超出职责的功能和流程一律不加。

**评测逻辑交给配套程序。** 优先采用主流模型报告广泛复用的公开实现，缺少通用实现时采用发布方代码。直接复用其提示、工具、环境操作、答案提取和评分逻辑。遵循原协议及用户明确确认的调整，接受基准自身的局限。不得自行重写已有功能、增加防作弊机制或另设作答限制、判分规则和准入门槛。旧方案中与此冲突的附加要求取消。

## 后续 rollout 统一作答预算

**后续公开评测和训练采样统一按作答类型配置预算，新增数据集同样适用。** 以表中精确 token 数为准，不再按数据集单独设置输出上限。

| 参数 | 单轮无工具任务 | Agentic 任务 |
|---|---:|---:|
| `contextWindow` | 409,600 | 320,000 |
| `maxTokens` | 262,144 | 65,536 |
| `compaction.reserveTokens` | 16,384 | 16,384 |

Agentic 任务对齐 [AbraNext PR #565](https://github.com/spxix/AbraNext/blob/e99e7dbb99dc950f61cc5abe6d7c08535f2264da/acp/config.ts#L233-L240)。单轮任务显式提高输出上限，以保留长推理作答。[历史截断复算](../../task-9-kimi-k31-pro/report.md#L78)显示，若将超过 131,072 tokens 的作答计零，DeepSeek 在数学和 HLE 上合计少答对 15 题。

新批次取消[旧日程](../../../abra-experiments/task-13-omni/omni-evaluation/schedule.json)对 ArXivMath、MathArena Apex 和 HLE-Diamond 的 128K 覆盖，三项均使用 262,144。提交前核对日程、激活模型和 `harnessSettings.maxTokens` 合并后的生效值，避免沿用旧覆盖或让单轮任务回退到 64K 默认值。

`maxTokens` 是单次输出上限。Pi 可根据剩余窗口调低实际请求预算。开启自动压缩时，单轮和 agentic 的压缩阈值分别为 393,216 和 303,616 tokens。后续训练的整条轨迹长度上限为 **400,000 tokens**，由训练侧核算。本轮完整导出轨迹，不据此截断作答或归档。

保留历史批次的冻结配置与成绩。与 [Task-11 和 Task-12 正式评测](../../task-12-scalable-rollout/report.md#L27)比较时，注明三项单轮评测从 128K 调至 256K，以及上下文窗口变化。[BrowseComp-Plus 历史验收](../../../abra-experiments/task-13-omni/checks/context-replay.json)使用 1,048,576 的窗口和 262,144 的输出上限，后续按 agentic 配置执行。

## 后续 rollout 精简审计

**公开评测和训练采样都放宽审计。** 只有偏差会影响作答协议、数据隔离、判分或样本归属，或者缺少判断这些事项所必需的证据时，才阻断相应结果。能从同一份可信记录确认的事实只检查一次。以下调整待实现，沿用上面的统一预算。

### 允许按剩余窗口下调输出

当前[归档校验](../../../abra-experiments/task-13-omni/sources.json#L792)（`core/archive.py:261-280`）已经核对激活模型的配置。[请求审计](../../../abra-experiments/task-13-omni/sources.json#L792)（`backends/audit.py:19`）又要求每次实际发送的输出上限与配置上限完全相等。Pi 为了让输入和输出装进同一窗口，会主动减小请求值。两次检查混淆了配置上限和当次可用预算，导致正常回答在进入评分前被拦下。

当前 Pi 对首轮纯文本按每 4 个 UTF-16 码元约 1 token 估算输入，另留 4,096 tokens 安全余量，与自动压缩预留独立计算。单轮窗口为 409,600 时，估算输入不超过 143,360 即可保留 262,144 的输出上限。按[AA-LCR 冻结题集](../../../general-rollout/benchmarks/aa_lcr/source.json)的完整提示离线复算，100 题估算输入为 60,179～137,205，均预计保留完整输出上限。实际请求仍待验证。

- **配置层保留核对。** 按实际生效的运行版本和模型配置检查窗口、输出上限、推理强度等。同一 Run 内相同配置可复用核对结果，仍确认各样本关联到正确版本。这样可以发现误用旧的 128K 覆盖或默认 64K。
- **请求层允许正常下调。** 单轮和多轮都允许 Pi 在配置上限内调整预算。用代表样本验证冻结运行时的调整行为，常规收集无需逐轮重建上下文或精确复算每个请求。越过上限、上限无效或有证据表明预算被错误覆盖时再拦截。短输入也普遍降到同一异常低值、截断率突增等情况先告警，定位受影响范围。
- **按可观测信息检查。** 当前归档用哈希指纹比较请求参数。指纹不同只能说明值不同，无法判断大小。取消对输出上限指纹的固定等值要求。需要逐请求检查范围时，可在请求端记录脱敏的数值或范围检查结果。旧归档仅有指纹时，结合生效配置和运行时证据复核，避免把未知值当成已验证的越界或合规。

### 其他可精简的检查

| 检查对象 | 后续处理 |
|---|---|
| 平台工具调用计数 | 无工具任务已核对启用工具、实际调用和轨迹。证据完整且一致时，重复的汇总计数异常只告警。若有越权调用迹象，仍查清再放行。 |
| 日志组织和重复元数据 | 可以唯一还原同一次作答、消息顺序和输入时，放宽日志必须恰好一份等存储形式限制。保留单轮任务只允许一次有效作答的约束，不能从多次回答中择优。 |
| HTTP 状态和平台终态 | 结合对应请求、结束原因和完整产物判断。已确认恢复的中间错误、与交付物无关的收尾错误只记录。最后一次 HTTP 状态不能单独决定答案是否有效。终止原因未知、回答不完整且原因不明或证据冲突时继续核查。 |
| 运行统计和可选材料 | 耗时、用量等辅助字段缺失按缺测记录。公开判分只要求本题评分和协议核对所需的材料。训练要求完整轨迹时单独检查训练可用性，避免混淆两种用途。 |

**沿用评测纪律。** 核对样本归属、实际作答条件、交付物和固定分母，参考答案及隐藏测试在作答期间保持隔离。模型正常失分按原协议处理。仅审计规则误拦时，优先用原归档重新核验和判分，不重采。

**改动验收。** 用短输入和 AA-LCR 长输入保留完整上限、超过单轮预算边界后正常下调、多轮上下文增长后下调作为应放行对照。用配置误回退、请求越过上限、题面错配和越权工具调用作为应拦截对照。确认告警不会阻断正常评分，真正异常仍能定位到受影响的样本或批次。用 [BrowseComp 历史原件](../../../abra-experiments/task-13-omni/checks/context-replay.json)回归超窗恢复、压缩后历史变化和缺失结束事件的情形。新窗口下实测自动压缩后继续作答、收分和导出，确认能定位压缩前后各轮实际输入。单轮任务仍须完整发送原题。

## 数据准入与运行环境

### 训练母题准入

**训练准入按实际题型、来源和任务接口判断。** 排除纯选择题、交互式算法题和合成拒答模板，保留各来源明确的专项条件及用途限制。不设额外主题过滤。初筛、补筛和复查均取消按关键词、词根或短语剔题的规则，不凭分项编号、单字母标答或题面出现 `interactive` 判定题型。数据集自身的关键词判分规则照常执行。

按修订后的规则从冻结来源重算在用候选池，更新计数和摘要，保留历史验收记录。[初筛](../../../abra-experiments/task-13-omni/data/audit.json)和[补筛](../../../abra-experiments/task-13-omni/data/clean.json)中，仅原敏感词隔离就涉及 11 个来源的 23,414 条记录。DR Tulu 2 Science 的 51 条隔离记录和 2 条疑似选择题均按新口径复核。全局 13-gram 去重继续覆盖公开评测全量母表、MMMU-Pro 同源文本、AA-LCR 全文及已确认内部测试集。同步更新候选池加载和验收条件。

### 存量实现与网络配置

**存量实现优先复查会改变输入、环境或得分的操作。** 只将最终正文交给文本评分器，避免[共用清洗](../../../abra-experiments/task-13-omni/sources.json#L792)（`benchmarks/_closed.py:23`）误删答案中合法的标签和代码。复查 OfficeQA 的非 root 启动条件、DeepSWE 的登录脚本改写和步数限制、DinD 镜像入口及权限覆盖、检索工具与上游的差异。删除无协议依据的限制和重复实现，保留必要的平台适配及已验证的低内存读取方式。

**按任务和阶段配置网络，清理以下额外限制。** 取消旧方案统一禁网、仅对部分终端题放行的限制。保留官方协议或已确认方案要求的无网、仅回环及离线检索配置。历史验收记录不改。

- **DinD 启动与判分。** 清理 [AbraNext 未传参数即断网](https://github.com/spxix/AbraNext/blob/4cd91b38db1eaabab9f12d7c537ebd99ed0a49e2/packages/pi/abra-core/general/dind.ts#L157-L161)造成的误禁网。按协议传递实际网络设置，核对[独立判分沿用作答配置](../../../abra-experiments/task-13-omni/sources.json#L792)（`core/grade.py:61`）是否符合该阶段要求，避免把筛题或定标时的断网带入正式运行。
- **预检和审计。** 移除首轮预检中的统一禁网断言，按[该轮环境记录](datasets-round1.md#容器边界与镜像存量)核对历史运行配置。同步调整[回执审计](../../../abra-experiments/task-13-omni/sources.json#L792)（`backends/audit.py:95`）及相关定标检查，按该次运行应采用的网络配置核对。
- **通用评分器。** 移除[额外拦截 Python 网络连接和 DNS 查询的钩子](../../../abra-experiments/task-13-omni/sources.json#L792)（`benchmarks/_validators.py:20-25`），涉及 MMMU-Pro、IFBench、DeepMath、Nemotron-IF、IFEvalG 和 Structured。单轮无工具作答方式保持不变。

### 容器权限、原地判分与收尾

**所有数据集按上游协议分别确定作答和判分用户。** 未指定时沿用任务镜像默认用户，包括 root。外层 Abra 保持普通用户。移除[原地判分强制非 root 的检查](https://github.com/spxix/AbraNext/blob/3b4d2fc9957f835faeebd6e63daa10b1017d5f96/packages/pi/abra-core/general/sandbox.ts#L564-L573)及相关准入限制。不得仅因内层 root 可改写文件或干扰判分而拒绝任务，也不自行降权或追加防作弊验证。

**原地判分保留作答现场。** 作答结束后，在同一容器中保留文件、进程和服务，按任务声明交付测试材料、执行配套程序并取回奖励。取消作答结束、[注入测试前和测试结束后](https://github.com/spxix/AbraNext/blob/3b4d2fc9957f835faeebd6e63daa10b1017d5f96/packages/pi/abra-core/general/sandbox.ts#L781-L832)的三处重启，移除无协议依据的空目录检查和权限改写。

**所有路径取消默认清场。** 除配套程序明确要求或用户确认外，不自行重启容器、扫描并终止后台进程或执行等效操作。按实际交付物和评分结果判断归档与判分是否完成，删除[依赖清场成功的条件](https://github.com/spxix/AbraNext/blob/3b4d2fc9957f835faeebd6e63daa10b1017d5f96/packages/pi/abra-core/general/sandbox.ts#L1058-L1076)，同步检查定标脚本及保留的 [FC 恢复入口](../../../general-rollout/backends/fc/recovery.py#L26)。收齐所需结果后正常回收资源。

**按完整生命周期核算超时。** [平台时限](../../../abra-experiments/task-13-omni/sources.json#L792)（`backends/abra.py:174`）须覆盖启动、作答、材料交接、原地判分和归档。以 SWE-rebench 为例，作答与判分分别允许 3,000 和 2,400 秒，仅在作答时限上增加 1,200 秒会提前终止判分。验收覆盖接近作答时限后继续收分。

**判分中断按已有证据恢复。** 已取回可信结果时单独处理回收异常。仅判分失败且原件可重放时，直接重判。若现场丢失且无可重放产物，保留原作答及未决原因，按既定基础设施异常规则处理。训练换题另记，不覆盖首次结果。文件交接只适配在用任务实际需要的产物，复用现有传输，核对原件及交付路径。

## 评分口径与公开评测

**评分与训练选样分开。** 保留逐题原分、量纲和失败原因，支持连续分和带符号分。ANLS、TextVQA 和 DR Tulu 2 Science 的部分得分轨迹允许进入后续训练筛选。IFEvalG 只接纳满分。Arena 完成分和 Structured 格式合规分仅表示各自检查结果。最终选样由训练侧负责。

### HLE-Diamond 裁判异常

[HLE-Diamond](datasets-round1.md#dataset-3) 新批次遇到[裁判连续解析失败](../../../abra-experiments/task-13-omni/sources.json#L792)（`benchmarks/_llm_judge.py:193-204`）时，保留原回答，按[官方程序](https://github.com/centerforaisafety/hle/blob/22ed3074b1e7b134bcbc09028d0ba320839b0655/hle_eval/run_judge_results.py#L131-L148)区分缺失裁判结果与答错。按既定上限重判，仍失败则列为未决，固定分母和历史成绩不变。

### 新增公开评测

**[IFBench_test](datasets-round1.md#dataset-8) 核验通过。** 保留现有接入方案。后续按统一单轮无工具配置评测全部 300 题，沿用官方题级准确率，Loose 为主列，Strict 为副列。无需专项修改。

**[AA-LCR v1.1](datasets-round1.md#dataset-9) 核验通过。** 保留按指定顺序拼接全文和使用修订标答的判分方案。新窗口下的输出预算按通用审计要求验收。

**[MMMU-Pro Vision-only](datasets-round1.md#dataset-10) 核验通过。** 已确认正式 Teacher 原生支持多模态输入。保留现有官方选项解析规则，提取失败计零，继续禁用随机猜测。

**[BrowseComp-Plus](datasets-round1.md#dataset-11) 人工核验通过。** 后续检索协议对齐[论文主评测](https://arxiv.org/pdf/2508.06600#page=11)。以下修正及通用审计调整仍待实施和验收。保留冻结的 150 题、统一作答预算和裁判模型约定。

- 仅开放 `search`，不开放 `get_document` 或其他全文读取入口。使用上游单工具提示 `QUERY_TEMPLATE_NO_GET_DOCUMENT`，保留引用要求。
- 使用官方 BM25 索引，每次最多返回排名前五的文档。按 `Qwen/Qwen3-0.6B` 分词器逐篇取开头 512 tokens，短文原样返回。仅需分词器，无需模型权重。
- 优先直接复用锁定的[上游检索器](https://github.com/texttron/BrowseComp-Plus/blob/046949032b0328319cc9a02663a759ec601d9402/searcher/searchers/bm25_searcher.py)和[片段截取逻辑](https://github.com/texttron/BrowseComp-Plus/blob/046949032b0328319cc9a02663a759ec601d9402/searcher/tools.py#L34-L49)，仅保留必要的 Abra 接口和隔离适配。
- 依据[首轮检索环境及专项验收](datasets-round1.md#dataset-11)修正验收口径。对照上游核验排名、文档 ID、分数和长短文片段，并检查模型实际收到的提示、工具列表和返回内容。历史批次开放双工具且搜索直接返回全文，保留原记录并注明差异。

**[Terminal-Bench 2.1](datasets-round1.md#dataset-12) 暂缓，本轮不再安排试跑或正式评测。** 冻结的 89 题中，82 题的官方判分脚本默认从 `astral.sh` 下载安装脚本并安装 uv。部分题在作答时也需要下载外部资源。当前境外网络速度和稳定性缺乏保障，下载失败或超时会影响评分。保留全部 89 题用于训练防污染，缺测单列。

待网络条件改善后再考虑恢复。届时按[原地判分通用要求](#容器权限原地判分与收尾)执行。历史三次探针均取回文件，其中两次归档未通过。将[探针记录](../../../abra-experiments/task-13-omni/runtime/isolation-48343eb578ea.json)纳入共用收尾流程复查。

## 训练来源与验真

### DeepCoder Preview

**[DeepCoder](datasets-round1.md#dataset-13) 恢复接入。** 保留 PrimeIntellect、TACO、LCB v5 训练来源，按通用规则重建候选池。用 `local` 单轮无工具作答，将归档回答和测试材料交给独立的无网 DinD 判题任务。共用预装依赖镜像，每题一个容器。按阶段选择后端，验证[独立判分](../../../abra-experiments/task-13-omni/sources.json#L792)（`core/grade.py:61`）中断后可直接重放。

锁定 rLLM 的 [DeepCoder 分支](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_reward.py#L318-L355)。PrimeIntellect 和 TACO 复用 [TACO 判题器](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_utils/taco.py#L69)，LCB v5 复用 [LiveCodeBench 判题器](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_utils/livecodebench.py#L399)。沿用配套代码提取、执行和结果比较，移除[自写判题逻辑](../../../general-rollout/benchmarks/deepcoder/__init__.py)。

**全部测试通过才接纳，失败可提前结束。** 跳过[上层默认最多抽测 15 个测试点](https://github.com/rllm-org/rllm/blob/eedfda9148ec0bf75aec0760bbaee0a654e2a681/rllm/rewards/code_reward.py#L98-L116)的步骤。旧池中 PrimeIntellect 和 TACO 分别有 13,008 和 5,984 题超过该上限，抽测还可能丢失函数名。对照三来源的标准流、函数入口、参数和列表返回值，验证超过 15 点时仍能检出错误。实测正确与错误程序、超时、内存限制和结果回收。

### SWE-rebench V2.1 RL

采用 Harbor Hub 的 [ibragim-badertdinov/swe-rebench-v2.1-rl@v1.1.0](https://hub.harborframework.com/orgs/ibragim-badertdinov/datasets/swe-rebench-v2.1-rl/latest/readme)。

- **取数。** 使用[发布方 Parquet 行仓](https://huggingface.co/datasets/ibragim-bad/SWE-rebench-V2.1/tree/26c0145ded93168b0d5d095420155901ad2d5a2f)和[配套转换程序](https://github.com/SWE-rebench/SWE-rebench-V2/blob/c24af324a648fe21673b253f628e42b5d596040f/scripts/to_harbor.py)，按需生成 Harbor 任务包。发布方说明生成文件与 Harbor Hub、[目录仓](https://huggingface.co/datasets/ibragim-bad/SWE-rebench-V2.1-harbor/tree/0e0ee91c0e8b09472167ed6edc36dd22dd8e4c09)一致，可用顶层 `manifest.parquet` 核对任务摘要。锁定上述版本，不全量克隆任务目录。
- **筛选。** 仅保留 [DeepSWE v1.1](datasets-round1.md#dataset-7) 覆盖的 `python/go/ts/js/rust` 五种语言及 `quality_flags` 为空的题，按原仓名整仓排除 DeepSWE 的 91 仓。清单实算依次为 21,272 → 18,808 → 18,720 → 18,227 题，最后一步命中 32 仓、493 题。继续按 Task-13 既定范围执行全局 13-gram 去重，再确定采样题目。
- **先选题，再同步镜像。** 选题时不按联网需求预筛，可适当多选一些作为替补。初筛后有 18,227 个不同镜像摘要，仅按需同步选中题目的预构建镜像。仓库已在镜像内检出，无需另加 `git fetch`。
- **联网定标和运行。** 对选中题目在正式联网环境运行官方标准解和判分程序，按 Harbor 声明保留作答现场。不做逐题断网筛选。确认网络、资源或环境不适配时记录原因并换题，正常模型失分不换题。
- **资源。** 从项目默认规格起步，外层 4 vCPU、12 GiB，内层 2 CPU、8 GiB，临时盘初始可用约 21 GiB。实测解压、编译和测试的空间、峰值内存及耗时。若某语言因资源不足明显损失覆盖，再针对该语言评估增配。

[发布方任务配置](https://github.com/SWE-rebench/SWE-rebench-V2/blob/c24af324a648fe21673b253f628e42b5d596040f/lib/harbor_tasks/task_files.py#L120)声明 6 CPU、24 GiB 内存和 32 GiB 存储。[Orchard-SWE](https://arxiv.org/pdf/2605.15040#page=9)使用 2 vCPU、8 GiB 沙盒，训练覆盖 V2 Python 子集。V2.1 五种语言在本平台的适用范围以实测为准。

### TMax 13K v1.1

采用 [TMax 13K v1.1 Harbor](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-harbor)。[原版训练研究](https://arxiv.org/abs/2606.23321)和[独立复用记录](https://arxiv.org/abs/2608.22631)提供选型依据。v1.1 按修订后的逐题审计和可解性记录选题，冻结 Harbor 包和审计仓的具体版本。

- **筛选。** 按 `task_id` 关联同版本[官方审计元数据](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1-metadata)。13,565 题中，保留 `in_filtered_subset=true` 的 7,015 道强模型实际通过的题，再按 `known_verifier_defect=false` 排除其中 89 道有已知判分缺陷的题。剩余 **6,926 题**进入通用清洗、全局 13-gram 去重和抽样，排除可识别的 Terminal-Bench 同源任务。
- **先选题，再同步镜像。** 初筛的 6,926 题对应 6,879 个不同镜像标签。完成去重和选题后，仅将入选任务指定的官方预构建镜像同步到内网，按摘要去重。将配套 Dockerfile 的基础镜像指向对应内网镜像，保留其余构建步骤，不重跑 `setup.sh`。
- **执行。** 使用 Harbor 的 `tmax/tmax-13k-v1.1@v1.1`，在 DinD 中按任务声明允许联网。保留作答现场，注入测试材料、执行原版判分程序并收集奖励。
- **联网异常换题。** 无需全量断网预筛。个别题确认因外网访问失败或过慢而无法正常作答或判分时，直接从候选池换题，记录换题原因。模型正常失分不换题。
- **验收。** Harbor 包提供判分程序及所需参考材料，未提供可直接回放的标准解，不影响正常判分。沿用[官方逐题验证结果](https://huggingface.co/datasets/TMaxxx/tmax-13k-v1.1/blob/main/AUDIT.md)筛题，无需自行补齐全量标准解。选代表题，用已知正确作答和空作答做正负对照，再验证真实作答到收分的完整链路。

### DeepMath-103K

**[DeepMath-103K](datasets-round1.md#dataset-16) 已通过人工核验，仅新增标答预检，待实施。** 正式抽样前，复用现有[评分器的标答处理和 Math-Verify 解析逻辑](../../../abra-experiments/task-13-omni/sources.json#L792)（`benchmarks/_validators.py:163`）逐题检查候选池。排除无法解析的标答并统计数量，避免生成后才发现无法判分。其余筛选、作答和评分规则保持不变。

### Nemotron 科学简答

**[Nemotron-RL-Science-v1](datasets-round1.md#dataset-17) 已通过人工核验，保留为科学简答训练源。** 该集有实际训练记录、逐题标答和配套判分程序。统一单轮无工具作答，复用官方逐题提示词和判分程序，待实施和验收。

- **作答。** 保留上游配置 Python 工具的题，按通用清洗约定重新统计题量。按[原始记录](https://huggingface.co/datasets/nvidia/Nemotron-RL-Science-v1)使用 `responses_create_params.input` 中的消息和答案格式要求，不下发工具声明，不接入 Python 执行环境。
- **判分。** 保留每题的 `template_metadata.output_regex` 和 `expected_answer`，复用 NVIDIA NeMo Gym 的[等价性判分程序、配套配置和裁判提示词](https://github.com/NVIDIA-NeMo/Gym/tree/bba99447857d3d5ffe9e1f0779badc67d6f8e4ea/resources_servers/equivalence_llm_judge)。按官方规则提取答案并判分，底层调用项目裁判模型。移除本项直接用通用短答裁判比较整段正文的做法。

### Workplace 判分

**[Workplace](datasets-round1.md#dataset-18) 改为在 DinD 任务容器内直接调用 [NeMo Gym 官方判分程序](https://github.com/NVIDIA-NeMo/Gym/blob/1c3b656c428850f908a9d33d39b44d3b3cd51dfe/resources_servers/workplace_assistant/app.py#L168-L192)，待实施和验收。** 作答结束后，将实际工具调用和参考动作交给官方程序，保留其重放动作和比较业务终态的逻辑，外层收取分数。移除逐步保存完整业务状态、导出 `state.json`、外部 Python 判分环境及额外的动作重放和一致性校验。保留作答所需的工具调用适配，在正常轨迹中归档动作名称、顺序和参数，验证可据此重判。接入时解除[自定义工具与原地判分互斥](https://github.com/spxix/AbraNext/blob/3b4d2fc9957f835faeebd6e63daa10b1017d5f96/packages/pi/abra-core/general/sandbox.ts#L138-L148)的限制。

### DR Tulu 2 选型与判分

**保留 [DR Tulu 2](datasets-round1.md#dataset-19) 的 Web、Finance 和 Science 三个子集。** 三者共用一张已验证的 DinD 镜像，检索和阅读均在本地语料上完成。冻结原始数据共 1,331 题，按大小写和空白归一化后无重复题面，未发现缺失标答或量表结构异常。Science 仍需补验真实长答。

三个子集复用上游答案判定组件和基础分，接入项目裁判模型。Pi 轨迹不套用 [Qwen 专用原始 token 和思考格式检查](https://github.com/allenai/dr-tulu2/blob/9ef5fd0db83cdd7b2c69f9670bd4bfc9e39c8c0a/drtulu2-client/drtulu2/training/judging.py#L268-L300)。不叠加[强化学习训练中的工具错误及缺答扣分](https://github.com/allenai/dr-tulu2/blob/9ef5fd0db83cdd7b2c69f9670bd4bfc9e39c8c0a/drtulu2-client/drtulu2/training/environment.py#L43-L53)。空答按项目口径计零。

- **Web、Finance。** 按官方 `extract_then_judge` 流程先提取最终答案，再与标答比对。移除当前通用短答裁判的一次性判断。
- **Science。** 沿用官方量表提示词、[真实裁判工具调用](https://github.com/allenai/dr-tulu2/blob/9ef5fd0db83cdd7b2c69f9670bd4bfc9e39c8c0a/drtulu2-client/drtulu2/training/rubric_judging.py#L156)、结果解析和加权计分，保留逐项结果及连续分。移除改写提示词、要求返回 JSON 文本再模拟工具调用的逻辑。用新题补验完整长答到收分的链路，保留历史空答结果。

### Nemotron 指令遵循

**保留 [Nemotron 指令遵循](datasets-round1.md#dataset-20)，单轮无工具作答。判分改为直接调用锁定版 [NeMo Gym 的 `verify()`](https://github.com/NVIDIA-NeMo/Gym/blob/1c3b656c428850f908a9d33d39b44d3b3cd51dfe/resources_servers/instruction_following/app.py#L147-L223)，待实施和验收。**

- 移除本项自写的检查器注册、约束遍历和分数汇总，接入[官方验证器](../../../general-rollout/benchmarks/nemotron_if/__init__.py)。沿用官方默认 `binary` 模式，全部约束通过才得 1 分。
- 单项检查器抛出官方程序捕获的异常时，该项记为未通过，继续检查其余约束。判分进程本身未能返回结果时仍按执行异常处理。
- 收取官方 `reward` 作为整题分数，同时保留 `follow_all_instructions` 和按原约束顺序返回的 `follow_instruction_list`，便于定位失分项。

### AllenAI 多约束指令与 IFEvalG

**保留 [AllenAI 多约束指令训练集](datasets-round1.md#dataset-21)，单轮无工具作答。筛题和判分直接复用锁定版 Open Instruct，待实施和验收。**

- **筛题。** 对原始约束调用官方 [`if_training_issues()`](https://github.com/allenai/open-instruct/blob/c1342e93c019b553fca6a86b8565c55b251ca865/open_instruct/ifeval_constraints.py#L45)，剔除返回问题标记的题。旧池 82,987 题中有 3,207 题命中，包括全文字母数上限过低、指定段落编号超过总段数等。按修订后的通用清洗规则从冻结来源重新筛选，更新题量和摘要。
- **判分。** 直接调用官方 [`IFEvalVerifier`](https://github.com/allenai/open-instruct/blob/c1342e93c019b553fca6a86b8565c55b251ca865/open_instruct/ground_truth_utils.py#L333-L381)，移除本项自写的约束遍历和二值计分逻辑。保留官方原分，即通过约束数除以总约束数。
- **训练选样。** 只接纳满分轨迹。验收覆盖部分满足的情况，例如五项约束通过四项时应记录 0.8 分，该轨迹不入选。

### Nemotron Structured Outputs v2

**保留 [Structured Outputs v2](datasets-round1.md#dataset-22)，单轮无工具作答。取消 32K–128K 长文抽取的选样和验收要求，无需补充长文数据源。**

判分直接调用锁定版 [NeMo Gym 的 `verify()`](https://github.com/NVIDIA-NeMo/Gym/blob/1c3b656c428850f908a9d33d39b44d3b3cd51dfe/resources_servers/structured_outputs/app.py#L202-L239)，收取官方 `reward` 和错误信息。删除[解析源码、抽取方法并重新组装评分器的逻辑](../../../abra-experiments/task-13-omni/sources.json#L792)（`benchmarks/_validators.py:69-114`）。五种格式均沿用官方校验规则，待实施和验收。单列参考 Schema 错误和执行异常，避免归入模型格式错误。

### Arena Human Preference

[Arena](datasets-round1.md#dataset-23) 保留 DeepSeek 作答前的母题语义筛选和现有[非空判分](../../../abra-experiments/task-13-omni/sources.json#L816)（`benchmarks/arena/__init__.py:10`）。Teacher 回答清理后非空记 1，空答记 0。该分数仅用于统计作答完成情况，无需另加质量裁判。

### 四个原始视觉问答训练集

**使用 DocVQA、InfographicVQA、ChartQA 和 TextVQA 各自发布的原始训练集。** 保留短边至少 256 像素的原图。先按题清洗去重，再按图确定性选一道合格题，保留该题完整原始标注。ChartQA 保留人工题和生成题来源。Teacher 接收原图、原问题和简短作答指令，单轮无工具。取消视觉模型裁判，直接以最终短答调用下列程序。

- **DocVQA、InfographicVQA** 复用 [Pix2Struct 的 ANLS 实现](https://github.com/google-research/pix2struct/blob/main/pix2struct/metrics.py)，在该题全部参考答案中取最佳匹配分。
- **ChartQA** 复用同一项目的 Relaxed Accuracy，沿用其数值容差和文本匹配规则。
- **TextVQA** 复用 [Meta 官方 TextVQAAccuracyEvaluator](https://github.com/facebookresearch/mmf/blob/main/mmf/utils/m4c_evaluators.py)，使用每题全部 10 份人工答案，保留重复答案以反映标注者的一致程度。

保留逐题 0～1 原分，沿用公开程序的归一化和聚合约定，区分逐题分与百分制汇总。核实原始图像、训练标注及使用条件，锁定数据与评分程序版本。四项分别验证原图传输、多标注或数值边界和真实短答收分。结果仅供训练筛选。

## 整改验收

按[原交付要求](../brief.md#交付物与判断标准)验收替换后的在用范围。冻结候选池、抽样清单、评分程序和镜像摘要，复核全量去重。对变更链路先做正负对照，再以真实样本贯通作答、判分、受限轨迹导出及回源核验。受阻项留证单列，继续其余任务。

复用[历史回放](report-round1.md#恢复并发与切换)核对既有七项协议。用新配置验证适度并发、固定 UUID 恢复、独立重判、额度暂停及生成模型切换，确认裁判配置保持独立。收尾核对在途运行与临时资源。
