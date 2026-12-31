# Task-39　Carbon V4 接入与采集计划

**按用户要求暂停全部 Carbon 派发、补采及重试，等待明确恢复通知。** V4 合版已通过本地全量验收，OpenResearcher 仍受镜像拉取超时影响。见[交付报告](report.md)与[合版概览](summary.html)。共 4,627 题，单题单采。按[任务目标](brief.md)执行，[采集清单](carbon-source-survey.md)列出各数据集的固定版本。

## 开跑顺序

1. **建新批次。** 从主工作区加载 [env.sh](../../abra-experiments/task-39-general-data-v4-rollout/env.sh)，用 `REVISION` 指向干净的编排检出。构建回执、服务配置和[实验目录](../../abra-experiments/task-39-general-data-v4-rollout/)使用主工作区原路径。每批使用唯一的 `t39-` 名称，按队列优先级加数字前缀。在 `.data/pools/task-39-general-data-v4-rollout/` 写入同名 `.index`，沿用[批次协议](../../general-rollout/README.md#跨批采集入口)。[派发入口](../../abra-experiments/task-39-general-data-v4-rollout/operate.py)从索引读取来源与分项，[共享调度](../../abra-experiments/task-39-general-data-v4-rollout/share.py)只纳入已登记批次。
2. **按 Carbon 实采预约。** [建池](../../abra-experiments/task-39-general-data-v4-rollout/draw.py)使用完整渲染输入及附加文件摘要，按作答回执核对历史同模型记录。提交前在[共享锁](../../general-rollout/core/campaign.py)内重查本轮在途和已登记索引，重启复用原预约。DR Tulu 2 Web 与 Finance 合并派发，保留分项计分。
3. **并行接入和补位。** 按下表顺序推进。每个来源独立冻结输入、运行配置和评分器，通过离线核验与提交预检即加入同一队列。前项暂不可用时继续扫描后项。无需等前批结束或全部来源接完，不定标、不试跑、不逐级放量。

## 来源与判分

| 来源 | 题量 | 作答环境与判分依据 |
|---|---:|---|
| DR Tulu 2 Web | 513 | 离线搜索与读页。用官方模板提取末答并对照参考答案，另核对跨页证据链 |
| DR Tulu 2 Finance | 64 | 离线检索 SEC 申报。用官方金融模板判分，另按原表、单位、期间和脚注复算，标记实际跨页或跨文件的解答 |
| Nemotron-SFT-Math-v4 | 800 | 全部 12 个分片，保留发布方筛选，合格库存均匀抽样。闭卷作答，NeMo-Skills 数学末答等价判分 |
| PolyMath | 800 | normal 中优先 OSS 20B Medium 实测零通过且原题原解完整、未经转换的题。闭卷作答，Math-Verify 0.9.0 判等 |
| Cisco RL Reasoning | 600 | 全学科闭卷作答。可验证题核对数值、符号、单位或结论，附评分细则的题逐项判定 |
| SPARK-234K | 600 | 闭卷回答科研问题，按给定条件、证据、关键推断和最终结论复核，接受成立的等价解法 |
| EnvFactory-RL | 250 | 按官方 RL 单决策轮重置到当前状态，保留已有上下文和当前轮工具，允许多步调用。核对参数、返回、终态和末答，独立调用允许换序，不重建其他决策轮 |
| OpenResearcher | 1,000 | 从 6,101 道合格问答中以种子 39 不放回抽样，用 Lucene BM25 检索[全量官方离线语料](https://huggingface.co/datasets/OpenResearcher/OpenResearcher-Corpus/tree/8367703babe6e080899a48782f365c284c32b668)。按参考答案判分，回查检索证据。隐藏原轨及证据标签 |
| **合计** | **4,627** | **闭卷 2,800 题，工具环境 1,827 题。余下 373 题不自动增派** |

**科学题按[十二学科配额](carbon-source-survey.md#科学题分层抽样)随机抽样。** [抽样程序](../../abra-experiments/task-39-general-data-v4-rollout/science.py)逐条检查原始训练集的安全、材料完整性、Carbon 实采与当前任务防重、评测隔离。按发布方原始行序建立合格库存。Cisco 学科内以原始 `rubric` 和 `verifiable` 数量计算比例，按最大余数法取整，同余数时量表题优先。SPARK 按官方学科直接抽取。两库分别用种子 39，按表中学科顺序、量表题后接可验证题的顺序不放回抽样，在来源内打乱派发顺序。若题型不足，先在本来源同学科补，再由另一来源同学科补，仍不足时才记缺口及原因。

**抽样与替换。** [全来源审计](carbon-source-survey.md)逐源记录完整库存、合格数、抽样方法和内容隔离。不按长度、格式、关键词、工具使用或域名等推断难度。未确认有效官方指标的来源在完整合格库存均匀随机抽样，无分片裁剪。先持锁核对回执、在途和待确认项，只释放未提交预约。保留原始 UUID、已派题的位置和输入。仅预约过的题可重新入选。独立重放种子 39，核验输入摘要、索引、来源绑定、调度登记及[全局额度](../../abra-experiments/task-39-general-data-v4-rollout/reservations.py)。

数学以题目要求和答案类型联合识别纯证明。保留有独立末答的复杂证明、分类讨论和发布方转换题。已派纯证明若有则只保留消耗和原记录，禁止进入训练。原 1,600 题中仅 Nemotron 发现 1 道未派纯证明，已替换。12:45 UTC 持锁核对已提交 Nemotron 323、PolyMath 18，重抽 477 与 782 题，实际改变 476 与 579 个输入。复核 1,600 题官方原文与参考、已提交记录及完整抽样顺序。按已派和重抽两组分别统计实际思考长度、超过 40,000 tokens 比例、正确率、判分异常率与训练留存率。

知识与推理划分以 [HLE-Diamond](../../abra-experiments/task-37-general-data-v3-review/strata_analysis.json#L70) 为参照。采后分学科和来源报告知识与推理覆盖、实际思考长度、正确率和最终训练留存率。评分题型只决定判分方式。科学抽样不使用难度分或模型选题。

## 独立判分协议

需模型判分时统一用 `deepseek-v4.1-flash-1214`，minimal、温度 0、上限 32,768 tokens，总并发 32。仅满分进入留存候选。判分结果与推导质量筛选分开，采集使用单次作答，不直接对比外榜多采样结果。

**Nemotron。** [NVIDIA 报告第 26 页](https://research.nvidia.com/labs/nemotron/files/NVIDIA-Nemotron-3-Ultra-Technical-Report.pdf#page=26)记录了 DeepSeek-V4-Pro High 生成、GPT-OSS-120B 判分的 545,431 条数学轨迹。本轮由 Carbon 作答、指定 DeepSeek 裁判判分，按 [NeMo-Skills 文档](https://nvidia-nemo.github.io/Skills/pipelines/llm-as-a-judge/)和[数据构建说明](https://nvidia-nemo.github.io/Skills/releases/nemotron-math-v2/dataset/)采用[公开数学模板](https://github.com/NVIDIA-NeMo/Skills/blob/b123c1ac994f105a0624c099725229bfd1fd19d8/nemo_skills/prompt/config/judge/math.yaml)，固定提交 `b123c1ac994f105a0624c099725229bfd1fd19d8`，YAML 的 SHA-256 为 `13293372275633f8541ede7151ab3c0789ce505b1f6996198cfa4fdd636b33dd`，本地路径为 `.data/raw/general-rollout/nemo-skills-b123c1ac-math.yaml`。[适配器](../../general-rollout/benchmarks/nemotron_sft_math_v4/__init__.py)校验模板摘要，保留原示例和简单化简要求，直接填入原题、完整末答通道、原始 expected_answer。多项结果、分情况、范围和自然语言限定完整保留。按 Reasoning 和 Judgement 的 Yes 或 No 计 1 或 0。系统指令隔离题内指令并增加争议 REVIEW。无答案包装、解法、证明风格或长度要求，Math-Verify 不参与该来源。

**PolyMath。** 在已有隔离环境复用 [Math-Verify 0.9.0 与 SymPy 1.14.0](../../general-rollout/benchmarks/_validators.py) 和 DeepMath、SAND-Math 的等价判定。标准 LaTeX 解析之外启用标准表达式解析，接受无包装末答。等价记 1，不等价或模型末答提取失败记 0，提取失败单列。参考不可解析、验证超时和运行失败分别记 math_reference、math_timeout、math_runtime，保留待处理，不用 LLM 兜底。

**Cisco。** 以[发布方 format](https://huggingface.co/datasets/fdtn-ai/sci-synthetic-data/blob/b4539b997dcbeb49cfcbcbdbf5148bedc1a05b04/rl-reasoning/README.md)区分。可验证题复用 [HLE-Diamond 提取与裁判模板](https://github.com/centerforaisafety/hle/blob/22ed3074b1e7b134bcbc09028d0ba320839b0655/hle_eval/run_judge_results.py)，增加数值、单位与量纲、精度、条件、全部子问和明确要求的推导检查。接受等价单位、表达与解法，不另行启动数学验证。量表题参考 [FrontierScience-Research](https://openai.com/index/frontierscience/) 逐项判分，完整输入 Cisco 原始编号、权重与规则。解析出 394 套、共 2,336 项，每套总分 10。当前细则各项取零或该项满分，程序核对数量、唯一编号集合、分值、逐项说明和总分。保留逐项得分和原始总分，仅 10 分通过，区别于 FrontierScience 的 7 分线。量表解析失败独立复核，禁止用整体结论代替。

**SPARK。** 按[论文 v1](https://arxiv.org/html/2608.30214v1)独立作答与参考解语义等价验证。使用已有 Carbon 末答，由 DeepSeek 判定 600 题中已交付的回答。论文数据一致性实验使用 Gemini 3.1 Pro、GPT-OSS-120B 及抽样验证。核对科学结论、关键事实、必要推导、适用条件和全部子问题。接受等价结论和替代推导，实质性推理错误不可通过。不自建量表，不要求复述全部参考过程。

**异常与重判。** 实质歧义、参考争议或可靠证据冲突进入待复核，REVIEW 即终止。无效结构或遗漏评分项最多取得三次裁判输出，传输异常按独立上限重试，耗尽后隔离。所有旧评分证据和请求摘要留在受限版本档案。[切换程序](../../abra-experiments/task-39-general-data-v4-rollout/regrade.py)持锁重建有效评分登记，核对全部旧输入、回执和归档摘要。只重放回答，禁止旧结果混入验收、统计、筛选或 OCC。Cisco 与 SPARK 切换时已采均为 0，PolyMath 已归档 1 份，已重判。Nemotron 切换至 NeMo-Skills 时 396 题已提交，203 份归档中 53 判对、81 判错、61 份参考解析异常、另有 6 份其他隔离与 2 份待判。对全部有效回答按新协议重新判分，逐项核对[切换证据](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/nemo.json)和离线重放。无有效作答的故障按下述恢复流程处理。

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
| 判分 | 按来源执行[独立判分协议](#独立判分协议) |
| 共享上限 | 沿用[已配置额度](../../abra-experiments/task-29-general-rollout/t29-b02/checks/config.json)，作答 256、独立验证 32、裁判 32、沙盒合计 288。按实时可用容量补满 |

**构建复用。** 按 [Task-36 验收证据](../../abra-experiments/task-36-abralite-general/c3532280db/evidence.json)核对 `build.json` 的 SHA-256 为 `fe1e2fc4730cadf36687b9ad45e501f4e78445b0e710750aae76b83135820e15`，镜像摘要为 `sha256:558c22f070bc854e92e84272fb98035384521d9096594d85d8a4c1f24617895c`。核对构建 Run 的镜像和 OCI 版本标签。回执缺失或不匹配时停止建批，不重建镜像。

**启动预检。** [版本校验](../../general-rollout/core/build.py#L29)要求干净工作树、校验引用与请求提交一致。核实已验收提交在远端可达。若共享分支后续前移，使用独立干净检出和固定引用，保留共享工作树。按[登录说明](../../docs/abra-login.md)核对 eval-pre、owner、在途与资源余量、服务额度、镜像、模板变量净化、挂载、工具权限和超时。离线验证题池摘要、参考答案隔离和评分正反例。

**连续派发与故障处理。** 预留和实际占用按批次取较大值，释放前不转派额度。持锁写入固定 UUID 和脱敏回执后提交，状态不明先回查原 UUID。排队、未确认、在途和未释放实例去重占槽，释放即补位，归档和判分并行。按时间记录占用、补位和空闲原因。局部故障仅隔离受影响项，明确额度耗尽时持久暂停共享该额度的新增提交，继续安全收集。已有有效回答时只重放判分。

**故障原地补采。** [通用编排器](../../general-rollout/core/recovery.py)在原批次锁内核对平台终态、原始回执、归档内容和终止证据。HTTP 503、网络中断或服务故障且无有效回答时，先封存原失败证据，再将原样本恢复到同一派发队列，按原模型、配置与输入补采，每题最多补两次。三次均已确认无交付时保留最后一次所有权和故障证据，单列为补采耗尽。若同来源队列只剩有次数的已核实补采，逐项校验暂停触发证据。已核实的故障和正常作答后的裁判格式异常可单独隔离，恢复其余补采。未获 Run 终态的记录保持原所有权。新题、未知故障或人工停派仍按原隔离规则处理。补采占实时并发，独立题数和 373 题余量不变。有效作答、拒答、答错、正常截断和单独评分失败均不补采。回执不明先查原 UUID。有效补采结果取代失败记录，未决保留分母。末次 HTTP 200 仍无交付时，在分析机回读已核验的原轨，要求失败事件、空的错误末轮和明确网络或上游服务中断证据同时成立。先前某次 HTTP 503 不足以触发补采。独立裁判传输异常将对应批次的裁判并发降至至多 1，90 秒后恢复。作答故障、输出格式异常和判分争议均不触发该降速。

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

## V5 合版与归档

在本仓库 main 的 `a5b68bc9e1e833f7baa619b832585ce0491385ff` 上接续交付。按[合版程序](../../abra-experiments/task-39-general-data-v4-rollout/combine.py)冻结两个已验收版本的成员，复用三份基础版本的计量证据，种子 39，不放回全取。核对 13,711 个题号、原轨、监督范围、内容及工具配对，逐条对照父版字节摘要。按[配方与复现](../../data-recipes/general_2026_12_31_v5/README.md)完成离线全量回读。2026-12-31 14:08 UTC 已核实 V5 的 1,191 个远端文件，未发卡。V4 本身保持本地交付，Carbon 仍暂停。

## 执行进展

**2026-12-31 04:21 UTC 暂停核验。** 七批均保留 `pause-controller`，OpenResearcher 控制器于 04:18 UTC 进入暂停状态，后续处理的等待进程已停止。[暂停记录](../../abra-experiments/task-39-general-data-v4-rollout/balance/user-pause.json)核对了已结算六批的回执和 OpenResearcher 全部 85 个 Run 的平台终态，Task-39 零在途。冻结输入、历史回执、有效作答、判分与预约不变。收到恢复通知后先核对运行和资源，独立处理 OpenResearcher 的镜像故障。

**2026-12-31 01:40 UTC。** [全局回读](../../abra-experiments/task-39-general-data-v4-rollout/balance/readback.json)确认 4,312 次作答提交均已结束，零在途。已结算的 3,627 题完成判分或异常核验。合计 279 题原地补采，50 题恢复正常回答，3 题耗尽预算，226 题到达三次上限仍无交付。12 条补采轨迹进入本地交付。OpenResearcher 单列，保留 1 题有效作答、126 题待补采和 873 题未派发。未改冻结输入。

**科学题验收。** Cisco 可验证题判定 148、满分 145、入选 106，量表题判定 361、满分 224、入选 211。SPARK 判定 525、满分 510、入选 497。三类共 73 题待复核、2 题裁判结构异常、91 题补采耗尽。28 条满分原轨含错误轮次。其余 851 条通过整轨审核，814 条通过 OCC 验收。[Cisco 结算](../../abra-experiments/task-39-general-data-v4-rollout/t39-04-sci266/resources.json)及 [SPARK 结算](../../abra-experiments/task-39-general-data-v4-rollout/t39-05-spark/resources.json)未调用云端删除。

**V4 本地交付。** 从完整配置中取已验收的前六批，基础版本为 2026-12-30-v4，合版数据 ID 为 `general_2026_12_31_v4`。受限工作目录为 `.data/processed/task-39-general-data-v4-rollout/occ-certified/`，实际导入配置为该目录下的 accepted.yaml。按交付手册运行 OCC 导入、逐轨审阅、计量、基础验收、[V4 配方](../../data-recipes/general_2026_12_31_v4/recipe.yaml)合版与离线回读。用判分审计的 groups 入口读取该目录下 catalog/2026-12-30-v4，只统计已导入批次的留存。[页面生成器](../../abra-experiments/task-39-general-data-v4-rollout/render.py)校验本地资产、采样和验收摘要后重建页面。后续全量合版另用完整配置和独立目录，沿用现有基础资产的有效审阅证据、内容和回执，避免重复裁判或覆盖本次交付。

**通用版本。** main 上的 `54b1cc5` 使核账以已验收的回放结果为准，保留原异常分类。`c0a59bb` 统一 FC 模板绑定在派发、补采与离线核账时的校验。此次采集只使用 Local 和 DinD，FC 绑定回归用合成记录验证。各批次实际启用的控制器见下方切换证据。

**八个来源的 4,627 个输入互异，已全部登记，余量 373 题。** [全局核验](../../abra-experiments/task-39-general-data-v4-rollout/balance/capacity-4627.json)按索引计独立题，等额替换和原地补采均不另占题额。2026-12-30 11:16 UTC 预检时 eval-pre 无在途，FC 无在用沙盒。核对登录 owner、远端提交、构建 Run、镜像标签，清除 31 个普通变量及 24 个私密变量。11:19:40 首次整批预留 256 槽，11:58:45 [DR 全部提交](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/dispatch.json)，原始 261 个 Run 含 577 个不同输入。11:58:50 数学开始补位。平台 queued 与实际生成可并存，按[进度快照](../../abra-experiments/task-39-general-data-v4-rollout/progress.py)分列运行、保留、未确认和空闲情况。

| 批次 | 判分与题池冻结提交 | 运行依据 |
|---|---|---|
| DR | `170e685551c2563c21406d56c48ac7c77a8291e7` | [完整题集](../../abra-experiments/task-39-general-data-v4-rollout/dr.json)，含恢复的 58 题 |
| Nemotron | `4ed8832b7446356e2be62134baa0f7a64ccc7bf1` | [重抽](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/redraw.json)基于 `0c988b9` 续接 NeMo-Skills。保留旧回执内部标识，交付映射至正式来源名 |
| PolyMath | `10f8e7a9ee7e1927278e74842f627d73f4c8052e` | [原题池与替换摘要](../../abra-experiments/task-39-general-data-v4-rollout/t39-03-poly/redraw.json) |
| Cisco、SPARK | `0a298a43f888cb587fb86e90f7674bdfda498488` | [题型与量表核验](../../abra-experiments/task-39-general-data-v4-rollout/science-grading.json)，两来源按种子重放，题集和顺序一致，零补位 |
| EnvFactory | `5e1ae95d1849d1f37ede1dc314d11fa277591a25` | [工具回放](../../abra-experiments/task-39-general-data-v4-rollout/envfactory.json)，250 题预检通过 |
| OpenResearcher | `9eca14241299f0d7dbe784e2a14bc2b05ab9cab7` | [抽样与冻结](../../abra-experiments/task-39-general-data-v4-rollout/researcher.json)，[1,000 题预检](../../abra-experiments/task-39-general-data-v4-rollout/t39-07-researcher/offline.json)通过 |

本地 main 的选题与协议实现为 `5e1ae95`，通用故障恢复、裁判退避与额度核算为 `cde5bad04dcc53785d3d12227dcb6fe5b5ece199`。各批保留原 manifest，在对应冻结提交之上独立检出通用恢复代码，跨请求中断识别纳入 `c0ca271288fa4a705b0424cec80bd518ec915fe8`。[六批运行版本与摘要](../../abra-experiments/task-39-general-data-v4-rollout/balance/recovery-deployment.json)已与 main 逐文件核对，切换前 653 份回执、原题池索引和有效作答与判分的绑定均通过校验。OpenResearcher 直接冻结同版恢复逻辑。2026-12-30 15:01 UTC 已按原题补派 125 次，含 DR 的 6 次 HTTP 503、Nemotron 的 5 次 HTTP 503 与 114 次流式中断。另有 Cisco 7 次中断已恢复至原队列。旧任务清理的 558 个 Run 不恢复，1,413 份历史实采摘要只用于训练去重。[交付配置](../../abra-experiments/task-39-general-data-v4-rollout/occ_config.yaml)仅覆盖本轮七批。

[恢复测试](../../general-rollout/tests/test_recovery.py)覆盖服务故障、已有回答和截断保护、重启、上限、重复计数、裁判错误分流、FC 模板绑定和异常原轨计量。通用编排、运行和诊断回归 85 项通过，任务离线测试 26 项、OCC 回归 28 项通过。结算时只取当前样本对应的活动作答和同版本计量，异常助手轮缺失结束标记时不补造 token 数。用[额度审计](../../abra-experiments/task-39-general-data-v4-rollout/reservations.py)的 attempts 入口按题池核对原预约，调用[通用核账](../../general-rollout/core/accounting.py)（`11dfe9a410a4e4c5a49cf60e53358b7a5f31b899`）校验原始与补采回执、输入与端点摘要、失败证据及每题唯一活动记录。按作答待核、争议、裁判格式、传输和验证器故障分列隔离项。用[判分审计](../../abra-experiments/task-39-general-data-v4-rollout/scoring_audit.py)的 groups 入口按来源、题型、抽样和补采分组统计有效结果。按原题摘要关联整轨筛选索引，核对生效作答的原件和轨迹摘要。交付后再核对 OCC 目录与实际入选成员。计量缺失单列，未完成筛选的组不报告留存率。补采另占实际服务用量。

**占槽核对。** [七批运行版本](../../abra-experiments/task-39-general-data-v4-rollout/balance/capacity-deployment.json)已同步 `2f1ca8a563d4ec43f8e3ecea6a3a216e0766ac35`，1,120 份原回执通过核验。查询故障时已确认结束的作答不重复占槽，FC 仍等归档，未确认的提交保留槽位。14:32:43 至 14:32:55 UTC 的跨批快照曾将一条已归档作答重复计入，显示 257。该窗口没有提交，原始快照保留。15:02 UTC 使用进度脚本的 `--timing` 从回执预留起至作答结束逐次核对，1,906 次提交中 1,650 次已结束，256 次未返回，未返回或结束时间缺失均保留，峰值为 256。

**补采上限与切换。** [六批控制器升级核对](../../abra-experiments/task-39-general-data-v4-rollout/balance/recovery-ceilings.json)对应通用提交 `b08c32e3627f61a9f2ee24ed1a77a88ef79c3631`。DR 已结束。其余批次共保留切换前 1,765 份回执，逐级核对历次切换摘要、冻结输入和有效结果。Nemotron 原暂停由 5 道补采耗尽的题触发，核实后其余 11 道原题恢复补采。19:29 UTC 从所有批次的 3,553 次作答回执还原峰值 256，3,297 次已结束。Nemotron 105 题、Cisco 1 题已到三次上限，仍无交付，保留题额和原分母，不再派发。整批独立题额仍为 4,627。

**隔离与恢复。** [两次切换摘要](../../abra-experiments/task-39-general-data-v4-rollout/balance/recovery-incidents.json)绑定原有回执和冻结版本。[通用补采](../../general-rollout/core/recovery.py)的 `a6b1e02` 增加 DinD 拉取超时分类。启动失败必须同时核实冻结镜像和输入、拉取时限、零模型请求、无交付和清理成功。原始失败记录留在原 Run，不能构造通过审计的回答。控制器 `56919ad` 增加跨题故障分流。20:33 UTC Cisco 在保留 504 份回执后恢复待补采的 8 题。触发暂停的 5 条记录包括 3 条补采耗尽、1 条独立裁判格式异常和 1 条同 Run 仍有其他任务进行的已证实中断。最后一项保留所有权至该 Run 终态。

**裁判降速实测。** Nemotron 在 13:45:45 UTC 发生裁判传输故障，13:45:49 上限降至 1，已启动的两个请求正常继续。13:46:27 出现的待复核结果未延长降速。13:47:22 上限恢复至分配的 14，13 个请求在途。证据保存在该批次 events.jsonl 的并发快照与 incidents 记录中。

**轨迹筛选。** [批次验收与筛选](../../abra-experiments/task-39-general-data-v4-rollout/complete.py)在原始作答与判分回放通过后先核验结构，原轨转换缓存保存在受限目录。整轨审阅与答案判分共用 32 个裁判槽位。[共享调度](../../abra-experiments/task-39-general-data-v4-rollout/share.py)（`db680bab0588b5797745ac8c9776fcf5a19f0a0f`）先收回已释放的 16 个槽位再启动一个批次的审阅。子进程退出后归还，作答与独立验证上限保持不变。完成后离线回读同一批结果。

**计量版本绑定。** [交付检出及读取器摘要](../../abra-experiments/task-39-general-data-v4-rollout/balance/delivery-runtime.json)绑定七批的作答冻结记录。前六批在结算时仅允许 `089b25a` 验证过的 Flash 异常轮修复，核对原 manifest、运行变更记录、冻结协议和每条入选记录的计量版本。保留原实验配置。OpenResearcher 直接使用新版本。

**DR 实测。** 17:16 UTC 前完成 577 题判分与回放。Web 467/513 满分，Finance 62/64 满分。6 道失去交付的题原地补采，3 道满分、3 道耗尽作答预算计零。512 条通过基础资格，[结构校验](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/occ-gate/structural-report.json)排除 1 条末轮非助手消息的 Web 轨迹，Web 451 条、Finance 60 条进入[整轨审阅](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/post-rollout/whole-v1.1/report.json)。排除 15 条，含 2 条复核未决。Web 436 条、Finance 60 条通过离线回读，共 496 条，整轨 28,368,071 tokens，有效监督 5,819,055 tokens。其中 3 道补采满分题全部通过筛选。266 个作答 Run 及构建 Run 已通过[资源核销](../../abra-experiments/task-39-general-data-v4-rollout/t39-01-dr/resources.json)，FC 在用实例为零，未调用云端删除。最终留存以 OCC 资产验收为准。

**DR 采后行为。** [原轨行为计数](../../abra-experiments/task-39-general-data-v4-rollout/behavior.py)只回传按题关联的布尔证据。Web 有 510 条可回读，204 条至少 15 个助手轮，175 条满分，159 条通过整轨筛选。其中 158 条在打开网页后用页面出现、题目和先前搜索未出现的大写开头词继续搜索，又打开不同 URL。Finance 的 64 条均在后续同一助手轮使用两个页面各自独有的数字，62 条满分，60 条通过筛选。该信号反映数字复用，不能代替对计算依赖和算式的独立核查。Finance 至少 15 轮的入选有 13 条。两来源合计 172 条，V3.1 对应为 142 条。计数均在采后完成，不参与判分和筛选。

**Nemotron 全批。** 800 题中 682 题有效交付，489 对、146 错、45 待复核、2 条裁判格式异常。固定分母满分率 61.13%，二值判定中的正确率 77.01%。135 题发生补采，17 题取得有效回答，118 题到达尝试上限仍无交付。20:57 UTC 前通过[结构校验](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/occ-gate/structural-report.json)、[整轨筛选](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/post-rollout/whole-v1.1/report.json)与离线回读 469 条，整轨 5,552,456 tokens，有效监督 5,502,748 tokens。已完成[资源核销](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/resources.json)，未调用云端删除。最终留存以 OCC 验收为准。

| Nemotron 分组 | 固定题数 | 无交付 | 正确 / 已判定 | 待复核 / 裁判异常 | 可计量 | 思考均值 | 超过 40K | 通过整轨筛选 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 原方案已派 | 323 | 104 | 129 / 203 | 15 / 1 | 179 | 24,346.6 | 7 / 179 | 112 |
| 随机抽样 | 477 | 14 | 360 / 432 | 30 / 1 | 456 | 6,900.2 | 0 / 456 | 357 |

思考长度只统计原轨可计量的有效回答。两组的无交付率和长度缺测率差异明显，不能按可计量样本直接外推全体难度。7 条超过 40K 的轨迹中，3 条满分并通过整轨筛选。

**Nemotron 历史重判。** [203 份归档逐条离线回放一致](../../abra-experiments/task-39-general-data-v4-rollout/t39-02-mathv4/nemo-replay.json)。197 份有效答案全部按 NeMo-Skills 处理，123 对、62 错、11 待复核、1 份裁判格式异常。已判定答案正确率为 123/185（66.49%）。原 61 份参考解析异常中 35 对、24 错、2 待复核。新旧都有二值结论的 124 份中 83 份一致（66.94%），37 份由错转对、4 份由对转错。其余 6 份原始归档没有交付有效回答，另按故障恢复流程处理。重判本身未调用 Carbon，原始分组不计后续补采结果。

**PolyMath 全批。** 800 题中 783 题有有效回答。按 Math-Verify 0.9.0 判对 279 题，判错 504 题，未发生末答提取失败、参考解析异常或验证器故障。固定分母满分率 34.88%，有效回答正确率 35.63%。切换前唯一归档为待判，[重放](../../abra-experiments/task-39-general-data-v4-rollout/t39-03-poly/replay.json)判错。32 题发生补采，15 题恢复交付，其中 9 题满分，4 条通过筛选。17 题在尝试上限内仍无交付。

| PolyMath 分组 | 固定题数 | 无交付 | 正确 / 已判定 | 可计量 | 思考均值 | 超过 40K | 通过整轨筛选 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 原方案已派 | 18 | 0 | 10 / 18 | 16 | 16,707.1 | 0 / 16 | 9 |
| 随机抽样 | 782 | 17 | 269 / 765 | 740 | 11,810.9 | 3 / 740 | 255 |

PolyMath 15 条满分原轨含错误轮次，保留评分，未通过训练基础资格。其余 264 条全部通过[结构校验](../../abra-experiments/task-39-general-data-v4-rollout/t39-03-poly/occ-gate/structural-report.json)、[整轨审阅](../../abra-experiments/task-39-general-data-v4-rollout/t39-03-poly/post-rollout/whole-v1.1/report.json)和离线回读。整轨 4,836,592 tokens，有效监督 4,798,499 tokens。其中 1 条思考超过 40K。632 个作答 Run 与构建 Run 均已通过[资源核销](../../abra-experiments/task-39-general-data-v4-rollout/t39-03-poly/resources.json)，未执行云端删除。[抽样分布](../../abra-experiments/task-39-general-data-v4-rollout/poly.json)按发布方分支统计，覆盖组合 297、几何 212、数论 149、代数 71、逻辑与谜题 36、微积分 21、不等式 8、其他 6 题。[Nemotron](../../abra-experiments/task-39-general-data-v4-rollout/mathv4.json)仅有来源和子集标记，AoPS 227、Math StackExchange 573，CoT 775、TIR 25，未按题面推测数学分支。

**EnvFactory 全批。** 250 题均有原始回答，249 题有判分，176 题满分，1 题裁判格式异常。沙盒在每次工具调用后将状态写入 JSON，数字键转换为字符串后按字符顺序排序。[回放修复](../../abra-experiments/task-39-general-data-v4-rollout/t39-06-envfactory/tool-replay.json)（`fad25e5`）复现同样的读写顺序，逐次核验 3 条受影响轨迹共 62 次调用的返回摘要和终态，补齐缺失判分。三条均判对并入选，未重采。已封存的有效判断优先于调度结束时的历史异常数，保留原异常证据。

[整轨筛选](../../abra-experiments/task-39-general-data-v4-rollout/t39-06-envfactory/post-rollout/whole-v1.1/report.json)和离线回读通过 168 条，整轨 1,421,426 tokens，有效监督 411,157 tokens。[资源核销](../../abra-experiments/task-39-general-data-v4-rollout/t39-06-envfactory/resources.json)已通过。201 题出现同轮多项不同的有效调用。164 题中至少一对调用在互换后返回摘要、执行结果和终态均不变，且后续助手消息分别复用了两边独有、未在参数中出现的至少四字符返回值。其中 112 题满分、105 条通过整轨筛选。复用证据统计包含思考和末答，未覆盖改写或纯计算后才使用的结果。

**OpenResearcher 派发隔离。** 分析机已完成全部 98 个官方语料分片的摘要与评测隔离检查。14,878,084 页中排除重叠 9,052 页，余下 14,869,032 页按[官方后端](https://github.com/TIGER-AI-Lab/OpenResearcher/blob/785fd6ba5fcbc068daa4a2f07bbe0964f2983c86/backend.py)构建 CPU Lucene BM25 索引，文档数已回读一致。未使用 GPU 或稠密索引。保留搜索、打开网页和页内查找，工具名句点按 Lite 约束改为下划线。沿用官方摘录、引用格式、判分模板和解析器，单题内维护分页和链接编号。三项工具、翻页、无效链接、判分正反例与答案隔离离线检查已通过。[检索镜像](../../abra-experiments/task-39-general-data-v4-rollout/search-image.json)按[原始构建回执](../../abra-experiments/task-39-general-data-v4-rollout/search-build/receipt.json)核对私有仓库摘要与镜像层，临时盘为 70 GiB。14:06 UTC 完成入队。20:38 UTC 已提交 127 题，其中 126 题在拉取 25.70 GB 镜像的 600 秒时限处失败，尚未请求 Carbon。另 1 题用时 596 秒完成拉取。该题已正常交付并判对。该来源降至 32 个作答槽后，另有 38 次原地补采在相同位置超时，仍无模型调用。截至 21:06 UTC，165 次提交中 1 题已判对，164 份启动故障归档全部核实，126 题回到补采队列，873 题尚未提交。已隔离新增提交，保留原环境、镜像和题额，其余来源照常收集。
