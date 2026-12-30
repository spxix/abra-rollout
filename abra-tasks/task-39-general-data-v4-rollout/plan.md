# Task-39　Carbon V4 接入与采集计划

**本轮已正式启动，DR Tulu 2 优先派发，已就绪来源持续补位。** 共 4,627 题，单题单采。按[任务目标](brief.md)执行，[采集清单](carbon-source-survey.md)列出各数据集的固定版本。

## 开跑顺序

1. **建新批次。** 从主工作区加载 [env.sh](../../abra-experiments/task-39-general-data-v4-rollout/env.sh)，用 `REVISION` 指向干净的编排检出。构建回执、服务配置和[实验目录](../../abra-experiments/task-39-general-data-v4-rollout/)使用主工作区原路径。每批使用唯一的 `t39-` 名称，按队列优先级加数字前缀。在 `.data/pools/task-39-general-data-v4-rollout/` 写入同名 `.index`，沿用[批次协议](../../general-rollout/README.md#跨批采集入口)。[派发入口](../../abra-experiments/task-39-general-data-v4-rollout/operate.py)从索引读取来源与分项，[共享调度](../../abra-experiments/task-39-general-data-v4-rollout/share.py)只纳入已登记批次。
2. **按 Carbon 实采预约。** [建池](../../abra-experiments/task-39-general-data-v4-rollout/draw.py)使用完整渲染输入及附加文件摘要，按作答回执核对历史同模型记录。提交前在[共享锁](../../general-rollout/core/campaign.py)内重查本轮在途和已登记索引，重启复用原预约。DR Tulu 2 Web 与 Finance 合并派发，保留分项计分。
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
| EnvFactory-RL | 250 | 按官方 RL 单决策轮重置到当前状态，保留已有上下文和当前轮工具，允许多步调用。核对参数、返回、终态和末答，独立调用允许换序，不重建其他决策轮 |
| OpenResearcher | 1,000 | 从 6,102 道问答选题，用 Lucene BM25 检索[全量官方离线语料](https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Corpus/tree/8367703babe6e080899a48782f365c284c32b668)。按参考答案判分，回查检索证据。隐藏原轨及证据标签 |
| **合计** | **4,627** | **闭卷 2,800 题，工具环境 1,827 题。余下 373 题不自动增派** |

**科学题按[十二学科配额](carbon-source-survey.md#科学题分层抽样)随机抽样。** [抽样程序](../../abra-experiments/task-39-general-data-v4-rollout/science.py)逐条检查原始训练集的安全、材料完整性、Carbon 实采与当前任务防重、评测隔离。按发布方原始行序建立合格库存。Cisco 学科内以原始 `rubric` 和 `verifiable` 数量计算比例，按最大余数法取整，同余数时量表题优先。SPARK 按官方学科直接抽取。两库分别用种子 39，按表中学科顺序、量表题后接可验证题的顺序不放回抽样，在来源内打乱派发顺序。若题型不足，先在本来源同学科补，再由另一来源同学科补，仍不足时才记缺口及原因。

**替换与复核。** 在[共享预约锁和调度锁](../../abra-experiments/task-39-general-data-v4-rollout/reservations.py)下核对派发记录、实际输入、批次归属和已占资源。仅撤销零派发批次，释放旧索引和调度登记，重新开放仅预留未实采的题。按完整原始库存记录分层数量、排除原因、补位及最终题集摘要，重放种子核对题集和顺序。新批次预检核对每题的输入摘要、冻结配置和队列来源，最后按全部活动预约与未登记配额对账。

知识与推理划分以 [HLE-Diamond](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L70) 为参照。采后分学科和来源报告知识与推理覆盖、实际思考长度、正确率和最终训练留存率。评分题型只决定判分方式。科学抽样不使用难度分或模型选题。

## 建池与隔离

- **来源与输入。** 按来源名锁定版本及预算，核实训练授权、划分和文件摘要。固定题序并按来源不放回抽取。只向模型提供题目和协议允许的材料及工具。答案、评分细则、示范轨迹和目标调用留在判分侧。受限材料按仓库规范保存在 `.data/`，清单仅记录摘要与计数。
- **训练去重。** 建池和提交共用同一判据。对照历史 Carbon 实采及本轮跨源记录，仅在完整题目和模型可见输入均相同时判重。仅入池、未实际采集或仅其他模型作答的题可用。当前在途与待确认记录持锁占位，防止并发重提。离线回归覆盖完全重复、输入不同、跨模型可用和重启幂等，并复核 [Carbon 历史实采](../task-16-general-rollout/report.md#L108) Web 508/1,021、Finance 36/100。
- **评测隔离。** 复用[独立评测检查](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py)对照全部评测版本，数字题号必须带来源名称。跨库检查题面、原题、变体、参考材料、检索库和工具可见数据。严格隔离命中项及相关证据，未决项单列。评测匹配规则只用于防污染。

## 运行配置

| 项目 | 固定配置 |
|---|---|
| 编排 | `/SPXvePFS/users/wndai/abra-rollout`，`main` 基线 `b59ba9bbbf8d3f3641ffe6f6198bbdfeeca32fe4`。清理及构建切换已在本地提交 `8daa04a229f8188c1c33511ea9c45fa59aae7069`，未推送。各批使用干净检出，记录实际版本及配置摘要。接入后续来源时保持在跑批次冻结 |
| 外层 | `/SPXvePFS/users/wndai/AbraLite` 的 `wndai/general`，派生基线 `a01a0588fd805f8e295cc1c104e314a9282fe54f`。本轮所有新批次在提交顶层指定 `repo=abralite`、`commit=c3532280db9ecc7c5e259faed59a33feb907f58c`，直接复用 [Task-36 构建回执](../../abra-experiments/task-36-abralite-general/c3532280db/build.json) |
| 教师 | `google/gemini-4-carbon`，high，服务默认采样，单题时限 10,800 秒。核对实际请求预算与思考回传 |
| 闭卷 | Local，关闭工具。上下文 400,000 tokens，输出上限 262,144 tokens |
| 多轮 | DinD，4 核、12 GiB 内存、默认 50 GiB 临时盘，OpenResearcher 另计压缩与解压层占用，仅开放任务工具。上下文 360,000 tokens，单次输出上限 65,536，压缩预留 32,768，沿用默认压缩策略 |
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

**2026-12-30 12:15 UTC，六个批次已登记，共 3,627 题。** eval-pre 在 11:16 全量扫描无在途、FC 无在用沙盒。CLI 0.1.21、Node 24.22.3，登录 owner 与模板匹配，清除 31 个普通变量及 24 个私密变量。已核对远端提交、构建 Run、镜像 OCI 标签与 DR 离线镜像摘要。作答与裁判额度无暂停记录。历史 558 个 Run 已于 11:04 核销，1,413 份历史实采摘要仅用于去重。

| 本地 main 冻结提交及干净检出 | 批次 | 题数与依据 |
|---|---|---|
| `170e685551c2563c21406d56c48ac7c77a8291e7`，`.local/t39-dr` | [t39-01-dr](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/offline.json) | Web 513、Finance 64。[历史对照](../../abra-experiments/task-39-general-data-v4-rollout/dr.json)恢复 26 + 32 题 |
| `e2d0b9ef3f1cb04f733af53cb609d3e6c2ce524a`，`.local/t39-closed` | [t39-02-mathv4](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/offline.json) | [Nemotron](../../abra-experiments/task-39-general-data-v4-rollout/mathv4.json) 扫描 12 片共 545,431 条，按来源解答完整性与推理长度排序，取 800 题 |
| `15f57bebef160c2fd86af53b76b747e7a0c31d54`，`.local/t39-replacement` | [t39-03-poly](../../abra-experiments/task-39-general-data-v4-rollout/t39-03-poly/offline.json) | [PolyMath](../../abra-experiments/task-39-general-data-v4-rollout/poly.json) normal 子集 800 题，有原题与原解，来源两组模型通过率均为零 |
| 同上 | [t39-04-sci266](../../abra-experiments/task-39-general-data-v4-rollout/t39-04-sci266/offline.json) | [Cisco](../../abra-experiments/task-39-general-data-v4-rollout/sci266.json) 原始 4,728 题，合格 4,717 题，量表 394 题、可验证 206 题 |
| 同上 | [t39-05-spark](../../abra-experiments/task-39-general-data-v4-rollout/t39-05-spark/offline.json) | [SPARK](../../abra-experiments/task-39-general-data-v4-rollout/spark.json) 原始 234,377 题，合格 233,614 题，十个学科共 600 题 |
| 同上 | [t39-06-envfactory](../../abra-experiments/task-39-general-data-v4-rollout/t39-06-envfactory/offline.json) | [EnvFactory](../../abra-experiments/task-39-general-data-v4-rollout/envfactory.json) 250 题均完成初始状态重置及正反例回放，其中 163 题含历史对话。共回放 1,224 次参考调用，54 题有状态变化。使用当前轮工具，名称分隔符按 Lite 接口转义 |

[进度查询](../../abra-experiments/task-39-general-data-v4-rollout/progress.py)读取各批快照和总额度，可按来源核对派发、判分和原轨计量。[交付配置](../../abra-experiments/task-39-general-data-v4-rollout/occ_config.yaml)按启动日记为 `2026-12-30-v4`，仅包含本轮七批。主目录按数据集名组织适配器，工具审计按适配器需求启用。其余批次继续使用各自的冻结提交和题池。

**[等额替换与额度核验](../../abra-experiments/task-39-general-data-v4-rollout/balance/capacity-3627.json)。** 四个旧池均为零派发，撤销 2,250 题后等额登记。DR 和 Nemotron 的题集摘要未变。科学两库按种子 39 重放一致，十二学科无补位、无缺口。仅预约过的题按相同规则参选，Cisco 和 SPARK 分别与旧池重合 114 和 2 题。[题号核查](../../abra-experiments/task-39-general-data-v4-rollout/identifier-audit.json)确认 EnvFactory 和 PolyMath 重选后分别保留 188 和 670 个原输入，PolyMath 仍拦截 15 个评测题面命中。四批逐题预检通过，进入正式队列，按可用槽位补位。加上 OpenResearcher 的已选输入，全局共 4,627 题，余量 373 题。

**OpenResearcher 正在接入。** 已核验全部 6,102 题的三个分片。按[官方后端](https://github.com/TIGER-AI-Lab/OpenResearcher/blob/785fd6ba5fcbc068daa4a2f07bbe0964f2983c86/backend.py)的 BM25 路径在分析机处理 98 个语料分片，逐片校验摘要、隔离评测重合材料，再构建 Lucene 索引。已选出的 1,000 题均有原始跨站读页和读页后再次检索记录。题号按来源标识，评测题面、变体和材料仍跨来源比对。仅用 CPU，不下载或部署稠密索引。

搜索、打开网页和页内查找使用来源工具参数，工具名中的句点按 Lite 约束改为下划线。沿用官方摘录、引用格式、判分模板和解析器，浏览器分页与链接编号在单题内维护。离线合成样例已验证三项工具、翻页、无效链接、判分正反例与答案隔离。按镜像实际层大小核算 [ACS 临时盘](../../docs/resources-config.md)，评测语料和其他题源不会随镜像进入访客环境。

11:19:40 首次整批预留 256 个槽，64 个 Run 均已确认。平台分题状态在实际生成期间仍可能显示 queued。按[沙盒与请求记录](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/t39-01-dr-carbon/activity.json)核对可观测作答，按[调度状态](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/t39-01-dr-carbon/status.json)核对预留与判分。11:58:45 [DR 最后一份回执](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/dispatch.json)落盘，共 261 个已观测 Run，577 个不同输入与题池逐一相符。11:58:50 Nemotron 接续补位。11:59:30 DR 与 Nemotron 分别预留 252 和 4 个作答槽，DR 已判分 324 题，隔离 0 题。

首个抽查 Run `f2a7e5fd-2ee3-4523-8746-e71a50956c59` 的一份作答正常结束，5 次工具调用均无报错。各批在主工作区同名目录保存回执和冻结配置，通过 [balance](../../abra-experiments/task-39-general-data-v4-rollout/balance/history.jsonl) 共享上限。闭卷采用原始题面，先计算明确数值的精确有理数关系，再由[独立裁判](../../general-rollout/benchmarks/_carbon_closed.py)核对完整解法和评分条件。采集结果用于筛选，未采用外榜多采样协议。
