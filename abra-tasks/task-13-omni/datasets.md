# Task-13 数据集与评分协议

**第七轮沿用 11 项公开评测、12 个训练池及 16 个训练分项的冻结协议。** 公开正式范围为 2,679 题，训练候选共 521,957 题。历史回放使用各轮原题单和归档。[DeepSeek 批量回归](plan.md#deepseek-批量回归)从现有范围独立抽取 512 道公开题和 800 道训练题，不重新建池。历史的样本量和模型配置见[第六轮协议](history/datasets-round6.md)。

[固定筛选规则](brief.md#rollout-前后固定筛选规则) · [第七轮方案](plan.md) · [公开评测](#公开评测速查) · [训练池统计](#候选池规模与防污染) · [训练接入](#训练来源与候选池)

<a id="protocol"></a>
<a id="runtime"></a>
<a id="network"></a>

## 每题作答时限与轮数

以下为[基线作答配置](history/plan-round6.md#共用配置)。模型实际支持的窗口与输出上限按冻结请求核验。作答时限包含模型等待和工具执行，验证单独计时。一次助手回复算一轮，可含多次工具调用。未列轮数的工具任务不另设轮数上限。两档均保留 Pi 自动压缩和单次输出动态下调，不另限整题累计输出。

| 作答方式 | 提示、工具和环境 | 上下文 / 单次输出 | 整题作答时限 |
|---|---|---:|---:|
| 单轮 | 无工具，缺省无系统指令。平台单轮环境，无专用作答容器。按题附图或全文 | 400,000 / 131,072 | 10,800 秒，一次回复 |
| 自定义工具 | 保留原消息或上游模板，只开放声明的函数。每题独立、断网的内层容器 | 320,000 / 65,536 | 10,800 秒 |
| 文件与 shell | Pi 默认系统提示和工作目录上下文，开放 read、bash、edit、write。内层按题配置网络和用户 | 320,000 / 65,536 | 10,800 秒 |

新版通用 Harness 对 Gemini 4 Carbon 的单次请求超时和 HTTP 空闲超时均为 7,200 秒。整题仍为 10,800 秒，客户端不自动重试。第七轮只离线核验该配置。

网络说明只约束内层作答与原地测试容器。常规工具任务内层为 2 核、8 GiB，独立判题按各项配置。平台单轮环境和外部裁判的联网条件另计。作答侧隔离参考答案、隐藏断言和测试。容器资源采用项目规格，不假定与上游机器或时延相同。生成作答材料时统一写入 10,800 秒整题时限。SWE-rebench 和 TMax 放宽了上游默认作答时限，原地判分仍读上游配置。详见[时限与外层余量](history/plan-round6.md#作答时限轮数与工具调用次数)。

**作答完整性前置判分。** 输出长度截断（终止原因为 `length` 或 `max_tokens`）、达到步限仍未提交最终答案或规定交付物、整题作答超时仍未完成提交，均记 `0` 分且不入训。动态下调输出额度后正常结束、最后一步正常提交的照常判分。平台收集异常与证据冲突按[异常分流规则](plan.md#作答结束与判分)单列。

<a id="judge"></a>

**正式模型判分。** [独立 DeepSeek 裁判](../../general-rollout/benchmarks/_llm_judge.py)各阶段固定为 `reasoning_effort=minimal`、温度 0、最大输出 32,768 tokens。保留发布方提示、解析和各项计分规则。每阶段至多三次判定，传输故障单独计数。裁判自身输出截断时仍按实际交付解析，取得有效判定后直接采用，不增设第二次独立判分。耗尽重试仍无有效判定则记未决。详见[计分与轨迹](plan.md#计分与轨迹)。

## 公开评测速查

正式评测按题单次作答。除 MMMU-Pro、AutomationBench、BrowseComp-Plus 使用[冻结子集](../../abra-experiments/task-13-omni/data/blacklist.json)外均取全量。子集按层和标识排序，每项以种子 20261208 分项无放回抽取。原始发布版本、文件摘要和模板见各适配器目录及[冻结程序](../../abra-experiments/task-13-omni/data/blacklist.py)。采样、工具、模型和预算相对外部公开榜的差异见各行说明，不同指标不合并。

### 单轮评测

| 来源与正式范围 | 作答输入和上游差异 | 判分与协议差异 |
|---|---|---|
| <a id="arxivmath"></a>[ArXivMath](../../general-rollout/benchmarks/arxivmath/) 151，MathArena 两版 103＋48，f0a9cf83、dca0d771 | 各自 YAML 指令加原题，要求末答入框，保留题内格式 | [MathArena 解析与等价比较](../../general-rollout/benchmarks/_matharena.py)，按配置处理列表和分隔符，非严格格式，只判末答 |
| <a id="apex"></a>[Apex 2025](../../general-rollout/benchmarks/apex/) 12，ac8a641d | train 全量，原题前加赛事入框要求，采用共用单轮预算 | 同一数学解析器，完整末答按数学等价判 0/1 |
| <a id="hle"></a>[HLE-Diamond](../../general-rollout/benchmarks/hle_diamond/) 1,000，04eeb7ef | 728 文字、272 图文。官方系统提示要求解释、末答和置信度 | 按 22ed3074 模板比较文字题、参考和回答，裁判不看图。沿用 correct 主分，独立 DeepSeek 裁判替换上游 o3-mini。历史复判对照见[第三轮报告](history/report-round3.md#统一-32k-裁判复判) |
| <a id="aa"></a>[AA-OmniScience Public v1.1](../../general-rollout/benchmarks/aa/) 300，1f9cbcec | 领域、子主题填入官方系统模板，原问题要求简答或明确未知 | 替换上游裁判模型，保留 A 正确 +1、B 错误 −1、C 部分正确及 D 未尝试 0 |
| <a id="ifbench"></a>[IFBench_test](../../general-rollout/benchmarks/ifbench/) 300，ed7c1245 | AllenAI 发布的评测题位于 train 分片，原提示直传 | 36e538d6 检查器，固定语言检测种子。严格列检查原文，宽松主列接受去首尾行或星号等变体，整题约束全部满足才通过 |
| <a id="lcr"></a>[AA-LCR v1.1](../../general-rollout/benchmarks/aa_lcr/) 100，9a77ef56 | 30 组材料，按 CSV 顺序拼接带编号的全文和问题，不检索、不摘要 | 官方模板比较问题、修订标答和终答，读取 JSON verdict，不重新核查文档 |
| <a id="mmmu"></a>[MMMU-Pro Vision-only](../../general-rollout/benchmarks/mmmu_pro/) 300 / 1,730，0d7426df | 30 学科各 10 题。官方图像指令要求转述、推理和末行字母，保留原图与实际选项数 | b26bdefc 映射与提取，有效字母匹配。无法提取记 0，取消随机猜测 |

### 工具评测

| 来源与正式范围 | 提示、环境与预算 | 判分与协议差异 |
|---|---|---|
| <a id="office"></a>[OfficeQA Pro v1](../../general-rollout/benchmarks/office/) 133，763a8366 | 文件与 shell，断网，697 份只读公报。按 [Hermit 指引](https://github.com/Infini-AI-Lab/hermit/blob/95164814ff01b6c3cdcc16b1d70f401c89432ef4/examples/officeqa_harbor/utils/prepare.py#L66-L115)将论文指引置于题前，改本地路径并移除网页搜索。需外部数值的题仍计入 | 7b9a3c15 奖励函数取最后完整答案标签，缺失时检查正文，规整单位和格式。主列相对容差 1%，精确列零容差 |
| <a id="automation"></a>[AutomationBench v1.0.6](../../general-rollout/benchmarks/automation/) 120 / 600，4a8e1061 | 六域各 20。原 system/user，断网模拟业务初态，仅 api_search、api_fetch、base64_encode，50 轮 | 先核验作答完整性，达到 50 轮步限且末步未提交直接记 0；正常提交后导出终态，独立检查允许服务和隐藏断言，按官方严格全通过计分（部分分仅作内部记录） |
| <a id="deepswe"></a>[DeepSWE v1.1](../../general-rollout/benchmarks/deepswe/) 113，datacurve-ai，0b9fabbb | 文件与 shell，原 instruction.md，逐题镜像，作答和验证断网。上游 113 题均为 10,800 秒 | 按上游仅取基线至 HEAD 的已提交补丁，在同版干净容器应用并运行隐藏测试，测试限 1,800 秒。未提交改动不收取 |
| <a id="browse"></a>[BrowseComp-Plus](../../general-rollout/benchmarks/browsecomp/) 150 / 830，Tevatron 题、语料、索引 144cff8e、b27b02bc、b3f37f70 | 全局抽样。换行系统占位，官方无全文模板，断网仅开放 search。BM25 最多五条，含 ID、分数和开头至多 512 个 Qwen3 tokens。100 轮，不沿用示例累计 10,000 输出限制 | 04694903 提示与解析，独立 DeepSeek 裁判替换 GPT-4.1，取正确性并保留置信度，不另算引用分 |

<a id="terminal"></a>

Terminal-Bench 2.1 暂缓，外网依赖尚未解决。全部 89 题仍在防污染母表。详见[历史接入](history/datasets-round1-2.md#terminal)。

<a id="第三轮配置与候选池"></a>

## 候选池规模与防污染

**[有效清单](../../abra-experiments/task-13-omni/data/active.json)锁定 12 池共 521,957 题。** [原始来源](../../abra-experiments/task-13-omni/data/sources.json)和[新增来源](../../abra-experiments/task-13-omni/data/alignment-sources.json)固定发布版本，下载回执给出完整修订号。适配器中的来源文件另锁定程序、镜像或输入摘要。许可、语料与底层仓库条款仍适用，见[历史来源核对](history/datasets-round1-2.md#训练来源与候选池)。入池不授予额外使用权。各项名称链接到当前适配器和来源锁，以下短哈希标识数据或实现的固定版本。

<a id="filters"></a>

**Task-13 按[固定筛选规则](brief.md#rollout-前后固定筛选规则)只在建池时筛一次。** 保留原有分项清洗、去重和防污染，去除纯选择题、合成拒答题和需要实时交互裁判的算法题。沿用已筛好的题池，题单确定后直接派发，不根据模型是否可能跳过思考筛题，不按关键词、图片或分项再筛，不做模型分类、二次复核或 MMMU 特殊放行。只有用户本人后续显式要求才能变更，须同步 brief、plan、本文及受影响的现行文档。

以下统计记录第三轮建池过程。原池含 DR Science 99 题，共 522,056 题。当前 DR 仅保留 Web 与 Finance，沿用已有复扫结果。

下表从专项预检后开始，行名链接指向对应来源的核验记录。DR 排除 Science 的全部 100 条输入（1 条原已列为受限、99 条原已入池），其余来源沿用第三轮复扫结果。选择、交互和拒答分别指纯选择、需要实时裁判的算法题和合成拒答模板。首问列只计 Arena 不完整或必须用工具的请求。受限列单列具体操作限制。待核不入池。并图列是保留标签中按图去重移除的条数。Workplace 直接按全量划分保留。

| 池 | 预检后 | 选择 | 交互 | 拒答 | 首问 | 受限 | 待核 | 并图 | 入池 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [deepcoder](../../abra-experiments/task-13-omni/data/round3/deepcoder-verified.json) | 24,026 | 6 | 59 | 0 | 0 | 0 | 67 | 0 | 23,894 |
| [swe_rebench](../../abra-experiments/task-13-omni/data/round3/swe_rebench-verified.json) | 18,203 | 3 | 1 | 0 | 0 | 2 | 10 | 0 | 18,187 |
| [tmax](../../abra-experiments/task-13-omni/data/round3/tmax-verified.json) | 6,924 | 0 | 1 | 0 | 0 | 72 | 0 | 0 | 6,851 |
| [deepmath](../../abra-experiments/task-13-omni/data/round3/deepmath-verified.json) | 31,635 | 428 | 3 | 0 | 0 | 1 | 24 | 0 | 31,179 |
| [science_open](../../abra-experiments/task-13-omni/data/round3/science_open-verified.json) | 60,074 | 41 | 0 | 9 | 0 | 217 | 2 | 0 | 59,805 |
| [science_python](../../abra-experiments/task-13-omni/data/round3/science_python-verified.json) | 90,563 | 75 | 1 | 16 | 0 | 355 | 0 | 0 | 90,116 |
| [workplace](../../abra-experiments/task-13-omni/data/round3/workplace-verified.json) | 1,800 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1,800 |
| [dr_tulu2](../../abra-experiments/task-13-omni/data/active.json) | 1,231 | 0 | 0 | 2 | 0 | 5 | 103 | 0 | 1,121 |
| [nemotron_if](../../abra-experiments/task-13-omni/data/round3/nemotron_if-verified.json) | 46,350 | 1,219 | 8 | 906 | 0 | 370 | 42 | 0 | 43,805 |
| [ifevalg](../../abra-experiments/task-13-omni/data/round3/ifevalg-verified.json) | 88,057 | 2,587 | 0 | 739 | 0 | 2,782 | 2,495 | 0 | 79,454 |
| [arena](../../abra-experiments/task-13-omni/data/round3/arena-verified.json) | 127,487 | 1,658 | 34 | 1,017 | 11,717 | 1,669 | 270 | 0 | 111,122 |
| [vqa](../../abra-experiments/task-13-omni/data/round3/vqa-verified.json) | 125,994 | 679 | 0 | 0 | 0 | 22 | 0 | 70,670 | 54,623 |
| 合计 | 622,344 | 6,696 | 107 | 2,689 | 11,717 | 5,495 | 3,013 | 70,670 | 521,957 |

Arena 首问排除项包含不完整 9,298 条和需工具 2,419 条。DeepMath 的 753 条标答解析失败已在预检中扣除。

[防污染母表](../../abra-experiments/task-13-omni/data/blacklist.json)覆盖 12 项公开完整范围和五项内部测试，包括暂缓的 Terminal-Bench、MMMU-Pro 同源文本和 AA-LCR 全文。按规范化后的题干和可用系统字段比对连续 13 个词或含中日韩文字的连续 13 个字符，另查长文、仓库和同源任务。全部池复扫零命中。图片内容、隐藏参考、部分嵌套字段和语义改写不在文本复扫覆盖内。

### IFEvalG 排除分布

95,373 条先排除约束问题 3,636、黑名单 3,543 和补充重合检查命中 137。以余下 88,057 为分母，第二轮未入池 12,317（13.99%），第三轮未入池 8,603（9.77%）。纯选择 2,587（2.94%）、实时裁判 0（0.00%）、拒答模板 739（0.84%）、执行受限 2,782（3.16%）、待核 2,495（2.83%）。

第三轮[分层盲复核](../../abra-experiments/task-13-omni/checks/round3/ifevalg-review.json)发现初筛拒答模板 32 条中仅 7 条同判。随后全量逐条重判，对 10,981 条用第三份提示裁决分歧。任一轮标为受限则单列，其余须两次同判，无法确定则待核。[标签迁移表](../../abra-experiments/task-13-omni/checks/round3/ifevalg-resolution.json)保留三次判断。三轮用同一模型，分歧反映提示敏感性，缺少人工金标来估计误删率。

## 训练来源与候选池

以下规模均为有效候选数。公开 DeepSWE 已映射全部 113 题。训练 SWE-rebench 与 TMax 所需镜像按抽样清单增量同步，数量以实际绑定为准。第六轮的逐题镜像绑定、题池引用和清洗凭证随批次冻结。第七轮按[材料与验收凭证](plan.md#材料与验收凭证)验证其对应关系。

本轮各训练来源先执行[作答完整性判分](#每题作答时限与轮数)，再按[六项固定条件及分项约定](brief.md#rollout-前后固定筛选规则)选样。允许正常的工具调用或最终回答回合没有可见思考内容。整条轨迹至少一个助手回合须有非空 `thinking`，已返回的思考内容须完整保留，遮蔽、截断或采集丢失均不入选。验收与汇总复用同一份结果。原始分项指标、工具使用统计和导出前复核均不增加筛选条件。新训练任务的长度筛选和监督量统计统一使用[DeepSeek 1214 计量口径](../../docs/trajectory-delivery.md#训练计量与基础资格)。

### 编程、仓库与终端

| 来源与准入 | 提示、环境与判分规则 |
|---|---|
| <a id="deepcoder"></a>[DeepCoder Preview](../../general-rollout/benchmarks/deepcoder/) 23,894，agentica-org [177913a7bd43](history/datasets-round1-2.md#deepcoder)。LCBv5 590、PrimeIntellect 16,031、TACO 7,273。检查测试配对、接口、类型和可转换性，排除一条无穷值测试 | 单轮原题含可用起始代码，注明函数或标准流接口。取最后完整围栏代码块。独立断网 rLLM 容器，2 核、2 GiB、1,800 秒。全部测试通过才得 1，失败可提前停止，取消两源最多抽测 15 点 |
| <a id="rebench"></a>[SWE-rebench V2.1 RL](../../general-rollout/benchmarks/swe_rebench/) 18,187，训练表 [26c0145d](history/datasets-round1-2.md#rebench)、Harbor 0e0ee91c。保留五语言且质量标记为空的实例，排除 DeepSWE 的 91 仓 | 文件与 shell，原 problem_statement，沿用官方 V2.1 RL 逐题镜像、用户与工作区。**内层作答与原地验证均关闭公网访问**（外层模型 API 保持连接）。整题作答 10,800 秒（上游 3,000 秒），原地验证 2,400 秒。按 c24af324 生成并执行离线测试，核对发布方报告、测试结果、修复与回归目标及奖励。实际测试失败按协议计零。没有已执行测试时，完整官方材料若能确认 Go 缺少被测接口或 Cargo 被测代码编译失败，同样计有效零分。若测试补丁冲突阻止验证、仅留下占位奖励等，现有证据不足以作出有效判定，则记未决。保留首次轨迹与测试日志。训练选样沿用[通用满分条件](brief.md#rollout-前后固定筛选规则)，得分只看 `score == 1`。不运行镜像探针，不追查 Git 历史，不另查测试分或状态。 |
| <a id="tmax"></a>[TMax 13K v1.1](../../general-rollout/benchmarks/tmax/) 6,851，任务 [5305c260](history/datasets-round1-2.md#tmax)、元数据 bd6aa1e5。13,565 中保留强模型通过的 7,015，排除 89 道验证缺陷及重合题，检查 Terminal-Bench 同源 | 文件与 shell，原指令、预置工作区，联网。整题作答 10,800 秒（上游 600 秒），原地验证 300 秒。恢复可执行位，注入上游测试，验证完成后收二值奖励，不要求 pytest 摘要 |

### 数学与科学

<a id="deepmath"></a>

**[DeepMath-103K](../../general-rollout/benchmarks/deepmath/) 31,179。** zwhe99 [5cf055d1fe3d](history/datasets-round1-2.md#deepmath)。103,022 中保留难度至少 7 的题，防污染后 32,388，另排除 Math-Verify 无法解析的标答 753 条，再做题型筛选。单轮原题追加末答入框要求。沿用原数学解析器判等价，仅判末答；批量采集时原评分器判零的轨迹直接跳过，不另加替代解析重判。

<a id="science"></a>

**Nemotron-RL-Science-v1 开放简答分两池。** NVIDIA [cc485d0ec5b5](history/datasets-round1-2.md#science)，读取 so_openq，检查题目、标答及原工具声明。系统提示为空，保留用户请求和输出格式。按 NeMo Gym bba99447857d 的逐题正则提取，未匹配时可能保留原文。用官方等价模板和统一裁判，冲突或无效标签按异常处理。

- [无工具池](../../general-rollout/benchmarks/science_open/) 59,805，单轮作答，按最终答案判 0/1。
- [Python 池](../../general-rollout/benchmarks/science_python/) 90,116，按原声明提供 stateful_python_code_exec，题内保留解释器状态，题间隔离。断网镜像用户 1001，2 核、8 GiB，Python 3.12.16，单次执行 60 秒；含 NumPy、pandas，无 SciPy、SymPy，异常前已执行的修改保留且不重放。由作答模型自行决定是否调用 Python，直接作答与调用工具的轨迹均按最终答案判分并依通用规则选样；统计 Python 工具使用示范时只计实际调用过 Python 的轨迹。

### 办公与检索

<a id="workplace"></a>

**[Nemotron Workplace Assistant](../../general-rollout/benchmarks/workplace/) 1,800。** NVIDIA [17d18b4e0e1e](history/datasets-round1-2.md#workplace)，train 1,255 与 validation 545 合用。核对原 system/user、非重复首问、参考动作和 26 或 27 个业务函数。断网模拟会话，原地验证 180 秒。官方验证器从相同初态分别执行模型动作和参考动作，五张业务表全部匹配得 1。缺奖励时可按归档动作重放。其中 241 题参考动作为空。

<a id="tulu"></a>

**[DR Tulu 2](../../general-rollout/benchmarks/dr_tulu2/) 1,121。** AllenAI Web [3107632776b7](history/datasets-round1-2.md#tulu) 保留 1,021，Finance 42ea10d51164 保留 100。要求问题和参考短答可用。按子集用官方 system/user 模板，断网，仅 search 和 webterminal 访问本域冻结语料。151 轮，不另限上游训练的 150 次工具执行和累计 131,072 输出。用对应模板先提取再判等，提取为空按协议失分，不加训练工具惩罚或 Qwen 格式检查。全库检索排序等价性未核实。

Science 因[长答裁判截断](history/report-round3.md#统一-32k-裁判复判)暂缓。共享镜像保留历史语料，启用子集由来源配置限制。原始数据、量表和独立实验见[历史记录](history/datasets-round1-2.md#tulu)。

### 指令遵循与对话

| 来源与准入 | 单轮输入与判分选样规则 |
|---|---|
| <a id="nemotron"></a>[Nemotron 指令遵循](../../general-rollout/benchmarks/nemotron_if/) 43,805，NVIDIA [bcdec57a62a1](history/datasets-round1-2.md#nemotron)。46,391 中检查无工具、非空请求、约束与参数配对 | 原用户提示。独立环境调用 Gym 检查器，固定语言检测种子，保留逐约束结果，全部满足得 1，其余记 0 |
| <a id="ifevalg"></a>[AllenAI 多约束指令](../../general-rollout/benchmarks/ifevalg/) 79,454，[2e3a77407b7f](history/datasets-round1-2.md#ifevalg)。无工具，按 Open Instruct c1342e93 预检约束标注，见[排除分布](#ifevalg-排除分布) | 首条用户请求，隐藏约束和参数。先按官方 IFEvalG 计算约束通过比例，再按 **0/1 二值化（满分记 1，其余有效分记 0）**，仅 1 分轨迹进入训练筛选 |
| <a id="arena"></a>[Arena Human Preference](../../general-rollout/benchmarks/arena/) 111,122，LMArena [6322995ab34d](history/datasets-round1-2.md#arena)。135,634 中去重、防污染，排除输入不完整或依赖外部工具的首问。取消最短字符数和学科限制 | 仅发送 A 侧首条用户文本，不发送静态回答、后续轮次或偏好。清理后的回复非空记 1、空答记 0，报告按完成率表述。照常采集并按通用轨迹筛选规则选样，不比对历史偏好回答或增设模型裁判 |

<a id="vqa"></a>

### 四项原始视觉问答

[共用入口](../../general-rollout/benchmarks/vqa/)合计 54,623。训练分片共 126,310 题，核对原图、问题与全部标注，剔除短边不足 256 像素的 316 题。建池时题型分类只看文本。按原图字节摘要每图留一题，ChartQA 同图优先人工题，同优先级按固定顺序选择。单轮发送原图和问题，追加只答短答的要求。发送前核对摘要，不切图、不重编码、不加 OCR 或模型判分。**DocVQA、InfographicVQA 和 TextVQA 先按各自原指标计算，再统一按 0/1 二值化（满分记 1，其余有效分记 0）；ChartQA 保留原宽松匹配二值评分，判零直接跳过。四项均只有 1 分轨迹进入后续训练筛选。**

| 来源 | 数量 | 原指标与二值选样口径 |
|---|---:|---|
| <a id="docvqa"></a>lmms-lab DocVQA，[539088ef](history/datasets-round1-2.md#docvqa) | 10,181 | 先算 Pix2Struct ANLS（忽略大小写，归一化编辑距离小于 0.5 时得 1 减距离，否则为零，多标答取最高），满分 1.0 记 1，其余有效分记 0 |
| <a id="infographic"></a>同仓 InfographicVQA | 4,354 | 保留完整信息图和全部短标答，先算同一 ANLS，满分 1.0 记 1，其余有效分记 0 |
| <a id="chartqa"></a>ahmed-masry ChartQA，[af8b6f5c](history/datasets-round1-2.md#chartqa) | 18,137 | 人工 3,525、增强 14,612，后续选样优先人工。保留原 Pix2Struct 宽松匹配（百分数换算，非零数值允许 5% 相对误差，其余忽略大小写比较），匹配记 1，判 0 直接跳过 |
| <a id="textvqa"></a>facebook TextVQA，[adeddaaa](history/datasets-round1-2.md#textvqa) | 21,951 | 保留十票。先算 MMF 指标（规整数字、冠词、缩写等，逐票留一，对其余匹配数除以三并截到 1，取均值），满分 1.0 记 1，其余有效分记 0 |

<a id="structured"></a>
<a id="decisions"></a>

## 已替换来源

Structured Outputs v2 已移除。SWE-smith、UltraTerminal、FineVision 分别由 SWE-rebench、TMax 和四个原始视觉集替代。保留[首轮记录](history/datasets-round1.md)和[第二轮依据](history/datasets-round1-2.md#已替换来源)，不从旧清单恢复派发。
