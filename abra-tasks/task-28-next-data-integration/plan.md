# Task-28 下一版蒸馏数据集接入与可行性验证方案

**本轮按[需求](brief.md)接续原 22 项并追加三项替换来源。** 编排沿用 main，续作基线 `75cd0dbaf3df094c625094b65b4e380ef7c6b924`。使用下表原工作树及 592ad606 外层起点。旧 12 源和两项已有零分来源复用冻结验证，新增源每项先取一题。各源可并行，按账号实时余量调度，沿用验证账本。建池覆盖全部指定划分，环境与判分按代表样本做正反对照，资格按已归档且判分可复核判定。训练回读单独计数。正式派发保持关闭。

## 代码基线与环境

| 对象 | 已核实的基线 | 本次使用方式 |
|---|---|---|
| 编排仓库 | `/SPXvePFS/users/wndai/abra-rollout`，`main` 与 `origin/main` 的起点均为 `2c4be89be3e790b529c7d041856083fb575e583a` | 在 `main` 接入 [general-rollout](../../general-rollout/README.md)。任务选源、建池和验收证据归入同名实验目录。 |
| AbraNext | `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext`，`wndai/task-13-omni` 本地与远端同为 `257a67623ee1cbf0bb98f15806075146bbacda28` | 原工作树保留。通用模式未加载会话亲和扩展，平台拒绝在 provider 里直接配置请求头。从该基线建立独立工作树 `/SPXvePFS/users/wndai/.codex/worktrees/task-28-next-data-integration/AbraNext`，分支 `codex/task-28-next-data-integration`，已推送 [592ad606f5e99c6179feff5ccfc39051836c6135](https://github.com/spxix/AbraNext/commit/592ad606f5e99c6179feff5ccfc39051836c6135)。 |

每批固定一个外层提交，在请求顶层显式指定完整 SHA，构建对照通过后登记镜像摘要及适用批次。运行期间冻结编排源码、适配器、版本目录、实验脚本、题单和配置。现有[批次管理](../../general-rollout/core/campaign.py)会校验整个题池目录文件的摘要，新增来源按就绪批次集中登记。在途批次继续使用原提交和冻结目录，旧批按原提交和资产回读。

**新运行时。** 任务分支从 `592ad606f5e99c6179feff5ccfc39051836c6135` 推进至 `0f8138319a348ad8bd88534919088692132bd19a`，支持有序多轮和注错后提取已提交补丁。修正逐轮结束过早关闭沙盒后，[实际推送提交](../../abra-experiments/task-28-next-data-integration/gateway/history.json)为 `dfed971a449e83620d13d2982086f9894b70b789`，与本地 `41d9432f4976e9dd39f33bdd6d149004f0352dd5` 树摘要一致。[构建对照](../../abra-experiments/task-28-next-data-integration/gateway/history/build.json)通过。两次首轮中断保留原账，恢复使用原题和独立验证标识。

**环境和资源。** 沿用 [eval-pre 账号和 owner](../../docs/abra-login.md)、分析机 AgenticFS、Abra CLI 0.1.14、Node 24.22.3 和 Python 3.12。每次提交前检查账号、活跃实例、共享额度暂停、构建身份和超时，移除默认模板环境。开发机流式处理索引与轻量编排。终端与 SheetCopilot 共用一个不带任务数据的 Ubuntu 镜像。编译、文档和软件项目分别绑定适用的依赖镜像，按资源预算构建。独立判分及外部程序在隔离云客体运行。镜像源、存量、归属、构建和回读结果由[镜像账本](../../abra-experiments/task-28-next-data-integration/checks/images/)绑定。

## 取数、隔离与题池

以 [Task-27 各表](../task-27-next-data-datasets/survey.md)指定的发布版本、子集和排除条件为边界。实际取数和逐文件摘要见[来源清单](../../abra-experiments/task-28-next-data-integration/sources/)。下表短 SHA 指本次查到的上游代码或数据仓库快照。取数时把完整提交、文件摘要、划分、依赖及评分版本写入来源清单，核对数据与代码兼容性。动态发布包和下载附件按实取字节冻结。公开统计与实物不一致时按实物列差异，原调研保持不变。

1. **分离作答与判分材料。** 由脚本按发布方标识关联题目、原图、初态、工具和目标。核对缺件、重复映射、不可解析标注及初态已达标等问题。沿用[建池筛选](../task-13-omni/datasets.md#filters)，排除纯选择题、合成拒答和依赖实时交互裁判的算法题。图文题须有不可替代的图示条件和可检验的推导。模型只见本题允许的输入和工具。原解、来源回答、隐藏测试、证据标签、目标文件和其他题目的状态不得通过镜像历史、缓存、检索库或挂载暴露。逐题重置工作区，以隔离样例验证跨题不可见。
2. **复扫评测污染。** 复用 [Task-13 母表和比对程序](../../abra-experiments/task-13-omni/data/dedup.py)，保留停用项及内部补充范围。先验母表完整性，再扫规范化连续 13 词或中日韩 13 字及长文档窗口。按[十一项来源边界](../task-27-next-data-datasets/survey.md#十一项评测的来源隔离)逐源记录覆盖、命中、排除和复扫结果，覆盖完整冻结来源及衍生材料。补查 DeepSWE 91 仓及别名、派生仓和补丁，公报与长文档原件及摘录，网页问答链、业务初态与断言，赛事或论文母题、事实关系、原图与重绘、跨语种底问及约束。对照中植入改写、答案反推和材料复用样例，验证能检出。来源不完整或无法分离的组不入池。
3. **计算独立增量。** 在本仓库 `main` 的 `bfca74ed229c0e39253f7dba5e251fd3ef1473fd` 上[重建题池](../../abra-experiments/task-28-next-data-integration/rebuild.py)。沿用旧池和评测隔离检查，按完整题目与输入材料去重。多轮任务比较全部轮次，图文、表格和环境任务同时比较原图、上下文或初态。仅 AppWorld 同场景任务与 MathConstruct 同题换参分列变体。验证单独记账，正式预留按题号扣除。
4. **登记可复用题池。** 沿用[有序索引与材料存储](../../general-rollout/core/pool.py)，把清洗凭证、版本、稳定匿名题号、材料与环境摘要绑定到适配器。受限原件、转换结果和索引分别进 `.data/raw`、`.data/processed`、`.data/pools`，凭据留在 `.private`。写入前核验 Git 忽略和目录 0700、文件 0600。数据仅由程序处理，公开记录限脱敏标识、计数和摘要。入池复扫零命中，两次独立生成的题序和摘要一致，换版、缺件或错配必须在提交前拦截。

## 各来源的适配与判分

按 [Task-27 接入对照](../task-27-next-data-datasets/survey.md#跨分类接入与验收)复用作答和验证能力。优先采用通行的公开提示与评分实现，无通用实现时使用发布方代码。下列取用范围仍须经过上述清洗。表中列出相对现有协议需验证的关键差异。

| 分类与来源 | 取用范围 | 作答、交付与判分依据 |
|---|---|---|
| SWE · SWE-Gym-Verified | 严格、Clean 且基模 8 次有成有败的交集，重建代码 `ecb39c8a` | 合并原任务和修订，按 Clean+FP 映射追加反例测试。干净环境重放提交，检查目标修复与回归，专测只改测试的伪修复。 |
| SWE · FeatureBench | v1.1 full，剔除 fastapi 全仓，代码 `08b25d95` | 从移除功能后的基线作答。复验移除与回填对照，要求新增功能和原有功能两组测试均过。 |
| SWE · SWE-smith | 论文版 `699b5340` 的 Procedural、LM Rewrite，代码 `9b74ac08` | 从注错后的干净提交起算，恢复原测试并按官方结果判定。空提交不得包含初始化差异。 |
| 终端 · Terminal-Lego-15k | 原版 `9c197f1c`、转换包 `d0821c2e` 的全部 15,048 项，交叉核对 PrimeIntellect 排除表 | 初态与测试分离，按各题路径准备工程，答后运行发布测试。优先验证涉及构建和修改工程状态的任务。 |
| 终端 · Nemotron-Terminal-Synthetic-Tasks | `7e53648e` 下 skill_based 全部 9 包 | 统计每包任务目录，按依赖和操作匹配通用环境，保留现场直跑原测试。区分断言失败与依赖缺失、收集失败和无测试。 |
| 终端 · OpenThoughts-Agent-v1-RL | `39ab7143` 的 train 环境、指令和测试 | 实取包用 Bash 比较输出文件字节，未附 pytest。核实命令输出和文件状态的判分覆盖。 |
| 科学 · PhysReason | full 中等和困难，评分代码 `54d28936` | 无工具输入原文及必要原图，按分问权重判末答，记录可见推导首错。用等价推导和已知错式复核换型裁判。 |
| 科学 · ClassicalMechanicsV1 | 2–3 公式层 | 复用有状态 Python，按发布方执行结果核对数值和单位。 |
| 科学 · ScienceWorld | 1.2.3 train，物态、测温、电路 11 类 | 接 JVM 文本模拟器。按初态复位，重放同版标准路径，核对动作、观测、满分与目标终态。 |
| 检索 · FinQA | `0f16e286` 的 train，可定位报告与页码 | 只读财报页检索，按发布方执行结果核对数值或是非答案。 |
| 检索 · ORBIT-20K | 外部模型核验通过且附页覆盖核查点者 | 将在线搜索改为冻结网页库，核对短答和逐事实来源。末答正确且核查点均有引用支持才记满分，单列离线覆盖限制。 |
| 检索 · HotpotQA | v1 distractor train，评分代码 `36358534` | 将原上下文改为含干扰项的题内检索，收答案与支持句，保留官方分项和联合分，以联合满分验收。 |
| 检索 · TAT-QA | `870accc4` 的 dataset_raw train | 保留表头、段序和量纲，按官方尺度及多片段精确匹配判满分，另报 F1。启发式映射不作金标。 |
| 数学 · SAND-Math | train_500 中唯一且可解析的末答 | 复用 DeepMath 单轮及 Math-Verify 0.9.0 判等，复核等价表达与不可解析参考的分流。 |
| 数学 · MathConstruct | `17a60e01` 中可追溯到 1998–2024 赛事的母题 | 使用逐题对象解析和性质检查器，验证不同可行构造与仅违反一条性质的反例，格式错误分记。 |
| 数学 · Geometry3K | InterGPS `99e6b529` 原库 train，图中有必要条件 | 原图输入，去掉选项。保留已冻结的推导题，新增题按发布方标注核对数值或文本答案。 |
| 指令 · SEQUOR | `6574f28a` 的 Everything，完整 50 轮 | 按轮跟踪新增、替换及撤销的规则，用逐约束裁判核实，报告逐轮与整段全满足率。 |
| 指令 · COLLIE-v1 | `efce1c88` 的句、段、篇 10 种结构 | 接原分词、计数及位置检查器，逐约束全过。原文作正例，单处错位和连带违约作反例。 |
| 指令 · Multi-IF | `0ab97ce0` 中文三轮，检查器 `1cdb53ed` | 按实际发布记录核对划分和首问，逐轮按中文适用规则严格检查，验证分句及先前约束的保持。 |
| 编程 · CodeContests⁺ HQ | 5×，正误提交各至少 10 份，正确解通过率、错解拒绝率均 ≥0.9 | 运行专用输出检查器和全测，回放已知正误程序，核对边界点和测试覆盖。 |
| 编程 · BigCodeBench | v0.1.0_hf 的 Complete 离线子集，代码 `09dd993f` | 预装多库依赖，在隔离目录执行官方函数测试，核对返回类型、顺序和副作用。 |
| 编程 · KodCode-V1 | v1.0 的 Algorithm、Data_Structure 函数题 | 用独立 pytest 核对接口和结果，验证空集、重复键和状态更新等错解能否检出。 |
| 办公 · AppWorld train | 原引擎 `42b5bcf3`，核对 30 场景、90 任务版本 | 独立应用、模拟时钟、Python API 会话和数据库初态，按官方全断言查目标变更及无关对象保持。 |
| 办公 · SheetCopilot | `09d38708`，221 题、28 本初稿、390 份 v2 参考 | 隔离交付 XLSX。启用官方 Linux 判分的单元格、图表与透视表检查，按官方多参考规则计分。 |
| 办公 · OfficeRL-500 | synth-doc 训练稿中 Word、PowerPoint 各 175 个候选，代码 `45c6a032` | 用 LibreOffice 打开、渲染并重存，以原生文档结构规则和整包完整性校验目标与旁项，排除真实稿和验证集。 |

## 框架改动与跨模块约束

**保留训练主流程。** 复用[适配器发现](../../general-rollout/benchmarks/__init__.py)、[准备与冻结](../../general-rollout/core/prepare.py)、[判分](../../general-rollout/core/grade.py)和[归档复判](../../general-rollout/core/replay.py)。共用执行环境的来源仍须独立绑定版本、题池、材料、判分协议和首题证据。现有[逐题镜像登记](../../general-rollout/core/assets.py)只覆盖 SWE-rebench 和 TMax，按需扩展到新来源，固定镜像直接按摘要引用。保留原 16 分项和公开评测行为，不覆盖旧清单。

**真实多轮。** 外层按冻结顺序逐轮注入用户消息，每轮只在上一轮助手结束后开放。禁提前提示后文或以工具返回代替用户轮。请求、归档、判分及训练读取逐轮核对用户消息摘要、响应和监督边界。Multi-IF 和 SEQUOR 分别验证三轮和五十轮。

**补丁和终端。** [SWE 适配](../../general-rollout/benchmarks/_repair/)在实例镜像上建立单一干净起点，注错和功能移除在模型作答前完成，交付仅计已提交的修改。在独立环境复建故障、应用模型补丁、恢复测试并用锁定版判分函数核对。SWE-Gym 从发布方指定的回归清单删除已撤销条目，允许清单为空。SWE-smith 和 FeatureBench 的原始改动用于构造起点。没有题干或无法构造起点的实例无法派发。镜像按题单同步和验摘要，避免逐题预拉取。

**FeatureBench 的镜像适配。** Sphinx 代表镜像的两个独立环境均未完成拉取，客体创建中止。用分析机上[按摘要校验的层](../../abra-experiments/task-28-next-data-integration/compact.py)重组同一原始版本。移除安装缓存、两层重复的 GPU 依赖及根目录中的第二份仓库，保留工作树、Python 环境和测试配置。编排仅对原镜像与实例都匹配的任务使用精简镜像。其他项目按选题同步，遇到同样问题需单独适配。

[一级任务检查](../../abra-experiments/task-28-next-data-integration/checks/feature.mask.json)覆盖 147 个实例，59 个移除补丁触及隐藏的目标测试。先隐藏目标文件，移除补丁只应用于可见文件。按镜像实际签出的受跟踪文件建立基线，消除两处编码转换产生的工作树差异。使用[与作答相同的初始化脚本](../../abra-experiments/task-28-next-data-integration/checks/feature.baseline.json)核查仅有一个提交且看不到备份仓库。判分时按发布方一级流程反向应用测试补丁，目标测试成组执行，回归测试分别执行。对照中移除功能会触发导入失败，保留测试退出码和收集错误计数。

Terminal-Lego 与 Nemotron 复用[同一离线 Shell](../../general-rollout/benchmarks/_terminal/)。非特权用户在保留文件状态的客体中工作，结束后才注入原测试。网络装包替换为镜像内预装依赖，沿用发布方 pytest 测试和退出状态。收集失败、缺少报告和无法确认测试运行单列为判分异常。测试数、轨迹和标准解都不作为题量门槛。

**文件和编译。** OfficeRL 用离线文档工具编辑 Word、PowerPoint，再在独立镜像内核查原生文件与渲染结果。SheetCopilot 交付 XLSX，用另一干净客体执行判分。CodeContests⁺ HQ 读取全部 39 个分片的筛选列，以发布版哈希按需读取所选题的完整测试，校验整片和材料。通用编译镜像运行 GNU++17 与题目自带的 testlib 检查器。测试或工作簿超出附件预算时停止该题准备，不裁剪。

[SheetCopilot 官方 Linux 入口](https://github.com/BraveGroup/SheetCopilot/blob/09d38708a17e6a8a2aac25084849b929de3f04f2/agent/evaluation_ubuntu.py)通过 openpyxl 和 LibreOffice UNO 核验工作簿。原件偶尔通过、公式缓存和重算差异属于官方判分的已知限制。保留原判，不加公式、旁项、原件拒绝或重存门槛。

## 采样、计分与故障处理

**验证模型与用途。** 作答、模型判分和整轨筛选均通过 `ds_flash_1214_gateway` 调用 `deepseek-v4.1-flash-1214`，共用额度暂停标识。按[网关说明](../../docs/llm-gateway-readme.md)、[既有 1214 实验](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd.json)和[服务配置](../../general-rollout/configs/models.json)锁定参数。作答与判分同模，仍独立会话、独立材料和独立回放。定标继续使用已知正误对照，不能用模型自评代替。

| 用途 | 思考强度 | 温度 | 单次输出上限 | 协议 |
|---|---|---:|---:|---|
| 验证作答 | max | 1 | 262,144 | 沿用既有 1214 的 max，采用网关推荐的 top_p 1 和输出预算，思考与正文合计。无工具、有工具上下文沿用 400,000、320,000，输入加输出不超过网关 1M 上限。 |
| [模型判分](../../general-rollout/benchmarks/_llm_judge.py) | minimal | 0 | 32,768 | 沿用分项提示、解析器和原计分规则。 |
| [整轨筛选](../../general-rollout/training/post_rollout.py) | none | 0 | 192 | 保留 whole-v1.1 的触发条件、三种视角、阈值及回放校验。 |

**三路实调验收。** 统一开启流式响应。每次请求携带 `X-Digest-Session-ID`。作答按 Pi 会话绑定，续轮复用，切换会话换号。判分和各筛选视角独立发起，不能沿用作答 ID。用[框架合成对照](../../abra-experiments/task-28-next-data-integration/gateway.py)验证有工具和无工具作答，核对逐轮流式事件、历史助手思考原样回传、工具结果配对、会话摘要、终止和回源复判。判分以正误样例验证，整轨筛选以保留和剔除样例触发真实调用，均核对解析及离线回放。构建与合成对照不计入题源分母。

**时限与容量。** 作答整题上限 10,800 秒，多轮共用整题预算。保留来源步限和独立测试时限，核验平台超时覆盖作答、现场验证和归档。按实际在途会话核算共享额度，独立来源同时派发，同一段对话按顺序追加用户消息。模型、采样、工具、断网和预算差异随结果披露，小批不作公开榜比较。

**原始指标和训练得分。** 按发布方保留分问、分轮、联合分和测试明细。部分得分保留原值，训练判定只认协议满分。新增的图形推导、提交、支持句或文件完整性要求在试跑前明确告知模型并固定评分口径，隐藏具体判据。过程观察与正式得分分列，不把是否遇错、换法或调用可选工具另设为筛选条件。

**首次作答与恢复。** 用文件锁、提交前脱敏回执和固定 UUID 防重，提交不明先查原 Run。有效错答、拒答、提取失败、长度截断、空补丁或补丁应用失败按首次结果计零。未知终止、测试未执行、裁判无法解析及证据矛盾进入审计，保留原分母。只有判分环境故障时，校验并重放原产物。确证基础设施故障且无可用原件时按框架每阶段最多补两次，保留各次身份。明确额度耗尽则持久暂停同额度新增请求，继续安全收集和独立额度任务。恢复前实测服务，沿用原账本。

## 验收与核销

1. 用离线边界样例和代表性正反对照验证公式、状态、测试与多轮约束。缺少逐题标准解不影响入池。共用镜像的来源保留各自的对照与实跑。
2. 每个来源取 1～3 题，每题一个独立分片。就绪项按账号实时容量并发，不设跨来源串行门槛。每个 Run 提交前加锁并落盘 UUID，状态不明按该 UUID 查证。保留首次有效作答。若只有验证失败，重放同一份已核验产物。
3. 完成作答、归档、判分和复核即可取得接入资格。逐轮核查助手与工具配对、思考回传和历史。按[训练规则](../task-13-omni/brief.md#rollout-前后固定筛选规则)和 [whole-v1.1](../../general-rollout/training/post_rollout.py)另计入选量。检查 K3 监督边界和训练索引，模型失分与整轨筛除不减题额。
4. 冻结全量材料和有序索引，复扫母题与历史正式派发。将每份验证账本与当前索引按题号和材料摘要核对，按题号逐项核对完整可用索引。正式初始化与重复预留拦截只在临时账本演练，不写正式预留，不派发。
5. 原始会话和产物保留在所属环境，仅在[实验目录](../../abra-experiments/task-28-next-data-integration/)保存脱敏回执与证据。校验终态、有效作答、判分回放、分片退役、分配归零和实例归属，保留后续采集所需的镜像和既有资源。

## 实施记录

首轮 14 项复用既有 37 题的回执。旧 12 项的两个索引保留在[分账基线](../../abra-experiments/task-28-next-data-integration/checks/full/prior-release/)。新版本恢复 ORBIT、ScienceWorld，取消 FinQA 与 TAT-QA 的专项隔离和财报归组。两项仍使用通用防污染和题面去重。通用框架与原题库同仓，历史批次按每次运行保存的提交和目录读取。

本轮 main 的核心变更依次为 `1c14fd0` 的接入资格与财报处理、`a00cf30` 的多轮协议和 TAT-QA、`9b2f42a` 的文档与竞赛判分、`96434fc` 的上下文预算回放、`75a4241` 的提交补丁与故障基线、`e702bc0` 的 SheetCopilot、`d8852d8` 的终端、`b7446bb` 的离线准备及空回归列表支持、`de01ce3` 的判分回归测试。FeatureBench 和完整 25 源目录的冻结提交为 `0a7a703a5297167a44a1ab3d98dffb87e5ba8360`。逐批编排提交由运行目录下的 `runtime.json` 及核销清单绑定。外层的实际推送提交见上表及[版本对照](../../abra-experiments/task-28-next-data-integration/gateway/history.json)。

OfficeRL 的长工具链实际触发了 Pi 的上下文剩余量限制。对归档请求用固定运行时、上一轮实际用量与工具响应长度逐条重算上限，核对全部 47 次请求。只重放原交付的判分。两项多轮初次启动都在首个用户轮后提前关闭，按[多轮中断回执](../../abra-experiments/task-28-next-data-integration/checks/multi_if.startup.json)及 [SEQUOR 回执](../../abra-experiments/task-28-next-data-integration/checks/sequor.startup.json)确认没有完整交付，再用相同题单恢复。

最终[逐源复核](../../abra-experiments/task-28-next-data-integration/checks/full/coverage.json)通过 25 项，48 道验证题全部完成复判。[全量索引](../../abra-experiments/task-28-next-data-integration/checks/full/selection.json)共 383,062 题，在隔离账本中按 50 个分片初始化，完整覆盖全部题号并阻断重复正式预留。批次身份、并发观测与资源终态见[回查记录](../../abra-experiments/task-28-next-data-integration/checks/operations-470eb6cf4aa5.json)，各来源净增、失败分类与限制见[报告](report.md)。

**验证记录清理。** `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 从 `8f00c2ec2d1faf33f36fe85d8f6d0649da8fff8b` 更新至 `aa14b8a0320ccbbb106886e07afe3c0ea427c9c6`。复用[验证回执](../../abra-experiments/task-28-next-data-integration/verification/)和原始归档，31 个编程题分片回放结果与原汇总一致。历史定标明细按[实验说明](../../abra-experiments/task-28-next-data-integration/README.md#全量建池与证据)留在原机。禁止读取这些明细时，全量对账和选题复验仍得到相同题单摘要，正式预留为 0。
