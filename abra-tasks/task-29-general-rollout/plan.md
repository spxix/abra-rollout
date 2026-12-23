# Task-29 通用训练轨迹采集方案

**先修复导出并验收旧版 7,146 条轨迹，再用 Infron Gemini 4 Carbon 逐批采集。** 按[需求](brief.md)每批固定 1,000 题。上批收尾时先冻结并派发下一批各来源配额下界内的题目，结算后按预计合版后的监督量分布确定最终配额，补齐剩余题目。提前准备镜像不占用题额。十批共 10,000 道不同题，监督总量、比例偏差和个别来源零入选均不阻塞采集。

## 主分支集成与复现

**正式框架已在 `main` 推送并回读 [a6e023f](https://github.com/spxix/abra-rollout/commit/a6e023fce1ffd31a05aa603a25304562f166564d)。** 编排仓库为 `/SPXvePFS/users/wndai/abra-rollout`。采集基线 `2a9e0f97e21bad70a5c497730169ab78a6bfd943` 保留。JSON 与 SWE-Gym 的独立提交在 `8d992351d411877c9ea8eecff3cb9aff9cbaecc6` 汇合。集成基线 `e937c4c23a9977328552c3a13182967f0bff7fe4` 已包含 Task-30 独立发布的结果。框架交付提交为 `a6e023fce1ffd31a05aa603a25304562f166564d`。两项评分器均经[正式加载和依赖冻结测试](../../general-rollout/tests/test_grading_defaults.py)验收。

[复现说明](../../abra-experiments/task-29-general-rollout/README.md)区分冻结采集、归档重判、历史 Parquet 与当前 OCC。按[正式交付手册](../../docs/trajectory-delivery.md)管理基础资产、合版、归档与发卡，按[报告规范](../../docs/trajectory-report.md)更新任务报告和页面。Git 保留重判程序、回归测试、脱敏汇总和哈希映射。逐 Run 回执及调度日志留在原目录，[工程验收记录](../../abra-experiments/task-29-general-rollout/checks/engineering.json)列出本地证据位置、版本摘要、回归结果和 Task-30 隔离检查。

## Compact 修复与旧版验收

### 错位证据与修复边界

[当前读取器](../../general-rollout/training/reader.py)只取第一次记录的上下文，随后按原始顺序追加消息。教师压缩历史后，交付数据仍把续写接在旧历史上。对照 [Task-24 原始请求核查](../../abra-experiments/task-24-gemini-audit/raw.py)、[重切对照](../../abra-experiments/task-24-gemini-audit/repair.py)和[逐切点证据](../../abra-experiments/task-24-gemini-audit/audit.json)，11 条有压缩的轨迹中，7 条 SWE、2 条 DR Web 有续写。194 次续写请求都带实际摘要，涉及 257 次工具调用。另 2 条在最后动作后压缩，没有后续目标。

**只在确定入选清单后修复导出。** 旧版直接读生效清单，新版取框架筛选后的清单。两者都从 AgenticFS 原件生成可独立训练的对话段。原整轨索引保留为入选依据，训练交付只使用修复后通过回读的版本。

1. **按实际请求还原历史。** 用[会话事件](../../general-rollout/backends/collect.py)中的压缩切点和首条保留记录定位边界，逐轮核对 `abra.request` 引用的 `abra.context` 指纹、回传历史和原始消息。上下文记录只含部分角色，须结合助手、工具调用和返回补齐顺序，核对系统指令、实际用户消息或摘要、保留轮、思考回传、工具定义及图片。仅增加用户轮或工具图片不算压缩。
2. **按段独立编码。** 压缩前保留已产生的目标及相应工具反馈。有续写才从压缩后的真实上下文另起一段，多次压缩逐次处理。各段独立起算位置，后段不能看到已移走的历史。摘要、重放的助手轮、用户输入、工具返回和图片只作上下文。原始助手的思考、调用、正文和结束标记按原轮次恰好计损一次。证据不足时保留原件待核，不回填摘要、猜测边界或静默截尾。
3. **保留完整轨迹，避免重复监督。** 沿用[上版 Parquet 四列](../../docs/trajectory-delivery.md) `id`、`dataset`、`messages`、`tools`。无压缩续写的轨迹仍一条一行。有续写的按段存放，配套分段索引将各段关联到原轨，标明段序和已在前段监督过的历史范围。读取时只对这部分重复助手历史屏蔽损失，保留内容供续写使用。禁止跳过原始轮次或把残缺轨迹拆段入选。[原读取方式](../../abra-experiments/task-16-general-rollout/verify_parquet.py)只读四列会重复监督，验收时须从交付文件和配套索引独立还原全部原始目标。

### 正式采集前的放行条件

**锁定旧版。** 以 [Task-16 最终累计清单](../../abra-experiments/task-16-general-rollout/t16-b05/checks/cumulative.json)及其绑定的本机冻结题单为准。已核对十份生效索引及原版十个分片摘要。前三批沿用 `whole-v1`，后七批沿用 `whole-v1.1`。按原批次、行序和样本指纹读取全部 16 个来源，含不参与合版的四个视觉来源。旧版不重采、不重判、不重筛。

[原导出入口](../../abra-experiments/task-16-general-rollout/export_parquet.py)绑定了旧清单、教师、读取器和版本目录。旧版对照使用提交 `9daae852c3dbccb21f5cad2da2c5d95428726db2` 的读取器，其摘要与清单一致。复用原件读取、流式分片、独立编码和发布校验，另行锁定修复版投影、读取器和[原始验收分词资产](../../general-rollout/training/tokenizer.json)。不以当前读取器直接替代旧版校验，也不按教师名称或样本编号切段。

| 验收 | 通过依据 |
|---|---|
| 切点回归 | 先复现旧投影的 9 条错位，再逐轮核对 194 次续写。移走的 397 个助手轮不再作为续写历史，保留的 46 轮在后段均不计损。2 条末端压缩不产生空段。用无压缩、多次压缩、多轮和带图工具对照，确认丢摘要、错接历史、错图、漏标和重复计损均能被检出。 |
| 全量回源与回读 | 按原 owner、Session、Task 和原件摘要逐条回源。独立从落盘分片和索引重建训练输入，逐段比对可见上下文、调用与反馈、图片字节和顺序、展开后的输入序列摘要及损失区间。按原轨合并目标，比对原轮次、顺序和 token 序列。7,146 条一一对应，预计 7,155 段，38,120 个原助手轮各监督一次。除 9 条错位外，其余 7,137 条输入与监督均应不变。 |
| 计量对账 | 按批、类别、来源及全库对照 [v1 回读基线](../../abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json)的入选原轨与助手轮次。逐条解释分段带来的输入长度、位置和上下文开销变化，核实有效目标守恒。报告采用修复版实测值。 |

[Task-24 的 1214 参考回放](../task-24-gemini-audit/report.md#已验证的修复与剩余缺口)验证了单切点、无图、保留完整轮的情形。9 条轨迹的续写原有 145,534 个目标，按 400K 右裁会损失 884 个，重切后可保留。这 884 个已包含在完整序列的监督量中。上述回归和旧版全量回读通过后才启动正式采集。

## 正式采集配置与题池

| 对象 | 采用依据和运行边界 |
|---|---|
| 编排与外层 | `/SPXvePFS/users/wndai/abra-rollout` 的 `main`，起草基线 `d866ac49f0762cca8343c84e6a1223fb403c0412`。实施后在本文登记实际推送并回读的 SHA。复用 [Task-28 外层](../../abra-experiments/task-28-next-data-integration/gateway/history.json)，已核对本地同树，提交顶层固定 `dfed971a449e83620d13d2982086f9894b70b789`，支持多轮用户消息和提交补丁。保持 Harness 和默认压缩策略不变。 |
| 正式教师 | 沿用[上次正式配置](../../abra-experiments/task-16-general-rollout/t16-b05/checks/config.json)的 `gemini-4-carbon-infron`，模型 `google/gemini-4-carbon`，思考档 high，服务默认采样，每题一次。按[框架预算](../../general-rollout/backends/abra.py)，无工具的上下文和单次输出上限分别为 400,000 和 131,072，有工具或客体时为 320,000 和 65,536。逐轮核对实际剩余窗口与动态上限。整题 10,800 秒，多轮共用，保留来源步限及验证时限。 |
| 裁判与整轨筛选 | 沿用 [Task-28 已验证协议](../task-28-next-data-integration/plan.md#采样计分与故障处理)，通过 `ds_flash_1214_gateway` 调用 `deepseek-v4.1-flash-1214`。模型判分用 minimal、温度 0、上限 32,768，整轨筛选关闭思考、温度 0、上限 192。与教师分账，各次判分和筛选独立会话。 |
| 并发 | 首批沿用 [Task-16 末批配置](../../abra-experiments/task-16-general-rollout/t16-b05/checks/config.json)的作答 128、独立验证 16、裁判 16、沙盒 144。第二批起跨批初始上限为作答 256、独立验证 32、裁判 32、沙盒 288。允许根据正式流量的实测吞吐上调作答与配套沙盒容量，已冻结的单批上限保持不变。工具和普通作答共享全部作答额度。批后整轨筛选沿用[上次质检配置](../../abra-experiments/task-16-general-rollout/review-workers.json)，从 16 起，吞吐改善且无错误时试至 32，限流或吞吐下降时回退。 |

**首批和整轮参考题量均有库存。** 已将[最新选题回执](../../abra-experiments/task-28-next-data-integration/checks/full/selection.json)与[版本目录](../../general-rollout/configs/pools.json)、[25 源覆盖记录](../../abra-experiments/task-28-next-data-integration/checks/full/coverage.json)、本机索引及材料摘要对齐。共 383,062 题，启动前正式账本在这 25 源预留 0 题。验证账本 53 条记录对应 48 道题，均不扣额。以重建后的统一题池为准，沿用现有质量检查、评测隔离和完整输入去重，不再按母题、场景、材料或验证结果排除。

每批复用 [Task-28 选题入口](../../abra-experiments/task-28-next-data-integration/available.py)按来源和题数顺序取题，零题项略过。沿用题池顺序和已有终端任务优先次序。只扣历次正式预留的具体数据集和题号，含失分、筛除和未决题。题单和回执按 Task-29 分批保存，核对材料和顺序摘要后，以 [`collection` 初始化](../../general-rollout/core/campaign.py)持锁复查冲突，按已冻结范围分别预留，补齐配额时扣除已预留题目。验证另记 `validation`，首批已用于定标的正式题保留在首批分母内。重启沿用原目录和原账本。

## 判分与训练资格

沿用 [Task-28 来源和定标凭证](../../abra-experiments/task-28-next-data-integration/README.md)及[当前适配器](../../general-rollout/benchmarks/)绑定的发布版本、提示、工具、环境和判分器。按题隔离工作区，作答端只见已开放的输入，参考、未来用户轮、隐藏测试和裁判凭据均不可见。保留分项、分轮和部分得分，整题满分才进入训练候选。题池、采样、离线工具和裁判条件随报告披露，结果用于训练选样，与公开榜有差异。

| 类别 | 既定判分依据 |
|---|---|
| 数学 | SAND-Math 用 Math-Verify 0.9.0 判末答等价，MathConstruct 用发布方检查器验构造，Geometry3K 按原图及题目协议核对末答或几何等式。 |
| 科学 | ClassicalMechanicsV1 核对数值和量纲。PhysReason 由裁判逐问判末答，全对得满分，推导首错另记。ScienceWorld 从冻结初态检查达成目标和终态满分。 |
| 检索 | FinQA 在财报页检索后核对数值或是非，TAT-QA 用官方尺度归一后的精确匹配。HotpotQA 在题内检索，答案和支持句须联合命中。ORBIT 用冻结网页核对答案、引用和全部事实。 |
| 算法编程 | CodeContests⁺ HQ 以 GNU++17 编译并跑完整测试和题目特判。BigCodeBench、KodCode-V1 在独立环境分别跑官方函数测试和 pytest。 |
| 指令与对话 | COLLIE 用单轮约束检查器。Multi-IF、SEQUOR 逐轮追加真实用户消息，分别按中文规则、逐约束裁判核验，整段全过计一题。 |
| SWE | SWE-Gym、SWE-smith、FeatureBench 从各自干净基线提取已提交的修改，独立恢复测试，依发布协议判目标与适用的回归项。 |
| 终端 | Terminal-Lego、Nemotron 保留现场，答后注入发布测试。OpenThoughts 按要求比对交付文件字节。 |
| 办公 | AppWorld 查应用终态和官方断言，OfficeRL 查原生文档规则与渲染，SheetCopilot 用官方 Linux 多参考评分器验 XLSX。 |

**原件复判和整轨去留分开。** 按 [`certify` 的六项资格](../../general-rollout/core/decisions.py)检查完整交付、协议满分、原件及回放一致、原始筛选口径下整轨不超过 400,000 tokens、有效且未遮蔽的思考、工具配对。载荷未变的裁判复判只回放已归档请求与返回。再由 `deliver` 按 [whole-v1.1](../../general-rollout/training/post_rollout.py) 检查凭据暴露、持续猜测隐藏评分等问题，保持各规则适用范围。只对通过基础资格且达到原有行为触发条件的候选调用 DeepSeek，先命中缓存就直接复用。正常结算只筛一次，中断后按冻结清单和缓存恢复。分段不能使超长题重新入选。新增入选轨迹按旧版修复的同一标准逐条导出和回读，不增加人工复筛、示范动作要求或局部删改。

## 批内执行与额度管理

沿用[分片采集](../task-14-general-rollout/plan.md#首批贯通与连续派发)的账本和资源归属规则。第二批起复用 Task-28 的接入验证结果与首批正式教师凭证，各批共享并发，作答、验证、归档与结算并行。

1. **预检与准备。** 在 [eval-pre](../../docs/abra-login.md) 实查账号、租户、owner 挂载、在途、可用额度及平台超时。核对已占用的共享额度和分片互斥性，整批补齐后核对覆盖。核对模板环境清空和[外层构建及镜像摘要](../../abra-experiments/task-28-next-data-integration/gateway/history/build.json)，冻结代码、输入、配置和协议。SWE 按题池顺序和剩余批次预计用量提前生成候选，按源镜像和清单摘要去重，优先当批与随后两批。清单固定题序和预期 digest，按已核验的逐题绑定放行，镜像未齐的题保留待派。预同步单独保留存量快照和归属回执。正式题单锁定后，按正式身份和实际清单摘要绑定，缺项补传。竞赛测试按选题验哈希。开发机只做轻量编排，重负载和独立测试使用分析机或隔离客体。
2. **直接满并发派发。** 第二批起禁止定标、首题验收、小批试跑和逐级放量。接入验证由用户另开任务，禁止在预检中追加试跑。预检通过后，扣除各批在途、排队、提交未确认及尚未释放的占用，按可用余量直接补满。上一批收尾期间，按[各来源配额下界](../../abra-experiments/task-29-general-rollout/prefix.py)派发下一批已确定的题目，保留各来源题序和每题唯一的正式预留。镜像未就绪或局部受阻时，其他就绪题目立即补位。运行中观察请求、输入输出 tokens、已归档作答增量和错误率。遇到限流、异常增加或吞吐持续下降时下调目标并发，让在途任务自然结束。
3. **异常隔离与恢复。** 提交前持锁落盘脱敏回执和固定 UUID，未确认先查原 Run。排队、未知、在途和未释放实例去重占槽。有效错答、拒答、提取失败、长度截断、空补丁和补丁应用失败保留首次零分。证据冲突、未知终止或验证未执行单列审计。只对核实且符合[恢复条件](../../general-rollout/core/reconcile.py)的基础设施故障按原题每阶段最多补两次。原答完整则只重放失败的判分阶段。保留所有尝试和未决项，局部故障隔离后继续，身份或账本冲突暂停相关提交。
4. **结算。** 逐片复判、汇总，核对固定分母、生效入选清单和导出回读。分别记录采样、判分、审计、交付和资源核销状态。按 `retire`、`settle` 核查终态、容量归零及批前后资源归属。仅在全批判分结清、无在途或待恢复引用且整批归属核验通过后回收自有临时资源，删后回读。候选中有预存、共享或归属不明资源时整批零删除，清理问题只阻止相关删除。

### 教师额度耗尽

用户提供的余额约为 **4,800 美元**。[上次十批估算约 4,614.75 美元](../task-16-general-rollout/report.md#采集耗时与费用)，其中后五批缺实付记录。每批前后核对可查余额、能归属的实际费用和剩余题量，按本轮实耗更新预估。[账号面板差额](../task-15-general-rollout/infron-reconciliation.md)单列。估算用于提示风险，不能保证跑满十批。

**检测到明确耗尽就暂停共享该额度的新增提交。** 沿用上次的额度标识 `gemini-4-carbon-infron`，复用[共享暂停标记](../../general-rollout/core/quota.py)和[控制器](../../general-rollout/core/controller.py)对提交错误、Run 状态、在线轨迹及终态归档的检查。现有逻辑可识别 `insufficient balance`、`insufficient_quota` 等明确语义。[Infron 的 HTTP 错误表](https://infron.ai/models/google/gemini-3.8-flash/api-reference)提示遇到 402 应核查余额、预算和配额。[在线观测](../../general-rollout/backends/activity.py)和控制器已接入 HTTP 402 停派，涵盖首批定标和后续正式作答。确认耗尽立即通知用户。

运行中同时检查模型请求的 HTTP 回执。若只见 402，维持相关作答暂停并核实余额，确认耗尽后持久暂停。普通 403、短期 429 单独核查。沿用[已完成的停派与恢复验证](../../general-rollout/tests/test_payment.py)，禁止消耗真实余额制造故障。

暂停期间不派新题、不补跑、不启动下一批。保留在途收集、归档和独立额度判分，报告触发时点、Run、已派与待派数。无有效作答的受影响题留待审计。补额后用 `recover-quota` 实测通过，再核对原 UUID 和账本续跑，不换模型或另抽题。

## 逐批调整题量

**首批严格按[首批题数](brief.md#本轮采集配额)逐源取题。** 按表序八类合计为 260、180、160、100、120、40、90、50 题，已核对 25 项共 1,000 题。第 1～9 批结束时只调整下一批，保留上一批预测和实际偏差。复用 [Task-15 的累计预测记录](../task-15-general-rollout/report.md#逐批校准与产量偏差)，本轮直接按预计合版占比调整，避免用缺口除以低产量放大题额。

1. **估算最终供给。** 旧数据先按[参考表](brief.md#最终训练参考配比)逐源试算拟用量，以修复版实际供给为限。新数据以派发时累计回读通过的监督量为实得，按当前配额和题池余量估计剩余批次题数，再以各源累计每题净产量估算增量。每题净产量为该源入选监督量除以已派不同题数，分母含失分和筛除题。
2. **先调类别，再调来源。** 分母统一用旧数据拟用量、新数据实得和预计增量之和。对照八类和 37 个来源各自占最终总量的参考比例。从预计占比偏高的类别转出部分题额给偏低类别，类内多采占比偏低的新来源，少采占比偏高的。旧来源只调整拟用量。入选率、单位净产量、能力覆盖和余量只辅助微调。[少数长轨](../task-16-general-rollout/report.md#各领域的监督量变化)影响明显时小幅调整。结清后零入选记零贡献，缺测单列，不强制补量。
3. **核对下一批。** 当前 AppWorld 参考取 90 题恰好用满，SEQUOR 和 SAND-Math 分别只余 9 和 22 题调整空间。按届时余量封顶，缺额转给其他可用新来源，整数题数合计 1,000。留存按类别和来源的预计占比、参考差距、增减题数和理由。已冻结题不因失分、落选或产量不足替换。

## 结构化回答协议与复判

**以发布方或权威公开实现的评分语义为准。** 将传输格式恢复与实质评分分离。原始 JSON 直接解析，仅解开包住整个答案的一层完整 Markdown 代码块。块内必须是单个 JSON 值，不拼接多段、不从解释中猜答案。HotpotQA 保留答案和支持句联合精确匹配，TAT-QA 保留锁定的官方归一及尺度计算，ClassicalMechanicsV1 保留量纲换算及容差，Geometry3K 保留所需几何证书。ORBIT 保留引用页、逐条事实与最终答案联合判断。

框架工作树为 `/SPXvePFS/users/wndai/abra-rollout/.local/task-29-json`，分支 `codex/task-29-json`，基线 `796beb4cda2640b6f90beeeb7a6759d9caf74289`，修复提交 `9f924cf54ada38653e7b678704fdbc1bcb47b708`。修复提交的 7 个文件与 Task-30 冻结的 82 个文件无交集。新适配器把共享解析器列入协议依赖。用合成正反例验证裸 JSON 与完整代码块同分、无效输入不误收、内容错误仍失分，另运行既有评分与交付回归。

[同源审计](../../abra-experiments/task-29-general-rollout/json-replay/audit.py)按来源核对冻结协议、对照结果和判零标签。[归档重判](../../abra-experiments/task-29-general-rollout/json-replay/json_scores.py)核对题目清单、初判、原件、最终回答和参考摘要，复用终止检查。对 ORBIT 先重建原空提交并比对请求摘要，只在答案和证据完整恢复后重送 `deepseek-v4.1-flash-1214`，保留原有协议重试与结束校验，离线回读新裁判回执。裁判并发上限 128，沿用原额度暂停机制。禁止重采教师作答。

[几何复判](../../abra-experiments/task-29-general-rollout/json-replay/diagram.py)使用相同的解析器。[增量筛选](../../abra-experiments/task-29-general-rollout/json-replay/increment.py)复用 whole-v1.1，只处理原先未入选且本次达到基础资格的新增满分。各来源按已归档分片并行处理，复用有效审阅缓存。Multi-IF 不变。按有效题单顺序将新增原轨插回 V2，依原替换清单核验身份。旧轨逐段与锁定指纹及 1214 计量对应，新增段重新编码并与筛前原轨计量交叉核对，两版均全量回读。

## OCC 审计与交付

**交付入口与依赖。** 工作区 `/SPXvePFS/users/wndai/abra-rollout`，`main` 基线 `796beb4cda2640b6f90beeeb7a6759d9caf74289`。为避免改变 Task-30 的冻结依赖，在 [独立交付入口](../../general-rollout/occ) 和 [training/occ](../../general-rollout/training/occ/) 实施。通过 [Git 子模块](../../.gitmodules) 固定上游 `68b0da5cd9fcd488d65aabf39b34880812ae8f24`，三个 Skill 使用仓内相对软链接。上游脚本保持原样。

**审计与审阅。** [历史导入](../../abra-experiments/task-29-general-rollout/occ_inputs.py)核对有效题单、来源、批次与既有筛选。按实际目标区间重建完整原轨，要求与分段前指纹一致，补回工具失败事件和压缩位置。按投影指纹去重，使用上游加载和审计脚本，审计覆盖同一原轨的所有版本。分析命中位置、后续工具恢复和完成状态。复用充分证据，其他按原轨合并告警，用已有 DeepSeek 客户端、脱敏、缓存、服务恢复和固定 128 工作者调度审阅，不发原题、参考、工具参数或返回体。首轮建议排除缺少定位证据，因此本次进一步核实具体片段，并对冲突、归因不清或无效片段编号做澄清。绑定[本次结论](../../abra-experiments/task-29-general-rollout/checks/occ/judge.json)，历史记录只读。

**后续默认规则。** [首轮取证](../../general-rollout/training/occ/judge.py)覆盖风险命中、后续恢复、最终回答与长推理内部，隐藏扫描器标签。用已封存裁决对照分歧、正常放行、未能有效判定及确认问题四组样本。[128 条同轨比较](../../abra-experiments/task-29-general-rollout/checks/occ/paired.json)逐条核对请求摘要。首轮看过程，必要时再要求具体类型与片段，在三种顺序中总分歧和未决最少。剩余漏判见[报告](report.md#后续质量审阅策略与剩余风险)。原有三次投机交叉审阅保持独立。新增质量审阅仅对首轮疑似淘汰或无法有效判定者再做一次独立复核，第二轮不接收首轮结论。两轮冲突、第二轮仍不明确时写入未决清单。仅缓存命中时不新增审阅，服务重试与答案评分另计。按原轨验证三次、两次与合计五次上限，禁止追加第三次质量仲裁。

**转换、计量与验收。** 对每段调用上游格式校验。格式异常逐项回查转换前字段和切点，无法通过的真实源端问题整轨隔离。使用 [1214 参考编码](../../general-rollout/training/occ/measure.py)核对分词器、图像配置、模板和编码实现，按实际消息计量，保留思考、工具调用和结束标记。只计未屏蔽的助手轮。全量回读时按还原图片后的字节指纹复用计量，验证逐段身份、监督范围、工具配对和来源。逐卡调用上游目录检查。保留 V1 的历史限制。按版本和数据集合并，whole-v1.1 仅新增公开示例凭据的精确豁免，已入选集合无变化，旧策略与调度批次无需拆卡。

**通用合版数据与采样记录。** [固定配方](../../data-recipes/general_2026_12_23_v3/recipe.yaml)采用种子 `20261223`。从 80M 有效监督 tokens 中扣除全部合格 V2 及 V1.1 的十个保留来源，再按 3.60 和 4.00 的参考量把余额分给旧 SWE-rebench 和 TMax。按完整原轨取最接近预算的前缀，不重复抽取。V3 独立落盘，核对父版字节、原轨顺序及所有来源。逐轨索引仅存受限区。[汇总与复现](../../abra-experiments/task-29-general-rollout/occ_report.py)检查 57 份基础资产、实际供给、分段长度和八类 37 源。[报告](report.md)区分历史采集分母和最终供给，[统计页](summary.html)展示通用合版数据的占比、各入选来源的 Data Card 名称和末尾的长度统计。保留原核销证据，未调用教师或重审。

**资产名称与迁移。** 以[旧来源冻结清单](../../abra-experiments/task-13-omni/data/downloads.json)、[旧来源补充清单](../../abra-experiments/task-13-omni/data/alignment-sources.json)和[新来源锁](../../abra-experiments/task-28-next-data-integration/sources/)为准，对照入池代码、受限索引中的入选分区及语言。将 41 组[正式名称与范围](../../general-rollout/training/occ/sources.json)统一用于数据 ID、文件名、配方与 README。迁移前保存文件摘要和原目录记录，拒绝重名或覆盖。在同一文件系统内重命名，重建路径引用与父版摘要，核对完整原轨顺序、文件哈希、计量及筛选结论。上游验收涵盖全部 58 份目录。配方及统计以可无损提取的形式写入合版数据的 README，逐条采样索引保持受限。

**归档与核对。** 采用 [spx-foundry-internal 0.6.11](https://github.com/spxix/spx-foundry-cli/tree/291052b61f54c4f3b3e8284f2630c44edff9eae7) 的隔离安装。锁定 V1.1、V2 和 V3 的 42 个标识及内容摘要，先查已存在归档，校验通过后按目录上传。超时先核对后台提交。按资产 ID 逐项取回服务端清单，核对 OSS 地址、总量及每个文件的路径、大小与 MD5。[迁移核对](../../abra-experiments/task-29-general-rollout/checks/occ/layout.json)与[42 份归档核对](../../abra-experiments/task-29-general-rollout/checks/occ/archive.json)均已通过。上传和发卡各自独立，未发送飞书消息或启动训练。

## 实施进展

**首批已完成预留和环境预检。** [按批入口](../../abra-experiments/task-29-general-rollout/operate.py)使用 `main` 的实施基线 `68f329bf0cf2bfcda1ed395601c821a28e6a2f1a`，首批编排已推送并回读 `2a9e0f97e21bad70a5c497730169ab78a6bfd943`。外层复用 [Task-28 同树证明](../../abra-experiments/task-28-next-data-integration/gateway/history.json)与已验证构建，未改 Harness。按[选题回执](../../abra-experiments/task-29-general-rollout/t29-b01/checks/draw.json)和[配置](../../abra-experiments/task-29-general-rollout/t29-b01/checks/config.json)锁定 25 源共 1,000 题、25 个互斥分片。首批容量表已移除旧版的独立工具槽位。

2026-12-22 10:02 UTC 的[账号快照](../../abra-experiments/task-29-general-rollout/t29-b01/checks/account-5431740752f3.json)显示 `eval-pre` 在途为零，租户、owner、挂载、镜像及默认环境净化已核对。CLI 0.1.14，Node 24.22.3。教师余额沿用用户提供的约 4,800 美元，平台暂停标记与实付余额分开记录。单独 HTTP 402 在定标和放量期间均按共享额度持久停派，标为待核款，保留收集与独立判分。整轨质检通过 [review.dispatch](../../general-rollout/training/review.py) 调度，沿用 16 起步、32 探测。离线覆盖[定标停派](../../general-rollout/tests/test_payment.py)、[多切点与多轮](../../general-rollout/tests/test_segments.py)、[屏蔽区间](../../abra-experiments/task-29-general-rollout/test_delivery.py)和[质检调度](../../general-rollout/tests/test_post_rollout.py)。

**旧版已交付，首批正式作答于 10:03:27 UTC 开始。** [压缩回归](../../abra-experiments/task-29-general-rollout/checks/regression-9ce4ab6860fc.json)与[全量回读](../../abra-experiments/task-29-general-rollout/checks/2026-12-16-v1.1.json)核对 38,120 次请求、379,141 个思考回传及 448 次图像输入。7,146 条对应 7,155 段，7,137 条不变，整轨 123,600,289 tokens，比原版增加 248,381，监督量保持 53,549,676。每段须配套读取 `segments.jsonl` 屏蔽已监督历史。[发布回执](../../abra-experiments/task-29-general-rollout/checks/2026-12-16-v1.1-published.json)记录正式和共享目录 13 个文件摘要。首个定标 Run 为 `117e3129-e73c-44c3-bd12-f76b92287640`。

### 首批暂结与后续派发

**首批暂结保留 13 题未决。** 首批 30 份竞赛测试已备齐，[四组首批定标](../../abra-experiments/task-29-general-rollout/t29-b01/checks/pilots.json)于 12 月 22 日 10:34:23 UTC 完成，10:35:43 UTC 升至 128。15:37:07 UTC [首批 1,000 题派发完毕](../../abra-experiments/task-29-general-rollout/t29-b01/checks/formal-dispatch.json)，16:25:30.157 作答结清，与第二批首个确认提交重叠 205.8 秒。16:36:45 [暂结](../../abra-experiments/task-29-general-rollout/t29-b01/checks/interim.json)时 987 题有分数、13 题未决，694 条满足基础资格，625 条通过整轨筛选。[独立回读](../../abra-experiments/task-29-general-rollout/checks/t29-b01-interim.json)确认 626 段、3,040 个原助手轮各监督一次，有效监督量保持 5,158,505 tokens。保留未决题和补跑引用。

**两段按来源和题池顺序合批。** [下界计算](../../abra-experiments/task-29-general-rollout/prefix.py)沿用[配额算法](../../abra-experiments/task-29-general-rollout/forecast.py)。类别和来源分别按相对占比缺口的四分之一调权，裁剪至原权重的 90%～110%。在库存、保底数与同分顺序固定时，将目标项取下限，其他项取上限，所得整数排序最不利于目标项。先算类别最小席位，再以此算类内来源最小席位。保底仅用于配额分配。按[第二批下界](../../abra-experiments/task-29-general-rollout/t29-b02/checks/lower-bound.json)预留 736 题，[首批实测预测](../../abra-experiments/task-29-general-rollout/t29-b02/checks/forecast.json)扣除逐源下界后[补齐 264 题](../../abra-experiments/task-29-general-rollout/t29-b02-fill/checks/draw.json)。差额首个 Run `218ab129-3ea8-4018-b6f9-49cfb7cbceec` 于 16:37:34.899 被接受。两批合计去重 2,000 题。[第三批下界](../../abra-experiments/task-29-general-rollout/t29-b03/checks/lower-bound.json)为 740 题，首个 Run `bc05755b-0064-4cea-8233-5f8f2f95d1a9` 于 16:39:03.542 被接受。

首批 SEQUOR 最长约 135 分钟，SWE-Gym 约 71 分钟。第二批优先 SEQUOR、Multi-IF 及 SWE。[正式控制器](../../abra-experiments/task-29-general-rollout/lane.py)用原锁、UUID、账本与分片控制器，按当前模板逐项清空环境变量和密钥。共用 profile 的待清空键数由 33 和 25 变为 31 和 24，实际要求是全部置空。运行版本和私仓摘要照常校验。没有新增定标或试跑。首个 Run `dc7f61ad-9b1c-4511-ab8b-08d7915b3605` 于 16:22:01.646 落盘、16:22:04.334 提交成功，首批仍在作答。三组 SWE 共 29 题均已核对正式仓完整 digest，16:22:31 起派发。

[全局调度器](../../abra-experiments/task-29-general-rollout/flow.py)在各批容量锁下分配余量，按分片逐项取目标、已应用、未释放三者最大值，只有确认释放才跨批转移。首批保持原控制器。12 月 22 日 16:24:40 UTC 作答占槽达到 256。16:27:41 的全局采样中作答占槽 256，平台排队 247，可观测会话 190，工具占用 161，验证 9。平台排队和在线会话有重叠。16:24:20 到 16:27:21 的三个窗口分别增加 39、42、49 份作答归档，未见新增请求错误。交接时按[16:29:14 快照](../../abra-experiments/task-29-general-rollout/checks/handoff-2026-12-22T16-29-14.json)逐一恢复在途观察，未重新首派。

**第二至十批按 15 小时目标推进。** 从第二批首派计算，目标时点为 12 月 23 日 07:22 UTC，平均每小时需完成 600 题。首派、主体完成、最后完成、重叠时间与时间加权空闲按[实际回执和采样](../../abra-experiments/task-29-general-rollout/pace.py)复核，作答、验证、未决补跑和交付分别计量。

### 跨批调度与判分

**保持单一容量写入者及原账本。** [跨批调度](../../abra-experiments/task-29-general-rollout/sequence.py)发现已冻结的运行后仅接续后处理。新批由[预检与选题](../../abra-experiments/task-29-general-rollout/advance.py)和[逐源接续](../../abra-experiments/task-29-general-rollout/relay.py)启动。冻结前一批完整配额后立即准备下一批确定前缀，按来源等待前段首派，不等判分。保留各物理目录独立快照、回执和锁。全账号历史翻页有重复记录，已[全量核对](../../abra-experiments/task-29-general-rollout/checks/scan-5904c9b1ec91.json)首批零在途基线以来的记录，按 UUID 复查在途和历史未确认项。[跨批检查](../../abra-experiments/task-29-general-rollout/account.py)要求在途唯一归属，并对照租户、owner、源码和镜像，含独立验证回执。只在本批占用归零时暂结。禁止启动旧串行入口。

**收紧配额下界。** 当已确定前缀均首派、上一批仍在作答时，[配额计算](../../abra-experiments/task-29-general-rollout/headroom.py)用上一批已封存判分的候选提前做原整轨筛选，按原件、投影、请求和策略摘要复用裁判结果。此前各批暂结量和这部分已入选监督量构成下限。未封存的已归档作答以同一读取器实测的可入选监督量为上限，未归档每题最多 400,000。按原预测计算各类别与来源供给范围，以自身最高占比对应的最低权重、其余最高权重和原库存求逐项保底题数。整数分配按固定优先级依次取题，其他条件不变时增加自身权重或总题数不会减少所得题数。[补位入口](../../abra-experiments/task-29-general-rollout/rolling.py)只填两个下界之间的差额，按来源等待前段首派，每段单独登记。暂结后复核累计实得在上下限内，再从最终配额扣除各段预留。每批总数、顺序和原调配算法不变。

**第二批回读通过。** [首派核验](../../abra-experiments/task-29-general-rollout/t29-b02/checks/formal-dispatch.json)确认 1,000 道不同题均已接收。16:53:07 UTC 已归档或以未决终态收尾 950 题，19:44:17 最后一题收尾。按[合批回读](../../abra-experiments/task-29-general-rollout/t29-b02/checks/cohort.json)，985 题有分数，707 条进入整轨筛选，634 条入选，2,827 个助手轮，5,012,400 个有效监督 tokens。15 题评分未决含 9 题镜像拉取、5 题未交付、1 题模拟器未启动。整轨筛选另有 1 条同一请求在允许次数内无有效判定，[按请求摘要持久化未决依据](../../abra-experiments/task-29-general-rollout/screening.py)，保留原评分，禁止入选。其余 72 条因评分行为排除。

**第三批按原配额补齐。** 先按[通用下界](../../abra-experiments/task-29-general-rollout/t29-b03/checks/lower-bound.json)派出 740 题，再按[首次收紧](../../abra-experiments/task-29-general-rollout/t29-b03/checks/tight-bound.json)补 99 题。已封存范围增加后，沿用已筛选结论作为下限，按新增判分收窄上限，[再次核算](../../abra-experiments/task-29-general-rollout/t29-b03/checks/revised-bound.json)再补 79 题。第二批暂结后按[最终配额](../../abra-experiments/task-29-general-rollout/t29-b03/checks/forecast.json)补齐 82 题。19:50:35 UTC [1,000 题全部首派](../../abra-experiments/task-29-general-rollout/t29-b03/checks/formal-dispatch.json)，已按原 UUID 核对平台接收和逐源顺序，38 份镜像绑定均已回读。第四批[确定前缀](../../abra-experiments/task-29-general-rollout/t29-b04/checks/lower-bound.json) 741 题于 19:51 UTC 接入。终端 Run `4298d68d-eda1-4ff9-828e-a18787a73e4c` 首次提交未确认，经账号清单、404 和请求摘要核对，19:56:41 按原 UUID 恢复。

**第三批已回读，第四批完成首派。** [第三批对账](../../abra-experiments/task-29-general-rollout/t29-b03/checks/cohort.json)确认 985 题有分数，684 条达到基础资格，整轨筛选排除 89 条，入选 595 条。4 题模拟器启动未果，11 题镜像拉取失败。[分段回读](../../abra-experiments/task-29-general-rollout/checks/t29-b03-interim.json)核对 596 段、3,161 轮、5,028,769 个有效监督 tokens。第四批按 741、188、41 和 30 题合并，于 20:33:45 UTC [完成千题首派核验](../../abra-experiments/task-29-general-rollout/t29-b04/checks/formal-dispatch.json)。第五批按[确定下界](../../abra-experiments/task-29-general-rollout/t29-b05/checks/lower-bound.json)先派 738 题，依次补位 150、18 题。各阶段按[合批核对](../../abra-experiments/task-29-general-rollout/collection.py)验证题目、入选轨迹、原件和监督范围，受限区暂结包与正式发布分开。

**后处理与作答并行。** [逐片复核](../../abra-experiments/task-29-general-rollout/finish_shard.py)按原判分和恢复规则分流，独立验证重放也计入全局额度。[合批暂结](../../abra-experiments/task-29-general-rollout/settlement.py)按原来源顺序合并前缀和差额，逐源对账并复查跨批唯一性。按整轨筛选及回读量预测下一批，独立进行[分段导出与回读](../../abra-experiments/task-29-general-rollout/stage.py)。[竞赛材料](../../abra-experiments/task-29-general-rollout/materials.py)按池顺序提前准备，按摘要复用，不产生预留。暂结结果保留待恢复引用，封版和清理另行核对。

**速度判据。** 用正式作答的归档增量、模型用量、限流与异常、可观测会话和验证积压判断并发。16:24:20～16:34:26 的十个完整窗口合计新增 455 份作答归档，16:40:50～16:43:53 的三个窗口分别增加 39、28 和 26 份。前缀派尽后 16:37:07 仅保留 171 个槽，差额接入后 16:37:28 恢复 256。供给受限时优先消除等待，达到目标速率后保持并发。持续监视限流和错误，出现明显恶化时回退，保留在途。

[示范统计](../../abra-experiments/task-29-general-rollout/coverage_metrics.py)只读入选原件，区分末轮思考至少 8,192 个 tokens 后正常交卷、超过 65,536 的深推子集、修改成功反馈后另轮执行测试并得到反馈、压缩后实际续写。复测只计模型操作，排除同轮修改和答后判分。费用若缺实付，以 [Task-15 四批实付及平台输入输出](../task-15-general-rollout/infron-reconciliation.md)为参照，按题数、输入量和输出量分别外推并说明差距，均不作为停派凭证。

**原 UUID 恢复与原件复判。** [未接收提交核对](../../abra-experiments/task-29-general-rollout/resume_run.py)保留原预约槽，逐次核实平台 404、账号清单、回执和请求摘要再按原 UUID 续送。第三批两题 HotpotQA 所在的 Run `cb2b2e34-e5e0-4b17-8ab8-dc9d350a7153` 查无接收记录，17:16:13 UTC 已按原 UUID 恢复。竞赛独立验证遇 413 时，[分片恢复](../../abra-experiments/task-29-general-rollout/verify_transport.py)沿用原测试及全局验证额度。第三批一份验证输入 88,731,979 字节，分四片传输后已验证。Terminal-Lego 末轮被过滤的样本 `07fcbd87f3dd` 已有可核验的现场测试失败记录，按发布方判分保留 0 分。Multi-IF 样本 `76577f8a6900` 的两次顺序重放与原始逐轮得分一致，沿用首次 0 分。上述判分均无补采。

**按原件核实异常分数。** 第三批补齐阶段有两条 Multi-IF 并行复判结果不一致。对 两条原件分别顺序重放两次，逐轮结果均与首次满分一致。ORBIT 样本 `aa9ecc551478` 的工具调用全部配对，4 次请求均 HTTP 200，末次明确为 `content_filter`，无交付、文件或判词。沿用 [Task-16 确认过滤无交付口径](../task-16-general-rollout/plan.md)，[复核入口](../../abra-experiments/task-29-general-rollout/audit_shard.py)核对原件摘要、状态与完整事件后计 0。保留对话首次结果。

**独立验证传输故障仅隔离相应分片。** 对同一验证 UUID 两次未接收、平台清单无记录、回查 404 且保留原请求 413 证据的项目，[账号核对](../../abra-experiments/task-29-general-rollout/account.py)单列仍保留的验证槽位。其他分片可照常通过预检。验证端允许 10 个文件，扣除指令、规格、测试库和执行器，原压缩包最多按 6 片原样重组。第四批最大一份 254,521,869 字节输入及另一份 95,624,007 字节输入，分别按 6 片和 4 片传输。第五批同分片 3 个验证保留各自原始拒收回执与测试哈希，一并恢复，另一个分片独立恢复。均已完成判分，无教师补采。

**前五批完成分段回读。** 第四批 [614 条](../../abra-experiments/task-29-general-rollout/t29-b04/checks/cohort.json)、第五批 [578 条](../../abra-experiments/task-29-general-rollout/t29-b05/checks/cohort.json)入选。前五批 5,000 题有分数 4,925 题、未决 75 题。3,046 条入选轨迹分成 3,049 段，14,331 个原助手轮各计损一次，合计 23,640,645 个监督 tokens。第五批于 12 月 22 日 21:52:47 UTC [完成首派](../../abra-experiments/task-29-general-rollout/t29-b05/checks/formal-dispatch.json)，第六批按 742、200、9 和 49 题接续，23:53:58 UTC [完成首派](../../abra-experiments/task-29-general-rollout/t29-b06/checks/formal-dispatch.json)。第七批在第六批最后 3 题作答期间已按[保底配额](../../abra-experiments/task-29-general-rollout/t29-b07/checks/revised-bound.json)派出 989 题。

**第七批保留两项独立证据。** OpenThoughts 一组四题中的一份工作区输入为 90,876,731 字节。原 UUID `7be9e6fa-bd18-494d-948a-95ca99f5b2e4` 两次未接收，核实 413 和平台无记录后，只对该题做[输入分片传输](../../abra-experiments/task-29-general-rollout/seed_transport.py)。传输回执绑定原输入、按字节重组的四片和原 UUID，来宾启动原工具前核对完整摘要。题目已按原件判分。SWE-Gym 的 启动待核题已完成镜像拉取，工作区初始化失败，模型和工具调用均为零，内层最低剩余 17,877,880,832 字节。核对空归档、平台终态及清理后按启动待核保留，未触发磁盘暂缓。

**第六批暂结和第七批补齐。** 第六批于 12 月 23 日 00:42:53 UTC 完成作答归档或异常登记。[回读核对](../../abra-experiments/task-29-general-rollout/t29-b06/checks/cohort.json)确认 981 题有分数、19 题未决，629 条进入筛选，536 条入选。第七批按 742、241、6 和 11 题接续，00:48:10 UTC [完成千题首派](../../abra-experiments/task-29-general-rollout/t29-b07/checks/formal-dispatch.json)。[逐批核对](../../abra-experiments/task-29-general-rollout/resource_check.py)只读各 Run 的平台终态与清理结果，按原回执和归档身份对齐。首六批共 4,744 个 Run 已清理，逐批凭证见各批 `checks/terminal-runs.json`。

**第八批 FeatureBench 的原版环境。** 冻结适配器有一条旧任务的精简镜像替换规则，正式仓迁移使旧规则的基线仓名不符，材料生成在提交前退出。核实分片没有提交记录，按[原版准备入口](../../abra-experiments/task-29-general-rollout/feature_original.py)比对基线完整摘要，仅在本进程对该题取消替换，使用原有遮蔽、移除额外工作副本及隐藏测试的步骤。逐题回读 12 份原版绑定及规格后沿用原控制器和总账本。准备凭证记录原版与旧替换摘要、冻结计划和实查绑定。12 题于 01:08 UTC 前均已接收。监控范围增加了已登记但缺状态文件且无持锁者的分片。

**复核和验证与后续采集并行。** 第八批前两段的五份竞赛测试包遇 413，按原题分片后在独立验证中重组，分别核对 15 题和 3 题的判分。Multi-IF 的复判分歧逐题对原件顺序重放两次，核对逐轮得分后保留首次结果。SWE-Gym 的来宾初始化失败用[逐题核对](../../abra-experiments/task-29-general-rollout/audit_shard.py)复查原始回执、空归档、镜像摘要、零调用、无产物和清理结果。沿用原始分母，判分未决，不占用后续题的作答额度。

**第七至九批完成暂结回读。** [第七批](../../abra-experiments/task-29-general-rollout/t29-b07/checks/cohort.json)、[第八批](../../abra-experiments/task-29-general-rollout/t29-b08/checks/cohort.json)、[第九批](../../abra-experiments/task-29-general-rollout/t29-b09/checks/cohort.json)分别入选 535、495、523 条。第八批按 742、185、11、62 题，第九批按 746、172、29、53 题接续。前九批 8,846 题已判，154 题未决，5,135 条入选，累计 36,509,772 个监督 tokens。第九批 1 条候选整轨审阅用尽现有尝试，保留原有满分并排除出交付。

**十批首次派发完成。** 第十批按[初始下界](../../abra-experiments/task-29-general-rollout/t29-b10/checks/lower-bound.json)、[收紧](../../abra-experiments/task-29-general-rollout/t29-b10/checks/tight-bound.json)、[再核](../../abra-experiments/task-29-general-rollout/t29-b10/checks/revised-bound.json)依次派 749、226、9 题，第九批暂结后按[最终配额](../../abra-experiments/task-29-general-rollout/t29-b10/checks/forecast.json)补齐最后 16 题。12 月 23 日 03:28:23 UTC 第九批仍占用 53 个作答槽，第十批已占用 202 个。04:35:45.850 UTC 最后一组首派获接收。[末批核验](../../abra-experiments/task-29-general-rollout/t29-b10/checks/formal-dispatch.json)对齐 1,000 题、29 个镜像绑定、419 个作答 Run。独立验证中一份 124,799,947 字节竞赛输入遭拒，保留原拒收记录和题目身份，分五片重组后核验该组 13 题，无教师重采。

### 复判与历史 Parquet 验收

**[三版交付验收](../../abra-experiments/task-29-general-rollout/checks/json-replay/releases.json)按修复后的有效清单结算。** V1.1 保留 7,146 条。V2、V3 在正式目录与授权共享目录中同名覆盖。保留[修复前回执](../../abra-experiments/task-29-general-rollout/checks/before-json/versions.json)，通过原分片和索引的摘要核对修复前基线。按原路径全量回读和去重，核对两处各 13 个文件、[当前版本清单](../../abra-experiments/task-29-general-rollout/checks/versions.json)和合版成员后清理冗余副本。未启动训练。

[框架回归](../../abra-experiments/task-29-general-rollout/checks/json-replay/framework.json)共 50 项通过。按[25 来源审计](../../abra-experiments/task-29-general-rollout/checks/json-replay/audit.json)，HotpotQA、TAT-QA、ClassicalMechanicsV1 分别新增满分 393、501、530 题。Geometry3K 另有 163 条同类输入，恢复 122 个满分。ORBIT 旧空提交中有 1 条确实没有证据，254 条重放后新增满分 46 题。[调用回执汇总](../../abra-experiments/task-29-general-rollout/checks/json-replay/usage.json)记录裁判峰值 128，教师调用为零。共新增满分 1,592 题、入选 1,443 条，增加 1,949,166 个有效监督 tokens。

- [V2](../../abra-experiments/task-29-general-rollout/checks/2026-12-23-v2-published.json) 按[固定 10,000 题](../../abra-experiments/task-29-general-rollout/checks/json-replay/collection.json)中的 9,975 个有效分数筛选，保留 7,213 条、7,219 段和 47,287,395 个有效监督 tokens。25 题判分未决，另有 4 条审阅未决。
- [V3](../../abra-experiments/task-29-general-rollout/checks/2026-12-23-v3-published.json) 按[供给与预算](../../abra-experiments/task-29-general-rollout/checks/2026-12-23-v3-mix.json)保留全部 V2 及 5,809 条旧版原轨。全库 13,022 条、13,032 段，监督量 79,991,744。八类 37 个来源均有入选，旧 SWE-rebench 和 TMax 各 59 条与 229 条。

执行入口使用本任务 `env.sh` 的运行环境。[父版本](../../abra-experiments/task-29-general-rollout/json-replay/parents.py)按发布摘要回读原件与 1214 版证明。[汇总](../../abra-experiments/task-29-general-rollout/json-replay/seal.py)只接受已完成的增量导出，封存[初判与复判对照](../../abra-experiments/task-29-general-rollout/checks/json-replay/corrections.json)并调用[交付程序](../../abra-experiments/task-29-general-rollout/json-replay/redeliver.py)。[统计入口](../../abra-experiments/task-29-general-rollout/json-replay/metrics.py)对齐批次、计分阶段和版本数据，保留历史统计。

### 十批首轮暂结

**12 月 23 日 04:55:05 UTC 全部题目已归档或登记未决。** 第二批起实际历时 12 小时 33 分，教师并发上限保持 256。末批先对已封存的 499 条候选按原协议筛选，复用请求缓存后整批核对。[第十批](../../abra-experiments/task-29-general-rollout/t29-b10/checks/cohort.json)入选 507 条、2,742,340 个监督 tokens。合批按原题单核对 10,000 个唯一身份及 4,759 条提前筛选的逐条结论。各批时序、[全局槽位积分](../../abra-experiments/task-29-general-rollout/checks/pace.json)、分来源净产量与实际配比见[报告](report.md)。

**05:01:57 UTC 受限区合并包通过验收。** [分批复核](../../abra-experiments/task-29-general-rollout/cohort.py)核对评分、筛选、原件与计损范围。[合批入口](../../abra-experiments/task-29-general-rollout/collection.py)的十批合并模式从冻结的分批产物独立回读，复核旧版两处已发布副本、原版摘要、样本与训练序列唯一性以及读取示例。[验收记录](../../abra-experiments/task-29-general-rollout/checks/collection.json)与[分段回读](../../abra-experiments/task-29-general-rollout/checks/2026-12-22-v1-interim.json)对应 5,642 条、5,645 段、39,252,112 个有效监督 tokens。首轮量由[分批复算](../../abra-experiments/task-29-general-rollout/checks/flash-1214-collection.json)中的原入选集汇总。尚未用接收方身份验证访问。

**暂结保留恢复引用。** [终态对账](../../abra-experiments/task-29-general-rollout/checks/terminal-audit.json)核实 7,047 个 Run 的唯一回执、清理结果与各批零占用。[云端核对](../../abra-experiments/task-29-general-rollout/checks/cloud-10a90657701d.json)覆盖 35 个阶段，已核实全部镜像绑定、2 个保护模板及 0 个活动沙盒。05:02:31 UTC [收尾核对](../../abra-experiments/task-29-general-rollout/checks/quiescent.json)确认 389 片均已停止工作，没有在途及未确认请求。核实本任务三个空闲常驻进程的命令、起始时间、子进程及文件锁后停止，未删除云端资源。

**首轮快照只用于核对变化。** 初始未决 174 题，含 140 题启动失败。未见能将这些失败直接归因于磁盘耗尽的证据。另有 4 条整轨审阅未决，保留原得分和排除状态。后续按[替换与回填](#替换与回填)汇总各阶段的有效清单，旧单目录结算入口无法覆盖拆分批次。新增版本按最终入选集发布，未决样本和原有证据继续保留。资源删除另行核验，十批固定分母不变。

### 独立 SWE 增补批

**增补按 SWE-Gym 60 题、SWE-smith 80 题独立核对。** 2026 年 12 月 23 日 05:54 UTC [云端快照](../../abra-experiments/task-29-general-rollout/checks/cloud-fbb2526fc52f.json)和 [05:58 账号复核](../../abra-experiments/task-29-general-rollout/t29-b11-swe/checks/account-3d8a5729aea3.json)中在途为零。按 Task-28 批准题池、正式预留、材料摘要及仓库元数据筛选，排除 FeatureBench、`getmoto/moto` 和其余三处曾发生测试收集或目标不符的仓库。原始抽题记录、启动待核证据及既有补丁保持不变。

按[预留变更凭证](../../abra-experiments/task-29-general-rollout/t29-b11-mix/checks/amendment.json)合并两个阶段。保留 `t29-b11-swe-gym` 已派的 23 题与 6 个原始 Run。`t29-b11-swe-smith` 在零提交时暂停并退出，保持停派。原抽题索引封存在该阶段受限账本的 `original-draw/`，已派预留由 `t29-b11-issued` 保留。[续派阶段](../../abra-experiments/task-29-general-rollout/t29-b11-mix/checks/draw.json)承接 80 道 Smith，并新增 37 道 Gym，另 37 道未提交 Smith 已解除预留。按合并清单摘要核对 140 题，禁止用初始抽题记录单独恢复。

[增补调度](../../abra-experiments/task-29-general-rollout/swe_mix.py)沿用原冻结提交和评测协议。[总并发账本](../../abra-experiments/task-29-general-rollout/shared_capacity.py)按 256 个作答、32 个独立验证及共计 288 个沙盒分配余量，增补批优先。使用自有订阅与[分析机传输](../../abra-experiments/task-29-general-rollout/swe_sync.py)并行同步原版镜像。新增 37 道 Gym 对应 35 个镜像摘要。跨阶段引用的 Smith 标签按首次发布账本认领，绑定时复核仓库和实际摘要。

**06:42:40 UTC 完成最后一组首派。** [派发核验](../../abra-experiments/task-29-general-rollout/t29-b11-mix/checks/formal-dispatch.json)逐题确认 60 个作答 Run 的接收回执，按[预留核对](../../abra-experiments/task-29-general-rollout/t29-b11-mix/checks/reservation-audit.json)确认与原十批无重叠。[分片核验](../../abra-experiments/task-29-general-rollout/swe_audit.py)随各片结束独立推进，[合并回读](../../abra-experiments/task-29-general-rollout/swe_release.py)核对整轨筛选决策、监督量和分段覆盖。

### 原批次服务异常补跑

**仅对[六份未交付记录](../../abra-experiments/task-29-general-rollout/checks/service-retry/scope.json)各追加一次尝试。** 12 月 22 日 16:40:52.593～16:40:53.585 UTC，第二批的 COLLIE 2 题及 SAND-Math、MathConstruct、KodCode 各 1 题在不同请求时长下返回相同的服务端错误。第四批 BigCodeBench 1 题在 21:48:51.469 UTC 返回上游不完整响应。六题首个请求均收到 HTTP 200，缺失结束标记与服务端用量，平台确认失败。归档验证回答为空、无工具调用、无提交产物，终态清理已完成。

原分片已锁定首次判定。常规 `release-infra` 要求不存在作答归档，无法直接释放这类已有失败归档的记录。[补跑编排](../../abra-experiments/task-29-general-rollout/service_retry.py)在各原 Run 的 `attempts/` 下按样本摘要追加第二次尝试，复用原预留、配置、输入和判分入口。逐题绑定首轮判定及失败归档摘要，沿用冻结的运行时与独立验证，禁止改写原记录或第三次作答。[提交前复核](../../abra-experiments/task-29-general-rollout/checks/service-retry/preflight.json)确认其余在途均为增补批。核对两次身份后按首次有效结果汇总，整轨筛选、分段回读与原批次标准一致。

[六题结果](../../abra-experiments/task-29-general-rollout/checks/service-retry/resolution.json)中，集中失败的 5 题均已回填，4 条满分轨迹入选，新增 48,375 个监督 tokens。SAND-Math 正常失分。BigCodeBench 再次在首个请求遇到相同的上游响应不完整错误，未替换、无第三次尝试。[6 个作答和 2 个验证 Run](../../abra-experiments/task-29-general-rollout/checks/service-retry/terminal-runs.json)均已完成清理。

### SWE-Gym 统一复判

**所有有补丁的 Gym 样本使用同一独立验证版本。** [三组对照](../../abra-experiments/task-29-general-rollout/swe-gym-diagnosis/comparison.json)与[逐题统计](../../abra-experiments/task-29-general-rollout/swe-gym-diagnosis/cases.csv)覆盖最初 21 道异常。原版、官方修复和原模型补丁在相同镜像的三个独立容器运行。16 题缺失的 1,657 个短名和对应完整名称集合三组相同，1,351 个短名对应多个参数实例。5 题只在模型补丁组出现官方测试补丁冲突。诊断结果仅用于校验机制。

[协议锁定记录](../../abra-experiments/task-29-general-rollout/swe-gym-replay/version.json)对应 `Arist12/SWE-Gym-Verified` 的 `ecb39c8a`，从 Task-28 留存的源码包按完整哈希核对。核查 `taskaudit/harness` 下的解析器、测试重置与冲突保护、执行脚本和最终判定。独立工作树 `.local/task-29-gym` 位于本仓库，分支 `codex/task-29-swe-gym` 从 `2a9e0f97e21bad70a5c497730169ab78a6bfd943` 派生，独立提交 `32d9ddcce9581aa4aa60583a9708c94c56b04a43`。外层 Harness 和其他来源沿用冻结版本。

按发布方首个空白前的键定位完整测试名。发布方内置解析器保留同键最后一次状态，本任务对碰撞组保留全部参数成员，组内每项均为 PASSED 或 XFAIL 才通过。缺失、无法归属或同一完整名判词冲突保留未决。依据官方测试补丁与追加反例补丁的全部路径恢复基线，隔离新建文件、重命名目标与父路径冲突，按发布方规则复原测试和影响 pytest 的配置。保留原目标、回归及反例清单，测试期间配置变化单列。模型补丁仍使用原严格应用方式，空补丁与应用失败是模型零分。测试命令、环境和预算不变。

[正式复判](../../abra-experiments/task-29-general-rollout/swe-gym-replay/regrade.py)以归档补丁的字节、作答身份、原镜像、测试输入和协议摘要绑定独立 Run。按共享余量并行，只允许无模型、断网的验证请求。复核原始回执与清理结果，检查模型调用为零。原 11 道初始化失败题没有补丁，不参与复判。[结果核对](../../abra-experiments/task-29-general-rollout/swe-gym-replay/gym_resolution.py)对照原判分，复用同投影、同政策和同请求的筛选回执。独立复判的测试结果决定分数，既有轨迹执行原训练资格和整轨筛选。保留初判和复判的双向追溯。

[自动回归与对照复核](../../abra-experiments/task-29-general-rollout/swe-gym-replay/checks/regression.json)通过 8 项测试。独立复判最初 21 题得到 18 题满分、3 题零分。16 道名称异常的目标和回归测试总数、失败数与对照模型组逐题一致，原有 4 个目标失败和 1 个回归失败均保留，未匹配数归零。15 题分组摘要相同，1 题额外识别 6 个短名组，仍有 1 个回归失败。另 5 题的官方测试补丁均成功应用并完成测试。

**[全量复判](../../abra-experiments/task-29-general-rollout/swe-gym-replay/checks/resolution.json)覆盖 131 份原补丁，判分未决从 30 降到 0。** 原十批 71 题由 67 题已判、64 条入选变为 71 题已判、67 条入选。增补 60 题由 34 题已判、28 条入选变为 60 题已判、46 条入选。恢复范围包括初次调查后出现的 9 题。合计 24 道短名异常恢复 16 题满分、8 题零分，6 道测试补丁冲突全部恢复满分。原有分数和入选状态逐题一致。新增 21 条入选、1,490,811 个监督 tokens，另 1 条恢复满分的原批次轨迹命中凭据规则。

[复判账本](../../abra-experiments/task-29-general-rollout/swe-gym-replay/checks/terminal.json)中 10 个首轮验证在创建沙盒时失败。首轮调度器记录这 10 次异常并以非零状态退出。[受控恢复](../../abra-experiments/task-29-general-rollout/swe-gym-replay/recover_verifier.py)核实原 UUID 终态、已清理、无测试输出和零调用后，以相同输入摘要各恢复一次。最终 131 份测试结果、10 份失败证据和 141 个不同的独立验证身份全部核对，复判教师调用为零。

### 替换与回填

[合并结算](../../abra-experiments/task-29-general-rollout/effective.py)除统一复判外，只更新 140 处已核实零调用的启动失败位置和 6 处原题服务故障位置。增补批按去重后的冻结题序取所有已判题，先用 Gym 替换原 11 处 Gym，其余顺序配给 FeatureBench 空位。各来源内依批号轮流取原位置，每批从前向后。服务补跑沿用原样本身份，按[复核结果](../../abra-experiments/task-29-general-rollout/service_delivery.py)覆盖首次未交付的计分状态。两类均保留零分及筛选淘汰，未决不换入，不追加取题。原预留、故障及首轮快照只供追溯。

按每批 1,000 题重建十批索引，核对题库版本、样本唯一性和逐项变更。按原件和训练序列去重，逐条比对首轮入选轨迹与复判带来的变化，再对十个合并分片执行全量编码回读。新包单独使用，增补批的独立回读包不得重复叠加。

**增补批 140 题均有正式分数。** 其中 139 题正常结束，另 1 题在 48 次工具调用后第 23 次请求无结束标记。平台标记失败，沙盒成功导出[空补丁](../../abra-experiments/task-29-general-rollout/t29-b11-mix/checks/incomplete-export.json)。初判与复判均按原协议计零分，保留在换入清单中，不入选、不重采。该题的中断与 8 道通过修复确认的测试失分分别记录。

Task-30 提交 `796beb4cda2640b6f90beeeb7a6759d9caf74289` 在共享仓库登记了另一网关，导致当前分支版本与 Task-29 的源版本预检不符。原服务回执复核使用 `.local/task-29-source` 中的冻结提交 `2a9e0f97e21bad70a5c497730169ab78a6bfd943`，既有运行保留原配置。归档清单按所记录的提交和依赖哈希回查。

### 首批异常核对

**首批异常处置保留原始账本。** 其余就绪分片继续派发。三个 SWE 来源按本批题单同步镜像，原始层和私有仓标签均按摘要校验。

- OfficeRL 的 Word 枚举校验缺少 XSD。[Task-28 打包入口](../../abra-experiments/task-28-next-data-integration/office_checks.py)只收录 Python 源码，漏掉同一版本的 30 份 schema 与 2 份汉字排序表。已核对发布归档、规则源码及输入摘要，[独立验证](../../abra-experiments/task-29-general-rollout/office_replay.py)在原镜像内补齐资源，按原答绑定两次验证。3 份归档文档重新渲染与判分均满分，已核对终态、清理和零模型调用。
- ScienceWorld 有 2 题模拟器初始化失败。沿用 [Task-28 空归档处置](../../abra-experiments/task-28-next-data-integration/outage.py)，[恢复脚本](../../abra-experiments/task-29-general-rollout/recover.py)逐次核对终态、资源释放、原账本和尝试次数。各补两次后仍无法启动，六次尝试均无教师请求、有效作答或产物。已达上限，两题保留在首批分母，未决且不入选。
- CodeContests⁺ HQ 的一份 132,582,899 字节压缩测试输入上传返回 HTTP 413。按原 UUID 确认平台未接收并保存原回执与传输摘要。[分片传输](../../abra-experiments/task-29-general-rollout/contest_transport.py)在独立验证端按原哈希重组 6 片，原判分程序和完整测试集保持不变。验证 Run `f6cba657-0cb2-4e8f-a384-370d80324140` 已完成并取得分数。
- 多轮对话分片 43 题中 30 题满分、12 题失分。两份 Multi-IF 原答在本地指定已有的 NLTK 资源后独立复核，逐轮结果均与首次判分一致。SEQUOR 的 Run `3ad39020-8222-4d5c-acb9-2e82670d27f2` 在 25 轮正常回复后，第 26 轮 HTTP 200 但缺结束原因，未交付完整对话。按原件确定为 `no_delivery`，不重采，保留未决。


### 磁盘异常与跨批补跑

十批所有来源沿用原镜像和原环境。候选 FeatureBench 的 19 个镜像中 4 个压缩后超过 15 GB，SWE-Gym 的 140 个镜像中 6 个超过 8 GB。压缩体积仅用于监测排序。按作答、验证分别记录内层磁盘、失败阶段和平台错误，外层文件系统剩余空间不能代替内层读数。出现明确空间不足证据才按完整 digest 暂缓关联题。沿用[故障账本](../../abra-experiments/task-29-general-rollout/disk_queue.py)，[当前清单](../../abra-experiments/task-29-general-rollout/checks/disk-queue.json)区分启动待核和待扩容。

受影响题保留原批次、题序、身份和分母。仅对证据齐全的待补项开放跨批暂结，其他题照常判分、筛选与归档。暂结记录已派数和未派数，配额依据仍为原预留数及已确认入选量。首轮暂结不触发最终发布或资源删除。后续按[交付结果](report.md#资产目录与验收)单独交付入选数据。原十批无作答的 140 处启动异常按[替换与回填](#替换与回填)处理。已替换的旧题不再重启，其他未决项保持原状。

首批 FeatureBench 样本 `207d7c036795` 的 Run 在原镜像 `cc9cc0e9b5bd` 拉取阶段失败，242.195 秒后结束，零模型、零工具调用，已清理。运行时隐藏了 Docker 标准错误，缺少内层磁盘读数，列为启动待核。另 8 题出现相同阶段的故障，合计涉及 4 个 digest。1 题使用原版镜像进入作答。没有按压缩体积停派。按[批间暂结](../../abra-experiments/task-29-general-rollout/settlement.py)复核未决证据和其余已得分题，沿用 whole-v1.1 与请求缓存。

### 提速与容量实测

**首批预同步已启动。** [候选清单摘要](../../abra-experiments/task-29-general-rollout/t29-b01/checks/image-queue.json)覆盖首批 40 题及按当前配额预计的 360 题，按来源镜像去重后为 SWE-Gym 140、SWE-smith 3、FeatureBench 19 项。首批需 21 个不同镜像。12 月 22 日 12:11 UTC，SWE-smith 两份镜像完成绑定，16 题提前放行。[候选生成](../../abra-experiments/task-29-general-rollout/image_queue.py)只读正式预留与批准题池，不预留后九批题。当前批使用原始账本，[候选预同步](../../abra-experiments/task-29-general-rollout/sync_queue.py)的快照、固定 UUID 和私仓回读放在受限区 `.data/processed/task-29-general-rollout/image-queue/`。后续批次按实际库存核验已存在标签，预同步归属单独核销。

**镜像传输受分析机入站带宽约束。** [传输入口](../../abra-experiments/task-29-general-rollout/image_transfer.py)用发布方返回的 HTTPS 地址在分析机并行取层，长连接分段读取，逐层比对尺寸和 SHA-256 后原样推入内网仓。首个 1.42 GB 镜像下载均速 8.71 MB/s，已核对远端清理和私仓摘要。多路同时下载时分析机总入站约 12.5 MB/s，继续增加连接会拖慢归档。公开层链接实测有效期 3,000 秒，六路并行时两份镜像在约 50 分钟处遭遇分段响应不符。按有效期和实测带宽将整体并行下载限制为两份，公网待下载量超过 10 GB 的镜像独占下载带宽，同仓已核验层按摘要复用。5 份已在开发机验完的旧链路暂存共 36.43 GB，按[原 UUID 与摘要](../../abra-experiments/task-29-general-rollout/resume_images.py)逐一传至私仓，成功后释放本地暂存。后续 141 项元数据均已核对，按私有仓和清单摘要合并到 138 项，与首批合计 159 项。13:59 UTC 分开计量公网下载与内网上传，实测两者并行时分别达到 12.59 和 17.31 MB/s。下载完成即释放带宽，私有标签锁仍保留至回读完成。[分题绑定](../../abra-experiments/task-29-general-rollout/bind_ready.py)随镜像就绪推进。

**平台容量以在线实测为准。** 当前 CLI 的 profile 只显示每个实例 2 核、4 GiB，没有账号可同时启动实例数。第二批起按[任务容量配置](../../abra-experiments/task-29-general-rollout/prefix.py)直接分配可用额度，实际在途数以平台和容量账本为准。首批冻结配置保持不变。

### SWE 逐题派发与原生订阅

**首批仅接入两个尚未启动的分片。** [逐题入口](../../abra-experiments/task-29-general-rollout/image_dispatch.py)在各自原分片锁内运行，入口摘要 `a2398babc92405850824e5ffe8bd3fff649fa1d5d843eb9a5815a991c94b1ddf`。首批编排源码、正式题单、协议、定标凭证、容量和题序均未重写。准备输入时以源清单锁定预期镜像。只有实际绑定落盘、原框架核对私仓 ID、标签和完整 digest 后，才将对应题纳入候选。请求前再次比对绑定与原输入。作答、验证、归档共用原控制器、UUID 和账本。已派题由原账本去重，留在同一分片结算。

12 月 22 日 UTC，SWE-Gym 前 10 题在 14:42:14 完成放行核验，14:42:19 落盘 3 个 Run，平台于 14:42:21 至 14:42:22 接受。此前最后一份绑定在 14:20:07 就绪，上线时仍缺 4 题。FeatureBench 首题在 14:42:05 绑定，14:42:22 被平台接受，间隔 17.304 秒。两组均通过顺序、覆盖及缺镜像不放行的检查。SWE-Gym 第 11 题在 14:46:15.160 绑定，平台于 14:46:23.836 接受，间隔 8.676 秒，另外 3 题仍在等镜像。FeatureBench 第 10 题于 14:55:14.696 绑定，14:55:27.272 接受，间隔 12.576 秒。SWE-Gym 第 13 题于 15:02:55.246 绑定，15:03:07.178 接受，间隔 11.933 秒。SWE-Gym 最后一题于 15:36:55.335 绑定，15:37:07.587 接受，间隔 12.252 秒。两个分片各题从绑定核验到平台接受均不超过 8.327 秒，未重复首派。

**ACR 原生订阅优先，已在途的传输继续。** [加速订阅](../../abra-experiments/task-29-general-rollout/subscription.py)实测 18,263,921,670 字节的 FeatureBench 镜像，任务 `crast-vcgk7ha40ge15vxm` 从 14:24:30 到 14:41:40，共 1,030 秒。源清单、中转仓 `latest` 和 `featurebench:sha-cc9cc0e9b5bdf7a86b8dad6e` 的完整 SHA-256 均为 `cc9cc0e9b5bdf7a86b8dad6ec7b1c56ae8141eef3563ba3ad9589810c0700fdc`。30 层[实例内挂载](../../abra-experiments/task-29-general-rollout/registry_copy.py)用时 1.74 秒，14:41:55 完成正式标签回读。按 12.5 MB/s 估算，中转路线仅下载即需约 1,461 秒。基础版 5 条规则中存量 1 条，经摘要核对保持原样。另 4 条自有规则通过 `featurebench-subscription-1` 至 `-4` 完成剩余 4 份 FeatureBench 的订阅与回读，已循环复用于 SWE-Gym。

**当前镜像清单已提前核对。** 12 月 22 日 19:13 UTC 的[正式仓回读](../../abra-experiments/task-29-general-rollout/t29-b01/checks/canonical-162-4561b783.json)确认 162 个不同摘要，含 SWE-Gym 137、SWE-smith 3、FeatureBench 22，覆盖按当前预测的十批用量。已包含[动态增补的候选](../../abra-experiments/task-29-general-rollout/t29-b03/checks/image-queue.json)。[订阅队列](../../abra-experiments/task-29-general-rollout/native_queue.py)按当前批和后续题序补齐差额。新预留只复用库存快照中已确认的正式标签，逐题再次核验摘要。仓库存在性与沙盒实际拉取分别记录。[关联暂停](../../abra-experiments/task-29-general-rollout/disk_admission.py)从第三批差额段起在派题前按完整镜像摘要检查，现有冻结回执照原账本收集。

**按[操作手册](../../docs/aliyun-fc-e2b-sandbox.md#31-建仓与镜像命名规则)统一正式仓。** 使用 `swe-gym`、`swe-smith-python`、`featurebench` 和不可变摘要标签。首批保持冻结引用，后续批次按新仓核对。两份误存的 Python 镜像已[迁移复核](../../abra-experiments/task-29-general-rollout/t29-b01/checks/warehouse-migration.json)，原 21 个标签未变。14:40:50 核查 1,735 条历史绑定无误存标签引用，模板未变，无在途平台作业和沙盒。首批判分及资源核销后由[迁移入口](../../abra-experiments/task-29-general-rollout/smith_migration.py)重做整批归属与引用检查，再核销误存标签。受限回执保存在 `.data/processed/task-29-general-rollout/image-queue/subscriptions/`。
