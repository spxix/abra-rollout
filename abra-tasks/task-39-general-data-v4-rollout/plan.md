# Task-39　Carbon V4 接入与采集计划

**本轮尚未启动。新会话收到用户开跑指令后，先派 DR Tulu 2，同时接入其余六个来源。** 共 4,627 题，单题单采。按[任务目标](brief.md)执行，[采集清单](carbon-source-survey.md)列出各数据集的固定版本。

## 开跑顺序

1. **建新批次。** 从主工作区加载 [env.sh](../../abra-experiments/task-39-general-data-v4-rollout/env.sh)，用 `REVISION` 指向干净的编排检出。构建回执、服务配置和[实验目录](../../abra-experiments/task-39-general-data-v4-rollout/)使用主工作区原路径。每批使用唯一的 `t39-` 名称，按队列优先级加数字前缀。在 `.data/pools/task-39-general-data-v4-rollout/` 写入同名 `.index`，沿用[批次协议](../../general-rollout/README.md#跨批采集入口)。[派发入口](../../abra-experiments/task-39-general-data-v4-rollout/operate.py)从索引读取来源与分项，[共享调度](../../abra-experiments/task-39-general-data-v4-rollout/share.py)只纳入已登记批次。
2. **先派可用库存。** 复用 [DR Tulu 2](../../general-rollout/benchmarks/dr_tulu2/__init__.py) 离线工具，数据集名 `dr_tulu2`，分项 `dr_tulu2_web` 和 `dr_tulu2_finance`。Web 487 题、Finance 32 题合计 519 题可先派发。修正[跨模型占用判断](../../general-rollout/core/campaign.py#L110)后加入 Web 26 题和 Finance 32 题。若启动前已修正，直接合并派发 577 题。
3. **并行接入和补位。** 按下表顺序推进。每个来源独立冻结输入、运行配置和评分器，通过离线核验与提交预检即加入同一队列。前项暂不可用时继续扫描后项。无需等前批结束或全部来源接完，不定标、不试跑、不逐级放量。

## 来源与判分

| 来源 | 题量 | 作答环境与判分依据 |
|---|---:|---|
| DR Tulu 2 Web | 513 | 离线搜索与读页。用官方模板提取末答并对照参考答案，另核对跨页证据链 |
| DR Tulu 2 Finance | 64 | 离线检索 SEC 申报。用官方金融模板判分，另按原表、单位、期间和脚注复算，标记实际跨页或跨文件的解答 |
| Nemotron-SFT-Math-v4 | 800 | 从全部 12 个分片选题。闭卷解答，按等价表达、取值域和题设条件验算。原有长解仅供选题和复核 |
| PolyMath | 800 | 从竞赛题中选高难题，闭卷作答。对照原始条件、参考解和等价答案判分 |
| Cisco RL Reasoning | 600 | 全学科闭卷作答。可验证题核对数值、符号、单位或结论，附评分细则的题逐项判定 |
| SPARK-234K | 600 | 闭卷回答科研问题，按给定条件、证据、关键推断和最终结论复核，接受成立的等价解法 |
| EnvFactory-RL | 250 | 每题重置工具环境，按对话进度开放工具，核对调用参数、返回、目标状态和末答。独立调用允许换序 |
| OpenResearcher | 1,000 | 从 6,102 道问答选题，接入[官方离线语料及索引](https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Corpus/tree/8367703babe6e080899a48782f365c284c32b668)。按参考答案判分，回查检索证据。隐藏原轨及证据标签 |
| **合计** | **4,627** | **闭卷 2,800 题，工具环境 1,827 题。余下 373 题不自动增派** |

科学对齐 [HLE-Diamond 的知识与推理分区](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L70)，优先专业判断、多步推导、辨析假设与证据。不得因学科、评分形式或缺少历史长解剔除题目。模型通过率和参考解长度仅作难度参考。记录实际覆盖，来源不足时如实列缺口。

## 建池与隔离

- **来源与输入。** 按来源名锁定版本及预算，核实训练授权、划分和文件摘要。固定题序并按来源不放回抽取。只向模型提供题目和协议允许的材料及工具。答案、评分细则、示范轨迹和目标调用留在判分侧。受限材料按仓库规范保存在 `.data/`，清单仅记录摘要与计数。
- **训练去重。** 建池和提交共用同一判据。对照历史 Carbon 实采及本轮跨源记录，仅在完整题目和模型可见输入均相同时判重。仅入池、未实际采集或仅其他模型作答的题可用。当前在途与待确认记录持锁占位，防止并发重提。离线回归覆盖完全重复、输入不同、跨模型可用和重启幂等，并复核 [Carbon 历史实采](../task-16-general-rollout/report.md#L108) Web 508/1,021、Finance 36/100。
- **评测隔离。** 复用[独立评测检查](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py)对照全部评测版本，检查来源标识、题面、变体、参考材料、检索库和工具可见数据。严格隔离命中项及相关证据，未决项单列。评测匹配规则只用于防污染。

## 运行配置

| 项目 | 固定配置 |
|---|---|
| 编排 | `/SPXvePFS/users/wndai/abra-rollout`，`main` 基线 `b59ba9bbbf8d3f3641ffe6f6198bbdfeeca32fe4`。清理及构建切换已在本地提交 `8daa04a229f8188c1c33511ea9c45fa59aae7069`，未推送。各批使用干净检出，记录实际版本及配置摘要。接入后续来源时保持在跑批次冻结 |
| 外层 | `/SPXvePFS/users/wndai/AbraLite` 的 `wndai/general`，派生基线 `a01a0588fd805f8e295cc1c104e314a9282fe54f`。本轮所有新批次在提交顶层指定 `repo=abralite`、`commit=c3532280db9ecc7c5e259faed59a33feb907f58c`，直接复用 [Task-36 构建回执](../../abra-experiments/task-36-abralite-general/c3532280db/build.json) |
| 教师 | `google/gemini-4-carbon`，high，服务默认采样，单题时限 10,800 秒。核对实际请求预算与思考回传 |
| 闭卷 | Local，关闭工具。上下文 400,000 tokens，输出上限 262,144 tokens |
| 多轮 | DinD，4 核、12 GiB 内存、50 GiB 临时盘，仅开放任务工具。上下文 360,000 tokens，单次输出上限 65,536，压缩预留 32,768，沿用默认压缩策略 |
| 判分 | 确定性验证优先。需语义判定时沿用独立 `deepseek-v4.1-flash-1214` 裁判，minimal、温度 0、上限 32,768 tokens |
| 共享上限 | 沿用[已配置额度](../../abra-experiments/task-29-general-rollout/t29-b02/checks/config.json)，作答 256、独立验证 32、裁判 32、沙盒合计 288。按实时可用容量补满 |

**构建复用。** 按 [Task-36 验收证据](../../abra-experiments/task-36-abralite-general/c3532280db/evidence.json)核对 `build.json` 的 SHA-256 为 `fe1e2fc4730cadf36687b9ad45e501f4e78445b0e710750aae76b83135820e15`，镜像摘要为 `sha256:558c22f070bc854e92e84272fb98035384521d9096594d85d8a4c1f24617895c`。核对构建 Run 的镜像和 OCI 版本标签。回执缺失或不匹配时停止建批，不重建镜像。

**启动预检。** [版本校验](../../general-rollout/core/build.py#L29)要求干净工作树、校验引用与请求提交一致。核实已验收提交在远端可达。若共享分支后续前移，使用独立干净检出和固定引用，保留共享工作树。按[登录说明](../../docs/abra-login.md)核对 eval-pre、owner、在途与资源余量、服务额度、镜像、模板变量净化、挂载、工具权限和超时。离线验证题池摘要、参考答案隔离和评分正反例。

**连续派发与故障处理。** 预留和实际占用按批次取较大值，释放前不转派额度。持锁写入固定 UUID 和脱敏回执后提交，状态不明先回查原 UUID。排队、未确认、在途和未释放实例去重占槽，释放即补位，归档和判分并行。按时间记录占用、补位和空闲原因。局部故障仅隔离受影响项，明确额度耗尽时持久暂停共享该额度的新增提交，继续安全收集。已归档作答只重放判分。仅确认无有效作答的基础设施故障可按冻结重试上限补跑。

## 验收与交付

以各来源冻结的独立题数为固定分母。首份有效作答答错、拒答、提取失败或长度截断均计零，未决单列。按[训练交付手册](../../docs/trajectory-delivery.md)核对正常完成、协议满分、原件与复判一致、思考完整、工具配对和原轨长度。统一用 DeepSeek V4.1 Flash 1214 分词器计量，完整原轨不超过 400,000 tokens。执行 `post_rollout`、`whole-v1.1`、整轨审计和 OCC 全量回读，每个原始助手轮只监督一次。

按[报告规范](../../docs/trajectory-report.md)逐源列出实采、满分、整轨入选、有效监督量及未决原因。分别统计目标行为命中、命中且满分、最终入选三层数量，与 [V3.1](../task-38-general-data-v3-1-resampling/report.md#L133) 同口径比较。

| 方向 | 目标行为 |
|---|---|
| 检索 | 至少 15 个助手轮，另核跨网页发现线索和查证过程 |
| 跨文档计算 | 计算实际依赖不同页面或文件的证据，口径和结果可复算 |
| 工具调用 | 同一助手轮至少两项相互独立的有效调用，结果用于后续作答 |
| 数学 | 思考超过 40,000 tokens，单列推导完整且正确收束的长解 |
| 科学 | 思考在 30,000–80,000 tokens 闭区间，按学科与来源拆分 |

长度与行为指标用于采后统计。自然压缩另计触发、压缩后继续作答且判分通过、最终入选的原轨数。核销资源后交付增量资产及报告，OSS 归档和飞书发布另行授权。

## 执行进展

任务已重置，题池预留、并发占用和新增提交均为零。新版 AbraLite 已核对 [验收 Run](../../abra-experiments/task-36-abralite-general/c3532280db/evidence.json) 的实际镜像和镜像内的提交标签。519 题已通过临时索引的离线配置核对，未登记或派发。

2026-12-30 11:04 UTC 在 eval-pre 回读全部 558 个历史 Run，清理已完成。原始回执和 1,413 个已完成作答的输入摘要保存在 `.data/processed/task-39-general-data-v4-rollout/retired/`。仅用 [retired_inputs](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py) 对照完整输入，不进入本轮训练或额度。
