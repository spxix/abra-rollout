# 通用 rollout

通用评测框架通过 Abra 批量运行基准任务，收集作答、判分并生成报告。每次实验使用独立目录保存配置、运行回执和逐样本结果。历史实验沿用原入口和冻结的源码快照。规模化验收见 [Task-12 报告](../abra-tasks/task-12-scalable-rollout/report.md)，历史基线见 [Task-11 报告](../abra-tasks/task-11-general-eval-refactor/report.md)。

新批按[版本目录](configs/pools.json)核验数据来源、池索引与清洗证明。正式 DeepSeek 裁判由[共用请求配置](benchmarks/_llm_judge.py)统一设置 minimal、温度 0 和 32,768 tokens 上限。适用范围见[数据集说明](../abra-tasks/task-13-omni/datasets.md)。新任务沿用现有数据和协议时，从[跨批采集入口](#跨批采集入口)开始。两份输入、运行结果与已知限制见[第七轮验收](../abra-tasks/task-13-omni/report.md)及[独立质检](../abra-tasks/task-13-omni/traj-audit.md#问题总表)。

## 目录结构

从 [rollout](rollout) 查看命令入口。修改运行流程看 `core/`，排查平台交互看 `backends/`，核对题目和评分规则看 `benchmarks/`，单批评测配置样例位于 `configs/`。

```text
general-rollout/
├── rollout                  命令行入口，解析参数并调用检查、运行、汇总和核销操作
├── configs/                 实验配置样例、模型声明和依赖
│   ├── config.json          运行身份、源码提交、镜像、服务和资源配置
│   ├── schedule.json        基准顺序、采样、输出上限和裁判配置
│   ├── models.json          模型能力与默认请求参数
│   ├── service.py           结合模型声明和私有凭据生成服务配置
│   ├── math.txt             数学判分与数据处理依赖
│   ├── install_math.py      在分析机安装并检查数学判分环境
│   └── cloud.txt            云资源管理依赖
├── training/                整轨测量、训练筛选与索引读取器
├── core/                    跨基准共用的实验流程
│   ├── campaign.py          从题目索引和实验配置生成跨批日程，核验构建、首题与交付
│   ├── scheduler.py         跨分片定标、就绪检查、阶梯放量与容量交接
│   ├── allocation.py        各批共享的容量上限、控制器确认值与保留量
│   ├── assets.py            版本绑定、去重指纹与逐题镜像任务
│   ├── decisions.py         原件复判、六项判定与生效记录
│   ├── prepare.py           准备样本材料，确定需要冻结的源码和配置
│   ├── ledger.py            管理实验锁、清单、作答与评分记录，按固定分母汇总
│   ├── controller.py        运行主循环，跟踪在途任务，协调提交、归档和判分
│   ├── inventory.py         严格模式的账号巡检与外部运行核对
│   ├── progress.py          增量队列、完成记录与恢复检查点
│   ├── groups.py            同题多采样统计与未决组
│   ├── trajectories.py      AgenticFS 索引、核验和历史分片读取
│   ├── dispatch.py          核算可用并发，选择下一批作答和独立测试
│   ├── workers.py           分配提交、归档和判分线程池
│   ├── quota.py             识别服务额度耗尽，记录暂停和恢复状态
│   ├── archive.py           收集并保存作答原件，校验后关联到样本
│   ├── grade.py             按结束原因和基准协议判分，必要时安排独立测试
│   ├── recovery.py          按原样本恢复确认无有效回答的服务故障，保留旧 Run 和尝试计数
│   ├── reconcile.py         核查提交状态、处理故障重跑和实验核销
│   ├── timing.py            从调度快照统计并发占用、空闲时间和缺测
│   ├── diagnostics.py       按基准汇总异常与耗时，和历史样本配对比较
│   └── files.py             文件摘要、原子写入和冻结记录校验
├── backends/                与运行平台、分析机和云服务交互
│   ├── abra.py              检查登录与运行配置，构造请求、记录回执并调用 Abra
│   ├── analysis_host.py     通过 SSH 在分析机执行命令
│   ├── activity.py          运行中增量读取轨迹，观察模型等待、限流和额度异常
│   ├── collect.py           结束后从会话提取回答、产物、执行回执和请求耗时
│   ├── audit.py             对照任务声明核验实际模型参数、工具、输入和运行环境
│   ├── cloud.py             用独立 Python 环境调用云服务 SDK
│   └── fc/                  管理云函数沙盒、模板、镜像、产物恢复和独立测试
├── benchmarks/              基准版本、输入格式、工具约束和判分规则
│   ├── __init__.py          按目录发现基准并加载适配模块、版本清单和默认后端
│   ├── material.py          校验发布方文件摘要，组装闭卷题输入
│   ├── _templates.py        从锁定的上游文件提取提示模板
│   ├── _llm_judge.py        模型裁判请求、重试记录和裁决解析
│   ├── _matharena.py        两项数学基准共用的答案提取与判等
│   ├── matharena.json       锁定数学判分源码及摘要
│   ├── arxivmath/           ArXivMath 题集清单
│   ├── apex/                Apex 题集清单
│   ├── aa/                  AA 公开版四分类与净指数
│   ├── hle_diamond/         HLE Diamond 图文输入与裁判协议
│   ├── gpqa_diamond/        GPQA Diamond 选项处理与判分
│   ├── deepswe/             代码补丁、独立测试和奖励解析
│   ├── office/              OfficeQA 文本语料与两档容差判分
│   └── automation/          AutomationBench 环境终态断言与专用依赖
└── tests/                   编排、并发限制、运行流程、异常统计和云资源测试
```

## 一道题的运行流程

1. **准备。** [prepare.py](core/prepare.py) 调用基准适配器生成输入和参考材料。[ledger.py](core/ledger.py) 按基准、题号和采样序号建立清单，固定计分分母。
2. **派发。** [controller.py](core/controller.py) 根据可用并发选择样本，通过 [abra.py](backends/abra.py) 提交 Run。单题交互由所选 Harness 执行。工具题默认使用 DinD，内层容器由 Harness 管理。显式选择 FC 时，编排端还需通过 [fc/](backends/fc/) 管理额外云资源。
3. **归档。** 运行中通过分析机观察轨迹。结束后，[collect.py](backends/collect.py) 读取会话，[audit.py](backends/audit.py) 核对协议，[archive.py](core/archive.py) 将原件摘要和运行身份写入样本记录。
4. **判分与汇总。** [grade.py](core/grade.py) 按基准调用确定性评分器、模型裁判或独立测试。报告从同一批样本记录汇总成绩、异常和耗时。不同样本的派发、归档和判分可以并行。

## 环境和材料

在工作区根目录操作。主解释器使用 Python 3.12 和 [数据与数学依赖](configs/math.txt)。上海 FC 操作使用 `~/.cache/abra-coding-eval/venv/bin/python` 和[云依赖](configs/cloud.txt)。AutomationBench 使用 `.local/general-rollout/automation-env/bin/python`，以 Python 3.13 安装[锁定依赖](benchmarks/automation/requirements.txt)。符号判分由分析机执行，[安装入口](configs/install_math.py)从已验证的 Python 3.12 环境和发布方源码缓存安装到分析机受限目录，判分前检查源码摘要及 LaTeX 解析。

SWE-rebench 和 TMax 在 `prepare` 和 `run` 时也会加载云 SDK。使用上述评测解释器时，在现有 `PYTHONPATH` 末尾追加 `$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages`。

发布方文件放在 `.data/raw/general-rollout/`。数学和知识题使用对应基准清单中的文件名。OfficeQA 使用 `office/table.csv` 和 `office/reward.py`，AutomationBench 使用 `automation/` 下的上游树，DeepSWE 使用 `deep/<题号>/` 下的任务材料。GPQA 使用 `gpqa/` 下的加密包、发布说明和 simple-evals 源码。受限目录和文件权限分别为 0700 和 0600。服务凭据沿用工作区 `.private/llm/`，模型声明见 [models.json](configs/models.json)。

模型配置先按服务名定位同名条目，再匹配模型 ID。裁判和作答分别加载，已有 `/v1` 或 `/v2` 后缀的地址保持原样。每个服务的 `.env` 可用 `sandbox_url` 单独指定沙盒作答地址。省略时沿用 `url`。开发机裁判始终使用 `url`。地址冻结和核验见[通用手册](../docs/general-eval-mode.md)。

## 沙箱资源与提交参数

[提交器](backends/abra.py)调用 `abra submit`，根据 `harness` 在请求顶层写入 `repo`（默认 `abranext`，也支持 `abralite`）和完整 `commit`。框架显式保留 `sandbox=v2`。启动前按 [CLI Guide](../docs/cli-guide.md) 核对提交进程实际使用的客户端，运行期间保持版本固定。

| 入口 | 资源配置与生效范围 |
|---|---|
| 原生 CLI | [资源规格配置](../docs/resources-config.md)中的三个字段可按需填写。原始请求使用 `config.resources`，ACS 的 DinD 临时盘默认 50 GiB。 |
| 单批 `config.json` | 仅 DinD 请求设置外层规格，默认 `cpuMillis=4000`、`memoryMiB=12288`。在顶层 `resources` 或 `resources_by_dataset.<数据集>` 中调整 CPU 和内存时，两个字段须成对填写。 |
| 跨批实验 | [批次管理](core/campaign.py) 从框架基础配置生成运行配置。资源字段放在支持该功能的实验配置顶层，教师的 `provider` 不接收资源字段。 |

**DinD 临时盘可单独设置。** 从 [`a557ae7`](https://github.com/spxix/abra-rollout/commit/a557ae7970a69c7bb099cc92ebd695c209876525) 起，单批、跨批和原生多轮均可在配置顶层按下例设置容量。已冻结的批次沿用原版本和原配置。

```json
{
  "resources": {"ephemeralStorageGiB": 100},
  "resources_by_dataset": {
    "swe_rebench": {"ephemeralStorageGiB": 160}
  }
}
```

容量为 15 至 256 GiB 的整数。分项字段优先，其余继承全局值。未指定容量时请求省略该键。显式指定后，[归档核验](backends/audit.py)要求平台回读相同的整数容量。配置只对 DinD 作答和 DinD 独立验证生效，Local、FC 请求及内层容器限制保持原样。

## AbraLite 运行配置

跨批配置顶层指定 `harness` 为 `abralite`，`commit` 填已验收的 40 位 SHA。构建时传入对应的干净 Lite 工作树与远端引用，使用安装过锁定依赖的 Node 环境。控制器读取该版本原生预算并核对运行回执。复用构建时绑定同一 Harness、提交、镜像摘要和 `build.json` 摘要。未声明 Harness 的旧配置和回执仍按 AbraNext 处理。Lite 支持 Local 闭卷及 DinD，FC 沿用原入口。

在教师的 `provider.lite_settings` 下只写需要覆盖的项。窗口、输出上限和压缩预留分别用正整数 `contextWindow`、`maxTokens`、`reserveTokens`。布尔开关为 `compaction`、`microcompact`、`warm_cache`、`fallback`、`spill`、`memory`、`time_guard`。不要带入旧的 `compact_threshold`。单独调整闭卷题时使用 `single_turn_context_window` 和 `single_turn_max_tokens`，不重复设置对应的 Lite 全局参数。[单轮 256K 配方](../eval-recipes/general_eval_v2/README.md)对应 400,000 的窗口和 262,144 的输出上限。

题目协议决定工具及子代理权限。闭卷禁用工具、记忆和提醒。工具结果落盘要求能回读文件。

**新实验默认省略 `provider.lite_settings.memory`。** Lite 按每题的工具权限决定是否启用会话记忆。普通任务有 `bash` 或同时有 `read` 和 `write` 时默认开启，闭卷、Guest 自定义工具和缺少文件读写能力的任务关闭。仅在实验需要时显式覆盖，设为 `true` 也不会增加权限。复用旧实验配置创建新实验时移除旧的记忆开关，接续原实验时保留冻结值。默认配置的提交环境不应包含 `ABRA_MEMORY_ENABLED`，实际启用状态见[归档核验](core/archive.py#L390)中的 `receipt.runtime.memory`。

训练审计在原会话核对每次发送的请求，按实际历史和工具变化分段。摘要保留在原轨，OCC 只监督作答。同步与验证步骤见 [Task-36 接入验收](../abra-experiments/task-36-abralite-general/README.md)。

## 跨批采集入口

[批次管理](core/campaign.py) 从两份输入准备实验。可参考[单服务评测配置](../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd.json)。题目索引保存在受限目录，文件摘要写入配置的 `index_sha256`。索引 `sources` 指明有效池、黑名单和各数据集版本。每行用 `dataset`、`id`、`item` 和 `material_sha256` 标识有序材料。训练材料摘要对应池记录原字节。按身份排除历史时可直接取 [exclusion_index](core/assets.py) 的去重摘要集。题单产生后不再按成绩换题。

实验配置的 `purpose` 默认为 `collection`。正式训练批次初始化时会锁定账本，按数据集和题号复核历史占用。重复初始化同一批次可接续，其他正式批次不能再次预留同一道题。独立的接入验证实验设为 `validation`，原始题单和结果留在验证账本，任何验证结果都不扣正式题额。未标注的旧批次沿用原有占用，不按目录名推断用途。正式实验内部的 `pilot` 分片仍属于该实验。

配置用 `order` 固定分项顺序，`training` 标明训练分项。框架校验训练分项属于总清单，公开评测和训练来源的划分由配置方负责。`teachers` 分别指定模型和分片，`judge` 单独指定裁判。按批次依次取尚未分配的样本。用 `units`、`exclude` 指定分项，用 `take` 指定每项取数。正式采集完成提交预检后直接按可用容量派发，不配置首题验收、定标或阶梯放量。同一模型、服务的同一逻辑作答只能分到一批。配置还应固定外层提交 `commit`、构建对照使用的 `control`、整题时限、判分协议与共享上限。采样器参数只供题单生产方使用。

[并发预设](core/units.py)为 128 个作答，跨批实验可在 `limits` 中显式申请最多 256 个作答、16 个独立验证、16 个裁判。沙盒总量和共享服务额度各最多 272。工具作答与普通作答共用作答额度，`tool_reserved` 只统计工具作答及验证占用。复用旧配置新建实验时删去 `tool_slots`，历史批次按冻结源码复现。

以下操作均经 `general-rollout/rollout`。实验目录和每个批次目录使用唯一名称。控制器与评分用评测环境，构建、镜像和云端盘点使用装有云 SDK 的环境。逐题镜像的附加依赖见[环境和材料](#环境和材料)。批次运行时保持源码、配置、清单和私有目录位置固定。

| 操作 | 范围与结果 |
|---|---|
| `init ROOT --index INDEX --config CONFIG` | 校验来源和分片覆盖，冻结实验与镜像清单。初始配额为零 |
| `build ROOT --harness CHECKOUT --upstream REMOTE_REF` | 首次构建校验版本与账号、盘点存量，提交真实构建对照并验证回答和镜像。已有 `build.json` 时复用摘要 |
| `sync-images ROOT [--dataset NAME]` | 为镜像分项按需同步。可信存量只引用，新增标签有独立归属回执。相同命令可续做 |
| `prepare ROOT/BATCH` | 按分片固化材料和运行清单。历史协议中引用首题凭证的批次在首题验收后准备 |
| `schedule ROOT` | 历史定标批次按冻结的调度配置和定标凭证启动或续接分片，首次使用首级额度 |
| `scale ROOT --slot-limit N` | 历史定标批次重验凭证后升一级或缩至已配置档位，0 暂停新增作答。实际释放量以控制器确认为准 |
| `allocate ROOT --changes JSON` | 以批名为键按[服务与额度关系](#环境档位与并发)分配容量。先缩容，等控制器确认且实际占用释放后再扩容。按 `allocation.json` 和 `allocations.jsonl` 查当前及历次占用 |
| `run ROOT/BATCH` | 持锁执行或恢复。正式批次按已分配额度直接派发，续接保留原账本 |
| `certify ROOT/BATCH` | 回源复判，生成 `decisions.json` 和带分索引。历史首题验收另有 `accepted.json` |
| `report ROOT/BATCH` | 基于生效结论生成统计，分列原常规分、隔离与已审未决 |
| `deliver ROOT` | 新训练实验先做整轨筛选，再按 Teacher 和原始题序导出索引并独立回读。文件和摘要见 `training.json` |
| `retire ROOT/BATCH`、`settle ROOT` | 对账终态和执行实例，再对整批镜像、模板与沙盒盘点。仍被冻结协议引用的长期标签留存 |

**历史定标批次复现。** [配置样例](../abra-experiments/task-16-general-rollout/t16-b01/checks/config.json)的 `scheduler.calibration` 按声明顺序列出各类定标的候选单题片，主片的 `pilot` 引用同组有序候选。`grants` 按分片配置作答权重、独立验证和裁判额度，`steps` 列出作答上限的递增档位，所有档位受 `limits` 约束。任务通过 [calibrate](core/scheduler.py) 提供定标证据核查回调。框架在全局单并发下逐组验收，全部通过后由 `schedule` 协调剩余单题片与主片，镜像依赖按成员匹配。已有调度配置的批次通过 `scale` 调额，历史手工调额入口继续使用 `allocate`。重启保留原目录、凭证、回执、`scale.json` 和容量账。

训练索引在 `.data/processed/general-rollout/experiments/<实验目录名>/exports/`，评测索引在对应批名的 `exports/`。核对候选原件时使用索引、外部核对的 SHA-256、[对应版本的计量资产](training/__init__.py)和原件读取权限。用 `read-training INDEX --sha256 HASH` 独立读取，无需批次账本。资产目录由[读取器配置](training/__init__.py)指定。普通评测不加载分词依赖。

**训练计量。** 按[训练计量与基础资格](../docs/trajectory-delivery.md#训练计量与基础资格)统一使用 `deepseek-v4.1-flash-1214`。新训练实验在顶层配置中显式指定 `training_tokenizer: deepseek-v4.1-flash-1214`，由 `certify` 在[首次筛选前计量原轨](training/flash.py)。未指定该字段的历史实验沿用[冻结的计量资产](training/tokenizer.json)。正式 OCC 交付按[监督范围与全量回读](../docs/trajectory-delivery.md#监督范围与全量回读)核验各段。

**整轨筛选。** 新建含训练分项的实验会冻结 [whole-v1.1](training/post_rollout.py)、[源端规则](training/post_scan.py)、读取器和实验裁判配置。`certify` 的六项资格决定候选集，`deliver` 只对候选逐条保留或淘汰，不改评分、分母、原件和监督区间。

- 源端检查凭据暴露。DR Web 另查同轮全部调用都盲试无来源地址且内部报 404 的情况，累计至少 3 轮、12 次调用才淘汰。
- 对通过上述检查且思考命中评分词表至少 15 次的轨迹，向实验裁判发送三组脱敏片段。按 12 段核对具体假设与主要活动，至少 3 段吻合或词频至少 30 且有 2 段吻合时淘汰。筛选使用温度 0、关闭思考、输出上限 192 tokens。判定缺失、证据错配或额度耗尽时停止交付，恢复后按请求摘要复用成功记录。
- `ROOT/post-rollout/<策略版本>/` 下的 `protocol.json`、`decisions.json`、`report.json` 分别记录冻结协议、逐轨证据与去留、分项数量与监督量。独立核实的参考泄漏、判分篡改、执行或数值矛盾可在首次交付前通过可选的 `confirmed.json` 数组及 `confirmed.sha256`（JSON 字符串）提供。每条用 `sample_sha256`、`projection_sha256`、`archive_sha256` 绑定候选，`reason` 取 [CONFIRMED](training/post_rollout.py) 中的一项，`evidence_sha256` 须匹配该条原件、来源或现有证据。协议封存后不得追加。

**历史重放。** 旧实验首次用 `deliver ROOT --post-rollout` 启用筛选，此后交付沿用该协议。新版清单位于 `ROOT/post-rollout/whole-v1/training.json`，保留原 `ROOT/training.json`。追加 `--offline` 时只接受匹配的模型缓存，仍须能访问分析机原件。

每题的 `http.answer` 与 `http.judge` 按服务、调用和尝试序号记录时间、状态和可见请求标识，共用本行的 Run、Session 和 Task 身份。经过本地代理时记录客户端收到的响应头，不能据此区分代理改写和上游原值。没有收到响应头或 ID 的字段留空。

**复判与恢复。** 需要复判的模型裁判题只回放已归档的返回。若原隔离原因与全部尝试复现的耗尽原因相符，按已审计未决入账。回放时遇到缺少返回、额外返回或请求摘要错配会中止发布。中断续做可以复用逐题判定缓存，命中时不会完整重验原件和原判。复判、交付、汇总和只读核销可以按批次记录的编排提交回查原文件，所在 Git 仓库须能读取该提交。首次派发和普通续跑仍校验工作目录源码。

TMax 的隐藏测试文件在验证阶段经普通文件名传输，随后在原测试目录恢复点号开头的文件名。遇到既有批次的 `Invalid verifier path`，先核实原 Run 终态、该样本零模型调用、无回答和无产物。仅在这些条件都满足且可按原文件重建时，以 `release-infra BATCH --evidence FILE` 留存故障证明，类型为 `verifier_path`。原始清单和输入留存。恢复绑定在 `repairs/`，重启时核对修复提交、原隔离记录及新旧输入散列。重新分配并发 1 后执行 `run BATCH --slot-limit 1`，只接续待派样本。

**离线验证。** 独立验证使用离线路由，允许启动时写入一条符合固定零重试与 7,200 秒超时配置的 `abra.transport` 事件。真实模型请求、HTTP 尝试、工具活动、额外事件或缺失的测试导出均不能通过审计。

**共享账号。** 新建跨批实验默认只管理本实验。构建前核对本实验回执和初始容量，派发时按分片回执保留未确认、排队和运行中的占用。其他实验的 Run 不阻塞构建、定标或扩量。作答与裁判仍受服务额度、实际平台限制及实验总容量约束。需要独占账号时，在实验配置顶层、初始化之前显式设置 `"exclusive_account": true`，构建前和运行中将核对全账号在途，未知 Run 阻止新增派发。已冻结的运行配置继续沿用其原有模式。

**核销。** 默认分片按原 UUID 逐一回读，外部在途数留空。整批核销仍按全账号清单单列其他在途。涉及 FC 删除时始终先核对全账号，归属不明则禁止删除。全部额度归零、正式判定已封存且没有 FC 资源时，可只读核对本实验终态和容器退出回执。`settle` 覆盖构建、作答及验证的全部 UUID，另列账号的其他活动数。没有外部在途时，整批入口检查分片核销文件是否存在，具体回读结果保存在各分片的 `retirement.json`。镜像仓库按绑定和批前快照核实增量，不删除仍被引用的标签。


## 单批实验入口

使用唯一的实验目录名。将 [config.json](configs/config.json) 和 [schedule.json](configs/schedule.json) 复制到该目录，核对服务、提交 SHA、镜像和身份。日程按 `order` 排序，`ids` 可按数据集映射到所选题号字符串列表，`samples_per_case` 默认 1。工具题默认 DinD，显式 FC 在配置的 `backends` 中按数据集指定。裁判服务单独配置。基准任务的 LLM 判分共用 [configured](benchmarks/_llm_judge.py) 的 minimal、温度 0 和 32,768 tokens 单次上限。修改配置后对原答独立判分可用 [Task-13 复判入口](../abra-experiments/task-13-omni/README.md#独立复判)。

```bash
umask 077
: "${D:?指定实验目录}"
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
R=general-rollout/rollout
"$PY" "$R" check "$D"
"$PY" "$R" summary "$D"
```

### 环境、档位与并发

- 在首次 `check` 前核对 `platform_url`、`email`、`tenant`、`owner`、共享模板 `revision`、外层 `commit` 和镜像摘要。项目使用 eval-pre。分析机参数放在 `analysis`，可指定 `host`、`host_key`、`user`、受限凭据文件名 `password_file` 和挂载根 `mount`。若需自动定位，先运行 `python -B general-rollout/configs/resolve_mount.py "$D" --environment eval-pre`。它从远端 `~/MOUNTS.txt` 匹配环境和唯一的租户、owner 会话目录，把根路径写回配置再冻结。冲突或多解时拒绝写入。
- 同名模型按 `model_profile` 选档案。`thinking_level`、`thinking_map` 和 `sampling_params` 控制思考及采样，日程可用 `thinking_by_dataset` 和 `sampling_by_dataset` 分项覆盖。新服务先核实原生字段、关闭语义和工具回传。Task-12 服务关闭档实测使用 `off` 到 `none` 的显式映射。其他服务须按实际请求定标。归档逐次核对响应思考字段指纹。目标为 `off` 时，非空思考按协议异常处理。其他档位允许单次响应无思考。
- 外层 `resources` 用毫核和 MiB，内层 `limits` 用 CPU 核数和 MiB。对应的 `resources_by_dataset`、`limits_by_dataset` 可分项覆盖。显式 FC 可在 `cloud` 设置账号 `account`、区域 `region`、实例 `acr_instance`、仓库 `registry` 和追加保护的 `protected_templates`。
- `slots` 限制作答，`judge_workers` 限制裁判，`verification_slots` 限制独立验证，`sandbox_slots` 限制作答与独立验证的物理总量。确定性判分走独立线程池。多实验并行须事先划分预算。同额度使用相同 `quota`，额度耗尽暂停跨实验生效。
- 作答和裁判的 `service` 或 `quota` 任一相同，`status.json` 中的 `shared_service` 为真。两者合计还受 `service_slots` 限制，分片共享槽为零时两边都停止新增。两者均不同时各用自己的并发上限，作答侧限流不压低裁判并发。独立分片将 `service_slots` 分配为 0，全部独立时实验总上限也可设为 0。
- 账本对每个维度取目标、已生效和仍在途占用的最大值。独立分片的实际共享槽占用为 0，显式分给它的共享槽仍会预留，调回 0 并经控制器确认后可转给其他分片。缩容和重启不会提前释放未确认的占用。
- `status.json` 的 `free` 是本轮预留后还容得下的作答数。它同时受作答上限、物理总槽和共享服务剩余额度限制，共享裁判已占用的并发会扣除。首题、挂起、额度暂停等门禁仍可能阻止派发。时间线按该余量累计空闲槽秒，作答预留率仍按原作答容量加权，不缩小分母。

### 模式切换和恢复

实验配置中的 `isolation_mode` 仅控制调度容错。接入新模型、服务或题集时，建议先用默认 `strict` 和较低的 `--slot-limit` 贯通前段样本，排清协议、路由和工具问题。稳定后暂停控制器，待其退出再修改 `config.json`，在原目录以 `sample` 放量无人值守采集。也可按同样步骤切回 `strict`。首次生效和变更写入 `events.jsonl`，重新生成的 `report.json` 列出当前配置、历史和实际隔离数。

`strict` 在启动及核销时全扫账号，运行中后台巡检，未知外部在途或连续三次巡检失败会暂停新增派发。协议异常挂起相关数据集。`sample` 仅追踪本实验回执，由操作者分配共享预算，可隔离单样本。两种模式均保留身份、额度和资源门禁。隔离样本占原评测分母，切换模式不会清除挂起或隔离。严格模式须全评分，核销前须结清隔离、归属和引用检查。

**数据集异常率与熔断。** 首次 `check` 前可在 `config.json` 设置正整数 `isolation_window`（默认 20）和 `isolation_threshold`（默认 5，不大于窗口）。`status.json` 和 `report.json` 的 `isolation` 按数据集列出累计与近期的隔离数、已结算数和比率。已评分与已隔离样本按数据集、题号、采样序号去重。正常零分只进分母，未结算不入窗，空分母的比率为 `null`。累计值供观察。最近窗口内隔离数达到阈值即暂停该项新增作答，未满窗也可触发。同项收集、归档、独立验证、判分和其他项补位继续。

控制器按完成顺序登记结算。隔离记录保存当时已登记的评分数和隔离顺序，重启结合评分日志与检查点恢复。若中断时已有评分文件尚未登记，仅将这些文件按修改时间补入，同时间按路径排序。旧批若缺少隔离顺序，只读汇总将相应近期统计留空。`paused` 和 `reason` 表示当前熔断，`last_trigger` 给出触发样本、窗口分母、阈值及隔离身份。即使窗口回落也不自动恢复。

**补采耗尽与来源暂停。** 达到三次上限仍确认无交付时，保留活动归属、末次归档和隔离记录，另记 `.exhausted.json`，不得再派该样本。仅当同来源队列全部是仍有次数的已核实补采，且每一条暂停触发记录均能独立解释时，控制器才归档触发证据，恢复这些补采。触发原因可以是补采耗尽、已核实释放、正常交付后的裁判格式异常，或同一 Run 中已结束且证实中断的作答。尚有其他题在途的 Run 必须先等终态再释放该题。未知故障、未提交新题或非自动释放仍受暂停保护。来源单独停派和共享额度暂停继续生效。

**人工解除。** 暂停控制器并等待退出，核对 `answer-holds/<数据集>`、对应 `quarantine/` 和原件。确认可恢复后将该作答挂起文件移到审计证据目录，再按需处理隔离并在原目录续跑。保留隔离记录时仍计入统计，下一次隔离达到阈值可再次触发。单独核对 `holds/<数据集>` 的首题、协议或身份阻断，解除作答熔断不会解除这些门禁。

首次检查冻结清单。在线前按[登录说明](../docs/abra-login.md)核对账号、在途与资源归属。`run "$D"` 默认直接按可用并发上限（`slots` / `--slot-limit`）满额派发，不再强制单题 readiness 探路等待；若需单题试水验收，可显式传 `run "$D" --pilot 数据集` 单并发贯通。运行中可调整日程的 `generation_slots`，命令行上限仍生效。创建 `pause-controller` 让控制器停止新增派发并等待工作线程退出，移除标记后原目录接续。

每个 `数据集/题号/sample_序号/` 的 `answer.json` 关联 Run、Session、Task、实际归档布局和可用的 Execution ID。会话根布局可能没有执行 ID。按 Run 回查 `runs/<UUID>/receipt.json` 的样本映射。新批次的受限输入与判分凭据在 `.data/processed/general-rollout/experiments/<实验名>/` 同构目录。采用 `agenticfs` 时按回执指向的原路径回源。评分通过答案记录哈希绑定原件。缺分时汇总保留分母，不发布百分比。用 `report "$D"` 保存脱敏的 `report.json`，其中列出服务、模型、后端、基准清单摘要、计分分母、暂停范围和核销状态。

提交不明时先核对原 UUID。仅确认未受理后使用 `resume-unconfirmed --run-id`。运行中和终态归档均检查明确耗尽信号，普通 403 单独核实。同额度持久暂停，独立确定性判分继续累计失败并按原上限隔离或挂起。补额后使用 `recover-quota` 实测恢复，独立裁判用 `--judge`。经核实的基础设施故障由 `release-infra --evidence` 核验原件状态与证据摘要。保留旧回执，每阶段最多补两次。审计、在途和资源引用结清后执行 `retire`，检查删除后回读。

**评分职责。** 框架核验身份、产物完整性和奖励合法性，直接采用有效官方评分。DeepSWE 的测试明细或补丁状态与奖励不符时，`reward_conflict` 仅供诊断，不改变分数、派发、导出或核销。独立测试退出码 124 仍按超时计零，缺失或非法奖励归入判分异常。

### 无有效回答的自动补采

正式采集的 sample 隔离模式由[控制器](core/controller.py)持批次锁执行[恢复检查](core/recovery.py)。只有平台 Run 已终态、该项明确失败，且原回执、会话、已验证归档及实际输入一致时才检查故障原因。需要有服务或网络故障证据，并确认没有交付答案、有效产物或正常结束记录。单独出现历史 HTTP 503 不触发补采。末次请求收到 HTTP 200 后中断时，回到已验证的会话记录检查失败事件、末轮内容和上游服务或网络错误。判据只回传布尔值，错误正文留在分析机。已有答案、拒答、截断、内容过滤、格式错误、参考争议、判分或验证失败均保留原作答。证据不足的样本保持隔离，核对后再处理。额度暂停仍由共享服务门禁控制。

**FC 模板绑定。** 派发、补采和核账按原始任务配置、镜像摘要和批次模板记录复算绑定模板 ID 后的输入摘要。原地补采还须核实模板就绪，并逐文件核对实际输入。模板核销后仍可离线核账。模板、镜像或输入不符时保留原归属并记录异常。

**DinD 拉取超时。** 对尚未启动内层容器的失败，核对哈希绑定的原始归档、原始输入、环境、镜像、题目身份和提示摘要。Lite 已开始拉取，至少经过 600 秒仍无成功标记，平台明确失败并已清理，且模型调用数为零，无请求、助手消息、工具记录、产物或回答，才按 `image_pull_timeout` 恢复。保留原 Run 的归档，禁止伪造有效作答或通过环境校验的记录。单独缺失网络字段、拉取成功后的报错或普通作答超时均不符合这一条件。批量拉取失败时隔离对应来源，接续其余批次与在途收集。

控制器先写恢复记录，按原 Run 归档失败的 answer、隔离记录和诊断文件，再释放该次作答的所有权。原回执、已验证归档和原始轨迹继续保留。重启先完成已落盘的恢复事务，再从剩余所有权还原队列。原样本使用同一数据集、题号、采样序号、模型、输入与运行配置重新进入普通并发队列。每次已确认失败后才允许产生下一份提交回执，每个样本含首采至多三次。提交未确认时仍查原 UUID。有效补采成为该样本唯一有效结果，已封存的评测与交付禁止自动变更。

`status.json` 中 unique_questions 按数据集与题号计数，unique_samples 还区分采样序号。answer_attempts 为所有作答提交记录数，repeat_attempts 为其超过独立样本数的部分。补采占在途并发和实际服务用量，计划题数、原始样本分母和独立题目额度不变。裁判传输故障令该批裁判并发在 90 秒内降至至多 1，判分格式不符按单题受控重试，参考争议直接复核，作答端的错误不降低独立裁判并发。

对在跑或已结束批次，从 general-rollout 目录执行 `python -m core.accounting BATCH` 可离线核对题数、采样次数、补采次数、在途与回填状态。[通用核账](core/accounting.py)复核回执、端点、输入、释放证据与唯一活动归属，对作答待核、判分争议、裁判格式或传输故障及验证器异常分别计数。验收封存后再核对生效判定及归档证据，原异常经重放取得有效评分的样本单列在 `resolved_by_replay`，不重复计入未决。核账不派发、不改变样本状态。状态查询失败时，已确认结束的项保持释放，FC 仍需归档完成。未确认的提交继续占槽。跨批计量从每条回执首次落盘算至作答结束，缺少结束证据时继续占槽，补采也单独计入实际并发。

在跑旧批次接入时，基于原冻结提交检出经核验的控制器修复版，保持适配器、模型、调度配置与材料不变。待原控制器交出独占锁后，从该检出执行 `python -m core.recovery BATCH`，复核历史 manifest、活动所有权、原始回执、作答和判分摘要。运行版本变更绑定于 recovery-update.json，后续迁移保留上次记录。新建批次直接冻结恢复模块。严格模式与未验证归档仍走原证据核查入口。

## 训练资产与质量审阅

[OCC 正式入口](occ)接续已筛选的训练索引。`occ deliver` 按完整原轨运行上游审计、增量 DeepSeek Judge、格式验证、`deepseek-v4.1-flash-1214` 计量与基础资产生成。`occ verify` 执行全量回读，`occ mix` 根据[配方](../data-recipes/general_2026_12_23_v3/)独立生成通用合版数据。每条原轨投机审阅最多三次，新增质量最多两次。只对疑似排除或无法判断者独立复核，仍有争议的单列未决。详见[交付手册](../docs/trajectory-delivery.md)和[报告与 HTML 规范](../docs/trajectory-report.md)。

默认交付根目录为仓库同级的 `general-rollout-traj/`。基础数据和通用合版数据按[正式来源名](training/occ/sources.json)及日期、版本生成标识，直接写入 `datasets/<data_id>/` 与 `mixtures/<data_id>/`。历史 Parquet 在 `legacy/`。本地清单 `reports/assets.json` 记录两类资产，`occ upload` 可按单个数据 ID 独立归档。合版 README 中的配方和统计可用 `occ extract-recipe` 无损取回。归档不会发卡，只有独立的 `occ send-card` 入口会发送消息。

## 多采样与受限导出

在日程中设置每题次数 `samples_per_case`，可用 `samples_per_case_by_dataset` 按项覆盖。同题共用输入，各次作答、判分和故障证据独立保存。完整组按题统计均值、总体方差及不超过采样数的 Pass@k。后者表示从本题样本中不放回抽取 k 次至少一次通过的概率。未决组保留分母，完整组的分布单列。

默认配置 `trajectory_storage=agenticfs` 时，完整轨迹留在分析机。采集在源端核对分段、请求上下文与工具往返，账本保存定位和摘要。判分与恢复按原执行目录回读末答，独立产物仍按摘要核对。`rollout export "$D"` 再次回源，向受限 `exports/<摘要>.jsonl` 写入已结清样本的身份、路径、分数与终止原因。未决和隔离样本另查账本。跨批训练先由 `certify` 核验[六项资格](../docs/trajectory-delivery.md#训练计量与基础资格)，再由 `deliver` 按冻结协议完成整轨筛选和交付，单批导出中的满分或 `--clean` 不足以判断训练资格。使用旧冻结版本的批次仍可读取原有分片和 `.jsonl.gz` 导出。可按 `--min-score`、`--max-score`、`--min-variance` 和 `--clean` 筛选。方差筛选只使用完整组，正方差表示该题存在不同分值。单独使用 `--quarantine` 导出隔离事件。核对导出数、计划数、隔离数及审计状态后再判断覆盖率。受限文件不得入库或复制到公开结果目录。

IFEvalG 完整导出保留逐约束通过比例。单独生成满分训练候选时使用 `rollout export "$D" --dataset ifevalg --min-score 1`。两次导出分别按内容摘要保存。

## 默认报告中的异常

`summary`、`run` 结束时的汇总和 `report` 均包含 `diagnostics`。每个基准按样本统计作答预算到期、长度截断、步数耗尽、长等待、模型错误、裁判传输异常、最终裁判失败、判分阶段异常及确认后释放的验证环境故障。判分阶段异常包含已恢复事件。DeepSWE 适配器另列独立测试超时、空补丁、应用失败和诊断日志缺失。新增基准可由 `anomalies(result)` 返回专有标记。所有标记可重叠，均不参与计分。

`diagnostics` 中各诊断标记的比例以有观测的样本为分母，另列计划数、缺测数。各组给出运行、作答、模型、等待、裁判和独立验证等可测耗时的次数、中位数、P95、最大值和总和，单位秒。请求耗时按次，其余按样本。作答等待占比只对同时有作答时长和逐次等待的样本计算。

归档时从同一轨迹提取请求到首个响应头的间隔。一次等待达到 60 秒即标为长等待，阈值只用于排查。中止时计到可见终点并标记未收到响应头。旧归档仅有平台累计首字节时长时，只有单次调用可代用。裁判时长按本地请求与结果落盘或故障记录估计，复制时须保留时间戳。首个作答请求发出时的裁判并发只统计本批有完整区间的客户端，结合服务配置判断是否竞争。

`report` 同时保存脱敏逐样本文件。下次运行 `rollout report "$D" --baseline "$OLD/report-samples.json"` 即按基准、题号、采样序号配对。核对两批题集和协议后解读结果。异常率变化只用双方均可观测的配对，单位为百分点。分别给出本轮异常组、历史异常组、双方可观测且至少一侧异常组的各指标总分差和升降题数。缺分不补零。两份样本文件的摘要保存在汇总中。

## 基准扩展与测试

在 `benchmarks/<名称>/` 放置版本清单、材料和评分适配，由[目录发现逻辑](benchmarks/__init__.py)按名称加载。目录下保留一份版本 JSON，工具声明可另用 `tools.json`。模块默认使用 `local`，容器任务声明 `backend = "dind"`。模型裁判的请求与裁决解析参考 AA，客体自定义工具、运行文件和导出物参考 AutomationBench。闭卷确定性评分示例见 [GPQA Diamond](benchmarks/gpqa_diamond/__init__.py)。需要独立测试环境时参考 [DeepSWE](benchmarks/deepswe/__init__.py) 的文件、命令和输出声明。只有新增执行能力时才需扩展后端或 AbraNext。

在本目录执行 `python -B -m unittest discover -s tests`。FC 模拟测试另用云解释器执行 `PYTHONPATH=.:tests ~/.cache/abra-coding-eval/venv/bin/python -B -m unittest fc_contracts`。

数据集答案裁判最多接受三次模型输出，首个有效裁决锁定。读取超时和可恢复 HTTP 错误单独记录，由调度器退避重试。连续失败时保留未决，按原作答续判。复查冻结批次使用对应源码快照。
