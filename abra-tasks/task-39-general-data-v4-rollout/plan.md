# Task-39　V4 新题源调研与采集计划

**15 个候选数据集，使用 AbraLite 和 Gemini 4 Carbon 正式单采，合计最多 5,000 题。** 按[任务范围](brief.md)，深度检索和文档计算预留 1,600 题，高难数学和科学预留 1,800 题，余下 1,600 题分给独立工具调用、首轮长文档和多图推理。训练筛选和交付统一按 DeepSeek V4.1 Flash 1214 计量。上下文压缩沿用默认机制，仅在采后统计。

## 题量分配

对照 [V3.1 验收版](../../data-recipes/general_2026_12_29_v3_1_1/README.md)的 11,581 道独立题和 72,598,036 个有效监督 tokens。下表按每题的主要用途互斥分配，顺序也是正式派发优先级。各项均为采集预算，最终留存取决于独立判分和整轨验收。

| 方向 | 拟采独立题 | 题源分配 | 分配依据 |
|---|---:|---|---|
| 深度检索 | 1,000 | EntiWeave 600、MuSiQue-Ans 400 | [BrowseComp 两版均回落](../task-37-general-data-v3-review/report.md#L71)，现有至少 15 个助手轮的检索轨迹共 142 条。优先补真实网页证据链，用有标注的多跳题补充可核验性 |
| 跨页或跨文档计算 | 600 | MultiHiertt 350、Nemotron-RL-Agentic-Finance 250 | 现有 DR Finance 仅 34 条，其中长检索 6 条。两源暂按预算分配，均须跨页或跨文档结合正文和表格完成计算 |
| 同轮独立工具调用 | 500 | Nemotron-Agentic 400、ToolACE 100 | [V3.1 八个单工具源](../task-38-general-data-v3-1-resampling/report.md#L139)的 10,160 个工具轮均为单调用。优先选可核验多项独立操作的任务 |
| 数学长推理 | 1,000 | OpenMathReasoning 650、OpenR1-Math 350 | 2,751 题中只有 13 条思考超过 40,000 tokens，优先选有外部难度信号且末答可判等的题 |
| 科学长推理 | 800 | Nemotron-SFT-Science 的 vendor 500、rqa 150，Nemotron-RL-knowledge-openqa 150 | 3,451 题中只有 28 条思考在 30,000–80,000 tokens。主采研究生难度开放题，另保留不同来源对照 |
| 首轮长文档 | 500 | LongMIT 300、LongCite 200 | 对齐 AA-LCR 的实际首轮输入分布。若均值相同，仅这 500 题的首轮输入就约 4,771 万 tokens |
| 宽域视觉与多图推理 | 600 | Molmo2-SynMultiImageQA 360、SPIQA 160、Molmo2-MultiImageQA 80 | 现有多图输入仅 6 条。优先补图表对比、电路和科研图，单列人文题覆盖 |
| **合计** | **5,000** | **DinD 2,100，Local 2,900** | 每题一次正式作答，所有来源共享上限 |

**总量控制。** 建池后按上表分层、不放回抽取，层内以固定种子 39 和母题指纹稳定排序。冻结前某源不足时，只用同方向、满足相同能力要求的其他候选补缺。没有合格替补就缩量，报告缺口。候选池、历史查重结果和实际采集清单分开记账。冻结后跨批累计独立题数不得超过 5,000，已提交、失分、筛除和未决均占名额，禁止按结果换题。基础设施补跑沿用原题和原账本。

## 题源与判分依据

实施状态与证据见[执行进展](#执行进展)。

以下链接固定到调研快照。数据卡行数可能包含同题多解、同图多问或混合题型。数据集许可与底层网页、图片、论文及转载题目的实际使用范围分别核实。

### 深度检索与文档计算

| 来源与范围 | 取舍和满分依据 |
|---|---|
| [EntiWeave](https://huggingface.co/datasets/jxg25/EntiWeave/blob/20f4c223b8ddec46afc92a764275acc77c528fdb/README.md)，CC BY 4.0，train 4,486 行 | 只取 train 中发布方标为已解出的 version 4，排除未验证版本、带轨迹的 train_sft 和 eval。按实体关系和原始链接核实跨来源证据，冻结可用网页。仅保留关键关系有独立页面支持、答案可复核的题。核对末答、实际读到的页面和关键事实，缺一不计满分 |
| [MuSiQue-Ans v1.0](https://github.com/StonyBrookNLP/musique/tree/922ac98f19a201998dbdae6d7f2887a5258dbdeb)，CC BY 4.0，train 19,938 题 | 取三、四跳可答题。按[训练集分解长度统计](https://datasets-server.huggingface.co/statistics?dataset=bdsaglam%2Fmusique&config=answerable&split=train)约有 5,562 条，实际取发布方原包。保留干扰段，隐藏分解步骤和支持标记。复用官方答案别名与支持段评分，两项均满分才入选 |
| [MultiHiertt](https://huggingface.co/datasets/yilunzhao/MultiHiertt/tree/f18473da528dede3d9ce2274366d9ee8102ea0fd)，数据卡 MIT，train 7,830 题 | 取有运算程序的算术题。[发布格式](https://github.com/psunlpgroup/MultiHiertt/tree/2d991a1bafcc721da11d06ca6e4da2d85e3c21c3#dataset)提供文本和表格证据索引，未提供页码。须将必要段落和单元格定位到原报告的不同页，无法还原时排除。用官方评分器核对答案，独立复算数值和尺度 |
| [Nemotron-RL-Agentic-Finance-v1](https://huggingface.co/datasets/nvidia/Nemotron-RL-Agentic-Finance-v1/blob/1f0014d9db3a9102d5e0821edac1a2416dd0b975/README.md)，OpenMDW 1.1，train 10,084 题 | 发布包不附申报原文。按题目时点还原 SEC 申报文件并锁定版本，核实必须查阅不同原件或同一原件的不同页。按期间、币种、单位和运算链独立复算，合成参考与原文不符的题排除 |

**文档计算入池条件。** 参照 [OfficeQA Pro](https://arxiv.org/html/2603.08655v1#S2)，V4 的 600 题预算只用于同时满足以下条件的题。

1. 至少两份独立原件或同一原件的至少两页各自提供不可省略的证据。仅有多张表、多个年度或多个检索分块不足以证明跨页或跨文档。
2. 计算必须同时用到正文或脚注提供的口径和表格数据。建池时记录原件标识、原页码或跨文档段落位置、表格单元格及其在计算中的作用。

普通跨表题只单列库存。两源可在冻结前互补，供给仍不足就缩量并报告缺口。判分时核对实际检索到的必要证据与计算结果，允许等价证据。按跨文档、同一文档跨页两类互斥统计合格题数和联合通过数。

四源均采用断网只读检索。复用[分页检索适配器](../../general-rollout/benchmarks/_pages/)，保留来源标识、正文、表头及原始位置。现有检索会列出全部标题并整页返回，网页和长报告需按实际文档边界分块、分页，保留同源干扰材料，避免直接暴露答案所在页。相对原协议，网页和 SEC 检索改用冻结语料，MuSiQue 与 MultiHiertt 改为主动检索。分列末答、证据和联合通过率，不与公开榜分数混用。

网页快照是深度检索的主要供给限制。[Task-28 的 ORBIT](../task-28-next-data-integration/report.md#L110) 曾有 13,071 条缺少引用页。EntiWeave 的版本表也与 train 总量不一致，按[完整分区统计](https://datasets-server.huggingface.co/statistics?dataset=jxg25%2FEntiWeave&config=default&split=train)推算 version 4 约 1,916 行，建池时按实物逐条核对。缺网页时可用 MuSiQue 补多跳覆盖，仍需单列真实网页缺口。

### 同轮独立工具调用

采用 [Nemotron-Agentic-v1](https://huggingface.co/datasets/nvidia/Nemotron-Agentic-v1/blob/ea36074628ef1a48692015d15980d3b9525d0b46/README.md) 的 tool_calling 分区（316,094 条，CC BY 4.0）和 [ToolACE](https://huggingface.co/datasets/Team-ACE/ToolACE/tree/6bda777c88d21e5a204703c1ee45597a8fa4f734) 的 train（11,300 条，Apache 2.0）。两者提供合成对话，需从中选出能独立执行和核验的请求。ToolACE 的[对话长度统计](https://datasets-server.huggingface.co/statistics?dataset=Team-ACE%2FToolACE&config=default&split=train)显示只有 800 条达到四条消息，故仅分配 100 题。

只取用户已给齐条件、有至少两项互不依赖的只读查询、工具定义和返回可还原的任务。用 Lite 自定义工具接入冻结事实表，由实际参数决定结果。无法重建查询语义、依赖后续用户信息或只有调用文本的题排除。来源对话、标准调用和预期末答留在判分端。独立核对必要查询的工具、参数、结果与最终交付，接受等价参数和合法顺序。串行正确解照常计分。同一助手轮发出多次有效独立调用才计目标示范，重复请求、单次脚本内部批处理和依赖前序返回的操作均不计。

### 数学与科学长推理

| 来源与范围 | 入池与判分 |
|---|---|
| [OpenMathReasoning](https://huggingface.co/datasets/nvidia/OpenMathReasoning/blob/d3d08664755704f422af97d43a7ff0ded4bd95df/README.md)，CC BY 4.0，cot 约 320 万条解答 | 只取能从原帖提取答案且有 72B 工具推理通过率的题。按原题合并多解，优先低通过率、答案可交叉验证的题。排除仅由生成解多数投票得到参考的记录。原通过率只作难度信号 |
| [OpenR1-Math-220k](https://huggingface.co/datasets/open-r1/OpenR1-Math-220k/blob/e4e141ec9dea9f8326f4d347be56105859b2bd68/README.md)，Apache 2.0，default/train 93,733 行 | 回指 NuminaMath 1.5，选有原始答案、至少一份可机器核验解且解法成功率较低的题。排除仅靠模型裁判放行的题。与前源及旧 DeepMath 合并检查竞赛母题和论坛转载 |
| [Nemotron-SFT-Science-v2](https://huggingface.co/datasets/nvidia/Nemotron-SFT-Science-v2/blob/4fc66ae8ebca85ae373c2cea343afa7108085e18/README.md)，CC BY-SA 4.0，vendor 与 rqa 的 train | vendor 取研究生难度的物理、化学开放题，rqa 取可复算的化学定量题。排除纯选择、旧版同源 SO 和仅有生成解且无法独立核对的题。逐题保留学科、子领域和原始来源，剥离来源模型回答 |
| [Nemotron-RL-knowledge-openqa](https://huggingface.co/datasets/nvidia/Nemotron-RL-knowledge-openqa/tree/130f72ff24afadfbd8552bd7f171d9d2582b72f2)，CC BY 4.0，train 122,389 行 | 只选可归类、确需多步求解的物理、工程等开放题。按来源难度记录分层，排除事实背诵。用原有答案格式提取，另核公式、量纲与数值 |

四源均采用首轮闭卷。数学沿用[末答判等](../../general-rollout/benchmarks/_validators.py)和 [Math-Verify 0.9.0](../../general-rollout/benchmarks/validators.txt)，排除证明题、参考不可解析和等价性无法核验的题。科学先用公式代入、数值复算或独立资料核实参考，按题目精度、有效数字和单位判等，未规定容差时不借用 OfficeQA 的 1%。按学科分报，不用末答正确推断整段推导正确。合格长解另检查关键推导、重复推演和正常收束，证据不足单列。

### 首轮长文档

采用 [LongMIT-128K](https://huggingface.co/datasets/donmaclean/LongMIT-128K/tree/67f5102ad51ae943a032b65ad2eda156ea3016e2) 和 [LongCite-45k](https://huggingface.co/datasets/zai-org/LongCite-45k/blob/b776b01faf6e132a3d9cc373de1b46cd6630d772/README.md) 的中英文 train，两者均标注 Apache 2.0。LongMIT 优先取多跳题，首轮提供原始完整文档组，线索文档标记只供判分。LongCite 提供带句级引用的参考回答，保留原文编号和引用要求。核查答案与关键论断所依赖的原文，接受支持同一结论的等价证据。缺文档、引用错位、参考无依据或需要外部检索的题排除。

按 [Task-37 的 100 题首轮输入统计](../../abra-experiments/task-37-general-data-v3-review/eval_analysis.json)对齐长度。用 DeepSeek 1214 分词器对完整首请求计量，按评测输入经验分布分层抽取，报告均值、P50、P95 与基准的差值。参照值分别为 95,428、95,355、114,882 tokens。另列教师实际首请求用量，不拼接无关文本、截去证据或用工具反馈补长度。LongCite 数据卡列 44,600 条，[平台索引](https://datasets-server.huggingface.co/size?dataset=zai-org%2FLongCite-45k)的 39,695 行只覆盖部分数据。[LongMIT](https://datasets-server.huggingface.co/size?dataset=donmaclean%2FLongMIT-128K) 和 [Science-v2](https://datasets-server.huggingface.co/size?dataset=nvidia%2FNemotron-SFT-Science-v2) 也有部分索引，须从原分片复算。

### 宽域视觉与多图推理

| 来源与范围 | 题量和验证重点 |
|---|---|
| [Molmo2-SynMultiImageQA](https://huggingface.co/datasets/allenai/Molmo2-SynMultiImageQA/blob/5a00b7a26f0ad416ae7dd030094270e0a3adfb0f/README.md)，ODC-BY | 取 train 的 chart 180、circuit 120、diagram 60，数据卡分别列 48,988、3,416、22,753 组。优先选须比对不同图中数值、结构或连接关系的题，按图中事实复算。只用发布图片，不执行随附生成代码 |
| [SPIQA](https://huggingface.co/datasets/google/spiqa/blob/1774b71511f029b82089a069d75328f25fbf0705/README.md)，CC BY 4.0 | 从原始 train 的 25,459 篇论文、262,524 个问答中选 160 题，侧重工程示意图、科研结果与图表解释。按论文分组，核对图号、必要图注和原文，不提供解答理由。仅依赖单张图的计宽域覆盖 |
| [Molmo2-MultiImageQA](https://huggingface.co/datasets/allenai/Molmo2-MultiImageQA/blob/f47ca3644d394b548be07a68d5a6fc0275924f08/README.md)，ODC-BY | 在 train 的 44,433 个图组中为人文、艺术及文化场景比较预留 80 题。只取授权清楚、原图哈希一致且存在客观对照依据的题。发布方未单列人文库存，缺额单报 |

两套 Molmo2 均需核对发布方注明的研究教育用途、图片使用条件及合成数据附加条款。未确认适用于本次训练的数据不纳入。每个图组只采一个独立问题，保留原图顺序与对应关系。复用 [PhysReason 多图附件与判分](../../general-rollout/benchmarks/phys/)及 [Lite 附件约束](https://github.com/spxix/AbraLite/blob/eb3fd812e5328b5016725fd8948f62ab79bb9513/packages/pi/abra-core/general/sandbox.ts)，逐图核对内容摘要、格式、顺序与实际发送结果。文件数超限时不删图。客观答案按数值或规范化文本判定，解释题由独立裁判结合原图和参考逐项核对。须能指出至少两张不同原图各自提供的必要信息，才计入多图推理。

## 建池与隔离

1. **冻结来源。** 实施时在同名实验目录登记来源版本、许可、实际分片及哈希、清洗前后计数、适配器和判分版本。先核实 Git 忽略与目录 0700、文件 0600。原件、必要转换和题池索引分别进入 `.data/raw/`、`.data/processed/`、`.data/pools/`。只由脚本处理受限材料，公开记录只含摘要及计数。按需在分析机流式处理，优先读元数据和必要列。仅 SPIQA 训练与验证图片合包已约 32 GB，Molmo2 只取指定配置，开发机不整库解包。
2. **检查污染。** 复用[历史母表与扫描器](../../abra-experiments/task-13-omni/data/dedup.py)和[十一项评测来源边界](../task-27-next-data-datasets/survey.md#十一项评测的来源隔离)，覆盖完整母集、旧版、停用项和衍生题。先查来源标识、规范化输入、连续 13 词或中日韩 13 字及文档窗口，再按来源归并题族。对照历版训练题、已预留清单及本轮跨源候选，排除换数、翻译、改写、复用底题和重复图组。不得仅以 V3.1 当前入选集合代替历史全集。
3. **隔离作答材料。** 同时扫描题面、检索库、附件、工具数据和参考来源。隔离 BrowseComp 全问题族与证据库、OfficeQA 财政公报及摘录、AA-LCR 文档和版本、AutomationBench 业务场景及断言、竞赛与论文母题、HLE 和 MMMU 原图及重绘。未决冲突按题族隔离。每题环境独立重置，隐藏原解、来源模型回答、证据标签、目标调用与评分器，禁止经文件名、元数据、缓存和工具返回泄露。

## AbraLite 执行边界

| 对象 | 实施选择 |
|---|---|
| 外层 | 复用 [Task-36 构建回执](../../abra-experiments/task-36-abralite-general/eb3fd812e5/build.json)。`/SPXvePFS/users/wndai/AbraLite` 的 `wndai/general` 派生自 `795abf30e0ae4e435435dcb0decbdecb6c707c16`，已推送并验收 `eb3fd812e5328b5016725fd8948f62ab79bb9513`。跨批配置显式选 abralite，eval-pre 提交顶层固定同名 repo 和该提交。回读镜像摘要 `sha256:eb8edfe95d4974a3f4bb467458b44d82ea69ef9f546e648620b22ab582a1fd10` |
| 编排 | `/SPXvePFS/users/wndai/abra-rollout` 的 main，起草基线 `989aba2b03c99461c6e28d3ec7e075c4a23ec57f`。复用 [general-rollout](../../general-rollout/README.md#abralite-运行配置) 的来源登记、执行、判分与训练交付。实施后补记实际推送 SHA、冻结清单和批次身份。本次不改 Lite 源码 |
| 教师 | 沿用 [V3.1 的 Carbon](../task-38-general-data-v3-1-resampling/report.md#L55) 单教师，`google/gemini-4-carbon`，high，服务默认采样。[Task-36](../task-36-abralite-general/report.md) 已验收 Lite 执行与回读，本轮新题源与教师组合在正式采集中观察 |
| 单轮闭卷 | 数学、科学、首轮长文档和视觉共 2,900 题，使用 Local，禁用工具、记忆、子代理和提醒。按 [general_eval_v2 单轮预算](../../eval-recipes/general_eval_v2/README.md)显式设置 400,000 tokens 上下文窗口，输出上限 **256K（262,144 tokens）** |
| 多轮工具 | 检索、文档计算和独立工具调用共 2,100 题，使用 DinD，仅开放任务工具。沿用 Lite 默认窗口 360,000、单次输出上限 65,536 和默认压缩策略 |
| 判分与资源 | 复用 [Task-29 裁判与资源配置](../task-29-general-rollout/plan.md#L43)。确定性评分优先，需语义判断时由独立的 DeepSeek 1214 裁判判定，minimal、温度 0、上限 32,768。整轨筛选沿用原专用配置。按用户追加授权，所有批次共享 [Task-29 第二批配置](../../abra-experiments/task-29-general-rollout/t29-b02/checks/config.json)，作答 256、独立验证 32、裁判 32、沙盒 288。普通作答与工具作答合计，释放后补位。DinD 参考 4 核、12 GiB、50 GiB 临时盘，复用[已登记内层镜像](../../general-rollout/benchmarks/finqa/source.json)，无新增模板计划 |

**预算核验。** 已离线核对[编排端](../../general-rollout/backends/abra.py#L138)能只对闭卷题覆盖窗口和输出上限。Carbon 服务端对 256K 的支持尚未实测。正式采集时按[实际请求](../../general-rollout/backends/audit.py#L36)核对输出上限和剩余窗口，预留 4,096 tokens。单列长输入占用窗口导致的上限下调及服务端拒绝。整题限时 10,800 秒，平台超时覆盖归档和独立验证。

**训练计量。** [当前资格判定](../../general-rollout/core/decisions.py#L17)仍依赖[旧分词配置](../../general-rollout/training/tokenizer.json)。实施时复用 [OCC 锁定的 DeepSeek 1214 编码](../../general-rollout/training/occ/measure.py)，在首次筛选前重算完整原轨，保留思考、展开图像，按不超过 400,000 tokens 判定长度。用恰好达标、超限、两种编码给出去留相反结论的样本验证筛选，再用含图和分段样本核对监督区间。交付时另按各段实际可见上下文计量，重放历史只作输入。

**正式训练采用默认满并发派发。** 起草基线的[批次管理](../../general-rollout/core/campaign.py#L363)限制普通训练显式开启直发，工作区的[控制器](../../general-rollout/core/controller.py#L300)已改为默认直发。保留 collection 身份和跨批防重，使用包含该行为的干净提交，显式绑定已验收的 Lite 构建，不配置定标分片或阶梯调度。冻结前离线核验普通训练无首题凭证也能补满额度、续接不重复、构建不符仍被拒绝。

提交前按[登录说明](../../docs/abra-login.md)核对 eval-pre 账号、owner、在途容量、额度、源码与镜像、模板净化、实际挂载、工具权限和超时。冻结输入及运行配置，持锁先落脱敏回执和固定 UUID，未知状态先查原 UUID。直接满并发派发，不定标、不试跑、不逐级放量。前项暂不可派时扫描后项，排队、未确认和未释放实例去重占槽，释放即补位。按时间戳核对占用、补位和空闲原因。明确额度耗尽时持久暂停共享额度的新提交，在途继续收集及判分。

**接入故障处理。** 隔离受影响的题或来源，其他来源继续派发。按原件复现问题，修复后离线复验，记录影响范围和版本。运行中的批次保持冻结，后续派发使用修订版并接续原账本。已归档的有效作答仅重放判分，保留首次结果和修订依据。

## 验收与交付

1. **离线检查。** 以合成对照和发布方评分程序检验检索缺证据、单位错位、同轮依赖、等价数学表达、长文截尾、错序和重复图片。文档计算应接纳必须查另一页脚注才能核算的单表题，拒绝同页多表、同页跨年、人工分页和仅靠表格即可计算的题。对污染扫描植入已知变体。回读冻结清单，检查各层合计、跨源唯一性、单教师单采、总量上限和重启幂等性。未通过的来源不派发。
2. **采集和判分。** 以冻结独立题数为固定分母，按来源列出可用、预留、实采、通过、整轨留存、最终入选与未决。有效错答、拒答、提取失败、长度截断均保留首次结果计零。判分故障优先重放已归档作答，仅确认无有效作答的基础设施故障允许按冻结上限补跑。未知终止或证据冲突进入审计。按来源留存脱敏个例和 Run、Session、Task 定位，核销本批资源。
3. **训练资产。** 按[交付手册](../../docs/trajectory-delivery.md#训练计量与基础资格)核实六项资格。采集索引采用 [post_rollout 策略](../../general-rollout/core/campaign.py#L752)，经过 OCC 结构校验和 whole-v1.1 后导出，确保索引与[正式导入器](../../general-rollout/training/occ/capture.py#L93)要求的保留集合一致。完整原轨质量审计在正式交付时执行，避免默认 occ_ready 提前剔除质量问题后索引与保留清单错位。锁定上游 `68b0da5cd9fcd488d65aabf39b34880812ae8f24`，逐源交付基础资产，按入选清单形成 V4 增量包并全量回读。核实真实可见上下文、工具配对、图片摘要及每个原始助手轮恰好监督一次。压缩分段不合规按现行规则整轨排除。只在事后按原轨统计自然压缩、压缩后继续作答且判分通过、其中最终入选三项数量。
4. **比较和建议。** 用同一验收结果生成 [report.md 与 summary.html](../../docs/trajectory-report.md)。有效监督量只计未屏蔽的助手目标。按来源和目标行为列新增独立题、有效监督量、每百道实采题的目标示范数及实际消耗。数学思考严格大于 40,000，科学为闭区间 30,000–80,000，均按原轨累加。长检索沿用至少 15 个助手轮，另报跨来源证据覆盖。行为可重叠，全库按原轨去重。分别报告首轮长输入和单轮输出截断数。按 [V3.1 超长轨迹标准](../task-38-general-data-v3-1-resampling/report.md#L35)统计整轨超过 128K 的监督量及读取侧实际保留情况，缺测单列。结合净增覆盖和单位成本提出 V4 配比建议，不预设训练增益。OSS 归档和飞书发卡分别另行授权。


## 执行进展

**2026-12-29，接入与离线验收。** 本轮在 main 的实际开发基线为 `989aba2b03c99461c6e28d3ec7e075c4a23ec57f`。保留工作区中已有的其他任务改动。正式控制器使用 main 提交的只读分离检出，与主工作区共用原有受限材料和预留账本。Lite 工作树及 origin/wndai/general 均为计划指定的 `eb3fd812e5328b5016725fd8948f62ab79bb9513`，不修改外层源码。

[来源下载与校验](../../abra-experiments/task-39-general-data-v4-rollout/sources.py)已核对 14 份 HF 发布清单及 MuSiQue 原包。MuSiQue-Ans 训练集 19,938 题，三跳 4,387 题，四跳 1,175 题。EntiWeave 训练集 4,486 行，version 4 有 1,916 行。两套 Molmo2 另有研究教育用途说明、生成模型条款或原图授权问题，未明确适用于本次训练前不派发。Lite 普通输入含任务说明和配置合计最多 10 个文件，超限整题排除。

[去重](../../abra-experiments/task-39-general-data-v4-rollout/isolate.py)覆盖历史各版索引与已审计的全量评测窗口。ScienceWorld 一个旧版索引的 1,001 个偏移不再对应当前物料，逐条使用原记录和题号双摘要校验，全部找回。[计量验收](../../abra-experiments/task-39-general-data-v4-rollout/meter.json)使用原轨完整投影与 OCC 同一编码，核对了 400,000 和 400,001 边界、旧编码误筛及含图历史掩码。共享账号预检限已构建、无新增镜像任务和无 FC 变更的 Local 或 DinD 采集，保留前后快照及归属核查。CLI 0.1.21，Node 24.22.3，eval-pre 身份检查通过。20:51:42 UTC 全量查询在途 0，FC 沙盒 0，派发时更新。

**首批 MuSiQue。** [历史核验](../../abra-experiments/task-39-general-data-v4-rollout/history.json)覆盖 41 个题池、141 版索引、1,792,212 条物料。按分解链绑定实体后再对各跳去重，保留独立原始 ID。[MuSiQue 清单](../../abra-experiments/task-39-general-data-v4-rollout/musique.json)冻结 400 题，其中三跳 360、四跳 40。全部保留干扰段，分页搜索每次最多返回 5 个标题。答案别名和支持段精确匹配与发布方程序逐题对照，另要求实际读取必要段落且返回摘要匹配。

批次 `t39-musique/t39-musique-carbon` 的[逐题预检](../../abra-experiments/task-39-general-data-v4-rollout/t39-musique/offline.json)绑定本地 main 提交 `c988ebda73d00190e142b6b0e5198ef139f0c022`。仓库 HTTPS 无写入凭据，GitHub 连接的创建树请求返回 403，外层 Lite 已推送，编排提交暂存本地。首 Run `d2b5da57-00bb-4f75-b50e-50a1569b76b3`，运行身份按 [runs](../../abra-experiments/task-39-general-data-v4-rollout/t39-musique/t39-musique-carbon/runs/) 下的 UUID 回执定位。21:03:33 UTC 首次分配误将框架 700 路实验上限当作全账号上限，扣除外部占用只分到 1 路。按[共享账号约定](../../general-rollout/README.md)纠正，21:04:07 已预留 128 路，此时评分数为 0。后续按本任务共享上限和实际平台准入派发。

**调额与在途接续。** 追加授权后，[调额记录](../../abra-experiments/task-39-general-data-v4-rollout/t39-musique/capacity-change.json)保持原始实验清单不变。[接续程序](../../abra-experiments/task-39-general-data-v4-rollout/resume.py)锁定本地 main `f11d56f3fe9803b5f94aa1a83edab26c3c4f4284`，保留 38 个 UUID、140 道题及其原有回执。Lite 请求保留嵌套的 extra_body，Carbon 历史回传只含 reasoning_details。改按实际结构核对完整参数和逐轮摘要，39 份已归档作答离线核对通过，32 份隔离记录改用原轨重审。21:09:20 UTC [控制器记录](../../abra-experiments/task-39-general-data-v4-rollout/t39-musique/t39-musique-carbon/events.jsonl)确认作答、验证、裁判、沙盒生效额度分别为 256、32、32、288，已预留 256 个作答槽。21:09:48 已判 64 题，隔离 0。按平台状态和会话可见量另报实际运行量。

**数学。** [构池](../../abra-experiments/task-39-general-data-v4-rollout/maths.py)限定可核对的整数末答，不给教师任何原解。[OpenMathReasoning](../../abra-experiments/task-39-general-data-v4-rollout/omr.json)取 cot 前八个完整分片，177,840 行归并筛出 7,367 题，固定抽 650 题。72B 工具解通过率均为 0，其中 581 题另有两份不同 CoT 解通过 Math-Verify，69 题一份。[OpenR1](../../abra-experiments/task-39-general-data-v4-rollout/r1.json)全 93,733 行回指 [NuminaMath-1.5](https://huggingface.co/datasets/AI-MO/NuminaMath-1.5/tree/1b05109f9e5c1ad06c0663519502416c30b300f8) 全 896,215 条，按非合成原题、原答、有效性标签和生成解复验筛出 3,122 个候选，排除跨源题族后取 350 题。两组按外部难度优先、同层种子 39 排序，统计仅代表该选样范围。

**跨批派发。** 数学批 `t39-math/t39-math-carbon`，本地 main `5847ba491280a6f4dfeb56af2371b8e2c2e7bb5c`，[逐题预检](../../abra-experiments/task-39-general-data-v4-rollout/t39-math/offline.json)通过 1,000 题，首 Run `0e713c51-39cf-4163-a6c8-685ce0b96e83`。[共享调度](../../abra-experiments/task-39-general-data-v4-rollout/share.py)按每批目标、已生效与仍占用三者最大值扣减，先等上批确认释放，再给下一批。[调额日志](../../abra-experiments/task-39-general-data-v4-rollout/balance/history.jsonl)显示 21:12 UTC 数学开始接续，21:13 两批分到 149 和 107 路作答，21:19 转到 29 和 224 路，过渡间隙不超发。首份实轨经 1214 完整重建得到 9 个助手轮，5,196 个完整 tokens，3,278 个监督 tokens。

**同轮工具。** [查询重建](../../abra-experiments/task-39-general-data-v4-rollout/queries.py)按返回记录内可索引字段查找，逐参数验证改值后原结果不再命中。仅允许可从首次用户请求独立绑定的只读操作。调用顺序、同轮与跨轮、重复调用、错误摘要和末答错误均做离线对照。[ToolACE](../../abra-experiments/task-39-general-data-v4-rollout/toolace.json)全 11,300 条含点号限定名也纳入解析，仍无合格记录。[Nemotron-Agentic](../../abra-experiments/task-39-general-data-v4-rollout/agent.json)全 316,094 条中 532 条可还原，去除 247 个重复题族后保留 285 题，154 题同工具查不同记录，131 题涉及不同工具。独立裁判核对最终交付，单独核对原轨中工具、参数、返回和助手轮，串行正确照常计分。

**工具批与裁判容量。** `t39-tools/t39-tools-carbon` 绑定 main `a5c7096907edcbbe434919028d2094184dda9aa3`，[派发预检](../../abra-experiments/task-39-general-data-v4-rollout/t39-tools/offline.json)覆盖 285 题，首 Run `0b5fc92c-c9f5-45d2-a1d6-dff68ae05aa5`。Task-29 第二批外层限额为 32 个裁判，但 judge.shared_workers 文件锁仍限定 16 个。采用 main `10e8f29d1b4e7800700778aa627fbf736ad08813` 的[调额程序](../../abra-experiments/task-39-general-data-v4-rollout/judge_capacity.py)使文件锁跟随 32 路共享额度，判分服务、协议和已发请求不变。数学和 MuSiQue 均用确定性判分。21:24 UTC 从原轨核到 191 次闭卷请求上限均为 262,144，2,817 次工具请求均为 65,536。独立裁判流无效时按原作答重放并保留退避。

**视觉。** [SPIQA](../../abra-experiments/task-39-general-data-v4-rollout/spiqa.json)全量 25,459 篇论文和 262,524 对问答，与 [arXiv 许可快照](https://huggingface.co/datasets/librarian-bots/arxiv-metadata-snapshot/tree/c428226b689a0e17db2cd55265133b9eca15d97f)对齐 25,453 篇。取 CC BY 4.0 或 CC0、能核对 v1 原文的图表题，限一文一题。按发布包目录和成员 CRC 取原图，核对文件摘要，与历史和评测图做精确和感知比对。160 题附件原样回读通过，数据图 67、示意图 55、表格 38。每题只有一张图，独立裁判同时核对原图取证与末答。[Molmo2-MultiImageQA](../../abra-experiments/task-39-general-data-v4-rollout/molmo.json)图组均为 2–5 图，URL 与摘要数量吻合，缺逐图许可字段。[Syn](../../abra-experiments/task-39-general-data-v4-rollout/syn.json)核对 chart、circuit、diagram 共 96 个训练分片与数据卡。两源均未确认训练使用范围，保留多图缺口。

**检索补缺。** [关系链接](../../abra-experiments/task-39-general-data-v4-rollout/enti.json)和[实体链接](../../abra-experiments/task-39-general-data-v4-rollout/enti-entities.json)分开检查。EntiWeave 的 1,916 条 version 4 中，1,881 条有可用结构，1,501 条各关系均有链接。原网页只使用可保留的英文维基百科署名来源，未将未知使用范围的转载、付费站和社交平台作为可交付原件。关系链接全覆盖且至少两页的有 11 题。扩至实体链接并要求答案可绑定实体、每条关系两端齐备后有 60 题，其中 1 题超出采集范围。对其余题的 213 个链接取回 212 页，1 页返回 404。59 题均未能在原文定位全部关键关系，未派发。结论限于本次可核实的原件与实体匹配口径。

[MuSiQue 追加视图](../../abra-experiments/task-39-general-data-v4-rollout/musique_extra.json)扫描完 5,562 条三、四跳题，排除预留题族和底层子问题复用后再得 63 题，其中三跳 61、四跳 2。原 400 题视图按旧索引逐条回读，内容与偏移未变。检索实际合计 463 题，缺 537 题，均为发布方段落检索。SPIQA 预检通过 160 题，批次 `t39-figures/t39-figures-carbon` 绑定 main `d45c9af71f3bc5e56bda3ee9badd2f80bee4cfe9`。高频新增 Run 时共享账号列表出现相邻页重复，改按 UUID 去重、检查游标前进并逐个刷新活动 Run。

**派发与回读。** 检索追加批 `t39-retrieval/t39-retrieval-carbon` 使用本地 main `35c48262bb218e5758e9328d446d63a141a35c46`，[预检](../../abra-experiments/task-39-general-data-v4-rollout/t39-retrieval/offline.json) 63 题，首 Run `25a4cd1e-e849-43c6-b032-73050f00ac8d`。首批 MuSiQue 的首 Run 在旧审计隔离期间已写结清标记，保留原标记并按回执和归档哈希重开审计，21:49 UTC 全 400 题判分落盘，隔离 0。

工具批 106 个 Run 和 285 份作答均已完成。[切换前记录](../../abra-experiments/task-39-general-data-v4-rollout/t39-tools/t39-tools-carbon/judge-drain.json)保留已判 124 题和一个未结束的裁判流。21:46 UTC 停止已暂停的旧控制器，原 UUID 与判分请求保留，按[运行修订](../../abra-experiments/task-39-general-data-v4-rollout/t39-tools/t39-tools-carbon/operational-update.json)从归档接续。[文件锁实测](../../abra-experiments/task-39-general-data-v4-rollout/t39-tools/judge-slots/usage.jsonl)已用到编号 31，21:48 UTC 控制器预留 32 路，期间至少 30 路请求实际重叠。同一时间数学与检索追加批分别预留 243 和 13 路作答，验证预留上限 32，跨批沙盒上限 288。
